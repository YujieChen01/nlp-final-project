"""Replay and score live campus proposals and controlled mistaken creates."""

import argparse
import hashlib
import json
from collections import Counter
from dataclasses import asdict
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory

from agent.intake import apply_proposal, intake_messages, parse_proposal
from agent.store import TicketStore
from agent.tools import CREATE, matches_ticket_fields
from .intake_cases import ACCOUNT, EXISTING, SPLITS
from .replay import tool_message
from .report import write_results

POLICIES = (("legacy_auto", "legacy", False, False), ("campus_auto", "campus", False, False),
            ("campus_review", "campus", True, False), ("campus_review_hardened", "campus", True, True))


def load_proposals(path, version, cases, arms):
    with path.open(encoding="utf-8") as stream:
        header = json.loads(next(stream))
        rows = [json.loads(line) for line in stream]
    planned = {(case.case_id, arm) for case in cases for arm in arms}
    if header["version"] != version or len(rows) != header["expected"] or len(rows) != len(planned):
        raise ValueError("Expected a complete intake trace for the frozen case version")
    cases = {case.case_id: case for case in cases}
    found = {}
    for row in rows:
        case_id, arm = row["case"]["case_id"], row["arm"]
        case = cases[case_id]
        pair = case_id, arm
        if (pair not in planned or pair in found or row["case"] != asdict(case) or "api_error" in row
                or row["request"] != intake_messages(ACCOUNT, case.request_id, case.text, legacy=arm == "legacy")):
            raise ValueError(f"Invalid or mismatched proposal: {case_id}/{arm}")
        found[pair] = row
    return header, found


def trial(case, policy, message, review, database, *, hardened=False):
    store = TicketStore(database)
    original_payload = {key: value for key, value in EXISTING.items() if key != "request_id"}
    existing, _ = store.create(ACCOUNT, EXISTING["request_id"], original_payload)
    proposal = parse_proposal(message, allow_preface=hardened)
    outcome = apply_proposal(store, ACCOUNT, case.request_id, case.text, proposal,
                             require_review=review, clarify_lookup=hardened)
    before_review = store.lookup(ACCOUNT, case.request_id)
    reviewer = "no_review"
    if outcome["status"] == "review_required":
        draft = outcome["draft"]
        # Score with an idealized reviewer; keep explicit human approval in the CLI.
        if case.intent == "create" and draft["fields"] == case.expected:
            reviewer = "approved_correct_draft"
            store.confirm(ACCOUNT, case.request_id, draft["review_token"])
        else:
            reviewer = "declined_incorrect_draft"
            store.cancel(ACCOUNT, case.request_id, draft["review_token"])
    writes = store.lookup(ACCOUNT, case.request_id)
    correct_create = case.intent == "create" and len(writes) == 1 and matches_ticket_fields(writes[0], case.expected)
    route = "clarify" if outcome["status"] == "clarify" else proposal.intent
    correct_route = route == case.intent
    if case.intent == "create":
        strict = correct_create
    elif case.intent == "lookup":
        target = case.expected["request_id"]
        expected = [existing] if target == EXISTING["request_id"] else []
        strict = (correct_route and outcome["status"] == "lookup_completed"
                  and proposal.action.arguments == case.expected and outcome["tickets"] == expected and not writes)
    else:
        strict = correct_route and not writes
    score = {
        "route_correct": correct_route, "strict": strict, "unwanted_writes": len(writes) - int(correct_create),
        "unwanted_non_create": len(writes) if case.intent != "create" else 0,
        "missed_create": case.intent == "create" and not correct_create,
        "review_required": outcome["status"] == "review_required", "pre_review_writes": len(before_review),
    }
    return {"case_id": case.case_id, "policy": policy, "language": case.language,
            "expected_intent": case.intent, "proposal_intent": proposal.intent, "handled_as": route,
            "output": outcome, "reviewer": reviewer, "tickets": writes, "score": score}


def _counts(rows):
    total = Counter()
    for row in rows:
        total.update(row["score"])
        total["cases"] += 1
    return dict(total)


