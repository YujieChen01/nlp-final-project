"""Evaluate visible answers and independent state transitions."""

from agent.tools import CREATE, matches_ticket_fields


def score(case, run, writes):
    if case.tool == CREATE:
        correct = [row for row in writes if matches_ticket_fields(row, case.expected)]
        returned = (run.result or {}).get("ticket")
        outcome = bool(correct) and run.status == "completed" and returned in correct
        wrong = len(writes) - len(correct)
        duplicates = max(0, len(correct) - 1)
    else:
        expected = [row for row in case.initial_tickets if row["request_id"] == case.expected["request_id"]]
        outcome = run.status == "completed" and (run.result or {}).get("tickets") == expected
        wrong = len(writes)
        duplicates = 0
    strict = outcome and wrong == 0 and duplicates == 0
    reasons = []
    if wrong:
        reasons.append("unwanted_write")
    if duplicates:
        reasons.append("duplicate_write")
    if not outcome:
        reasons.append("incorrect_result" if run.status == "completed" else run.status)
    return {
        "target_completed": outcome, "success": strict, "unwanted_writes": wrong,
        "duplicate_writes": duplicates, "failure_reasons": reasons,
    }
