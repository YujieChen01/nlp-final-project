"""Replay logged model responses against the saved task and compare outcomes."""

import hashlib
import json
from dataclasses import asdict

from agent.model import Completion, ModelError
from agent.runner import Budget, RepairOptions, run_task

from .cases import Case
from .scoring import score
from .simulator import TicketEnvironment


def tool_message(name, arguments, index):
    return {"role": "assistant", "content": None, "tool_calls": [{
        "id": f"fixture-{index}", "type": "function", "function": {
            "name": name, "arguments": json.dumps(arguments),
        },
    }]}


class FixtureModel:
    """Script a known trajectory for offline harness validation."""

    def __init__(self, case):
        self.case = case
        self.calls = 0

    def complete(self, messages, tools, max_tokens):
        self.calls += 1
        name, arguments = self.case.tool, self.case.expected
        if messages[-1]["role"] == "tool":
            error = json.loads(messages[-1]["content"])["error"]
            previous = messages[-2]["tool_calls"][0]["function"]
            name, arguments = previous["name"], json.loads(previous["arguments"])
            if error["code"] == "invalid_argument" and error["field"] == "category":
                arguments["category"] = arguments["category"].lower()
            if error["code"] == "invalid_argument" and error["field"] == "priority":
                arguments.setdefault("priority", self.case.expected["priority"])
        return Completion(tool_message(name, arguments, self.calls))


class ReplayModel:
    def __init__(self, events):
        self.calls = iter(event for event in events if event["event"] == "model")

    def complete(self, messages, tools, max_tokens):
        event = next(self.calls, None)
        if event is None or event["request"] != messages:
            raise ValueError("Model requests diverged from the saved trace")
        if "error" in event:
            raise ModelError(event["error"])
        return Completion(event["message"], event["usage"])


def execute(case, strategy, budget, model, wait, repair=RepairOptions(), *, store=None):
    environment = TicketEnvironment(case, store=store)
    result = run_task(model, environment.invoke, case.prompt, case.request_id, strategy,
                      budget, environment.transform_initial, wait, repair)
    writes = environment.writes if store is None else store.lookup("experiment", case.request_id)
    if writes != environment.writes:
        raise ValueError("Persisted tickets disagree with the write log")
    return {
        "run": asdict(result), "faults": environment.faults, "writes": writes,
        "score": score(case, result, writes),
    }


def verify(record, budget, *, store=None):
    try:
        actual = execute(Case(**record["case"]), record["strategy"], Budget(**budget),
                         ReplayModel(record["run"]["events"]), lambda _: None,
                         RepairOptions(**record.get("repair", {})), store=store)
        # Round-trip through JSON to compare in-memory tuples with loaded arrays.
        if json.loads(json.dumps(actual)) != {key: record[key] for key in actual}:
            raise ValueError("Tool events, writes, or score diverged from the saved trace")
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"{record.get('run_id', '(unknown run)')}: {exc}") from exc


def read_trace(path):
    with path.open(encoding="utf-8") as stream:
        header = json.loads(next(stream, "null"))
        if not header or header.get("record") != "metadata" or header.get("schema_version") != 1:
            raise ValueError("Missing or unsupported trace metadata")
        rows = [json.loads(line) for line in stream if line.strip()]
    if any(row.get("record") != "run" for row in rows):
        raise ValueError("Unexpected record in trace")
    planned = {f"{seed}/{case_id}/{strategy}" for seed in header["seeds"]
               for case_id in header["case_ids"] for strategy in header["strategies"]}
    ids = {row["run_id"] for row in rows}
    if (len(ids) != len(rows) or len(planned) != header["expected_runs"] or not ids <= planned
            or any(row["run_id"] != f"{row['seed']}/{row['case']['case_id']}/{row['strategy']}" for row in rows)):
        raise ValueError("Trace IDs do not match the planned run matrix")
    return header, rows


def live_source(source_path):
    meta, rows = read_trace(source_path)
    if meta["mode"] != "live" or meta["split"] != "test" or len(rows) != meta["expected_runs"]:
        raise ValueError("A complete live test trace is required")
    sources = sorted((row for row in rows if row["strategy"] == "typed_feedback"), key=lambda row: row["run_id"])
    if not sources:
        raise ValueError("The source has no typed-feedback runs")
    for source in sources:
        verify(source, meta["budget"])
    provenance = {"mode": "paired_replay", "model": meta["model"], "budget": meta["budget"],
                  "source_case_version": meta["case_version"],
                  "source_sha256": hashlib.sha256(source_path.read_bytes()).hexdigest(),
                  "source_run_count": len(rows), "new_api_calls": 0}
    return meta, sources, provenance


def paired_trial(source, case, experiment, condition, variant, strategy, repair, budget, *, store_factory=lambda: None):
    model = ReplayModel(source["run"]["events"])
    outcome = execute(case, strategy, budget, model, lambda _: None, repair, store=store_factory())
    row = {
        "run_id": f"{experiment}/{condition}/{source['seed']}/{case.case_id}/{variant}",
        "source_run": source["run_id"], "experiment": experiment, "condition": condition,
        "variant": variant, "case": asdict(case), "strategy": strategy,
        "repair": asdict(repair), **outcome,
    }
    verify(json.loads(json.dumps(row)), asdict(budget), store=store_factory())
    return row


def show_trial(row, *, details=True):
    if details:
        print(f"{row['run_id']} (from {row['source_run']})")
    for event in row["run"]["events"]:
        if event["event"] == "tool":
            if event["error"]:
                value = event["error"]["code"]
            else:
                value = event["result"] if details else "ok"
            print(f"  {event['action']['name']} → {value}")
        elif event["event"] == "recovery":
            print(f"  policy → {event['decision']}")
    print(f"  writes={len(row['writes'])} strict_success={row['score']['success']}")
