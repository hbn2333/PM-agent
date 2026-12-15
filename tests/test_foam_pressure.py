"""Hand-calculated hydraulic screens, independent of the plugin equations."""
import tempfile
import unittest

from plugin_host import Host


class FoamPressureTests(unittest.TestCase):
    def setUp(self):
        state = tempfile.TemporaryDirectory()
        self.addCleanup(state.cleanup)
        self.host = Host(state=state.name)
        plugins, _ = self.host.discover()
        self.assertTrue(plugins.get("foam-pressure", {}).get("enabled"),
                        "foam-pressure must be registered and trusted as shipped")
        self.inputs = dict(flow=6, area=20, mu=2, l1=6, l2=4, k1=2e-10,
                           k2=1e-10, extra=3, pump=22, other=12)

    def screen(self, **changes):
        report = self.host.execute("foam-pressure", self.inputs | changes)
        self.assertEqual(report["status"], "estimate")
        self.assertEqual(set(report["values"]), {"speed", "dp1", "dp2", "plate", "margin", "keq"})
        return report["values"]

    def test_hand_balance_at_pump_limit(self):
        # 6 L/min through 20 cm² gives 0.05 m/s using the full section.
        # Pressure gradients of 0.5 and 1 MPa/m over 6 and 4 mm cost 3 and
        # 4 kPa. Adding 3 kPa for fittings uses the entire 10 kPa budget.
        v = self.screen()
        for key, expected in dict(speed=0.05, dp1=3, dp2=4, plate=10, margin=0).items():
            self.assertAlmostEqual(v[key], expected, places=10, msg=key)
        # Compare scaled permeabilities so an erroneous zero cannot pass.
        self.assertAlmostEqual(v["keq"] * 1e12, 142.85714285714286, places=8)

    def test_identical_material_is_independent_of_split_and_fittings(self):
        for l1, l2, extra in [(6, 4, 0), (1, 9, 5)]:
            with self.subTest(l1=l1, extra=extra):
                v = self.screen(l1=l1, l2=l2, k2=2e-10, extra=extra)
                self.assertAlmostEqual(v["keq"] * 1e12, 200)
                self.assertAlmostEqual(v["plate"], 5 + extra)

    def test_reversing_complete_layers_swaps_only_their_drops(self):
        forward = self.screen()
        reverse = self.screen(l1=4, l2=6, k1=1e-10, k2=2e-10)
        self.assertAlmostEqual(reverse["dp1"], forward["dp2"])
        self.assertAlmostEqual(reverse["dp2"], forward["dp1"])
        for key in ("plate", "margin", "speed"):
            self.assertAlmostEqual(reverse[key], forward[key])
        self.assertAlmostEqual(reverse["keq"] / forward["keq"], 1)

    def test_doubled_flow_doubles_darcy_drops_and_retains_negative_margin(self):
        v = self.screen(flow=12)
        self.assertAlmostEqual(v["speed"], 0.1)
        self.assertAlmostEqual(v["dp1"], 6)
        self.assertAlmostEqual(v["dp2"], 8)
        self.assertAlmostEqual(v["plate"], 17)
        self.assertAlmostEqual(v["margin"], -7)
        self.assertAlmostEqual(self.screen(pump=0, other=0, extra=0)["margin"], -7)

    def test_missing_unknown_or_out_of_range_inputs(self):
        for field in self.inputs:
            partial = self.inputs.copy()
            del partial[field]
            with self.subTest(missing=field), self.assertRaises(ValueError):
                self.host.execute("foam-pressure", partial)
            invalid = -1 if field in ("pump", "other", "extra") else 0
            with self.subTest(boundary=field), self.assertRaises(ValueError):
                self.screen(**{field: invalid})
        for bad in [dict(flow=True), dict(mu=float("inf")), dict(k1=-1e-9),
                    dict(area=float("nan")), dict(l1="6"), dict(porosity=0.8)]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.screen(**bad)
