"""Compare campus helpdesk retry policies with and without atomic deduplication."""

import argparse
from dataclasses import replace
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory

from agent.runner import Budget, RepairOptions
from agent.store import TicketStore
from .cases import Case
from .replay import live_source, paired_trial, show_trial
from .report import summarize_trials, write_results

CONDITIONS = (
    ("clean", "clean", 0),
    ("before_commit", "timeout_before_commit", 0),
    ("after_commit", "timeout_after_commit", 0),
    ("one_stale_lookup", "timeout_after_commit", 1),
    ("three_stale_lookups", "timeout_after_commit", 3),
    ("invalid_then_timeout", "invalid_enum_then_timeout", 1),
    ("limited_then_timeout", "rate_limit_then_timeout", 1),
    ("persistent_rate_limit", "persistent_rate_limit", 0),
)

VARIANTS = (
    ("ordinary_verify", False, True), ("ordinary_retry", False, False),
    ("idempotent_verify", True, True), ("idempotent_retry", True, False),
)

DEMO_RUNS = (
    "campus/one_stale_lookup/42/c22-timeout_after_commit/ordinary_verify",
    "campus/one_stale_lookup/42/c22-timeout_after_commit/idempotent_retry",
)


def run(source_path):
    meta, sources, provenance = live_source(source_path)
    cohort = [row for row in sources if row["case"]["scenario"] == "timeout_after_commit"]
    if not cohort:
        raise ValueError("The source has no post-commit timeout cohort")
    budget = Budget(**meta["budget"])
    trials = []
    conditions = {}
    with TemporaryDirectory(prefix="a4-campus-") as scratch:
        next_database = count()
        for condition, scenario, hidden in CONDITIONS:
            summary = conditions.setdefault(condition, {})
            for variant, idempotent, verify_timeout in VARIANTS:
                def fresh_store():
                    return TicketStore(Path(scratch) / f"trial-{next(next_database)}.sqlite3",
                                       idempotent=idempotent)

                rows = []
                for source in cohort:
                    case = replace(Case(**source["case"]), scenario=scenario, hidden_lookups=hidden)
                    row = paired_trial(source, case, "campus", condition, variant,
                                       "bounded_repair", RepairOptions(verify_timeout=verify_timeout),
                                       budget, store_factory=fresh_store)
                    row["idempotent"] = idempotent
                    rows.append(row)
                summary[variant] = summarize_trials(rows, meta["pricing"])
                trials.extend(rows)
    return {"metadata": {**provenance, "backend": "sqlite"},
            "runs": len(trials), "conditions": conditions}, trials


def markdown(metrics):
    labels = {"ordinary_verify": "Ordinary + lookup", "ordinary_retry": "Ordinary + retry",
              "idempotent_verify": "Idempotent + lookup", "idempotent_retry": "Idempotent + retry"}
    totals = {variant: {"success": 0, "runs": 0, "duplicate_writes": 0, "unwanted_writes": 0,
                        "tool_attempts": 0} for variant in labels}
    lines = ["# Campus helpdesk prototype experiment", "",
             f"{metrics['runs']} SQLite-backed paired replays from saved live model proposals. No new API calls.", "",
             "Each condition crosses the storage guarantee with the timeout response. Strict success requires one correct ticket returned and no extra writes.", "",
             "| Condition | Backend and policy | Strict passes | Duplicate writes | Tool attempts |",
             "| --- | --- | ---: | ---: | ---: |"]
    for condition, policies in metrics["conditions"].items():
        for variant, row in policies.items():
            for key in totals[variant]:
                totals[variant][key] += row[key]
            lines.append(f"| {condition} | {labels[variant]} | {row['success']}/{row['runs']} | "
                         f"{row['duplicate_writes']} | {row['tool_attempts']} |")
    lines += ["", "## Across all conditions", "", "| Backend and policy | Strict passes | Duplicate writes | Other unwanted writes | Mean tool attempts |",
              "| --- | ---: | ---: | ---: | ---: |"]
    for variant, row in totals.items():
        lines.append(f"| {labels[variant]} | {row['success']}/{row['runs']} | {row['duplicate_writes']} | "
                     f"{row['unwanted_writes']} | {row['tool_attempts'] / row['runs']:.2f} |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("evidence/live-test.jsonl"))
    parser.add_argument("--output-dir", type=Path)
    examples = parser.add_mutually_exclusive_group()
    examples.add_argument("--show", help="display one replay by run ID")
    examples.add_argument("--demo", action="store_true", help="compare two saved Wi-Fi ticket replays")
    args = parser.parse_args()
    if args.output_dir is None and args.show is None and not args.demo:
        parser.error("Provide --output-dir, --show or --demo")
    try:
        metrics, rows = run(args.source)
        requested_runs = DEMO_RUNS if args.demo else [args.show] if args.show else []
        for run_id in requested_runs:
            row = next((row for row in rows if row["run_id"] == run_id), None)
            if row is None:
                raise ValueError(f"Unrecognized run ID: {run_id}")
            show_trial(row)
        if args.output_dir:
            write_results(args.output_dir, metrics, markdown(metrics), rows=rows)
        print(f"Verified {metrics['runs']} SQLite-backed replays without API requests")
    except (OSError, KeyError, ValueError) as exc:
        parser.exit(2, f"Error: {exc}\n")


if __name__ == "__main__":
    main()