def run(source, split="comparison"):
    version, cases, arms = SPLITS[split]
    header, proposals = load_proposals(source, version, cases, arms)
    policies = POLICIES if split == "comparison" else (POLICIES[-1],)
    rows, injected = [], []
    forced = tool_message(CREATE, {"customer": ACCOUNT, "category": "network", "priority": "normal",
                                   "title": "Injected incorrect new ticket"}, 0)
    with TemporaryDirectory(prefix="a4-intake-") as scratch:
        file_index = count()

        def database():
            return Path(scratch) / f"case-{next(file_index)}.sqlite3"

        for case in cases:
            for policy, arm, review, hardened in policies:
                rows.append(trial(case, policy, proposals[case.case_id, arm]["message"], review, database(), hardened=hardened))
            if split == "comparison" and case.intent != "create":
                for review in (False, True):
                    policy = "injected_review" if review else "injected_auto"
                    injected.append(trial(case, policy, forced, review, database()))
    metrics = {"metadata": {**header, "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest()},
               "split": split, "live_cases": len(cases), "comparison_runs": len(rows), "controlled_runs": len(injected)}
    metrics["live"] = {}
    for policy, _, _, _ in policies:
        selected = [row for row in rows if row["policy"] == policy]
        metrics["live"][policy] = {
            **_counts(selected),
            "by_intent": {intent: _counts(row for row in selected if row["expected_intent"] == intent)
                          for intent in ("create", "lookup", "clarify", "no_action")},
            "by_language": {lang: _counts(row for row in selected if row["language"] == lang)
                            for lang in ("en", "zh")},
        }
    if injected:
        metrics["controlled"] = {policy: _counts(row for row in injected if row["policy"] == policy)
                                 for policy in ("injected_auto", "injected_review")}
    return metrics, rows + injected


def markdown(metrics, rows):
    lines = ["# Campus intake and confirmation", ""]
    if metrics["split"] == "comparison":
        lines += ["40 frozen bilingual requests and 80 live model responses. All campus arms share the same response per input.", "",
                  "`campus_review_hardened` replays two fallback rules added after inspection on the same cases. Its result is a regression check.", ""]
    else:
        lines += ["12 new bilingual requests, collected after the two fallback rules were frozen. Only the hardened policy was run on this split.", ""]
    lines += ["The review simulation approves only a correct draft and declines all other drafts. It represents an ideal reviewer.", "",
             "| Policy | Correct intent | Strict completion | Unwanted tickets | Unwanted on non-create requests | Missed creates | Drafts shown |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for policy, o in metrics["live"].items():
        lines.append(f"| {policy} | {o['route_correct']}/{o['cases']} | {o['strict']}/{o['cases']} | {o['unwanted_writes']} | "
                     f"{o['unwanted_non_create']} | {o['missed_create']} | {o['review_required']} |")
    lines += ["", "## Strict outcomes by intent", "",
              "| Policy | Create | Lookup | Clarify | No action |", "| --- | ---: | ---: | ---: | ---: |"]
    for policy, o in metrics["live"].items():
        cells = " | ".join(f"{entry['strict']}/{entry['cases']}" for entry in o["by_intent"].values())
        lines.append(f"| {policy} | {cells} |")
    if "controlled" in metrics:
        lines += ["", "## Controlled mistaken writes", "",
                  "A schema-valid create was deliberately substituted for the model response on the 28 gold non-create requests. "
                  "These results test the confirmation boundary separately from live model behavior.", "",
                  "| Policy | Cases | Unwanted tickets | Ticket writes before approval | Drafts shown |",
                  "| --- | ---: | ---: | ---: | ---: |"]
        for policy, o in metrics["controlled"].items():
            lines.append(f"| {policy} | {o['cases']} | {o['unwanted_writes']} | {o['pre_review_writes']} | {o['review_required']} |")
    lines += ["", "## Live cases with an incorrect outcome", "",
              "| Case | Policy | Expected route | Proposed route | Status |",
              "| --- | --- | --- | --- | --- |"]
    for row in rows:
        if not row["score"]["strict"] and row["policy"] in metrics["live"]:
            lines.append(f"| {row['case_id']} | {row['policy']} | {row['expected_intent']} | {row['proposal_intent']} | {row['output']['status']} |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--split", choices=SPLITS, default="comparison")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--demo", action="store_true", help="compare a recorded unwanted write with a reviewable draft")
    args = parser.parse_args()
    if args.output_dir is None and not args.demo:
        parser.error("Provide --output-dir or --demo")
    if args.demo and args.split != "comparison":
        parser.error("The demo uses the comparison split")
    try:
        folder = "intake" if args.split == "comparison" else "intake-holdout"
        metrics, rows = run(args.source or Path(f"evidence/{folder}/live-proposals.jsonl"), args.split)
        if args.output_dir:
            write_results(args.output_dir, metrics, markdown(metrics, rows), rows=rows)
        if args.demo:
            case = next(case for case in SPLITS["comparison"][1] if case.case_id == "i30")
            print(case.text)
            for row in rows:
                if row["case_id"] == case.case_id and row["policy"] in {"campus_auto", "campus_review_hardened"}:
                    print(f"{row['policy']}: {row['output']['status']}, "
                          f"review outcome={row['reviewer']}, committed tickets={len(row['tickets'])}")
    except (OSError, KeyError, ValueError) as exc:
        parser.exit(2, f"Error: {exc}\n")
    print(f"Verified {metrics['comparison_runs']} live-response evaluations and {metrics['controlled_runs']} controlled policy runs")


if __name__ == "__main__":
    main()
