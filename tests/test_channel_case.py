"""Contract checks for the local channel adapter. No real compiler needed here."""
import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from diagnostics import diagnose
from scripts import channel_case as channel


class ChannelCaseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.runner = channel.ChannelRunner(self.root)

    def test_reject_outside_fixed_matrix_before_touching_files(self):
        invalid = [(12.0, "sync", 2), (96, "sync", 2), (12, "../sync", 2),
                   (12, [], 2), (12, "sync", 2.0), (12, "sync", True),
                   (12, "sync", 3), (12, "sync", 0), (12, "sync", 24)]
        for args in invalid:
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.runner.run(*args)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_analytic_output_preserves_units_first_step_and_last_window(self):
        # H=12 has 5 x 12 fluid nodes. The first-step mass defect is
        # independent of the later velocity-change calculation.
        for n, density, scale in [(1, 0.97, 0.01), (250, 1, 0.8), (500, 1, 1)]:
            rows = []
            for j in range(14):
                y = j - 0.5
                speed = scale * 0.0002 * y * (12 - y) / 0.4
                row = "0 1 1" if j in (0, 13) else f"{speed} {density} 0"
                rows.extend([row] * 5)
            (self.root / f"step{n}.dat").write_text("\n".join(rows), encoding="ascii")
        cfg = channel.settings(12, "original", 2)
        result = channel.collect(self.root, cfg)
        self.assertAlmostEqual(result["first_loss"], 0.03)
        self.assertAlmostEqual(result["predicted_loss"], 24 / (36 * 60))
        self.assertAlmostEqual(result["drift"], 0.20)
        self.assertAlmostEqual(result["mass_loss"], 0)
        self.assertAlmostEqual(result["error"], 0)
        self.assertFalse(result["accepted"])
        self.assertTrue(result["findings"])
        text = (self.root / "monitor.csv").read_text(encoding="utf-8")
        rows = list(csv.DictReader(text.splitlines()))
        self.assertEqual([r["step"] for r in rows], ["250", "500"])
        self.assertAlmostEqual(float(rows[-1]["quantity"]), 0.012041666666666667)
        self.assertAlmostEqual(float(rows[-1]["residual"]), 0.2)
        self.assertAlmostEqual(float(rows[0]["residual"]), 1.0)
        review = diagnose(dict(csv=text, mode="steady", rtol=1e-4, balance_tol=1e-3))
        self.assertEqual(review["status"], "insufficient")

    def test_interval_and_units_match_reference_across_all_run_sizes(self):
        for h in (12, 24, 48):
            for w in (2, 4, 6, 12):
                cfg = channel.settings(h, "sync", w)
                self.assertAlmostEqual(cfg["force"] * h**3 / (8 * cfg["viscosity"]**2), 1.08)
                self.assertEqual(cfg["interval"], 1000 * h**2 // 24**2)
                self.assertEqual(cfg["steps"], w * cfg["interval"])
                self.assertIn("quantity", cfg["columns"])
                self.assertIn("residual", cfg["columns"])

    def test_copy_hash_failure_retains_failed_summary(self):
        with patch.object(channel.flow.base, "prepare_source", side_effect=ValueError("哈希不匹配")):
            with self.assertRaisesRegex(RuntimeError, "哈希不匹配"):
                self.runner.run(24, "sync", 4)
        path, = self.root.rglob("summary.json")
        summary = json.loads(path.read_text(encoding="utf-8"))
        self.assertFalse(summary["ok"])
        self.assertIn("哈希不匹配", summary["detail"])
        self.assertEqual(json.loads(path.with_name("config.json").read_text(encoding="utf-8"))["steps"], 4000)

    def test_missing_field_does_not_leave_success_or_hide_failure_stage(self):
        def stub(folder, command, logfile, timeout):
            if logfile == "build.log":
                (folder / "channel.exe").write_bytes(b"compiler fixture")

        with patch.object(channel, "solver_source", return_value="// isolated test"), \
                patch.object(channel.flow, "execute", side_effect=stub):
            with self.assertRaisesRegex(RuntimeError, "step1.dat"):
                self.runner.run(24, "sync", 6)
        summary, = self.root.rglob("summary.json")
        data = json.loads(summary.read_text(encoding="utf-8"))
        self.assertEqual(data["stage"], "流场验证")
        self.assertFalse(data["ok"])
        self.assertFalse(data["accepted"])

    def test_grid_cached_while_modes_and_windows_keep_distinct_files(self):
        calls = []

        def simulate_process(folder, command, logfile, timeout):
            calls.append((logfile, command[1:]))
            if logfile == "build.log":
                (folder / "channel.exe").write_bytes(b"compiler fixture")
            else:
                mode, windows = command[1:]
                cfg = json.loads((folder / "config.json").read_text(encoding="utf-8"))
                self.assertEqual((mode, int(windows)), (cfg["mode"], cfg["windows"]))
                # Unit lattice density and fixed nonzero velocity for all fluid nodes.
                for n in [1, *range(cfg["interval"], cfg["steps"] + 1, cfg["interval"])]:
                    data = (["0 1 1"] * cfg["nx"] + ["0.01 1 0"] * (cfg["nx"] * cfg["height"])
                            + ["0 1 1"] * cfg["nx"])
                    (folder / f"step{n}.dat").write_text("\n".join(data), encoding="ascii")

        with patch.object(channel, "solver_source", return_value="// isolated test"), \
                patch.object(channel.flow, "execute", side_effect=simulate_process):
            results = [self.runner.run(*args) for args in (
                (12, "original", 2), (12, "sync", 4), (12, "sync", 4), (24, "sync", 12))]
        self.assertEqual(sum(log == "build.log" for log, _ in calls), 2)
        self.assertEqual(len({r["case_dir"] for r in results}), 4)
        for r in results:
            path = self.root / r["case_dir"] / "summary.json"
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), r)
            self.assertTrue((self.root / r["monitor_csv"]).is_file())
            self.assertTrue(r["ok"])
            self.assertFalse(r["accepted"])
            self.assertEqual(len(r["history"]), r["windows"] + 1)
