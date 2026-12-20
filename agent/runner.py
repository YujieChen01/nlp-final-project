"""Execute one task with a shared budget and one of three recovery policies."""

import json
from dataclasses import asdict, dataclass, replace
from time import sleep
from typing import Callable, List, Optional

from .model import ModelError
from .tools import Action, CREATE, LOOKUP, Observation, TOOLS, TRANSIENT, matches_ticket_fields, parse_tool_call

STRATEGIES = ("plain_retry", "typed_feedback", "bounded_repair")

SYSTEM = (
    "You are a help desk assistant. Make exactly one tool call. "
    "Follow the requested action, and preserve the exact requested customer and title. "
    "The request ID supplied by the runtime identifies a write from this task. "
    "If a tool error is returned, use it to make one corrective tool call. "
    "A create timeout can occur after the write was committed. "
    "Use lookup_ticket with the runtime request ID to verify uncertain writes."
)


@dataclass(frozen=True)
class Budget:
    model_calls: int = 2
    tool_calls: int = 4
    output_tokens: int = 256


@dataclass(frozen=True)
class RepairOptions:
    """Controls for the bounded strategy and its mechanism ablations."""

    verify_timeout: bool = True
    normalize_enum: bool = True
    empty_reads_before_retry: Optional[int] = 1

    def __post_init__(self):
        if self.empty_reads_before_retry is not None and self.empty_reads_before_retry < 1:
            raise ValueError("The empty-read threshold must be positive or None")


@dataclass
class RunResult:
    status: str
    result: Optional[dict]
    model_calls: int
    tool_calls: int
    events: List[dict]


def _normalize(action, error):
    if error.code != "invalid_argument" or not error.allowed:
        return None
    value = action.arguments.get(error.field)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in error.allowed:
            return replace(action, arguments={**action.arguments, error.field: normalized})
    return None


def _feedback(action, call_id, error):
    # Echo attempted arguments so injected faults look like model argument errors.
    return [
        {"role": "assistant", "content": None, "tool_calls": [{
            "id": call_id, "type": "function", "function": {
                "name": action.name, "arguments": json.dumps(action.arguments, ensure_ascii=False),
            },
        }]},
        {"role": "tool", "tool_call_id": call_id,
         "content": json.dumps({"error": asdict(error)}, ensure_ascii=False)},
    ]


def run_task(model, dispatch: Callable[[Action], Observation], prompt: str,
             request_id: str, strategy: str, budget: Budget = Budget(),
             transform_initial: Callable[[Action], Action] = lambda action: action,
             wait: Callable[[float], None] = sleep,
             repair: RepairOptions = RepairOptions(), *, tool_definitions=TOOLS) -> RunResult:
    if strategy not in STRATEGIES:
        raise ValueError(f"Unknown strategy: {strategy}")
    if min(budget.model_calls, budget.tool_calls, budget.output_tokens) < 1:
        raise ValueError("Budgets must be positive")

    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": f"Runtime request ID: {request_id}\n{prompt}"}]
    events: List[dict] = []
    model_count = tool_count = 0

    def ask(context):
        nonlocal model_count
        model_count += 1
        try:
            reply = model.complete(context, tool_definitions, budget.output_tokens)
        except ModelError as exc:
            events.append({"event": "model", "request": context, "error": str(exc)})
            return None, "model_error"
        events.append({"event": "model", "request": context, "message": reply.message,
                       "usage": reply.usage})
        plan = parse_tool_call(reply.message)
        return plan, "invalid_model_output" if plan is None else None

    def invoke(action):
        nonlocal tool_count
        tool_count += 1
        observation = dispatch(action)
        events.append({"event": "tool", "action": asdict(action), **asdict(observation)})
        return observation

    def finish(status, value=None):
        return RunResult(status, value, model_count, tool_count, events)

    initial, failure = ask(messages)
    if initial is None:
        return finish(failure)
    action, call_id = initial
    action = transform_initial(action)
    uncertain_write = None
    empty_reads = 0
    normalized = False
    while tool_count < budget.tool_calls:
        observation = invoke(action)
        error = observation.error
        if error is None:
            if uncertain_write is None or action.name != LOOKUP:
                return finish("completed", observation.result)
            tickets = observation.result["tickets"]
            if tickets:
                match = next((ticket for ticket in tickets if matches_ticket_fields(ticket, uncertain_write.arguments)), None)
                return finish("completed", {"ticket": match}) if match is not None else finish("uncertain_write")
            if strategy != "bounded_repair" or tool_count >= budget.tool_calls:
                return finish("unconfirmed_write")
            empty_reads += 1
            threshold = repair.empty_reads_before_retry
            if threshold is not None and empty_reads >= threshold:
                action, uncertain_write = uncertain_write, None
                decision = "retry_after_empty_lookup"
            else:
                decision = "repeat_lookup_after_empty"
            events.append({"event": "recovery", "decision": decision})
            continue

        if tool_count >= budget.tool_calls:
            break
        if action.name == CREATE and error.code == "timeout":
            uncertain_write = action
            empty_reads = 0
        if strategy == "plain_retry":
            events.append({"event": "recovery", "decision": "retry_unchanged"})
            continue
        if strategy == "bounded_repair":
            if action.name == LOOKUP and uncertain_write and error.code not in TRANSIENT:
                return finish("uncertain_write")
            if error.code in TRANSIENT:
                if error.code == "rate_limited":
                    wait(error.retry_after_ms / 1000)
                if repair.verify_timeout and action.name == CREATE and error.code == "timeout":
                    action = Action(LOOKUP, {"request_id": request_id})
                    decision = "verify_write"
                else:
                    decision = "retry_transient"
                events.append({"event": "recovery", "decision": decision})
                continue
            correction = _normalize(action, error) if repair.normalize_enum and not normalized else None
            if correction:
                normalized = True
                action = correction
                events.append({"event": "recovery", "decision": "normalize_enum"})
                continue
            if error.code not in {"invalid_argument", "unknown_tool"}:
                return finish(error.code)

        if model_count >= budget.model_calls:
            return finish("model_budget_exhausted")
        messages = [*messages, *_feedback(action, call_id, error)]
        events.append({"event": "recovery", "decision": "ask_with_typed_error"})
        updated, failure = ask(messages)
        if updated is None:
            return finish(failure)
        action, call_id = updated

    return finish("tool_budget_exhausted")
