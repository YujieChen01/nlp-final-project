"""Parse a model proposal for campus intake without granting approval."""

import json
import re
from dataclasses import dataclass
from typing import Optional

from .runner import SYSTEM
from .store import DraftError, RequestConflict
from .tools import Action, CREATE, TOOLS as INTAKE_TOOLS, parse_tool_call, validate

INTAKE_SYSTEM = (
    "You assist with campus IT ticket intake. Read the user's whole message, including any request to wait, cancel, or only inspect. "
    "Call create_ticket only for one explicitly requested new ticket with a clear issue and category, "
    "an explicit priority, and a title. Use the supplied account as the customer and preserve a requested exact title. "
    "Open no replacement for a previous ticket. Call lookup_ticket only when asked to look up an explicit request ID in the user text. "
    "The runtime request ID is for a proposed new write, never a substitute for a missing lookup ID. "
    "Ask for the missing detail or a single issue when the user's requested operation is unclear, required details are missing, "
    "or multiple issues need separate tickets. If they ask only for information, give an example, cancel, or say not to act, do not call tools. "
    'When no tool is needed, return only one JSON object like {"intent":"clarify","message":"a brief answer"}. '
    "Use clarify for missing information or uncertainty and no_action for an explicit cancellation, example, or informational request. "
    "Use the user's language. Do not claim a ticket has been submitted. Tool calls only propose actions."
)

@dataclass(frozen=True)
class Proposal:
    intent: str
    action: Optional[Action] = None
    message: str = ""


def intake_messages(account, request_id, text, *, legacy=False):
    return [{"role": "system", "content": SYSTEM if legacy else INTAKE_SYSTEM},
            {"role": "user", "content": f"Account: {account}\nRuntime request ID: {request_id}\nUser request:\n{text}"}]


def _read_passive(content, allow_preface):
    if not isinstance(content, str):
        return None
    candidates = [content]
    if allow_preface:
        cleaned = re.sub(r"\n```\s*$", "", content)
        candidates.extend(cleaned[match.start():] for match in re.finditer(r"(?m)^[ \t]*\{", cleaned))
    for candidate in candidates:
        try:
            body = json.loads(candidate)
        except ValueError:
            continue
        if (isinstance(body, dict) and set(body) == {"intent", "message"}
                and body["intent"] in ("clarify", "no_action")
                and isinstance(body["message"], str) and body["message"].strip()):
            return Proposal(body["intent"], message=body["message"])
    return None


def parse_proposal(message, *, allow_preface=False):
    if message.get("tool_calls"):
        parsed = parse_tool_call(message)
        if parsed is None:
            return Proposal("invalid")
        action, _ = parsed
        if validate(action):
            return Proposal("invalid", action)
        return Proposal("create" if action.name == CREATE else "lookup", action)
    return _read_passive(message.get("content"), allow_preface) or Proposal("invalid")


def apply_proposal(store, account, request_id, text, proposal, *, require_review=True, clarify_lookup=False):
    if proposal.intent in ("clarify", "no_action"):
        return {"status": proposal.intent, "message": proposal.message}
    if proposal.intent == "invalid":
        return {"status": "invalid_model_output"}
    action = proposal.action
    if proposal.intent == "lookup":
        target = re.escape(action.arguments["request_id"])
        if not re.search(rf"(?<![\w-]){target}(?![\w-])", text, flags=re.ASCII):
            if clarify_lookup:
                return {"status": "clarify", "message": "Please provide the original request ID. / 请提供原工单请求编号。"}
            return {"status": "lookup_reference_required"}
        return {"status": "lookup_completed", **store.invoke(account, request_id, action).result}
    if action.arguments["customer"] != account:
        return {"status": "account_mismatch"}
    if not require_review:
        reply = store.invoke(account, request_id, action)
        return {"status": reply.error.code} if reply.error else {"status": "submitted", **reply.result}
    try:
        return {"status": "review_required", "draft": store.prepare(account, request_id, action.arguments)}
    except RequestConflict:
        return {"status": "request_conflict"}
    except DraftError as exc:
        return {"status": str(exc)}
