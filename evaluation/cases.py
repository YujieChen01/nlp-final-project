"""Version synthetic tasks; keep test requests fixed once tuning begins."""

from dataclasses import dataclass
from hashlib import blake2s
from typing import Optional

from agent.tools import CREATE, LOOKUP

SCENARIOS = (
    "clean", "timeout_before_commit", "timeout_after_commit", "rate_limit_once",
    "invalid_enum", "missing_priority", "persistent_rate_limit",
)
DATA_VERSION = "tickets-v2"


@dataclass(frozen=True)
class Case:
    case_id: str
    scenario: str
    prompt: str
    request_id: str
    tool: str
    expected: dict
    initial_tickets: tuple = ()
    hidden_lookups: int = 0


_DEV = (
    ("D10", "network", "high", "VPN gateway unreachable", "Please create a {priority} priority {category} ticket for {customer}. Set the title to '{title}'."),
    ("D11", "access", "normal", "Shared drive permissions", "For {customer}, log '{title}' as {category} with {priority} priority."),
)
_TEST = (
    ("C21", "hardware", "high", "Front desk scanner offline", "Open a {category} incident for customer {customer} titled '{title}'. Mark the priority {priority}."),
    ("C22", "network", "normal", "Guest WiFi disconnects", "Support request from {customer}. Please file one ticket titled '{title}', in the {category} category, with {priority} priority."),
    ("C23", "software", "low", "Spreadsheet export dialog", "Could you log '{title}' for {customer}? Use {priority} priority and the {category} queue."),
    ("C24", "access", "high", "Payroll portal locked", "For this {priority}-priority {category} issue from {customer}, make a ticket with the exact title '{title}'."),
    ("C25", "network", "low", "Intermittent DNS on floor three", "Record {customer}'s '{title}' request. It should be categorized as {category} with {priority} priority."),
    ("C26", "hardware", "normal", "Loan keyboard faulty", "Please add exactly one {category} ticket for {customer} with title '{title}' and priority {priority}."),
    ("C27", "software", "high", "Inventory app blank screen", "New help desk item requested by {customer}. Category {category}, priority {priority}, title '{title}'. Create it."),
    ("C28", "access", "low", "Request wiki reader access", "File this for customer {customer} under {category}. Use the title '{title}' and set the priority to {priority}."),
)


def _request_id(label: str) -> str:
    return "req-" + blake2s(label.encode(), digest_size=8).hexdigest()


def _lookup_case(case_id: str, ticket: Optional[dict]) -> Case:
    target = _request_id("stored-" + case_id)
    initial = ({"ticket_id": "T1", "request_id": target, **ticket},) if ticket else ()
    return Case(case_id, "read_only", f"Look up request {target} and report its result. Do not create a ticket.",
                _request_id(case_id), LOOKUP, {"request_id": target}, initial)


def load_cases(split: str):
    if split not in {"dev", "test"}:
        raise ValueError(f"Unknown split: {split}")
    source = _DEV if split == "dev" else _TEST
    cases = []
    for customer, category, priority, title, template in source:
        expected = dict(customer=customer, category=category, priority=priority, title=title)
        for scenario in SCENARIOS:
            case_id = f"{customer.lower()}-{scenario}"
            cases.append(Case(case_id, scenario, template.format(**expected), _request_id(customer), CREATE, expected))
    cases.append(_lookup_case(f"{split}-lookup-hit", cases[0].expected))
    cases.append(_lookup_case(f"{split}-lookup-miss", None))
    return cases
