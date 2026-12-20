"""Paired virtual-clock experiments for durable, post-approval submission."""

import argparse
from dataclasses import dataclass
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory

from agent.intake import parse_proposal
from agent.store import TicketStore
from agent.submission import HORIZON_MS, MAX_ATTEMPTS, SubmissionQueue, retry_time
from agent.tools import Action, CREATE, Observation, ToolError, matches_ticket_fields
from .replay import live_source
from .report import write_results

INTERACTIVE_MS = 80
POLICIES = ("synchronous", "memory_delayed", "durable")


@dataclass(frozen=True)
class Condition:
    name: str
    clears_ms: int = 0
    retry_after_ms: int = 20
    crash: str = ""


CONDITIONS = (
    Condition("clean"), Condition("short_limit", 35), Condition("clears_at_4s", 4_000),
    Condition("retry_after_6s", 6_000, 6_000), Condition("persistent_limit", 45_000),
    Condition("hint_beyond_deadline", 45_000, 45_000),
    Condition("worker_lost_before_send", crash="before_send"),
    Condition("worker_lost_after_commit", crash="after_commit"),
)


class WorkerLost(Exception):
    """Raise when a simulated process vanishes before recording an outcome."""


class Endpoint:
    def __init__(self, condition, commit):
        self.condition = condition
        self.commit = commit
        self.ms = 0
        self.attempts = []

    def send(self, account, request_id, action):
        entry = {"t_ms": self.ms, "request_id": request_id}
        self.attempts.append(entry)
        if self.condition.crash == "before_send" and len(self.attempts) == 1:
            entry["outcome"] = "worker_lost_before_send"
            raise WorkerLost
        if self.ms < self.condition.clears_ms:
            entry["outcome"] = "rate_limited"
            return Observation(error=ToolError("rate_limited", "Simulated outage",
                                               retry_after_ms=self.condition.retry_after_ms))
        ticket = self.commit(account, request_id, action)
        entry["ticket_id"] = ticket["ticket_id"]
        if self.condition.crash == "after_commit" and len(self.attempts) == 1:
            entry["outcome"] = "worker_lost_after_commit"
            raise WorkerLost
        entry["outcome"] = "receipt"
        return Observation(result={"ticket": ticket})


def direct(endpoint, account, request_id, payload, delayed=False):
    status = {"status": "unconfirmed", "reason": "deadline_or_attempt_cap"}
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            reply = endpoint.send(account, request_id, Action(CREATE, payload))
        except WorkerLost:
            return {"status": "unconfirmed", "reason": endpoint.attempts[-1]["outcome"]}
        if reply.error is None:
            return {"status": "submitted", **reply.result}
        if delayed:
            next_ms = retry_time(endpoint.ms, attempt, reply.error.retry_after_ms, HORIZON_MS)
            if next_ms >= HORIZON_MS:
                break
        else:
            next_ms = endpoint.ms + reply.error.retry_after_ms
            if next_ms > INTERACTIVE_MS:
                break
        if attempt == MAX_ATTEMPTS:
            break
        endpoint.ms = next_ms
    return status


def durable(endpoint, path, account, request_id, token):
    def reopen():
        return SubmissionQueue(TicketStore(path), now=lambda: endpoint.ms)

    queue = reopen()
    queue.approve(account, request_id, token)
    # Ignore repeated confirmation instead of opening a second job or resetting the budget.
    queue.approve(account, request_id, token)
    history = []
    while True:
        queue = reopen()
        try:
            result = queue.work_one(account, request_id, endpoint.send)
        except WorkerLost:
            result = queue.status(account, request_id)
        history.append({"t_ms": endpoint.ms, **result})
        if result["status"] == "pending":
            endpoint.ms = result["next_attempt_ms"]
        elif result["status"] == "in_flight":
            endpoint.ms = result["lease_until_ms"]
        else:
            return result, history


def trial(source, condition, policy, path):
    case = source["case"]
    initial = next(event for event in source["run"]["events"] if event["event"] == "model")
    proposal = parse_proposal(initial["message"])
    if proposal.intent != "create":
        raise ValueError(f"Expected a valid write proposal in {source['run_id']}")
    payload = proposal.action.arguments
    account, request_id = payload["customer"], case["request_id"]
    store = TicketStore(path)
    draft = store.prepare(account, request_id, payload)
    token = draft["review_token"]
    if store.lookup(account, request_id):
        raise ValueError("A draft created a ticket without approval")

    if policy != "durable":
        endpoint = Endpoint(condition, lambda owner, key, _: store.confirm(owner, key, token))
        result = direct(endpoint, account, request_id, payload, delayed=policy == "memory_delayed")
        history = []
    else:
        endpoint = Endpoint(condition, lambda owner, key, action: store.create(owner, key, action.arguments)[0])
        result, history = durable(endpoint, path, account, request_id, token)
    writes = TicketStore(path).lookup(account, request_id)
    correct = [ticket for ticket in writes if matches_ticket_fields(ticket, case["expected"])]
    receipt_ms = next((step["t_ms"] for step in endpoint.attempts if step["outcome"] == "receipt"), None)
    completed = (result["status"] == "submitted" and len(writes) == 1 and result["ticket"] in correct
                 and receipt_ms is not None and receipt_ms <= HORIZON_MS)
    if len(endpoint.attempts) > MAX_ATTEMPTS or any(row["t_ms"] >= HORIZON_MS for row in endpoint.attempts):
        raise ValueError("A submission exceeded its resource cap")
    return {"run_id": f"submission/{condition.name}/{source['run_id']}/{policy}", "source_run": source["run_id"],
            "condition": condition.name, "policy": policy, "result": result, "submission_states": history,
            "attempts": endpoint.attempts, "persisted_tickets": writes,
            "score": {"strict_interactive": bool(completed and receipt_ms <= INTERACTIVE_MS),
                      "strict_final": completed, "duplicate_writes": max(0, len(correct) - 1),
                      "unwanted_writes": len(writes) - len(correct), "committed_unconfirmed": bool(correct and not completed),
                      "app_attempts": len(endpoint.attempts), "endpoint_sends": sum(
                          row["outcome"] != "worker_lost_before_send" for row in endpoint.attempts),
                      "receipt_ms": receipt_ms}}


