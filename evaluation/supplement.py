"""Replay paired recovery ablations and delayed-visibility stress cases."""

import argparse
from dataclasses import replace
from pathlib import Path

from agent.runner import Budget, RepairOptions
from .cases import Case
from .replay import live_source, paired_trial, show_trial
from .report import summarize_trials, write_results

STRESS_CASES = (
    ("before_commit", "timeout_before_commit", 0),
    *((f"lag_{delay}", "timeout_after_commit", delay) for delay in range(4)),
)
STRESS_POLICIES = (
    ("plain_retry", "plain_retry", RepairOptions()),
    ("single_lookup", "bounded_repair", RepairOptions()),
    ("double_lookup", "bounded_repair", RepairOptions(empty_reads_before_retry=2)),
    ("verify_only", "bounded_repair", RepairOptions(empty_reads_before_retry=None)),
)
ABLATIONS = (
    ("write_verification", ("timeout_before_commit", "timeout_after_commit"),
     RepairOptions(verify_timeout=False)),
    ("enum_normalization", ("invalid_enum", "missing_priority"),
     RepairOptions(normalize_enum=False)),
)


def run(source_path):
    meta, sources, provenance = live_source(source_path)
    budget = Budget(**meta["budget"])
    results = []
    paired_metrics = {}

    def compare(experiment, condition, scenario, delay, variants):
        cohort = [source for source in sources if source["case"]["scenario"] == scenario]
        if not cohort or any(not row["faults"] for row in cohort):
            raise ValueError(f"Missing or untreated source cases for {scenario}")
        report = paired_metrics.setdefault(experiment, {}).setdefault(condition, {})
        for name, strategy, repair in variants:
            replayed = [paired_trial(source, replace(Case(**source["case"]), hidden_lookups=delay),
                               experiment, condition, name, strategy, repair, budget) for source in cohort]
            report[name] = summarize_trials(replayed, meta["pricing"])
            results.extend(replayed)

    for name, scenario, delay in STRESS_CASES:
        compare("visibility", name, scenario, delay, STRESS_POLICIES)
    for experiment, conditions, disabled in ABLATIONS:
        variants = (("full", "bounded_repair", RepairOptions()), ("ablated", "bounded_repair", disabled))
        for condition in conditions:
            compare(experiment, condition, condition, 0, variants)

    return {"metadata": provenance, "runs": len(results), "experiments": paired_metrics}, results


def markdown(metrics):
    experiments = metrics["experiments"]
    lines = ["# Recovery ablations and visibility stress test", "",
             f"{metrics['runs']} paired replays from saved live model responses. No new API requests.", "",
             "The visibility lag is the number of matching lookups that hide the initially committed ticket. "
             "Unconfirmed writes may already have committed.", "", "## Visibility stress test", "",
             "| Condition | Policy | Strict recovery | Duplicate writes | Unconfirmed | Committed but unconfirmed | Tool attempts |",
             "| --- | --- | ---: | ---: | ---: | ---: | ---: |"]
    for condition, policies in experiments["visibility"].items():
        for policy, counts in policies.items():
            lines.append(f"| {condition} | {policy} | {counts['success']}/{counts['runs']} | "
                         f"{counts['duplicate_writes']} | {counts['unconfirmed']} | "
                         f"{counts['committed_unconfirmed']} | {counts['tool_attempts']} |")
    lines += ["", "## Mechanism ablations", "",
              "| Mechanism | Condition | Policy | Strict recovery | Duplicate writes | Model calls replayed | Tool attempts | Estimated CNY |",
              "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |"]
    for experiment in ("write_verification", "enum_normalization"):
        for condition, policies in experiments[experiment].items():
            for name, counts in policies.items():
                cost = counts["estimated_cny"]
                display_cost = f"{float(cost):.6f}" if cost is not None else "N/A"
                lines.append(f"| {experiment} | {condition} | {name} | {counts['success']}/{counts['runs']} | "
                             f"{counts['duplicate_writes']} | {counts['model_calls']} | {counts['tool_attempts']} | "
                             f"{display_cost} |")
    lines += ["", "Model calls and prices describe the replayed paths. Re-running this supplement is free.", ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("evidence/live-test.jsonl"))
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--show", help="display events for a specific supplementary run ID")
    args = parser.parse_args()
    if args.output_dir is None and args.show is None:
        parser.error("Provide --output-dir or --show")
    try:
        metrics, rows = run(args.source)
        if args.show:
            example = next((row for row in rows if row["run_id"] == args.show), None)
            if example is None:
                raise ValueError(f"Unrecognized run ID: {args.show}")
            show_trial(example)
        if args.output_dir:
            write_results(args.output_dir, metrics, markdown(metrics), rows=rows)
        print(f"Verified {metrics['runs']} paired replays without API requests")
    except (OSError, KeyError, ValueError) as exc:
        parser.exit(2, f"Error: {exc}\n")


if __name__ == "__main__":
    main()
