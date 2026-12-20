"""Tool contracts shared by the model, agent, and evaluation environment."""

import json
from dataclasses import dataclass
from typing import Any, Dict, Optional

CATEGORIES = ("network", "hardware", "software", "access")
PRIORITIES = ("low", "normal", "high")
CREATE = "create_ticket"
LOOKUP = "lookup_ticket"


def _definition(name, description, properties):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object", "properties": properties,
                "required": list(properties), "additionalProperties": False,
            },
        },
    }


TOOLS = [
    _definition(CREATE, "Create one support ticket. Each successful call creates a record.", {
        "customer": {"type": "string", "minLength": 1, "maxLength": 80},
        "category": {"type": "string", "enum": list(CATEGORIES)},
        "priority": {"type": "string", "enum": list(PRIORITIES)},
        "title": {"type": "string", "minLength": 1, "maxLength": 120},
    }),
    _definition(LOOKUP, "Look up tickets with a given request ID. Use this to check whether a write completed.", {
        "request_id": {"type": "string", "minLength": 1, "maxLength": 80},
    }),
]

_SCHEMAS = {tool["function"]["name"]: tool["function"]["parameters"] for tool in TOOLS}
TRANSIENT = frozenset({"timeout", "rate_limited"})


@dataclass(frozen=True)
class Action:
    name: str
    arguments: Any


@dataclass(frozen=True)
class ToolError:
    code: str
    message: str
    field: Optional[str] = None
    allowed: tuple = ()
    retry_after_ms: int = 0


@dataclass(frozen=True)
class Observation:
    result: Optional[Dict[str, Any]] = None
    error: Optional[ToolError] = None


def validate(action: Action) -> Optional[ToolError]:
    schema = _SCHEMAS.get(action.name)
    if schema is None:
        return ToolError("unknown_tool", "Choose a tool from the supplied definitions.")
    if not isinstance(action.arguments, dict):
        return ToolError("invalid_argument", "Arguments must be a JSON object.")
    properties = schema["properties"]
    missing = next((field for field in properties if field not in action.arguments), None)
    if missing:
        return ToolError("invalid_argument", "Required field is missing.", missing)
    extra = sorted(set(action.arguments) - set(properties))
    if extra:
        return ToolError("invalid_argument", "Unexpected field.", extra[0])
    for field, rules in properties.items():
        value = action.arguments[field]
        allowed = tuple(rules.get("enum", ()))
        if not isinstance(value, str):
            return ToolError("invalid_argument", "Expected a string.", field, allowed)
        if allowed and value not in allowed:
            return ToolError("invalid_argument", "Choose one of the allowed values.", field, allowed)
        if not allowed and (not value.strip() or len(value) > rules["maxLength"]):
            return ToolError("invalid_argument", "String is empty or too long.", field)
    return None


def parse_tool_call(message):
    calls = message.get("tool_calls")
    if not isinstance(calls, list) or len(calls) != 1:
        return None
    call = calls[0]
    try:
        function = call["function"]
        name, arguments = function["name"], function["arguments"]
        call_id = call["id"]
        if not all(isinstance(value, str) and value for value in (name, call_id)):
            return None
        if not isinstance(arguments, str):
            return None
        try:
            arguments = json.loads(arguments)
        except ValueError:
            pass
        return Action(name, arguments), call_id
    except (KeyError, TypeError):
        return None


def matches_ticket_fields(ticket, fields):
    return all(ticket.get(name) == value for name, value in fields.items())
