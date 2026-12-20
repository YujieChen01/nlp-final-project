import json
import os
import unittest
from unittest.mock import MagicMock, patch

from agent.model import Completion, SiliconFlow
from agent.runner import Budget, RepairOptions, run_task
from agent.tools import Action, CREATE, LOOKUP, Observation, ToolError, validate

ARGS = {"customer": "AC1", "category": "network", "priority": "high", "title": "VPN issue"}


class ScriptedModel:
    def __init__(self, *actions):
        self.actions = iter(actions)
        self.requests = []

    def complete(self, messages, tools, max_tokens):
        self.requests.append((messages, tools, max_tokens))
        action = next(self.actions)
        return Completion({"tool_calls": [{"id": str(len(self.requests)), "function": {
            "name": action.name, "arguments": json.dumps(action.arguments),
        }}]})


class AgentTests(unittest.TestCase):
    def test_validation(self):
        self.assertIsNone(validate(Action(CREATE, ARGS)))
        error = validate(Action(CREATE, {**ARGS, "priority": 3}))
        self.assertEqual((error.code, error.field), ("invalid_argument", "priority"))
        self.assertEqual(validate(Action("invented_tool", {})).code, "unknown_tool")
        self.assertEqual(validate(Action(CREATE, {**ARGS, "title": "  "})).field, "title")

    def test_plain_retry_reuses_arguments_until_cap(self):
        original = Action(CREATE, {**ARGS, "category": "NETWORK"})
        model = ScriptedModel(original)
        calls = []

        def dispatch(action):
            calls.append(action)
            return Observation(error=validate(action))

        result = run_task(model, dispatch, "Create one ticket.", "op", "plain_retry", Budget(2, 3, 16))
        self.assertEqual(calls, [original] * 3)
        self.assertEqual((result.status, result.model_calls, result.tool_calls), ("tool_budget_exhausted", 1, 3))

    def test_typed_feedback_includes_field_and_reuses_budget(self):
        model = ScriptedModel(Action(CREATE, {**ARGS, "category": "NETWORK"}), Action(CREATE, ARGS))

        def dispatch(action):
            error = validate(action)
            return Observation(error=error) if error else Observation(result={"ticket": action.arguments})

        result = run_task(model, dispatch, "Create one ticket.", "op", "typed_feedback")
        self.assertEqual(result.status, "completed")
        messages, _, limit = model.requests[1]
        error = json.loads(messages[-1]["content"])["error"]
        self.assertEqual((error["code"], error["field"]), ("invalid_argument", "category"))
        self.assertEqual(messages[-1]["tool_call_id"], messages[-2]["tool_calls"][0]["id"])
        self.assertEqual(limit, Budget.output_tokens)

    def test_bounded_checks_state_without_repeating_write(self):
        model = ScriptedModel(Action(CREATE, ARGS))
        called = []
        ticket = {**ARGS, "ticket_id": "T1", "request_id": "op"}

        def dispatch(action):
            called.append(action.name)
            if action.name == CREATE:
                return Observation(error=ToolError("timeout", "unknown write"))
            return Observation(result={"tickets": [ticket]})

        result = run_task(model, dispatch, "Create one ticket.", "op", "bounded_repair")
        self.assertEqual(called, [CREATE, LOOKUP])
        self.assertEqual(result.result, {"ticket": ticket})
        self.assertEqual(result.model_calls, 1)

    def test_bounded_honors_retry_after(self):
        model = ScriptedModel(Action(CREATE, ARGS))
        observations = iter((Observation(error=ToolError("rate_limited", "Wait", retry_after_ms=20)),
                             Observation(result={"ticket": ARGS})))
        waits = []
        result = run_task(model, lambda _: next(observations), "Create one.", "op", "bounded_repair", wait=waits.append)
        self.assertEqual(waits, [0.02])
        self.assertEqual(result.status, "completed")

    def test_two_reads_can_confirm_a_write_hidden_on_first_lookup(self):
        model = ScriptedModel(Action(CREATE, ARGS))
        ticket = {**ARGS, "ticket_id": "T1", "request_id": "op"}
        observations = iter((Observation(error=ToolError("timeout", "unknown write")),
                             Observation(result={"tickets": []}),
                             Observation(result={"tickets": [ticket]})))
        actions = []

        def dispatch(action):
            actions.append(action.name)
            return next(observations)

        result = run_task(model, dispatch, "Create one.", "op", "bounded_repair",
                          repair=RepairOptions(empty_reads_before_retry=2))
        self.assertEqual(actions, [CREATE, LOOKUP, LOOKUP])
        self.assertEqual((result.status, result.result), ("completed", {"ticket": ticket}))

    def test_verify_only_uses_available_reads_and_reports_uncertainty(self):
        actions = []

        def dispatch(action):
            actions.append(action.name)
            if action.name == CREATE:
                return Observation(error=ToolError("timeout", "unknown write"))
            return Observation(result={"tickets": []})

        result = run_task(ScriptedModel(Action(CREATE, ARGS)), dispatch, "Create one.", "op",
                          "bounded_repair", Budget(tool_calls=3),
                          repair=RepairOptions(empty_reads_before_retry=None))
        self.assertEqual(actions, [CREATE, LOOKUP, LOOKUP])
        self.assertEqual(result.status, "unconfirmed_write")

    def test_verification_ablation_retries_write_directly(self):
        observations = iter((Observation(error=ToolError("timeout", "unknown write")),
                             Observation(result={"ticket": ARGS})))
        actions = []

        def dispatch(action):
            actions.append(action.name)
            return next(observations)

        result = run_task(ScriptedModel(Action(CREATE, ARGS)), dispatch, "Create one.", "op",
                          "bounded_repair", repair=RepairOptions(verify_timeout=False))
        self.assertEqual(actions, [CREATE, CREATE])
        self.assertEqual(result.status, "completed")

    @patch.dict(os.environ, {"SILICONFLOW_API_KEY": "synthetic-key"})
    @patch("agent.model.urlopen")
    def test_transport_sends_one_chat_completion_request(self, urlopen):
        stream = MagicMock()
        stream.read.return_value = '{"choices":[{"message":{"content":"ok"}}],"usage":{"prompt_tokens":10}}'
        urlopen.return_value.__enter__.return_value = stream
        reply = SiliconFlow("test-model").complete([], [], 48)
        self.assertEqual(reply.usage["prompt_tokens"], 10)
        urlopen.assert_called_once()
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, SiliconFlow.endpoint)
        payload = json.loads(request.data)
        self.assertEqual(payload["max_tokens"], 48)
        self.assertFalse(payload["stream"])
