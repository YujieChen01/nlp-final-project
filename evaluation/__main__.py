"""Commands for running, inspecting, and reproducing A4 experiments."""

import argparse
import json
import os
import random
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from time import monotonic, sleep

from agent.model import DEFAULT_MODEL, create_model, load_local_env
from agent.runner import Budget, STRATEGIES
from .cases import DATA_VERSION, load_cases
from .replay import FixtureModel, execute, read_trace, show_trial, verify
from .report import aggregate, failures_markdown, summary_markdown, write_results


TERMINAL_API_ERRORS = {
    f"{provider} HTTP {code}"
    for provider in ("SiliconFlow", "DeepSeek")
    for code in (400, 401, 402, 403, 404, 422)
}


def _positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be positive")
    return number


def _price(value):
    try:
        rate = Decimal(value)
        if rate.is_finite() and rate >= 0:
            return str(rate)
    except InvalidOperation:
        pass
    raise argparse.ArgumentTypeError("must be a finite, non-negative rate")


def _write_jsonl(stream, record):
    stream.write(json.dumps(record, ensure_ascii=False) + "\n")
    stream.flush()


def _run(args):
    cases = load_cases(args.split)
    if args.case:
        cases = [case for case in cases if case.case_id == args.case]
        if not cases:
            raise ValueError(f"Case not found in split: {args.case}")
    if args.limit:
        cases = cases[:args.limit]
    strategies = [args.strategy] if args.strategy else list(STRATEGIES)
    live = args.mode == "live"
    live_model = create_model(args.model) if live else None
    model_id = args.model or (live_model.model if live_model else DEFAULT_MODEL)
    rates = (args.input_price, args.cached_input_price, args.output_price, args.price_source)
    if any(rate is not None for rate in rates) and not all(rate is not None for rate in rates):
        raise ValueError("Specify all three prices and --price-source together")
    pricing = dict(zip(("input", "cached_input", "output", "source"), rates)) if live and all(rates) else None
    budget = Budget(args.model_calls, args.tool_calls, args.output_tokens)
    meta = {
        "record": "metadata", "schema_version": 1, "case_version": DATA_VERSION,
        "mode": args.mode, "split": args.split, "model": model_id if live else "scripted-v1",
        "pricing": pricing, "budget": asdict(budget), "workers": args.workers,
        "seeds": list(range(args.seed, args.seed + args.repeats)),
        "expected_runs": len(cases) * len(strategies) * args.repeats,
        "case_ids": [case.case_id for case in cases], "strategies": strategies,
        "created_utc": datetime.now(timezone.utc).isoformat(), "python": sys.version.split()[0],
    }
    def run_case(job):
        seed, case, strategy = job
        start = monotonic()
        outcome = execute(case, strategy, budget, live_model or FixtureModel(case),
                          sleep if live else lambda _: None)
        return {"record": "run", "run_id": f"{seed}/{case.case_id}/{strategy}",
                "seed": seed, "case": asdict(case), "strategy": strategy, **outcome,
                "elapsed_seconds": round(monotonic() - start, 6)}

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream, ThreadPoolExecutor(args.workers) as pool:
        _write_jsonl(stream, meta)
        for seed in meta["seeds"]:
            matrix = [(seed, case, strategy) for case in cases for strategy in strategies]
            random.Random(seed).shuffle(matrix)
            for offset in range(0, len(matrix), args.workers):
                terminal_error = None
                for record in pool.map(run_case, matrix[offset:offset + args.workers]):
                    _write_jsonl(stream, record)
                    for event in record["run"]["events"]:
                        if event["event"] == "model" and event.get("error") in TERMINAL_API_ERRORS:
                            terminal_error = event["error"]
                if terminal_error:
                    raise ValueError(f"{terminal_error}. Stopped early. Partial trace saved to {args.output}.")
    print(f"Recorded {meta['expected_runs']} {args.mode} runs in {args.output}")


def _report(args):
    meta, rows = read_trace(args.trace)
    metrics = aggregate(meta, rows)
    write_results(args.output_dir, metrics, summary_markdown(metrics), failures=failures_markdown(metrics))
    print(f"Wrote summary, failure table, and metrics to {args.output_dir}")


def _replay(args):
    meta, rows = read_trace(args.trace)
    selected = [row for row in rows if not args.run_id or row["run_id"] == args.run_id]
    if not selected:
        raise ValueError("No matching runs")
    for row in selected:
        verify(row, meta["budget"])
        if args.run_id:
            show_trial(row, details=False)
    print(f"Verified {len(selected)} saved runs without API calls")


def main():
    load_local_env()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="run a fixed experiment matrix")
    run.add_argument("--mode", choices=("fixture", "live"), default="fixture")
    run.add_argument("--split", choices=("dev", "test"), default="dev")
    run.add_argument("--case", help="run a specific case for smoke testing")
    run.add_argument("--limit", type=_positive, help="use only the first N cases")
    run.add_argument("--strategy", choices=STRATEGIES)
    run.add_argument("--model", help="SiliconFlow model ID")
    run.add_argument("--seed", type=int, default=42)
    run.add_argument("--repeats", type=_positive, default=2)
    run.add_argument("--workers", type=_positive, default=1, help="maximum concurrent tasks")
    run.add_argument("--model-calls", type=_positive, default=Budget.model_calls)
    run.add_argument("--tool-calls", type=_positive, default=Budget.tool_calls)
    run.add_argument("--output-tokens", type=_positive, default=Budget.output_tokens)
    run.add_argument("--input-price", type=_price, help="uncached input CNY per million tokens")
    run.add_argument("--cached-input-price", type=_price, help="cached input CNY per million tokens")
    run.add_argument("--output-price", type=_price, help="output CNY per million tokens")
    run.add_argument("--price-source", help="provider reference, rate window, and date")
    run.add_argument("--output", required=True, type=Path)
    run.set_defaults(handler=_run)

    report = commands.add_parser("report", help="write metrics and Markdown tables")
    report.add_argument("trace", type=Path)
    report.add_argument("--output-dir", required=True, type=Path)
    report.set_defaults(handler=_report)

    replay = commands.add_parser("replay", help="deterministically verify saved traces")
    replay.add_argument("trace", type=Path)
    replay.add_argument("--run-id", help="show one verified run step by step")
    replay.set_defaults(handler=_replay)
    args = parser.parse_args()
    try:
        args.handler(args)
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(2, f"Error: {exc}\n")


if __name__ == "__main__":
    main()
