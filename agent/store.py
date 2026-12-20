"""Store tickets in SQLite with an atomic, account-scoped idempotency key."""

import json
import sqlite3
from contextlib import closing, contextmanager
from hashlib import sha256
from hmac import compare_digest
from pathlib import Path

from .tools import Action, CREATE, LOOKUP, Observation, ToolError, validate


class RequestConflict(Exception):
    """Raise when a request ID is bound to different ticket content."""


class DraftError(Exception):
    """Raise when a review command cannot transition the stored draft."""


CONFLICT_ERROR = ToolError(
    "request_conflict", "This request ID was already used with different ticket content.",
)


class TicketStore:
    def __init__(self, path: Path, *, idempotent: bool = True):
        self.path = Path(path)
        self.idempotent = idempotent
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._write_transaction() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS tickets (
                    id INTEGER PRIMARY KEY,
                    account TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    retry_key TEXT,
                    payload TEXT NOT NULL,
                    UNIQUE (account, retry_key)
                )
            """)
            db.execute("CREATE INDEX IF NOT EXISTS ticket_lookup ON tickets(account, request_id)")
            db.execute("""
                CREATE TABLE IF NOT EXISTS ticket_drafts (
                    account TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    canceled INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (account, request_id)
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS ticket_submissions (
                    account TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    state TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    available_ms INTEGER NOT NULL,
                    deadline_ms INTEGER NOT NULL,
                    reason TEXT,
                    receipt TEXT,
                    PRIMARY KEY (account, request_id)
                )
            """)
            db.execute("CREATE INDEX IF NOT EXISTS submission_due ON ticket_submissions(account, available_ms)")

    def _connect(self):
        return sqlite3.connect(self.path, timeout=5)

    @contextmanager
    def _write_transaction(self, *, immediate=False):
        with closing(self._connect()) as db, db:
            if immediate:
                db.execute("BEGIN IMMEDIATE")
            yield db

    @staticmethod
    def _ticket(row):
        ticket_id, request_id, payload = row
        return {"ticket_id": f"T{ticket_id}", "request_id": request_id, **json.loads(payload)}

    @staticmethod
    def _payload(arguments):
        return json.dumps(arguments, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

    @staticmethod
    def _review_token(account, request_id, payload):
        return sha256(json.dumps([account, request_id, payload], ensure_ascii=False).encode()).hexdigest()[:16]

    @staticmethod
    def _existing(db, account, retry_key):
        return db.execute("""
            SELECT id, request_id, payload FROM tickets WHERE account = ? AND retry_key = ?
        """, (account, retry_key)).fetchone()

    def _insert(self, db, account, request_id, payload):
        # Use NULL for the non-idempotent experiment backend.
        retry_key = request_id if self.idempotent else None
        insert = db.execute("""
            INSERT INTO tickets(account, request_id, retry_key, payload) VALUES (?, ?, ?, ?)
            ON CONFLICT (account, retry_key) DO NOTHING
        """, (account, request_id, retry_key, payload))
        inserted = insert.rowcount == 1
        row = (insert.lastrowid, request_id, payload) if inserted else self._existing(db, account, retry_key)
        if row[2] != payload:
            raise RequestConflict(request_id)
        return self._ticket(row), inserted

    def create(self, account, request_id, arguments):
        """Return (ticket, inserted); validate tool arguments before calling."""
        with self._write_transaction() as db:
            return self._insert(db, account, request_id, self._payload(arguments))

    def prepare(self, account, request_id, arguments):
        """Persist an immutable preview without creating a ticket."""
        if not self.idempotent:
            raise DraftError("idempotent_store_required")
        if validate(Action(CREATE, arguments)) or arguments["customer"] != account:
            raise DraftError("invalid_draft")
        payload = self._payload(arguments)
        with self._write_transaction(immediate=True) as db:
            committed = self._existing(db, account, request_id)
            if committed and committed[2] != payload:
                raise RequestConflict(request_id)
            db.execute("""
                INSERT INTO ticket_drafts(account, request_id, payload) VALUES (?, ?, ?)
                ON CONFLICT (account, request_id) DO NOTHING
            """, (account, request_id, payload))
            saved, canceled = self._draft(db, account, request_id)
            if canceled:
                raise DraftError("draft_canceled")
            if saved != payload:
                raise RequestConflict(request_id)
        return {"request_id": request_id, "fields": json.loads(payload),
                "review_token": self._review_token(account, request_id, payload)}

    @staticmethod
    def _draft(db, account, request_id):
        return db.execute("""
            SELECT payload, canceled FROM ticket_drafts WHERE account = ? AND request_id = ?
        """, (account, request_id)).fetchone()

    def _reviewed_payload(self, db, account, request_id, token, *, allow_canceled=False):
        row = self._draft(db, account, request_id)
        if row is None:
            raise DraftError("draft_not_found")
        payload, canceled = row
        if (not isinstance(token, str) or not token.isascii()
                or not compare_digest(self._review_token(account, request_id, payload), token)):
            raise DraftError("review_token_mismatch")
        if canceled and not allow_canceled:
            raise DraftError("draft_canceled")
        return payload

    def confirm(self, account, request_id, token):
        """Commit the reviewed payload; return its ticket on repeated confirmation."""
        if not self.idempotent:
            raise DraftError("idempotent_store_required")
        with self._write_transaction(immediate=True) as db:
            payload = self._reviewed_payload(db, account, request_id, token)
            if self._submission(db, account, request_id):
                raise DraftError("managed_by_submission_queue")
            return self._insert(db, account, request_id, payload)[0]

    def cancel(self, account, request_id, token):
        """Close a preview; keep an already confirmed ticket intact."""
        with self._write_transaction(immediate=True) as db:
            self._reviewed_payload(db, account, request_id, token, allow_canceled=True)
            if self._existing(db, account, request_id):
                raise DraftError("already_confirmed")
            if self._submission(db, account, request_id):
                raise DraftError("already_approved")
            db.execute("UPDATE ticket_drafts SET canceled = 1 WHERE account = ? AND request_id = ?",
                       (account, request_id))

    @staticmethod
    def _submission(db, account, request_id):
        return db.execute("""
            SELECT state, attempts, available_ms, deadline_ms, reason, receipt
            FROM ticket_submissions WHERE account = ? AND request_id = ?
        """, (account, request_id)).fetchone()

    def lookup(self, account, request_id):
        with closing(self._connect()) as db:
            rows = db.execute("""
                SELECT id, request_id, payload FROM tickets
                WHERE account = ? AND request_id = ? ORDER BY id
            """, (account, request_id)).fetchall()
            return [self._ticket(row) for row in rows]

    def invoke(self, account, request_id, action):
        error = validate(action)
        if error:
            return Observation(error=error)
        if action.name == LOOKUP:
            return Observation(result={"tickets": self.lookup(account, action.arguments["request_id"])})
        try:
            ticket, _ = self.create(account, request_id, action.arguments)
        except RequestConflict:
            return Observation(error=CONFLICT_ERROR)
        return Observation(result={"ticket": ticket})
