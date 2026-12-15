import math
from pathlib import Path
import time
import unittest
from unittest.mock import patch

from plugin_host import plugin_directory
from scripts import verify_robin as slab


class RobinSlabTests(unittest.TestCase):
    def test_extracted_solver_is_pinned(self):
        with self.assertRaisesRegex(ValueError, "SHA"):
            slab.kernel(b"unreviewed")
        if slab.previous.SOURCE.exists():
            source = slab.kernel(slab.previous.SOURCE.read_bytes())
            self.assertIn("Mg[l]=mg[l]-s[l]", source)
            self.assertIn("double Cf = max(C, 0.0);", source)
            self.assertIn("outgoing - Cw / 4.0", source)
            self.assertNotIn("/*EXTRACT_", source)

    def test_steady_resistances_add_in_series(self):
        for da in (0.25, 1, 4):
            self.assertEqual(slab.steady(0, da), 1)
            self.assertAlmostEqual(slab.steady(1, da), 1/(1+da))
            self.assertAlmostEqual(da * slab.steady(1, da), 1/(1+1/da))
            self.assertAlmostEqual(slab.steady(0.5, da), (1+slab.steady(1, da))/2)

    def test_transient_reference_satisfies_independent_boundary_and_pde(self):
        for da in (1, 4):
            c = lambda x, t: slab.transient(x, t, da)
            t = 0.125
            h = 1e-4
            self.assertAlmostEqual(c(0, t), 1)
            self.assertLess(c(1, t), slab.steady(1, da))
            self.assertAlmostEqual(c(1, 8), slab.steady(1, da), places=12)
            dy = (3*c(1, t) - 4*c(1-h, t) + c(1-2*h, t))/(2*h)
            self.assertAlmostEqual(-dy, da*c(1, t), places=7)
            dt = (c(0.5, t+h) - c(0.5, t-h))/(2*h)
            dyy = (c(0.5+h, t)-2*c(0.5, t)+c(0.5-h, t))/h**2
            self.assertAlmostEqual(dt, dyy, places=6)

    def test_analytic_mode_roots_and_decay(self):
        for index, mu in enumerate(slab.roots(1)):
            self.assertGreater(mu, (index+0.5)*math.pi)
            self.assertLess(mu, (index+1)*math.pi)
            self.assertAlmostEqual(mu*math.cos(mu)+math.sin(mu), 0, places=11)
        self.assertAlmostEqual(slab.roots(1)[0], 2.028757838110434)

    def test_temporal_scaling_preserves_da_and_fourier_time(self):
        for n, d in ((8, 0.0005), (16, 0.0005), (8, 0.00025)):
            params = slab.scale(n, d, 1.0)
            self.assertAlmostEqual(params["k"] * n / d, 1)
            self.assertEqual([step*d/n**2 for step in params["steps"]], list(slab.TIMES))

    def test_negative_faces_and_balance_are_independent_of_final_steady_check(self):
        good = dict(profile_error=1e-9, wall_relative=1e-9, flux_relative=1e-9,
                    final_gap=1e-9, rate=1e-9, peak_residual=1e-14, negative_c=0,
                    negative_q=0, negative_wall=0, overshoot=0)
        self.assertTrue(slab.steady_check(good))
        self.assertTrue(slab.nonnegative_check(good))
        for key in ("profile_error", "wall_relative", "flux_relative", "final_gap", "rate", "peak_residual"):
            self.assertFalse(slab.steady_check({**good, key: 1e-3}))
        for key in ("negative_c", "negative_q", "negative_wall", "overshoot"):
            data = {**good, key: 1}
            self.assertTrue(slab.steady_check(data))
            self.assertFalse(slab.nonnegative_check(data))

    def test_paired_grid_sequences_hold_da_and_diffusivity_at_two_reactivities(self):
        for da in (1, 4):
            for link in (False, True):
                layers = [n for _, n, d, a, paired, robin in slab.CASES
                          if a == da and d == 0.0005 and paired and robin == link]
                self.assertEqual(layers, [8, 16, 32])

    @unittest.skipUnless(slab.previous.SOURCE.is_file() and slab.CXX.is_file(),
                         "需要本机已登记的源文件与 MinGW")
    def test_real_four_way_control_and_analytic_slab(self):
        slab.ROOT.mkdir(exist_ok=True, parents=True)
        with plugin_directory(slab.ROOT) as out, patch.object(slab, "CASES", slab.CASES[:4]):
            result = {"cases": {}}
            slab.execute(Path(out), result, time.monotonic()+25)
            cases = result["cases"]
            self.assertEqual(len(cases), 4)
            self.assertTrue(all(d["steady_ok"] for d in cases.values()))
            self.assertLess(cases["original"]["minimum"], -0.1)
            self.assertGreater(cases["wall_only"]["negative_c"], 0)
            self.assertEqual(cases["even_only"]["negative_c"], 0)
            self.assertGreater(cases["even_only"]["negative_q"], 0)
            joint = cases["link"]
            self.assertTrue(joint["range_ok"])
            self.assertAlmostEqual(joint["wall"], 0.5, places=8)
            self.assertAlmostEqual(joint["flux"], 0.5, places=8)
            self.assertLess(joint["peak_robin_error"], 1e-10)
            self.assertLess(joint["early"]["flux_relative"], 0.03)
            self.assertGreater(joint["early"]["flux_relative"], 0.02)
            self.assertLess(joint["early"]["profile_error"], 0.003)


if __name__ == "__main__":
    unittest.main()
