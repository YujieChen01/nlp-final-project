"""Aggregate the primary metrics and failure taxonomy from saved traces."""

import json
from collections import Counter
from decimal import Decimal

from agent.runner import STRATEGIES
from .cases import SCENARIOS

CONTROL = {"clean", "read_only"}


def _usage(event):
    usage = event.get("usage")
    if not isinstance(usage, dict):
        return None
    prompt, completion = usage.get("prompt_tokens"), usage.get("completion_tokens")
    if any(not isinstance(number, int) or number < 0 for number in (prompt, completion)):
        return None
    cached = usage.get("prompt_cache_hit_tokens")
    if cached is None:
        details = usage.get("prompt_tokens_details") or {}
        cached = details.get("cached_tokens")
    if cached is not None and (not isinstance(cached, int) or not 0 <= cached <= prompt):
        return None
    return prompt, completion, cached


def estimate_cost(rows, price):
    if price is None:
        return None
    rates = {name: Decimal(price[name]) for name in ("input", "cached_input", "output")}
    total = Decimal(0)
    for row in rows:
        for event in row["run"]["events"]:
            if event["event"] != "model":
                continue
            usage = _usage(event)
            if usage is None:
                return None
            prompt, completion, cached = usage
            if cached is None and rates["input"] != rates["cached_input"]:
                return None
            cached = cached or 0
            total += ((prompt - cached) * rates["input"] + cached * rates["cached_input"]
                      + completion * rates["output"]) / 1_000_000
    return total


def aggregate(meta, rows):
    groups = {}
    failures = {}
    for strategy in STRATEGIES:
        selected = [row for row in rows if row["strategy"] == strategy]
        if not selected:
            continue
        counts = Counter()
        per_scenario = {}
        per_repeat = {}
        for row in selected:
            outcome = row["score"]
            scenario = row["case"]["scenario"]
            counts["total"] += 1
            for key in ("success", "target_completed", "unwanted_writes", "duplicate_writes"):
                counts[key] += outcome[key]
            counts["tasks_with_side_effects"] += bool(outcome["unwanted_writes"] + outcome["duplicate_writes"])
            counts["model_calls"] += row["run"]["model_calls"]
            counts["tool_calls"] += row["run"]["tool_calls"]
            counts["usage_calls"] += sum(event["event"] == "model" and _usage(event) is not None
                                         for event in row["run"]["events"])
            for event in row["run"]["events"]:
                usage = _usage(event) if event["event"] == "model" else None
                if usage is not None:
                    counts["known_prompt_tokens"] += usage[0]
                    counts["known_output_tokens"] += usage[1]
            per = per_scenario.setdefault(scenario, Counter())
            per["assigned"] += 1
            per["triggered"] += bool(row["faults"])
            per["success"] += outcome["success"]
            if scenario not in CONTROL:
                counts["fault_assigned"] += 1
                counts["fault_triggered"] += bool(row["faults"])
                counts["fault_success"] += outcome["success"]
                repeat = per_repeat.setdefault(str(row["seed"]), Counter())
                repeat["fault_assigned"] += 1
                repeat["fault_success"] += outcome["success"]
            for reason in outcome["failure_reasons"]:
                key = (scenario, strategy, reason)
                item = failures.setdefault(key, {"count": 0, "example": row["run_id"]})
                item["count"] += 1
        price = meta.get("pricing") if meta["mode"] == "live" else None
        total = estimate_cost(selected, price)
        groups[strategy] = {
            "counts": dict(counts), "scenario": {k: dict(v) for k, v in per_scenario.items()},
            "repeats": {k: dict(v) for k, v in per_repeat.items()},
            "total_cost_cny": None if total is None else str(total),
            "cost_per_success_cny": None if total is None or not counts["success"] else str(total / counts["success"]),
        }
    failure_rows = [{"scenario": scenario, "strategy": policy, "reason": reason, **data}
                    for (scenario, policy, reason), data in sorted(failures.items())]
    return {"metadata": meta, "rows": len(rows), "strategies": groups, "failures": failure_rows}


def _ratio(good, total):
    return f"{good}/{total} ({good / total:.1%})" if total else "N/A"


