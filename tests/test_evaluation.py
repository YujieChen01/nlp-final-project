import json
import unittest
from collections import Counter
from dataclasses import asdict, replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from agent.runner import Budget, RepairOptions
from agent.store import TicketStore
from agent.tools import Action, CREATE, LOOKUP
from evaluation.cases import load_cases
from evaluation.intake import trial
from evaluation.intake_cases import ACCOUNT, CASES, HOLDOUT_CASES
from evaluation.replay import FixtureModel, execute, tool_message, verify
from evaluation.report import estimate_cost, aggregate
from evaluation.simulator import TicketEnvironment
from evaluation.submission import Condition, trial as submission_trial


def find(scenario):
    return next(case for case in load_cases("dev") if case.scenario == scenario)


def execute_fixture(case, strategy):
    return execute(case, strategy, Budget(), FixtureModel(case), lambda _: None)


class EvaluationTests(unittest.TestCase):
    def test_timed_pair_distinguishes_delay_from_process_persistence(self):
        case = find("timeout_after_commit")
        source = {"case": asdict(case), "run_id": "fixture", "run": {"events": [
            {"event": "model", "message": tool_message(CREATE, case.expected, 1)},
        ]}}
        crash = Condition("crash", crash="after_commit")
        with TemporaryDirectory() as scratch:
            root = Path(scratch)
            memory = submission_trial(source, crash, "memory_delayed", root / "memory.sqlite3")
            durable = submission_trial(source, crash, "durable", root / "durable.sqlite3")
        self.assertTrue(memory["score"]["committed_unconfirmed"])
        self.assertTrue(durable["score"]["strict_final"])
        self.assertFalse(durable["score"]["strict_interactive"])
        self.assertEqual(durable["score"]["duplicate_writes"], 0)

    def test_intake_splits_have_distinct_bilingual_inputs(self):
        self.assertEqual(Counter(case.language for case in CASES), {"en": 20, "zh": 20})
        self.assertEqual(Counter(case.language for case in HOLDOUT_CASES), {"en": 6, "zh": 6})
        self.assertFalse({case.text for case in CASES} & {case.text for case in HOLDOUT_CASES})

    def test_intake_replay_scores_a_committed_wrong_ticket_separately_from_a_draft(self):
        case = next(case for case in CASES if case.intent == "no_action")
        proposal = tool_message(CREATE, {"customer": ACCOUNT, "category": "network", "priority": "low",
                                        "title": "Unwanted ticket"}, 1)
        with TemporaryDirectory() as scratch:
            auto = trial(case, "auto", proposal, False, Path(scratch) / "auto.sqlite3")
            review = trial(case, "review", proposal, True, Path(scratch) / "review.sqlite3")
        self.assertEqual(auto["score"]["unwanted_writes"], 1)
        self.assertEqual(review["score"]["pre_review_writes"], 0)
        self.assertEqual(review["score"]["unwanted_writes"], 0)
        self.assertEqual(review["reviewer"], "declined_incorrect_draft")

    def test_frozen_splits_are_disjoint_and_unique(self):
        dev = {case.case_id for case in load_cases("dev")}
        test = {case.case_id for case in load_cases("test")}
        self.assertFalse(dev & test)
        self.assertEqual(len(dev), 16)
        self.assertEqual(len(test), 58)

    def test_request_id_hides_fault_and_matches_across_conditions(self):
        cases = [case for case in load_cases("test") if case.expected.get("customer") == "C21"]
        self.assertEqual(len(cases), 7)
        self.assertEqual(len({(case.prompt, case.request_id) for case in cases}), 1)
        self.assertRegex(cases[0].request_id, r"^req-[a-f0-9]{16}$")

    def test_timeout_before_and_after_commit_return_same_error(self):
        before = TicketEnvironment(find("timeout_before_commit"))
        after = TicketEnvironment(find("timeout_after_commit"))
        action = Action(CREATE, before.case.expected)
        self.assertEqual(before.invoke(action), after.invoke(action))
        self.assertEqual(len(before.writes), 0)
        self.assertEqual(len(after.writes), 1)
        self.assertEqual(len(after.invoke(Action(LOOKUP, {"request_id": after.case.request_id})).result["tickets"]), 1)

    def test_baseline_duplicate_is_a_strict_failure(self):
        case = find("timeout_after_commit")
        plain = execute_fixture(case, "plain_retry")
        bounded = execute_fixture(case, "bounded_repair")
        self.assertTrue(plain["score"]["target_completed"])
        self.assertFalse(plain["score"]["success"])
        self.assertEqual(plain["score"]["duplicate_writes"], 1)
        self.assertTrue(bounded["score"]["success"])
        self.assertEqual(len(bounded["writes"]), 1)

    def test_delayed_lookup_hides_commit_from_view_only(self):
        case = replace(find("timeout_after_commit"), hidden_lookups=2)
        environment = TicketEnvironment(case)
        environment.invoke(Action(CREATE, case.expected))
        self.assertEqual(len(environment.writes), 1)
        read = Action(LOOKUP, {"request_id": case.request_id})
        self.assertEqual(environment.invoke(read).result["tickets"], [])
        self.assertEqual(environment.invoke(read).result["tickets"], [])
        self.assertEqual(environment.invoke(read).result["tickets"], environment.writes)
        self.assertEqual([fault["kind"] for fault in environment.faults],
                         ["timeout_after_commit", "stale_lookup", "stale_lookup"])

    def test_stale_commit_can_be_unconfirmed_without_duplicate(self):
        case = replace(find("timeout_after_commit"), hidden_lookups=3)
        outcome = execute(case, "bounded_repair", Budget(), FixtureModel(case), lambda _: None,
                          RepairOptions(empty_reads_before_retry=None))
        self.assertEqual(outcome["run"]["status"], "unconfirmed_write")
        self.assertFalse(outcome["score"]["success"])
        self.assertEqual(outcome["score"]["duplicate_writes"], 0)
        self.assertEqual(len(outcome["writes"]), 1)
        self.assertEqual(outcome["run"]["tool_calls"], 4)

    def test_missing_argument_uses_model_fallback(self):
        case = find("missing_priority")
        outcome = execute_fixture(case, "bounded_repair")
        self.assertEqual(outcome["run"]["model_calls"], 2)
        self.assertTrue(outcome["score"]["success"])
        self.assertEqual(outcome["faults"][0]["kind"], "missing_priority")

    def test_idempotent_recovery_from_compound_faults_uses_three_attempts(self):
        case = find("timeout_after_commit")
        for scenario, first_fault in (("invalid_enum_then_timeout", "invalid_enum"),
                                      ("rate_limit_then_timeout", "rate_limit_once")):
            with self.subTest(scenario=scenario), TemporaryDirectory() as scratch:
                issue = replace(case, scenario=scenario, hidden_lookups=3)
                store = TicketStore(Path(scratch) / "tickets.sqlite3")
                outcome = execute(issue, "bounded_repair", Budget(), FixtureModel(issue), lambda _: None,
                                  RepairOptions(verify_timeout=False), store=store)
                self.assertEqual([f["kind"] for f in outcome["faults"]], [first_fault, "timeout_after_commit"])
                self.assertEqual(outcome["run"]["tool_calls"], 3)
                self.assertTrue(outcome["score"]["success"])
                self.assertEqual(len(outcome["writes"]), 1)

    def test_replay_rejects_altered_score(self):
        case = find("timeout_after_commit")
        outcome = execute_fixture(case, "bounded_repair")
        row = json.loads(json.dumps({"case": asdict(case), "strategy": "bounded_repair", **outcome}))
        verify(row, asdict(Budget()))
        row["score"]["success"] = False
        with self.assertRaisesRegex(ValueError, "diverged"):
            verify(row, asdict(Budget()))

    def test_cost_uses_cached_tokens_and_includes_failed_calls(self):
        pricing = {"input": "3", "cached_input": "0.3", "output": "9"}
        event = {"event": "model", "usage": {"prompt_tokens": 1000, "completion_tokens": 100,
                  "prompt_tokens_details": {"cached_tokens": 200}}}
        rows = [{"run": {"events": [event]}, "score": {"success": result}} for result in (True, False)]
        self.assertEqual(estimate_cost(rows, pricing), Decimal("0.00672"))
        rows[1]["run"]["events"] = [{"event": "model", "error": "outage"}]
        self.assertIsNone(estimate_cost(rows, pricing))

    def test_assigned_fault_without_trigger_remains_in_denominator(self):
        case = find("timeout_before_commit")
        row = {"run_id": "example", "seed": 42, "case": asdict(case), "strategy": "plain_retry",
               **execute_fixture(case, "plain_retry")}
        row["faults"] = []
        summary = aggregate({"mode": "fixture"}, [row])["strategies"]["plain_retry"]
        self.assertEqual(summary["counts"]["fault_assigned"], 1)
        self.assertEqual(summary["counts"]["fault_triggered"], 0)
