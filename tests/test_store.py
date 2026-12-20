import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from agent.store import RequestConflict, TicketStore
from agent.tools import Action, CREATE

PAYLOAD = {"customer": "student-demo", "category": "network", "priority": "high", "title": "Lab Wi-Fi"}


class TicketStoreTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "tickets.sqlite3"
        self.store = TicketStore(self.path)

    def test_reopen_and_replay_returns_original_ticket(self):
        original, inserted = self.store.create("alice", "op", PAYLOAD)
        self.assertTrue(inserted)
        reopened = TicketStore(self.path)
        reordered = dict(reversed(list(PAYLOAD.items())))
        self.assertEqual(reopened.create("alice", "op", reordered), (original, False))
        self.assertEqual(reopened.lookup("alice", "op"), [original])

    def test_conflicting_payload_keeps_the_original(self):
        original, _ = self.store.create("alice", "op", PAYLOAD)
        changed = {**PAYLOAD, "title": "Different failure"}
        with self.assertRaises(RequestConflict):
            self.store.create("alice", "op", changed)
        reply = self.store.invoke("alice", "op", Action(CREATE, changed))
        self.assertEqual(reply.error.code, "request_conflict")
        self.assertEqual(self.store.lookup("alice", "op"), [original])

    def test_concurrent_retries_commit_once(self):
        with ThreadPoolExecutor(max_workers=8) as workers:
            results = list(workers.map(lambda _: self.store.create("alice", "op", PAYLOAD), range(24)))
        self.assertEqual(sum(inserted for _, inserted in results), 1)
        self.assertEqual(len({ticket["ticket_id"] for ticket, _ in results}), 1)
        self.assertEqual(len(self.store.lookup("alice", "op")), 1)

    def test_concurrent_conflicting_writes_preserve_the_winner(self):
        first = dict(PAYLOAD)
        second = {**PAYLOAD, "title": "Another incident"}

        def submit(arguments):
            return self.store.invoke("alice", "op", Action(CREATE, arguments))

        with ThreadPoolExecutor(max_workers=2) as workers:
            responses = list(workers.map(submit, (first, second)))
        successes = [reply.result["ticket"] for reply in responses if reply.result]
        self.assertEqual(len(successes), 1)
        self.assertEqual([reply.error.code for reply in responses if reply.error], ["request_conflict"])
        self.assertEqual(self.store.lookup("alice", "op"), successes)

    def test_request_keys_are_scoped_and_distinct_requests_can_match(self):
        first, _ = self.store.create("alice", "op", PAYLOAD)
        second, _ = self.store.create("bob", "op", PAYLOAD)
        other, _ = self.store.create("alice", "new-op", PAYLOAD)
        self.assertEqual(self.store.lookup("alice", "op"), [first])
        self.assertEqual(self.store.lookup("bob", "op"), [second])
        self.assertEqual(len({first["ticket_id"], second["ticket_id"], other["ticket_id"]}), 3)

    def test_ordinary_sqlite_control_creates_a_duplicate(self):
        ordinary = TicketStore(self.path.with_name("control.sqlite3"), idempotent=False)
        ordinary.create("alice", "op", PAYLOAD)
        ordinary.create("alice", "op", PAYLOAD)
        self.assertEqual(len(ordinary.lookup("alice", "op")), 2)
