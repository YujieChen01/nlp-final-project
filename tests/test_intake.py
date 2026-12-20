import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from agent.intake import apply_proposal, parse_proposal
from agent.store import DraftError, RequestConflict, TicketStore
from agent.tools import CREATE, LOOKUP

ACCOUNT = "student-demo"
PAYLOAD = {"customer": ACCOUNT, "category": "network", "priority": "high", "title": "Lab Wi-Fi"}


def tool(name, arguments):
    return {"tool_calls": [{"id": "call-1", "function": {"name": name, "arguments": json.dumps(arguments)}}]}


class IntakeTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name) / "test.sqlite3"
        self.store = TicketStore(self.path)

    def test_model_create_only_prepares_a_preview(self):
        output = apply_proposal(self.store, ACCOUNT, "op", "Please create it", parse_proposal(tool(CREATE, PAYLOAD)))
        self.assertEqual(output["status"], "review_required")
        self.assertEqual(output["draft"]["fields"], PAYLOAD)
        self.assertEqual(self.store.lookup(ACCOUNT, "op"), [])

    def test_draft_token_binds_scope_id_and_immutable_payload(self):
        draft = self.store.prepare(ACCOUNT, "op", PAYLOAD)
        with self.assertRaises(RequestConflict):
            self.store.prepare(ACCOUNT, "op", {**PAYLOAD, "priority": "low"})
        with self.assertRaisesRegex(DraftError, "review_token_mismatch"):
            self.store.confirm(ACCOUNT, "op", "invalid-token")
        with self.assertRaisesRegex(DraftError, "draft_not_found"):
            self.store.confirm("other", "op", draft["review_token"])
        self.assertEqual(self.store.lookup(ACCOUNT, "op"), [])

    def test_confirm_after_restart_is_idempotent(self):
        draft = self.store.prepare(ACCOUNT, "op", PAYLOAD)
        reopened = TicketStore(self.path)
        ticket = reopened.confirm(ACCOUNT, "op", draft["review_token"])
        self.assertEqual(reopened.confirm(ACCOUNT, "op", draft["review_token"]), ticket)
        self.assertEqual(reopened.lookup(ACCOUNT, "op"), [ticket])
        with self.assertRaisesRegex(DraftError, "already_confirmed"):
            reopened.cancel(ACCOUNT, "op", draft["review_token"])

    def test_concurrent_confirmation_commits_once(self):
        draft = self.store.prepare(ACCOUNT, "op", PAYLOAD)
        with ThreadPoolExecutor(max_workers=6) as pool:
            replies = list(pool.map(lambda _: self.store.confirm(ACCOUNT, "op", draft["review_token"]), range(12)))
        self.assertEqual({ticket["ticket_id"] for ticket in replies}, {"T1"})
        self.assertEqual(len(self.store.lookup(ACCOUNT, "op")), 1)

    def test_canceled_draft_cannot_be_confirmed(self):
        draft = self.store.prepare(ACCOUNT, "op", PAYLOAD)
        self.store.cancel(ACCOUNT, "op", draft["review_token"])
        with self.assertRaisesRegex(DraftError, "draft_canceled"):
            self.store.confirm(ACCOUNT, "op", draft["review_token"])
        self.assertEqual(self.store.lookup(ACCOUNT, "op"), [])

    def test_lookup_needs_a_full_request_id_in_the_user_text(self):
        proposed = parse_proposal(tool(LOOKUP, {"request_id": "req-10"}))
        output = apply_proposal(self.store, ACCOUNT, "op", "Check req-101", proposed, clarify_lookup=True)
        self.assertEqual(output["status"], "clarify")
        self.assertNotIn("tickets", output)

    def test_preface_parser_only_admits_passive_json(self):
        message = {"content": 'Preamble\n```json\n{"intent":"clarify","message":"Which priority?"}\n```'}
        self.assertEqual(parse_proposal(message).intent, "invalid")
        self.assertEqual(parse_proposal(message, allow_preface=True).intent, "clarify")
        invalid = {"content": 'Preamble\n{"intent":"create","message":"Already submitted"}'}
        self.assertEqual(parse_proposal(invalid, allow_preface=True).intent, "invalid")
