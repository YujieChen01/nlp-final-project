import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from agent.store import DraftError, TicketStore
from agent.submission import HORIZON_MS, LEASE_MS, MAX_ATTEMPTS, SubmissionQueue
from agent.tools import Observation, ToolError

ACCOUNT = "student-demo"
PAYLOAD = {"customer": ACCOUNT, "category": "network", "priority": "high", "title": "Lab Wi-Fi"}


class SubmissionTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name) / "store.sqlite3"
        self.store = TicketStore(self.path)
        self.time = 0
        self.queue = self.reopen()
        self.token = self.store.prepare(ACCOUNT, "request", PAYLOAD)["review_token"]

    def reopen(self):
        return SubmissionQueue(TicketStore(self.path), now=lambda: self.time)

    def approve(self):
        self.queue.approve(ACCOUNT, "request", self.token)

    @staticmethod
    def rate_limited(*_args, retry_after=10):
        return Observation(error=ToolError("rate_limited", "Throttled", retry_after_ms=retry_after))

    def test_work_never_submits_a_preview(self):
        self.assertEqual(self.queue.work_due(ACCOUNT), [])
        self.assertEqual(self.queue.status(ACCOUNT, "request")["status"], "not_approved")
        with self.assertRaisesRegex(DraftError, "review_token_mismatch"):
            self.queue.approve(ACCOUNT, "request", "wrong")
        self.assertEqual(self.store.lookup(ACCOUNT, "request"), [])

    def test_repeated_approval_preserves_budget_and_retry_after(self):
        self.approve()
        first = self.queue.work_one(ACCOUNT, "request", lambda *a: self.rate_limited(*a, retry_after=4000))
        self.assertEqual(first["next_attempt_ms"], 4000)
        self.time = 3999
        self.approve()
        second = self.reopen().work_one(ACCOUNT, "request")
        self.assertEqual(second, first)
        self.time = 4000
        resumed, = self.reopen().work_due(ACCOUNT)
        self.assertEqual(resumed["status"], "submitted")
        self.assertEqual(resumed["attempts"], 2)
        self.assertEqual(self.store.lookup(ACCOUNT, "request"), [resumed["ticket"]])
        self.assertEqual(resumed["deadline_ms"], HORIZON_MS)

    def test_crash_after_commit_returns_original_ticket(self):
        self.approve()
        lease = self.queue.claim(ACCOUNT, "request")
        original, _ = self.store.create(lease.account, lease.request_id, lease.payload)
        # Commit the write without recording a receipt.
        self.assertEqual(self.reopen().work_one(ACCOUNT, "request")["status"], "in_flight")
        self.time = LEASE_MS
        self.assertEqual(self.reopen().status(ACCOUNT, "request")["reason"], "worker_lease_expired")
        resumed = self.reopen().work_one(ACCOUNT, "request")
        self.assertEqual(resumed["ticket"], original)
        self.assertEqual(resumed["attempts"], 2)
        self.assertEqual(self.store.lookup(ACCOUNT, "request"), [original])
        stale = self.queue.finish(lease, self.rate_limited())
        self.assertEqual(stale, resumed)

    def test_persistent_failure_stops_at_attempt_cap(self):
        self.approve()
        for expected in range(1, MAX_ATTEMPTS + 1):
            status = self.queue.work_one(ACCOUNT, "request", self.rate_limited)
            self.assertEqual(status["attempts"], expected)
            self.time = status.get("next_attempt_ms", self.time)
        self.assertEqual(status["status"], "unconfirmed")
        self.assertEqual(self.reopen().work_one(ACCOUNT, "request"), status)
        self.assertEqual(self.store.lookup(ACCOUNT, "request"), [])

    def test_retry_hint_after_deadline_is_not_ignored(self):
        self.approve()
        first = self.queue.work_one(ACCOUNT, "request", lambda *a: self.rate_limited(*a, retry_after=60_000))
        self.assertEqual(first["next_attempt_ms"], HORIZON_MS)
        self.time = HORIZON_MS
        final = self.reopen().work_one(ACCOUNT, "request")
        self.assertEqual((final["status"], final["attempts"]), ("unconfirmed", 1))
        self.assertEqual(self.store.lookup(ACCOUNT, "request"), [])

    def test_concurrent_workers_consume_one_attempt(self):
        self.approve()
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(lambda _: self.reopen().work_one(ACCOUNT, "request"), range(16)))
        status = self.queue.status(ACCOUNT, "request")
        self.assertEqual((status["status"], status["attempts"]), ("submitted", 1))
        self.assertEqual(len(self.store.lookup(ACCOUNT, "request")), 1)

    def test_pending_approval_cannot_be_canceled_as_a_draft(self):
        self.approve()
        with self.assertRaisesRegex(DraftError, "already_approved"):
            self.store.cancel(ACCOUNT, "request", self.token)
        with self.assertRaisesRegex(DraftError, "managed_by_submission_queue"):
            self.store.confirm(ACCOUNT, "request", self.token)
        self.assertEqual(self.queue.status(ACCOUNT, "request")["status"], "pending")

    def test_malformed_receipt_cannot_look_submitted(self):
        self.approve()
        def wrong_receipt(account, request_id, _action):
            return Observation(result={"ticket": {**PAYLOAD, "request_id": "different", "ticket_id": "T99"}})
        result = self.queue.work_one(ACCOUNT, "request", wrong_receipt)
        self.assertEqual((result["status"], result["reason"]), ("pending", "invalid_receipt"))
        self.assertNotIn("ticket", result)

    def test_work_is_account_scoped(self):
        other_payload = {**PAYLOAD, "customer": "other"}
        token = self.store.prepare("other", "request", other_payload)["review_token"]
        self.queue.approve("other", "request", token)
        self.assertEqual(self.queue.work_due(ACCOUNT), [])
        self.assertEqual(self.queue.status("other", "request")["attempts"], 0)

    def test_pre_queue_confirmed_ticket_does_not_consume_an_attempt(self):
        previous = self.store.confirm(ACCOUNT, "request", self.token)
        self.approve()
        state = self.queue.work_one(ACCOUNT, "request")
        self.assertEqual((state["status"], state["attempts"], state["ticket"]), ("submitted", 0, previous))
