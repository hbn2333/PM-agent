"""Analytical and symmetry regressions for the new, periodic D3Q19 kernel."""
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from scripts.pore_engine import PoreEngine


class PoreEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root = Path(cls.tmp.name)
        cls.engine = PoreEngine(cls.root)

    def setUp(self):
        self.plates = np.zeros((3, 10, 6), dtype=np.uint8)
        self.plates[:, (0, -1), :] = 1

    def test_half_grid_velocity_profile_and_full_volume_mean(self):
        result = self.engine.run(self.plates, "x", 1e-6, 1500, 50)
        self.assertTrue(result["converged"])
        self.assertLess(result["steps"], 1500)
        self.assertGreaterEqual(len(result["history"]), 2)
        self.assertTrue(all(r["drift"] < 1e-6 for r in result["history"][-2:]))
        # Fluid channel height 8. Measured from the halfway wall, the first
        # and last centres are at 0.5 and 7.5. The two solid planes count in U.
        y = np.arange(8) + 0.5
        expected = 1e-6 * y * (8 - y) / (2 * 0.2)
        self.assertAlmostEqual(result["mean_velocity"] / (expected.sum() / 10), 1, places=5)
        self.assertLess(result["mass_error"], 1e-10)
        self.assertLess(result["density_error"], 1e-7)
        self.assertLess(result["flux_spread"], 1e-7)
        case = self.root / result["case_dir"]
        field = np.load(case / "velocity.npy", allow_pickle=False)
        self.assertEqual(field.shape, (*self.plates.shape, 3))
        np.testing.assert_allclose(field[1, 1:-1, 2, 0], expected, rtol=2e-6)
        np.testing.assert_allclose(field[..., 1:], 0, atol=1e-12)
        np.testing.assert_equal(field[self.plates == 1], 0)
        self.assertEqual(json.loads((case / "summary.json").read_text(encoding="utf-8")), result)
        self.assertTrue((case / "config.json").is_file())
        self.assertTrue((case / "monitor.csv").is_file())

    def test_rotation_reversal_and_signed_response(self):
        ref = self.engine.run(self.plates, "x", 1e-6, 1000, 50)
        rot = self.engine.run(self.plates.swapaxes(1, 2), "y", 1e-6, 1000, 50)
        neg = self.engine.run(self.plates.swapaxes(0, 2), "z", -2e-6, 1000, 50)
        self.assertAlmostEqual(rot["mean_velocity"] / ref["mean_velocity"], 1, places=5)
        self.assertAlmostEqual(neg["mean_velocity"] / ref["mean_velocity"], -2, places=5)
        self.assertLess(neg["flux_max"], 0)
        self.assertNotEqual(ref["case_dir"], rot["case_dir"])

    def test_isolated_voxel_is_not_evidence_of_through_flow(self):
        closed = np.ones((4, 5, 6), dtype=np.uint8)
        closed[1, 2, 3] = 0
        result = self.engine.run(closed, "x", 1e-6, 80, 20)
        self.assertLess(abs(result["mean_velocity"]), 1e-14)
        self.assertIsNone(result["flux_spread"])
        self.assertFalse(result["converged"])
        json.dumps(result, allow_nan=False)

    def test_solid_partition_blocks_periodic_through_flow(self):
        mask = np.zeros((8, 8, 8), dtype=np.uint8)
        mask[:, :, 0] = 1
        result = self.engine.run(mask, "x", 1e-6, 1500, 100)
        self.assertLess(abs(result["mean_velocity"]), 1e-14)
        self.assertFalse(result["converged"])
        self.assertIsNone(result["flux_spread"])
        self.assertGreater(result["density_error"], 1e-6)

    def test_fully_3d_rotation_and_restart_with_one_build(self):
        mask = (np.random.default_rng(53).random((14, 15, 16)) < .2).astype(np.uint8)
        original = self.engine.run(mask, "x", 1e-6, 400, 100)
        rotated = self.engine.run(mask.transpose(2, 0, 1), "z", 1e-6, 400, 100)
        restart = self.engine.run(mask, "x", 1e-6, 400, 100)
        self.assertEqual(original["build_dir"], restart["build_dir"])
        self.assertNotEqual(original["case_dir"], restart["case_dir"])
        self.assertEqual(original["history"], restart["history"])

        def velocity(result):
            return np.load(self.root / result["case_dir"] / "velocity.npy", allow_pickle=False)

        field = velocity(original)
        expected = field.transpose(2, 0, 1, 3)[..., [1, 2, 0]]
        np.testing.assert_allclose(velocity(rotated), expected, atol=1e-13)
        self.assertAlmostEqual(original["mean_velocity"], field[..., 0].mean(), places=15)
        screens = field[..., 0].mean(axis=(0, 1))
        self.assertAlmostEqual(original["flux_min"], screens.min(), places=15)
        self.assertAlmostEqual(original["flux_max"], screens.max(), places=15)

    def test_open_periodic_domain_accelerates_and_saves_partial_window(self):
        empty = np.zeros((3, 4, 5), dtype=np.uint8)
        result = self.engine.run(empty, "z", -1e-6, 43, 20)
        self.assertEqual([s["step"] for s in result["history"]], [20, 40, 43])
        self.assertAlmostEqual(result["mean_velocity"], -43e-6, places=12)
        self.assertFalse(result["converged"])

    def test_invalid_requests_rejected(self):
        for mask in [None, np.ones((1, 1, 1), dtype=np.uint8), self.plates[1],
                     self.plates.astype(float), self.plates * 2, np.zeros((49, 1, 1), np.uint8)]:
            with self.subTest(shape=getattr(mask, "shape", None)), self.assertRaises(ValueError):
                self.engine.run(mask, "x", 1e-6, 10, 5)
        for args in [("t", 1e-6, 10, 1), ("x", float("nan"), 10, 1),
                     ("x", 0, 10, 1), ("x", 1e-3, 10, 1), ("y", 1e-6, 0, 1),
                     ("x", 1e-6, 100, 101), ("x", 1e-6, 100, False), ("x", 1e-6, 30000, 10)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.engine.run(self.plates, *args)
