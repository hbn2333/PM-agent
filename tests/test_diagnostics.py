"""Monitor diagnostics must distinguish evidence, model assumptions and failure."""
import json
import unittest
from pathlib import Path

from diagnostics import diagnose


def monitor(residuals=(0.4, 0.1, 0.01, 1e-5, 1e-6, 1e-7), **options):
    fields = dict(residual=residuals, quantity=options.pop("q", [12] * len(residuals)),
                  balance_error=options.pop("b", [0] * len(residuals)),
                  minimum=options.pop("lo", None), maximum=options.pop("hi", None))
    columns = {key: values for key, values in fields.items() if values is not None}
    lines = ["step," + ",".join(columns)]
    for i, row in enumerate(zip(*columns.values(), strict=True)):
        lines.append(",".join(map(str, (i * 10, *row))))
    return dict(csv="\n".join(lines), mode="steady", rtol=1e-4, balance_tol=1e-3) | options


class DiagnosisTest(unittest.TestCase):
    def expect(self, payload, status):
        answer = diagnose(payload)
        self.assertEqual(answer["status"], status, answer)
        json.dumps(answer, allow_nan=False)
        for key in ("title", "detail", "next"):
            self.assertTrue(isinstance(answer[key], str) and answer[key])
        self.assertTrue(answer["findings"])
        self.assertTrue(all(isinstance(line, str) for line in answer["findings"]))
        table = answer["table"]
        self.assertTrue(table["headers"])
        for row in table["rows"]:
            self.assertEqual(len(row), len(table["headers"]))
        return answer

    def test_input_failures_are_explicit_and_not_solver_divergence(self):
        for bad in (None, [], {}, monitor(mode="dynamic"), monitor(rtol=0), monitor(rtol=True),
                    monitor(balance_tol=-1), monitor(balance_tol=float("inf")),
                    monitor(lower_bound=1, upper_bound=0), monitor(upper_bound=False)):
            with self.subTest(bad=bad):
                self.expect(bad, "invalid")
        for bad in ("", "step\n0", "step,residual,residual\n0,1,2",
                    "step,residual,quanity\n0,1,1", "step,residual\n2,1\n1,2",
                    "step,residual\n0,1\n0,2", "step,residual\n2.5,1",
                    "step,residual\n0,-2", "step,residual\n0,1,2",
                    "step,residual\n0,", "step,residual\n0,NaN",
                    "step,residual,quantity\n0,.1,Inf", "step,residual\n0,1e309"):
            with self.subTest(bad=bad):
                self.expect(monitor(csv=bad), "invalid")
        msg = self.expect(monitor(csv="step,residual\n2,1\n2,1"), "invalid")
        self.assertIn("重复", msg["detail"])

    def test_physical_bounds_apply_to_every_observation_only_when_requested(self):
        data = monitor(lo=[-0.5, -0.1, 0, 0, 0, 0], hi=[5] * 6)
        self.expect(data, "candidate")  # Celsius can be negative.
        result = self.expect(data | {"lower_bound": 0}, "invalid")
        self.assertIn("-0.5", str(result))
        self.assertIn("0", result["detail"])
        self.expect(data | {"upper_bound": 4, "mode": "transient"}, "invalid")
        self.expect(monitor(lo=[3] * 6, hi=[2] * 6), "invalid")
        self.expect(monitor(lower_bound=0), "insufficient")
        self.expect(monitor(upper_bound=1, hi=[1, "", 1, 1, 1, 1]), "insufficient")

    def test_low_residual_alone_cannot_justify_acceptance(self):
        self.expect(monitor([0] * 5), "insufficient")
        self.expect(monitor(q=None), "insufficient")
        self.expect(monitor(b=None), "insufficient")
        self.expect(monitor(q=[1, 1, 1, 1, "", 1]), "insufficient")
        self.expect(monitor([1, 1, 1, 1, 0, 0]), "unsettled")
        self.expect(monitor([1e-4] * 6, q=[0] * 6, b=[-1e-3] * 6), "candidate")
        self.expect(monitor(q=[1e308] * 6), "candidate")
        self.expect(monitor(q=[0, 0, 0, 1e308, -1e308, 1e308]), "unsettled")

    def test_drift_and_balance_have_distinct_explanations(self):
        drift = self.expect(monitor(q=[10, 10, 10, 10, 11, 10]), "unsettled")
        self.assertIn("目标量", drift["title"])
        failed = self.expect(monitor(b=[0, 0, 0, -0.01, 0, 0]), "unsettled")
        self.assertIn("守恒", failed["title"])
        self.assertIn("30", str(failed))
        self.expect(monitor([1, 1, 2, 3, 4, 7], q=None, b=None), "diverging")
        self.expect(monitor([1, .5, .2, .1, .101, .1]), "stalled")
        self.expect(monitor([1, .5, .2, .1, .05, .01]), "unsettled")
        self.expect(monitor([1e-12, 1e-11, 1e-10, 1e-9, 1e-8, 1e-7]), "candidate")

    def test_inclusive_limits_and_last_window(self):
        self.expect(monitor(q=[0, 0, 0, 99, 100, 99], rtol=.01), "candidate")
        self.expect(monitor(q=[0, 0, 0, -100, -99, -100], rtol=.01), "candidate")
        self.expect(monitor([1, 1, 1, 1, .95, 1]), "stalled")
        self.expect(monitor(csv="step,residual\n1,1e-900"), "invalid")
        self.expect(monitor(lo=[0] * 6, hi=[1] * 6, lower_bound=0, upper_bound=1), "candidate")

    def test_report_the_first_crossing_when_both_limits_fail(self):
        result = self.expect(monitor(lo=[0, 0, -1, 0, 0, 0], hi=[1, 2, 1, 1, 1, 1],
                                     lower_bound=0, upper_bound=1), "invalid")
        self.assertIn("第 10 步", result["detail"])
        self.assertIn("最大值", result["detail"])

    def test_transient_never_uses_a_steady_residual_test(self):
        data = monitor([1, 2, 3, 4, 5, 9], q=[1, 8, 1, 2, 10, 3], mode="transient")
        self.expect(data, "transient")
        self.expect(monitor(mode="transient", b=[0, -.5, 0, 0, 0, 0]), "unsettled")
        self.expect(monitor(mode="transient", lo=[0, -1, 0, 0, 0, 0], lower_bound=0), "invalid")

    def test_short_history_reports_known_balance_failures_before_trend(self):
        for mode in ("steady", "transient"):
            for values in ([-.9], ["", -.9, 0, 0, 0]):
                with self.subTest(mode=mode, values=values):
                    result = self.expect(monitor([0] * len(values), mode=mode, b=values), "insufficient")
                    self.assertIn("守恒", result["title"])
                    self.assertIn("-0.9", str(result["findings"]))
                    self.assertIn("0.001", str(result["table"]))
                    self.assertIn("复算", result["next"])
            self.expect(monitor([], mode=mode), "insufficient")
            self.expect(monitor([0], mode=mode, lo=[-1], lower_bound=0, b=[.9]), "invalid")

    def test_transient_needs_complete_evidence_for_declared_checks(self):
        for options, label in ((dict(q=None), "quantity"), (dict(b=None), "balance_error"),
                               (dict(q=[1, "", 1, 1, 1, 1]), "quantity"),
                               (dict(b=[0, 0, "", 0, 0, 0]), "balance_error"),
                               (dict(lower_bound=0), "minimum"),
                               (dict(upper_bound=1, hi=["", 1, 1, 1, 1, 1]), "maximum")):
            with self.subTest(options=options):
                result = self.expect(monitor(mode="transient", **options), "insufficient")
                self.assertIn(label, result["next"])
                self.assertIn("瞬态", result["title"])
        failed = self.expect(monitor(mode="transient", q=None, b=[0, "", .2, 0, 0, 0]), "unsettled")
        self.assertIn("守恒", failed["title"])
        self.assertIn("quantity", str(failed["findings"]))

    def test_early_balance_failure_disclosed_even_when_steady_tail_passes(self):
        result = self.expect(monitor(b=[0, -0.02, 0, 0, 0, 0]), "candidate")
        self.assertIn("第 10 步", str(result["findings"]))
        self.assertIn("守恒", str(result["findings"]))

    def test_column_order_bom_and_examples(self):
        self.expect(monitor(csv="\ufeff residual , step \r\n1,0\r\n"), "insufficient")
        folder = Path(__file__).parents[1] / "examples"
        for name, status in (("monitor.csv", "candidate"), ("monitor-drift.csv", "unsettled")):
            text = (folder / name).read_text(encoding="utf-8")
            self.expect(monitor(csv=text), status)
        transient = (folder / "monitor-transient.csv").read_text(encoding="utf-8")
        self.expect(monitor(csv=transient, mode="transient"), "transient")


if __name__ == "__main__":
    unittest.main()
