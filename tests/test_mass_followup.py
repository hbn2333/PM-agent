import unittest

from scripts import mass_followup as followup


class MassFollowupTests(unittest.TestCase):
    def test_pinned_kernel_only(self):
        with self.assertRaisesRegex(ValueError, "SHA"):
            followup.instrument(b"unreviewed kernel")
        if followup.previous.SOURCE.exists():
            code = followup.instrument(followup.previous.SOURCE.read_bytes())
            self.assertEqual(code.count(b"#if PM_PAIR"), 1)
            self.assertEqual(code.count(b"trace.csv"), 1)
            self.assertIn(b"pm_wall ?", code)
            self.assertEqual(code.count(followup.previous.OPEN), 0)
            self.assertEqual(code.count(followup.OPEN), 1)

    def test_same_continuum_ratios_and_window(self):
        for factor in (1, 20, 40):
            s = followup.scaling(factor)
            self.assertAlmostEqual(s["Dg"] / s["DN"], 5000)
            self.assertAlmostEqual(s["kdis"] / s["DN"], 200)
            self.assertAlmostEqual(s["kelec"] * 8 / s["DN"], 1)
            self.assertAlmostEqual(s["steps"] * s["DN"], 10001 * 0.0005)

    def test_negative_outgoing_gas_population_without_reaction(self):
        self.assertAlmostEqual(followup.predict_outgoing(1), 0.25 * (1/8 - (1 - 1/10.5)/2))
        self.assertLess(followup.predict_outgoing(1), 0)
        self.assertAlmostEqual(followup.predict_outgoing(20), 0.25/8)

    def test_finer_step_alone_can_invert_forward_population(self):
        self.assertAlmostEqual(followup.predict_forward(40, False), -1/96)
        self.assertAlmostEqual(followup.predict_forward(40, True), 1/48)
        self.assertAlmostEqual(followup.predict_outgoing(40, True), 5/48)

    def test_pure_gas_series_has_two_unit_boundaries_and_reflection_symmetry(self):
        self.assertAlmostEqual(followup.slab_value(0, 4), 1)
        self.assertAlmostEqual(followup.slab_value(12, 4), 1)
        self.assertAlmostEqual(followup.slab_value(1.5, 4), followup.slab_value(10.5, 4))
        self.assertLess(followup.slab_value(6, 4), followup.slab_value(0.5, 4))

    def test_robin_equation_does_not_clip_outgoing(self):
        for outgoing in (0.02, 0.0, -0.02):
            k = 0.0005 / 8
            cw, q = followup.link_robin(outgoing, k)
            self.assertAlmostEqual(q, k*cw, places=16)
            self.assertAlmostEqual(q, 2*outgoing - cw/4, places=16)
            self.assertEqual(q < 0, outgoing < 0)

    def test_legacy_residual_and_first_negative_link_checked(self):
        data = {"first_gout": 0.001, "first_wall": 0.01, "first_q": -0.0005}
        followup.check_negative(data)
        with self.assertRaises(ValueError):
            followup.check_negative({**data, "first_q": -1.0})

    def test_no_steady_state_inference_from_small_balance_residual(self):
        self.assertIsNone(followup.imbalance(0.0, 0.0))
        self.assertAlmostEqual(followup.imbalance(2e-5, 3e-6), 0.85)


if __name__ == "__main__":
    unittest.main()
