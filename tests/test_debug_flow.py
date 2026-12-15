"""Analytical checks for the fixed Poiseuille boundary experiment."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import debug_flow as flow


def profile(cfg, rho=1.0, factor=1.0):
    h = cfg["height"]
    rows = []
    for j in range(h + 2):
        if j in (0, h + 1):
            line = "0 1 1"
        else:
            y = j - 0.5
            u = factor * y * (h - y) * cfg["force"] / 0.4
            line = f"{u} {rho} 0"
        rows.extend([line] * cfg["nx"])
    return rows


class FlowDebugTests(unittest.TestCase):
    def test_same_reynolds_aspect_ratio_and_dimensionless_times(self):
        self.assertEqual(flow.HEIGHTS, (12, 24, 48))
        for h in flow.HEIGHTS:
            cfg = flow.config(h)
            self.assertAlmostEqual(cfg["force"] * h**3 / (8 * 0.2**2), 1.08)
            self.assertAlmostEqual(cfg["nx"] / h, 10 / 24)
            self.assertAlmostEqual(cfg["steps"] / h**2, 6000 / 24**2)
            self.assertAlmostEqual(cfg["interval"] / h**2, 1000 / 24**2)
            self.assertEqual(cfg["steps"] % cfg["interval"], 0)
        with self.assertRaises(ValueError):
            flow.config(9600)

    def test_first_step_missing_links_predicted_from_walls(self):
        self.assertAlmostEqual(flow.predicted_loss(flow.config(24)), 44 / (36 * 240))

    def test_steady_but_biased_flow_is_not_accepted(self):
        cfg = flow.config(12)
        good = flow.measure(profile(cfg), cfg)
        self.assertLess(good["error"], 1e-12)
        self.assertAlmostEqual(good["density_error"], 0.0)
        wrong = flow.measure(profile(cfg, rho=0.99), cfg)
        self.assertAlmostEqual(wrong["density_error"], 0.01)
        self.assertAlmostEqual(wrong["mass_loss"], 0.01)
        self.assertTrue(flow.accept(good, 1e-8))
        self.assertFalse(flow.accept(wrong, 1e-8))
        self.assertFalse(flow.accept(good, 1e-3))
        self.assertFalse(flow.accept(flow.measure(profile(cfg, factor=0.96), cfg), 1e-9))

    def test_incomplete_and_nonfinite_outputs_are_not_diagnostics(self):
        cfg = flow.config(12)
        case = profile(cfg)
        for bad in [case[1:], ["0 1 0"] + case[1:], profile(cfg, rho=float("nan")),
                    profile(cfg, factor=float("inf")), profile(cfg, rho=0)]:
            with self.subTest(), self.assertRaises(ValueError):
                flow.measure(bad, cfg)

    def test_physical_verdict_is_independent_of_diagnostic_completion(self):
        def negative_control(_folder, cfg, mode):
            loss = flow.predicted_loss(cfg) if mode == "original" else 0
            return dict(mode=mode, **cfg, predicted_loss=loss, first_loss=loss - 4.4e-16,
                        density_error=0.02, mass_loss=loss, drift=1e-8,
                        error=0.1 / cfg["height"]**2, accepted=False)

        with tempfile.TemporaryDirectory() as tmp, patch.object(flow, "OUTPUT", Path(tmp)), \
                patch.object(flow.base, "prepare_source", return_value=""), \
                patch.object(flow, "variant", return_value=""), \
                patch.object(flow, "execute"), patch.object(flow, "experiment", negative_control):
            result = flow.run()
        self.assertTrue(result["ok"])
        self.assertEqual(len(result["table"]["rows"]), 6)
        self.assertTrue(all(row[-1] == "未通过" for row in result["table"]["rows"]))
        self.assertNotIn("-0.00000%", str(result["findings"]))
        self.assertNotIn("仅在当前平行板算例保留", result["next"])

    def test_failed_run_replaces_stale_success_and_keeps_required_fields(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(flow, "OUTPUT", Path(tmp)):
            summary = Path(tmp) / "summary.json"
            summary.write_text('{"ok":true}', encoding="utf-8")
            with patch.object(flow.base, "prepare_source", side_effect=ValueError("源码不匹配")):
                result = flow.run()
            self.assertFalse(result["ok"])
            self.assertIn("源码不匹配", result["detail"])
            self.assertEqual(json.loads(summary.read_text(encoding="utf-8")), result)
            self.assertEqual((Path(tmp) / result["run_id"] / "summary.json").read_bytes(),
                             summary.read_bytes())
            self.assertIn("findings", result)
            self.assertIn("next", result)
            self.assertIn("headers", result["table"])
            self.assertEqual(result["table"]["rows"], [])
