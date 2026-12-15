from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import verify_mass as mass


class MassReports(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.sources = {
            "mpi": self.root / "src/LBM_csr.cpp",
            "trt": self.root / "src/oxygen_lbm.cpp",
            "film": self.root / "strong_lbm/oxygen_lbm.cpp",
        }
        for role, path in self.sources.items():
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(role.encode())
        self.digests = {role: hashlib.sha256(path.read_bytes()).hexdigest()
                        for role, path in self.sources.items()}
        self.expected = {path: self.digests[role] for role, path in self.sources.items()}

    def invoke(self, negatives):
        # Only exercise packaging here. Each real solver has its own validation.
        output = self.root / "output"
        with patch.object(mass, "ROOT", output), patch.object(mass, "SOURCES", self.expected), \
                patch.object(mass, "verify_dry", return_value=[{"relative_error": 1e-8}]), \
                patch.object(mass, "verify_film", return_value=[{"relative_error": 2e-9}]), \
                patch.object(mass, "verify_mpi", return_value={
                    "four_phase": {10: {"negative_count": negatives}}}), redirect_stdout(io.StringIO()):
            code = mass.main()
        raw = (output / "summary.json").read_bytes()
        report = json.loads(raw)
        self.assertRegex(report["run_id"], r"^[0-9a-f]{32}$")
        version = output / report["run_id"] / "summary.json"
        self.assertEqual(raw, version.read_bytes())
        self.assertEqual(code, 0 if report["ok"] else 1)
        return report, version

    def test_repeated_checks_preserve_history_and_separate_warnings(self):
        initial, version = self.invoke(16)
        self.assertTrue(initial["ok"])
        self.assertEqual(initial["source_sha256"], self.digests)
        self.assertEqual(len(initial["warnings"]), 1)
        self.assertIn("四相第 10 步", initial["warnings"][0])
        self.assertIn("16", initial["warnings"][0])
        self.assertEqual(initial["mpi"]["four_phase"]["10"]["negative_count"], 16)
        second, _ = self.invoke(0)
        self.assertTrue(second["ok"])
        self.assertEqual(second["warnings"], [])
        self.assertNotEqual(initial["run_id"], second["run_id"])
        self.assertEqual(json.loads(version.read_bytes()), initial)

    def test_failed_check_records_observed_hash_and_keeps_earlier_summary(self):
        previous, version = self.invoke(16)
        self.sources["trt"].write_bytes(b"changed")
        failed, _ = self.invoke(0)
        self.assertFalse(failed["ok"])
        self.assertEqual(failed["warnings"], [])
        self.assertEqual(failed["source_sha256"]["trt"], hashlib.sha256(b"changed").hexdigest())
        self.assertNotIn("mpi", failed)
        self.assertEqual(json.loads(version.read_bytes()), previous)
