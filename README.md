# Reliable Ticket Submission for a Campus IT Helpdesk

CSC6052 Final Project · Track A / A4. A hand-written minimal agent that compares three recovery policies for tool-call failures under a fixed budget. Tasks and tickets are synthetic, faults are injected locally, and no live service desk is involved.

## Main result

We ran 58 cases twice under each of three policies with DeepSeek-V4-Flash on SiliconFlow. Recovery covers the 96 fault runs per policy. Duplicate counts, costs and mean elapsed times cover all 116 runs per policy, including 20 clean controls. Each run allows two model calls and four tool attempts, with up to 256 output tokens per model call.

| Policy | Recovery rate | Duplicate writes | CNY / success | Mean time per run |
| --- | ---: | ---: | ---: | ---: |
| Plain retry | 33.3% | 16 | 0.004146 | 2.96 s |
| Typed feedback | 66.7% | 0 | 0.004973 | 5.12 s |
| Bounded repair | 83.3% | 0 | 0.002497 | 3.42 s |

See the [results](evidence/summary.md) and [failure categories](evidence/failures.md). Four extension studies are also included: paired ablations and delayed visibility (448 replays), SQLite idempotency (512 replays), intake confirmation (40 + 12 requests), and a durable submission queue (384 replays).

## Quick start

The original main run used Python 3.9.6. The evaluation uses the Python standard library, including SQLite. Run the following commands from the repository root. All steps through the demonstrations run offline without an API key.

```sh
python3 -m unittest discover -s tests -q
python3 -m evaluation replay evidence/live-test.jsonl
python3 -m evaluation report evidence/live-test.jsonl --output-dir runs/reproduced
```

These commands run 46 tests, check all 348 trajectories and regenerate the main metrics, summary and failure table. Compare the regenerated metrics with `evidence/metrics.json`. The saved responses are fixed, so the replay checks the agent and scoring logic without resampling the model.

### Reproduce the timing column

The live run used up to six concurrent tasks. Each recorded duration includes API waits and tool execution from the start of a task. The calculation includes failures and excludes time waiting for a worker. The submission experiment below uses a separate virtual clock.

```sh
python3 - <<'PYTHON'
import json
from collections import defaultdict
from statistics import mean

times = defaultdict(list)
with open("evidence/live-test.jsonl", encoding="utf-8") as stream:
    for line in stream:
        row = json.loads(line)
        if row["record"] == "run":
            times[row["strategy"]].append(row["elapsed_seconds"])
for policy, values in sorted(times.items()):
    print(f"{policy}: {len(values)} runs, {mean(values):.2f} s per run")
PYTHON
```

### Reproduce the extension studies

```sh
python3 -m evaluation.supplement --output-dir runs/supplement
python3 -m evaluation.deployment --output-dir runs/deployment
python3 -m evaluation.intake --output-dir runs/intake
python3 -m evaluation.intake --split holdout --output-dir runs/intake-holdout
python3 -m evaluation.submission --output-dir runs/submission
```

Compare each generated `metrics.json` with the corresponding file under `evidence/`. The 39/40 intake score is an in-sample regression check after adding parsing fallbacks. The separate holdout scored 9/12. Both review simulations assume a reviewer who approves only correct drafts.

### Offline demonstrations

```sh
# Compare two writes after a stale read with one write under idempotent retry.
python3 -m evaluation.deployment --demo
# Compare automatic submission with review of the same mistaken proposal.
python3 -m evaluation.intake --demo
# Inspect delayed confirmation and restart after a lost receipt.
python3 -m evaluation.submission --demo
```

## Project layout

### `agent/` — hand-written agent and local prototype

| File | Purpose |
| --- | --- |
| `tools.py` | The two tools: `create_ticket` and `lookup_ticket`, with category and priority validation |
| `model.py` | SiliconFlow Chat Completions client and tool-call parsing |
| `runner.py` | Single-task executor, the three recovery policies, and the budget (2 model calls / 4 tool attempts) |
| `store.py` | SQLite ticket store with an account + request ID unique key for idempotent writes |
| `intake.py` | Proposal validation: create, lookup, clarification, or no action |
| `submission.py` | Draft approval gate and durable submission queue with restart recovery |
| `helpdesk.py` | Prototype CLI: `ask` / `confirm` / `work` / `status` / `cancel` |

### `evaluation/` — experiment harness

| File | Purpose |
| --- | --- |
| `__main__.py` | Main experiment CLI: `run` / `replay` / `report` |
| `cases.py` | 16 development cases and 58 held-out cases |
| `simulator.py` | Fault injection: pre/post-commit timeouts, rate limits, invalid arguments |
| `scoring.py` | Strict success, recovery rate, cost, and duplicate/unwanted write statistics |
| `replay.py` | Offline replay and verification of saved trajectories |
| `report.py` | Result-table generation from logs |
| `supplement.py` | Paired ablations and delayed-visibility replays |
| `deployment.py` | SQLite idempotency factorial experiment |
| `intake.py`, `intake_cases.py`, `intake_live.py` | Intake confirmation study and bilingual requests |
| `submission.py` | Timed comparison of the durable queue with a virtual clock |

### `evidence/` — saved evidence

| Path | Purpose |
| --- | --- |
| `live-test.jsonl` | 348 main-experiment trajectories with model responses and token usage |
| `metrics.json`, `summary.md` | Main result tables and cost estimates |
| `failures.md` | Failure categories and representative traces |
| `supplement/`, `deployment/`, `intake/`, `intake-holdout/`, `submission/` | Trajectories and summaries for four extension studies, with a separate intake holdout |
| `*-smoke.json` | Smoke checks for the prototype and process restart |

### Other files

| Path | Purpose |
| --- | --- |
| `tests/` | 5 test files with 46 unit tests |
| `examples/` | Offline fixtures and fault examples |
| `docs/campus-helpdesk.md` | Scenario description and prototype boundaries |
| `.env.example` | Environment variable template; API keys are not committed |
| `.gitignore` | Ignores `.env`, `runs/`, caches, and other local files |

## Run on a live model

Optional. This sends requests to SiliconFlow and may incur charges. Copy `.env.example` to `.env` if needed. Explicitly set `MODEL_PROVIDER=siliconflow` and supply `SILICONFLOW_API_KEY` locally. Leaving the provider value blank causes an error. Keep the key private. Existing shell variables take precedence over the file.

The following command uses the original test matrix and standard-window rates in CNY per million tokens for comparison. Check current rates before estimating a new bill. Use a fresh output filename for each run. Model responses and timings may vary.

```sh
python3 -m evaluation run --mode live --split test --model deepseek-ai/DeepSeek-V4-Flash \
  --seed 42 --repeats 2 --workers 6 --model-calls 2 --tool-calls 4 --output-tokens 256 \
  --input-price 3 --cached-input-price 0.3 --output-price 9 \
  --price-source "SiliconFlow standard window, 2026-11-19, https://docs.siliconflow.cn/docs/release-notes/overview" \
  --output runs/new-live.jsonl
python3 -m evaluation report runs/new-live.jsonl --output-dir runs/new-live
```

[Course project guide](https://nlp-course-cuhksz.github.io/final-project.html) · [SiliconFlow Chat Completions](https://docs.siliconflow.cn/docs/api/chat-completions-post)
