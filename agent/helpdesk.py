"""Local campus support assistant with explicit draft review and persistent tickets."""

import argparse
import json
import os
import sqlite3
from pathlib import Path

from .intake import INTAKE_TOOLS, apply_proposal, intake_messages, parse_proposal
from .model import ModelError, create_model, load_local_env
from .runner import Budget
from .store import DraftError, RequestConflict, TicketStore
from .submission import SubmissionQueue
from .tools import Action, LOOKUP, validate


def request_value(value):
    error = validate(Action(LOOKUP, {"request_id": value}))
    if error:
        raise argparse.ArgumentTypeError("must have between 1 and 80 characters")
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=Path("runs/helpdesk.sqlite3"))
    parser.add_argument("--account", type=request_value, required=True, help="local account scope")
    commands = parser.add_subparsers(dest="command", required=True)
    ask = commands.add_parser("ask", help="look up a ticket or propose a new draft with the model")
    ask.add_argument("--request-id", type=request_value, required=True, help="use one stable ID per request")
    ask.add_argument("--model", help="override the configured SiliconFlow model")
    ask.add_argument("prompt")
    lookup = commands.add_parser("lookup", help="find an existing ticket without a model call")
    lookup.add_argument("request_id", type=request_value)
    status = commands.add_parser("status", help="check progress for an approved submission")
    status.add_argument("request_id", type=request_value)
    commands.add_parser("work", help="process submissions due now for this local account")
    for name, detail in (("confirm", "commit the reviewed draft"), ("cancel", "discard an unconfirmed draft")):
        review = commands.add_parser(name, help=detail)
        review.add_argument("request_id", type=request_value)
        review.add_argument("--review-token", required=True, help="the review token shown with the draft")
    args = parser.parse_args()
    try:
        if args.command != "ask" and not args.database.is_file():
            raise ValueError("The local ticket database does not exist")
        store = TicketStore(args.database)
        if args.command == "lookup":
            output = {"status": "lookup_completed", "tickets": store.lookup(args.account, args.request_id)}
        elif args.command == "confirm":
            queue = SubmissionQueue(store)
            queue.approve(args.account, args.request_id, args.review_token)
            output = queue.work_one(args.account, args.request_id)
        elif args.command == "status":
            output = SubmissionQueue(store).status(args.account, args.request_id)
        elif args.command == "work":
            output = {"status": "queue_processed", "submissions": SubmissionQueue(store).work_due(args.account)}
        elif args.command == "cancel":
            store.cancel(args.account, args.request_id, args.review_token)
            output = {"status": "draft_canceled"}
        else:
            load_local_env()
            model = create_model(args.model)
            messages = intake_messages(args.account, args.request_id, args.prompt)
            response = model.complete(messages, INTAKE_TOOLS, Budget.output_tokens)
            proposal = parse_proposal(response.message, allow_preface=True)
            output = apply_proposal(store, args.account, args.request_id, args.prompt, proposal, clarify_lookup=True)
        print(json.dumps(output, ensure_ascii=False, indent=2))
        if output["status"] not in {"lookup_completed", "submitted", "review_required", "draft_canceled",
                                    "clarify", "no_action", "pending", "in_flight", "queue_processed",
                                    "unconfirmed", "not_approved"}:
            parser.exit(2)
    except RequestConflict:
        parser.exit(2, "Local helpdesk error: request_conflict\n")
    except (DraftError, ModelError, OSError, sqlite3.Error, ValueError) as exc:
        parser.exit(2, f"Local helpdesk error: {exc}\n")


if __name__ == "__main__":
    main()