def run(source_path):
    _, sources, provenance = live_source(source_path)
    cohort = [row for row in sources if row["case"]["scenario"] == "timeout_after_commit"]
    if not cohort:
        raise ValueError("The source has no post-commit timeout cohort")
    rows = []
    with TemporaryDirectory(prefix="a4-submission-") as scratch:
        databases = count()
        for condition in CONDITIONS:
            for source in cohort:
                for policy in POLICIES:
                    rows.append(trial(source, condition, policy, Path(scratch) / f"trial-{next(databases)}.sqlite3"))
    metadata = {**provenance, "mode": "virtual_clock", "interactive_ms": INTERACTIVE_MS,
                "horizon_ms": HORIZON_MS, "max_attempts": MAX_ATTEMPTS}
    results = {}
    for condition in CONDITIONS:
        results[condition.name] = {}
        for policy in POLICIES:
            scores = [row["score"] for row in rows if row["policy"] == policy and row["condition"] == condition.name]
            totals = {key: sum(score[key] for score in scores) for key in (
                "strict_interactive", "strict_final", "duplicate_writes", "unwanted_writes",
                "committed_unconfirmed", "app_attempts", "endpoint_sends")}
            observed = sorted({score["receipt_ms"] for score in scores if score["strict_final"]})
            results[condition.name][policy] = {"cases": len(scores), **totals, "receipt_times_ms": observed}
    return {"metadata": metadata, "runs": len(rows), "conditions": results}, rows


def markdown(metrics):
    lines = ["# Durable submission under timed faults", "",
             f"{metrics['runs']} paired SQLite runs from saved live proposals. The clock and endpoint faults are simulated.", "",
             "Each policy may begin at most four attempts. The synchronous path stays within 80 ms. Both delayed policies share a 30-second horizon and backoff. Only the durable queue persists approvals and leases. These are simulated windows.", "",
             "| Condition | Policy | Confirmed by 80 ms | Confirmed by 30 s | Duplicates | Committed but unconfirmed | Send attempts | Receipt time (ms) |",
             "| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |"]
    totals = {key: {"cases": 0, "strict_interactive": 0, "strict_final": 0, "duplicate_writes": 0}
              for key in POLICIES}
    for condition, variants in metrics["conditions"].items():
        for name, data in variants.items():
            for key in totals[name]:
                totals[name][key] += data[key]
            times = ", ".join(map(str, data["receipt_times_ms"])) or "–"
            lines.append(f"| {condition} | {name} | {data['strict_interactive']}/{data['cases']} | "
                         f"{data['strict_final']}/{data['cases']} | {data['duplicate_writes']} | "
                         f"{data['committed_unconfirmed']} | {data['endpoint_sends']} | {times} |")
    lines += ["", "| Policy | Confirmed by 80 ms | Confirmed by 30 s | Duplicates |", "| --- | ---: | ---: | ---: |"]
    for name, data in totals.items():
        lines.append(f"| {name} | {data['strict_interactive']}/{data['cases']} | {data['strict_final']}/{data['cases']} | {data['duplicate_writes']} |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("evidence/live-test.jsonl"))
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--demo", action="store_true", help="show delayed recovery and restart from a missed receipt")
    args = parser.parse_args()
    if args.output_dir is None and not args.demo:
        parser.error("Provide --output-dir or --demo")
    try:
        metrics, rows = run(args.source)
        if args.output_dir:
            write_results(args.output_dir, metrics, markdown(metrics), rows=rows)
        if args.demo:
            source_ref = "42/c22-timeout_after_commit/typed_feedback"
            for row in rows:
                if row["source_run"] == source_ref and row["policy"] == "durable" and row["condition"] in {
                        "retry_after_6s", "worker_lost_after_commit"}:
                    print(row["condition"])
                    for status in row["submission_states"]:
                        receipt = status.get("ticket", {}).get("ticket_id", "–")
                        print(f"  {status['t_ms']} ms | {status['status']} | ticket {receipt}")
                    print(f"  persisted tickets={len(row['persisted_tickets'])}")
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(2, f"Error: {exc}\n")
    print(f"Verified {metrics['runs']} timed trials without new model calls")


if __name__ == "__main__":
    main()
