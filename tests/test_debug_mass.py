import unittest
from pathlib import Path

from scripts import debug_mass as diag


class MassDiagnosticTests(unittest.TestCase):
    def test_hash_guard_rejects_any_other_kernel(self):
        with self.assertRaisesRegex(ValueError, "SHA"):
            diag.instrument(b"unknown C++ program")

    def test_one_incoming_population_has_negative_original_coefficient(self):
        # C=a, g(+y)=a, all other g=0. D_N=0.0005 remains fixed.
        odd = 1 / 0.502
        self.assertAlmostEqual(diag.coefficient(1), 1 / 8 + (1 - odd) / 2)
        self.assertLess(diag.coefficient(1), 0)
        self.assertAlmostEqual(diag.coefficient(2 - odd), (2 - odd) / 8)
        self.assertGreater(diag.coefficient(2 - odd), 0)

    def test_identical_geometry_with_periodic_halo(self):
        data = diag.geometry()
        self.assertEqual(len(data), 10 * 14 * 3)
        at = lambda i, j, k: data[(i * 14 + j) * 3 + k]
        self.assertEqual([at(1, j, 1) for j in range(1, 13)], [0]*3+[1]*5+[0]*4)
        self.assertEqual(at(4, 6, 1), 3)
        self.assertEqual(at(5, 6, 1), 2)
        self.assertTrue(all(at(4, 6, k) == 3 for k in range(3)))

    def test_red_flags_do_not_disappear_when_last_frame_is_clean(self):
        rows = [{"step": n, "minimum": -0.2 if n == 1 else 0, "maximum": 1.2 if n == 1 else 1,
                 "neg": 2 if n == 1 else 0, "neg_pore": 0, "neg_ion": 2 if n == 1 else 0,
                 "mass_residual": 1e-14, "negative_pt": 0, "net_pt": 0, "influx": 0}
                for n in range(11)]
        metrics = diag.summarize(rows)
        self.assertEqual(metrics["first_negative"], 1)
        self.assertEqual(metrics["neg10"], 0)
        self.assertEqual(metrics["min"], -0.2)
        self.assertEqual(metrics["max"], 1.2)
        self.assertEqual(metrics["peak_negative"], 2)
        self.assertEqual(metrics["negative_frames"], 1)
        self.assertEqual(metrics["last_negative"], 1)
        self.assertEqual(metrics["overshoot_frames"], 1)
        self.assertEqual(metrics["negative_ion_frames"], 1)
        self.assertEqual(metrics["negative_pore_frames"], 0)

    def test_negative_face_does_not_necessarily_mean_negative_net_flux(self):
        rows = [{"step": n, "minimum": 0, "maximum": 1, "neg": 0,
                 "neg_pore": 0, "neg_ion": 0, "mass_residual": 0,
                 "negative_pt": int(n < 2), "net_pt": -1 if n == 0 else 1, "influx": 2}
                for n in range(11)]
        metrics = diag.summarize(rows)
        self.assertEqual(metrics["negative_pt_frames"], 2)
        self.assertEqual(metrics["negative_total_pt_frames"], 1)
        self.assertEqual(metrics["final_imbalance"], 0.5)

    def test_instrumentation_contract_on_reviewed_local_source(self):
        if not Path(diag.SOURCE).exists():
            self.skipTest("仅在已登记传质工程的主机核验插桩位置")
        src = diag.SOURCE.read_bytes()
        modified = diag.instrument(src)
        self.assertEqual(modified.count(b"#if PM_PAIR"), 1)
        self.assertEqual(modified.count(b"trace.csv"), 1)
        self.assertEqual(modified.count(b"max(C["), src.count(b"max(C["))
        self.assertEqual(modified.count(b"gpost[i][j][k][3]=Mg[0]"), 1)
