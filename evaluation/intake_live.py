"""Collect matched SiliconFlow proposals for the frozen campus intake study."""

import argparse
import json
import os
import random
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from agent.intake import INTAKE_TOOLS, intake_messages
from agent.model import ModelError, create_model, load_local_env
from agent.runner import Budget
from .intake_cases import ACCOUNT, SPLITS


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--model")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--split", choices=SPLITS, default="comparison")
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers must be positive")
    load_local_env()
    try:
        model = create_model(args.model)
    except ValueError as exc:
        parser.error(str(exc))
    version, cases, arms = SPLITS[args.split]
    jobs = [(case, arm) for case in cases for arm in arms]
    seed = 61
    random.Random(seed).shuffle(jobs)
    max_tokens = Budget.output_tokens

    def call(job):
        case, arm = job
        messages = intake_messages(ACCOUNT, case.request_id, case.text, legacy=arm == "legacy")
        record = {"record": "proposal", "case": asdict(case), "arm": arm, "request": messages}
        try:
            completion = model.complete(messages, INTAKE_TOOLS, max_tokens)
            record.update(message=completion.message, usage=completion.usage)
        except ModelError as exc:
            record["api_error"] = str(exc)
        return record

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream, ThreadPoolExecutor(args.workers) as pool:
        header = {"record": "metadata", "version": version, "model": model.model,
                  "created_utc": datetime.now(timezone.utc).isoformat(), "seed": seed,
                  "max_model_calls_per_case_arm": 1, "max_tokens": max_tokens, "expected": len(jobs)}
        print(json.dumps(header), file=stream, flush=True)
        # Stop after the first batch with an API error.
        for offset in range(0, len(jobs), args.workers):
            batch = list(pool.map(call, jobs[offset:offset + args.workers]))
            for row in batch:
                print(json.dumps(row, ensure_ascii=False), file=stream, flush=True)
            if any("api_error" in row for row in batch):
                parser.exit(2, "The provider returned an error. Inspect the partial trace.\n")
    print(f"Collected {len(jobs)} live proposals")


if __name__ == "__main__":
    main()