def summary_markdown(metrics):
    meta = metrics["metadata"]
    complete = metrics["rows"] == meta["expected_runs"]
    lines = ["# A4 evaluation summary", "", f"Mode: **{meta['mode']}** · Split: **{meta['split']}** · "
             f"Cases: `{meta.get('case_version', 'unknown')}` · Model: `{meta['model']}` · "
             f"Coverage: {metrics['rows']}/{meta['expected_runs']}", ""]
    if meta["mode"] == "fixture":
        lines += ["These runs use scripted responses and verify the harness only.", ""]
    if not complete:
        lines += ["**Partial run.** Coverage differs from the planned matrix.", ""]
    if meta.get("pricing"):
        lines += [f"Costs are token-based estimates in CNY. Pricing source: {meta['pricing']['source']}.", ""]
    lines += ["| Policy | Fault recovery | Faults triggered | Strict success | Unwanted writes | Duplicate writes | Affected tasks | CNY per success |",
              "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for name, group in metrics["strategies"].items():
        counts = Counter(group["counts"])
        cost = group["cost_per_success_cny"]
        display_cost = "N/A" if cost is None else f"{Decimal(cost):.6f}"
        lines.append(f"| {name} | {_ratio(counts['fault_success'], counts['fault_assigned'])} | "
                     f"{counts['fault_triggered']}/{counts['fault_assigned']} | {_ratio(counts['success'], counts['total'])} | "
                     f"{counts['unwanted_writes']} | {counts['duplicate_writes']} | {counts['tasks_with_side_effects']} | {display_cost} |")
    lines += ["", "## Resource use", "",
              "| Policy | Model calls | Tool attempts | Calls with token counts | Prompt tokens recorded | Output tokens recorded | Total estimated CNY |",
              "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for name, group in metrics["strategies"].items():
        counts = Counter(group["counts"])
        cost = group["total_cost_cny"]
        display_cost = "N/A" if cost is None else f"{Decimal(cost):.6f}"
        lines.append(f"| {name} | {counts['model_calls']} | {counts['tool_calls']} | {counts['usage_calls']} | "
                     f"{counts['known_prompt_tokens']} | {counts['known_output_tokens']} | {display_cost} |")
    names = list(metrics["strategies"])
    lines += ["", "## Strict successes by scenario", "", f"| Scenario | {' | '.join(names)} |",
              "| --- | " + " | ".join(["---:"] * len(names)) + " |"]
    for scenario in (*SCENARIOS, "read_only"):
        strata = [metrics["strategies"][name]["scenario"].get(scenario, {}) for name in names]
        cells = [_ratio(row.get("success", 0), row.get("assigned", 0)) for row in strata]
        lines.append(f"| {scenario} | {' | '.join(cells)} |")
    lines += ["", "## Recovery by repeat", "", "| Policy | Seed | Strict recovery |", "| --- | ---: | ---: |"]
    for name, group in metrics["strategies"].items():
        for seed, row in sorted(group["repeats"].items(), key=lambda item: int(item[0])):
            lines.append(f"| {name} | {seed} | {_ratio(row['fault_success'], row['fault_assigned'])} |")
    return "\n".join(lines) + "\n"


def failures_markdown(metrics):
    lines = ["# Failure categories", "", f"Evidence mode: **{metrics['metadata']['mode']}**.", "",
             "A run can contribute to more than one failure category.", "",
             "| Assigned scenario | Policy | Observed outcome | Runs | Example trace ID |",
             "| --- | --- | --- | ---: | --- |"]
    for row in metrics["failures"]:
        lines.append(f"| {row['scenario']} | {row['strategy']} | {row['reason']} | {row['count']} | `{row['example']}` |")
    if not metrics["failures"]:
        lines += ["", "No failed runs were recorded."]
    return "\n".join(lines) + "\n"


def summarize_trials(rows, tariff):
    outcome = Counter()
    for row in rows:
        outcome["runs"] += 1
        for key in ("success", "unwanted_writes", "duplicate_writes"):
            outcome[key] += row["score"][key]
        outcome["model_calls"] += row["run"]["model_calls"]
        outcome["tool_attempts"] += row["run"]["tool_calls"]
        unconfirmed = row["run"]["status"] == "unconfirmed_write"
        outcome["unconfirmed"] += unconfirmed
        outcome["committed_unconfirmed"] += unconfirmed and bool(row["writes"])
    cost = estimate_cost(rows, tariff)
    return {**outcome, "estimated_cny": str(cost) if cost is not None else None}


def write_results(directory, metrics, summary, *, rows=None, failures=None):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    (directory / "summary.md").write_text(summary, encoding="utf-8")
    if failures is not None:
        (directory / "failures.md").write_text(failures, encoding="utf-8")
    if rows is not None:
        with (directory / "trajectories.jsonl").open("w", encoding="utf-8") as trace:
            for row in rows:
                trace.write(json.dumps(row, ensure_ascii=False) + "\n")
