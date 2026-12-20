"""Durable retries for approved, idempotent ticket writes."""

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from time import time

from .store import RequestConflict
from .tools import Action, CREATE, Observation, ToolError, TRANSIENT, matches_ticket_fields

MAX_ATTEMPTS = 4
HORIZON_MS = 30_000
FIRST_DELAY_MS = 1_000
LEASE_MS = 6_000


def wall_clock_ms():
    return int(time() * 1000)


def retry_time(now, attempt, retry_after_ms, deadline):
    delay = max(FIRST_DELAY_MS * 2 ** (attempt - 1), retry_after_ms)
    return min(now + delay, deadline)


def _limit_reason(now, attempts, deadline):
    if now >= deadline:
        return "deadline_exhausted"
    if attempts >= MAX_ATTEMPTS:
        return "attempt_limit"
    return None


@dataclass(frozen=True)
class Claim:
    account: str
    request_id: str
    attempt: int
    deadline_ms: int
    payload: dict


class SubmissionQueue:
    def __init__(self, store, now=wall_clock_ms):
        if not store.idempotent:
            raise ValueError("Submission retries require an idempotent store")
        self.store = store
        self.now = now

    def approve(self, account, request_id, token):
        """Approve one immutable preview; keep its original deadline on re-approval."""
        with self.store._write_transaction(immediate=True) as db:
            payload = self.store._reviewed_payload(db, account, request_id, token)
            existing = self.store._existing(db, account, request_id)
            if existing and existing[2] != payload:
                raise RequestConflict(request_id)
            state = "submitted" if existing else "pending"
            receipt = json.dumps(self.store._ticket(existing)) if existing else None
            now = self.now()
            db.execute("""
                INSERT INTO ticket_submissions(account, request_id, state, available_ms, deadline_ms, receipt)
                VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (account, request_id) DO NOTHING
            """, (account, request_id, state, now, now + HORIZON_MS, receipt))

    def status(self, account, request_id):
        with closing(self.store._connect()) as db:
            row = self.store._submission(db, account, request_id)
        if row is None:
            return {"status": "not_approved", "request_id": request_id}
        state, attempts, available, deadline, reason, receipt = row
        now = self.now()
        expired_lease = state == "in_flight" and now >= available
        if state == "pending" and now >= deadline:
            state, reason = "unconfirmed", "deadline_exhausted"
        elif expired_lease:
            limit = _limit_reason(now, attempts, deadline)
            state, reason = ("unconfirmed", limit) if limit else ("pending", "worker_lease_expired")
        result = {"status": state, "request_id": request_id, "attempts": attempts, "deadline_ms": deadline}
        if state == "pending":
            result["next_attempt_ms"] = available
        elif state == "in_flight":
            result["lease_until_ms"] = available
        if reason:
            result["reason"] = reason
        if receipt:
            result["ticket"] = json.loads(receipt)
        return result

    def claim(self, account, request_id):
        with self.store._write_transaction(immediate=True) as db:
            row = self.store._submission(db, account, request_id)
            if row is None or row[0] not in {"pending", "in_flight"}:
                return None
            _, attempts, available, deadline, _, _ = row
            now = self.now()
            if now < available:
                return None
            reason = _limit_reason(now, attempts, deadline)
            if reason:
                db.execute("""
                    UPDATE ticket_submissions SET state = 'unconfirmed', reason = ?
                    WHERE account = ? AND request_id = ?
                """, (reason, account, request_id))
                return None
            payload, _ = self.store._draft(db, account, request_id)
            db.execute("""
                UPDATE ticket_submissions SET state = 'in_flight', attempts = ?, available_ms = ?
                WHERE account = ? AND request_id = ?
            """, (attempts + 1, now + LEASE_MS, account, request_id))
            return Claim(account, request_id, attempts + 1, deadline, json.loads(payload))

    def finish(self, claim, reply):
        now = self.now()
        ticket = (reply.result or {}).get("ticket")
        if reply.error is None and isinstance(ticket, dict) and ticket.get("ticket_id") and (
                ticket.get("request_id") == claim.request_id
                and matches_ticket_fields(ticket, claim.payload)):
            state, reason, available, receipt = "submitted", None, now, json.dumps(ticket)
        else:
            error = reply.error
            reason = error.code if error else "invalid_receipt"
            available = retry_time(now, claim.attempt, error.retry_after_ms if error else 0, claim.deadline_ms)
            receipt = None
            transient = error is None or error.code in TRANSIENT
            if not transient:
                state = "rejected"
            elif _limit_reason(now, claim.attempt, claim.deadline_ms):
                state = "unconfirmed"
            else:
                state = "pending"
        with self.store._write_transaction() as db:
            # Reject late results from expired leases by matching the attempt count.
            db.execute("""
                UPDATE ticket_submissions SET state = ?, available_ms = ?, reason = ?, receipt = ?
                WHERE account = ? AND request_id = ? AND state = 'in_flight' AND attempts = ?
            """, (state, available, reason, receipt, claim.account, claim.request_id, claim.attempt))
        return self.status(claim.account, claim.request_id)

    def work_one(self, account, request_id, send=None):
        claim = self.claim(account, request_id)
        if claim is None:
            return self.status(account, request_id)
        dispatch = send or self.store.invoke
        try:
            reply = dispatch(account, request_id, Action(CREATE, claim.payload))
        except sqlite3.OperationalError as exc:
            if not any(word in str(exc).lower() for word in ("locked", "busy")):
                raise
            reply = Observation(error=ToolError("timeout", "The store was busy and the result is unconfirmed."))
        return self.finish(claim, reply)

    def work_due(self, account, limit=20):
        if limit < 1:
            raise ValueError("Worker limit must be positive")
        with closing(self.store._connect()) as db:
            rows = db.execute("""
                SELECT request_id FROM ticket_submissions
                WHERE account = ? AND state IN ('pending', 'in_flight') AND available_ms <= ?
                ORDER BY available_ms, request_id LIMIT ?
            """, (account, self.now(), limit)).fetchall()
        return [self.work_one(account, request_id) for (request_id,) in rows]
