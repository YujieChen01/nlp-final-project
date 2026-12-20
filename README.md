# Reliable Ticket Submission for a Campus IT Helpdesk

CSC6052 Final Project · Track A / A4. A hand-written minimal agent that compares three recovery policies for tool-call failures under a fixed budget. Tasks and tickets are synthetic, faults are injected locally, and no live service desk is involved.

## Main result

348 recorded API trajectories (DeepSeek-V4-Flash):

| Policy | Recovery rate | Duplicate writes | CNY / success |
| --- | ---: | ---: | ---: |
| Plain retry | 33.3% | 16 | 0.004146 |
| Typed feedback | 66.7% | 0 | 0.004973 |
| Bounded repair | 83.3% | 0 | 0.002497 |

See the [results](evidence/summary.md) and [failure categories](evidence/failures.md). Four extension studies are also included: paired ablations and delayed visibility (448 replays), SQLite idempotency (512 replays), intake confirmation (40 + 12 requests), and a durable submission queue (384 replays).

## Quick start

Requires Python 3.9 or newer. Run commands from the repository root. All commands below work offline without an API key.

```sh
python3 -m unittest discover -s tests -q
python3 -m evaluation replay evidence/live-test.jsonl
python3 -m evaluation report evidence/live-test.jsonl --output-dir runs/reproduced
```

These run the 46 unit tests, verify the 348 saved trajectories, and rebuild the result tables. Each extension can be rebuilt offline with its own command, for example `python3 -m evaluation.supplement --output-dir runs/supplement-reproduced`.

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
| `supplement/`, `deployment/`, `intake/`, `intake-holdout/`, `submission/` | Trajectories and summaries for the five extension studies |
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

Copy `.env.example` to `.env` and set `SILICONFLOW_API_KEY` locally to collect new live runs. The saved evidence and all offline replays do not require a key.

[Course project guide](https://nlp-course-cuhksz.github.io/final-project.html) · [SiliconFlow Chat Completions](https://docs.siliconflow.cn/docs/api/chat-completions-post)
