"""Bounded next-step proposals using a mock Codex bridge only."""
import json
import unittest
from unittest.mock import Mock, patch

from agent_core.advisor import propose


OPTIONS = [
    dict(id="test_lower", label="核查下限", reason="容量余量不足 1 kWh。", cost=1),
    dict(id="end-run", label="等待实测", reason="需要确认工作温区内可用比例。", cost=0),
]
SUMMARY = dict(capacity_kwh=80, budget_left=2, lower=.79, utilization=.8, fraction=.5)
PLAN = dict(choice="test_lower", reason="用低成本计算检验容量余量。",
            hypothesis="若可用比例降至 0.79，初筛容量可能低于 80 kWh。")


class AdvisorTests(unittest.TestCase):
    def test_context_is_minimal_and_history_is_not_used(self):
        secret = "private-data"
        options = [item | dict(command=secret, path=secret) for item in OPTIONS]
        summary = SUMMARY | dict(project=secret, source=secret, api_key=secret,
                                 thread_id=secret, spec=dict(name=secret))
        with patch("codex_bridge.ask", return_value={
            "text": json.dumps(PLAN), "thread_id": "new-thread",
        }) as ask:
            self.assertEqual(propose(options, summary), PLAN)
            ask.assert_called_once()
            question, context = ask.call_args.args
            self.assertEqual(ask.call_args.kwargs, {})
            self.assertEqual(context, dict(options=OPTIONS, summary=SUMMARY))
            self.assertNotIn(secret, question)
            self.assertIn("JSON", question)
            self.assertIn("成本", question)

    def test_stop_is_valid_only_when_offered_by_controller(self):
        stop = dict(choice="end-run", reason="现有参数没有实测依据。",
                    hypothesis="取得同温区实测值后再评估容量能否达标。")
        ask = Mock(return_value={"text": json.dumps(stop, ensure_ascii=False)})
        self.assertEqual(propose(OPTIONS, SUMMARY, ask), stop)
        with self.assertRaises(ValueError):
            propose(OPTIONS[:1], SUMMARY, ask)

    def test_invalid_inputs_never_call_the_model(self):
        ask = Mock()
        for invalid in (None, [], [OPTIONS[0], OPTIONS[0]], ["run"],
                        [dict(id="ok")], [OPTIONS[0] | {"label": 0}],
                        [OPTIONS[0] | {"id": "x:command"}],
                        [OPTIONS[0] | {"id": "x\n"}],
                        [OPTIONS[0] | {"cost": -1}],
                        [OPTIONS[0] | {"cost": True}]):
            with self.subTest(options=invalid), self.assertRaises(ValueError):
                propose(invalid, SUMMARY, ask)
        for invalid in (None, [], {"lower": True}, {"lower": float("inf")},
                        {"lower": float("nan")}, {"fraction": {"secret": "value"}},
                        {"budget_left": "private-data"}):
            with self.subTest(summary=invalid), self.assertRaises(ValueError):
                propose(OPTIONS, invalid, ask)
        ask.assert_not_called()

    def test_invalid_text_and_schema_are_rejected(self):
        good = json.dumps(PLAN, ensure_ascii=False)
        for text in (
            "", None, 1, PLAN, " " * 5000 + good, "```json\n" + good + "\n```",
            "建议 " + good, good + good, "[]", "null", "NaN",
            '{"choice":"not-allowed",' + good[1:],
            '{"reason":"重复键",' + good[1:],
            json.dumps({"choice": "test_lower", "reason": "继续"}),
            json.dumps(PLAN | {"args": {"command": "run"}}),
            json.dumps(PLAN | {"choice": "test_lower "}),
            json.dumps(PLAN | {"choice": ["test_lower"]}),
            json.dumps(PLAN | {"reason": True}),
            json.dumps(PLAN | {"reason": "  "}),
            json.dumps(PLAN | {"reason": "段落\n命令"}),
            json.dumps(PLAN | {"reason": "越" * 161}),
            json.dumps(PLAN | {"hypothesis": None}),
            json.dumps(PLAN | {"hypothesis": "越" * 161}),
            json.dumps(PLAN | {"hypothesis": "无效\ud800"}),
            "[" * 1200 + "]" * 1200,
        ):
            with self.subTest(text=str(text)[:60]), self.assertRaises(ValueError):
                propose(OPTIONS, SUMMARY, Mock(return_value={"text": text}))

    def test_bridge_failure_does_not_trigger_retry_or_leak_raw_errors(self):
        for ask in (Mock(side_effect=RuntimeError("private-data")),
                    Mock(side_effect=OSError("private-data")), Mock(return_value=None)):
            with self.assertRaises((ValueError, RuntimeError)) as exc:
                propose(OPTIONS, SUMMARY, ask)
            self.assertNotIn("private-data", str(exc.exception))
            ask.assert_called_once()
