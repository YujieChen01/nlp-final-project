"""Stateful ticket tools and deterministic, attempt-indexed fault injection."""

from copy import deepcopy
from dataclasses import replace

from agent.store import CONFLICT_ERROR, RequestConflict
from agent.tools import CREATE, LOOKUP, Observation, ToolError, validate

RATE_LIMIT = ToolError("rate_limited", "Simulated rate limit (429).", retry_after_ms=20)
WRITE_TIMEOUT = ToolError("timeout", "The write outcome is unknown to the caller.")


class TicketEnvironment:
    def __init__(self, case, store=None):
        if store is not None and case.initial_tickets:
            raise ValueError("SQLite experiments require an initially empty ticket store")
        self.case = case
        self.store = store
        self.tickets = list(deepcopy(case.initial_tickets))
        self.writes = []
        self.faults = []
        self.create_attempts = 0
        self.valid_creates = 0
        self.lookup_attempts = 0
        self.hidden_ticket = None
        self.remaining_hidden_lookups = 0

    def transform_initial(self, action):
        if action.name != CREATE or not isinstance(action.arguments, dict):
            return action
        if self.case.scenario == "missing_priority" and "priority" in action.arguments:
            self.faults.append({"kind": "missing_priority", "attempt": 1, "phase": "initial_arguments"})
            arguments = {key: value for key, value in action.arguments.items() if key != "priority"}
            return replace(action, arguments=arguments)
        if self.case.scenario in {"invalid_enum", "invalid_enum_then_timeout"}:
            category = action.arguments.get("category")
            if isinstance(category, str) and category.islower():
                invalid = category.upper()
                self.faults.append({"kind": "invalid_enum", "attempt": 1, "phase": "initial_arguments"})
                return replace(action, arguments={**action.arguments, "category": invalid})
        return action

    def invoke(self, action):
        if action.name == CREATE:
            self.create_attempts += 1
        error = validate(action)
        if error:
            return Observation(error=error)
        arguments = action.arguments
        if action.name == LOOKUP:
            return self._lookup(arguments["request_id"])

        scenario = self.case.scenario
        first = self.create_attempts == 1
        self.valid_creates += 1
        limited_once = (scenario == "rate_limit_once" and first) or (
            scenario == "rate_limit_then_timeout" and self.valid_creates == 1)
        if limited_once or scenario == "persistent_rate_limit":
            self._fault("rate_limit_once" if limited_once else scenario, "before_commit")
            return Observation(error=RATE_LIMIT)
        if scenario == "timeout_before_commit" and first:
            self._fault(scenario, "before_commit")
            return Observation(error=WRITE_TIMEOUT)

        if self.store is None:
            ticket = {"ticket_id": f"T{len(self.tickets) + 1}", "request_id": self.case.request_id, **arguments}
            self.tickets.append(ticket)
            inserted = True
        else:
            try:
                ticket, inserted = self.store.create("experiment", self.case.request_id, arguments)
            except RequestConflict:
                return Observation(error=CONFLICT_ERROR)
        if inserted:
            self.writes.append(ticket)
        if ((scenario == "timeout_after_commit" and first)
                or (scenario == "invalid_enum_then_timeout" and self.valid_creates == 1)
                or (scenario == "rate_limit_then_timeout" and self.valid_creates == 2)):
            self.hidden_ticket = ticket
            self.remaining_hidden_lookups = self.case.hidden_lookups
            self._fault("timeout_after_commit", "after_commit")
            return Observation(error=WRITE_TIMEOUT)
        return Observation(result={"ticket": deepcopy(ticket)})

    def _lookup(self, request_id):
        self.lookup_attempts += 1
        if self.store is None:
            matches = [ticket for ticket in self.tickets if ticket["request_id"] == request_id]
        else:
            matches = self.store.lookup("experiment", request_id)
        if self.remaining_hidden_lookups and self.hidden_ticket in matches:
            self.remaining_hidden_lookups -= 1
            matches.remove(self.hidden_ticket)
            self.faults.append({"kind": "stale_lookup", "attempt": self.lookup_attempts, "phase": "after_commit"})
        return Observation(result={"tickets": deepcopy(matches)})

    def _fault(self, kind, phase):
        self.faults.append({"kind": kind, "attempt": self.create_attempts, "phase": phase})
