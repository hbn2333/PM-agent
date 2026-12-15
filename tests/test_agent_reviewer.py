"""Replay real copper screens and corrupt one item at a time."""
from copy import deepcopy
import json
from math import inf, nan, nextafter
from pathlib import Path
import unittest
from unittest.mock import patch

import copper
import design
from agent_core.reviewer import review_plate, suggest_fraction


class PlateReviewTests(unittest.TestCase):
    def setUp(self):
        project = Path(__file__).resolve().parents[1]
        self.spec = json.loads((project / "templates.json").read_text(encoding="utf-8"))[2]["spec"]
        self.targets = design.plan(self.spec)["storage_targets"]
        self.inputs = dict(area=50, thickness=50, fraction=.5, eps_a=.85, eps_b=.97,
                           k_a=15, k_b=5, density=800, latent=200, utilization=.8,
                           delta=8, source=" 演示假设 ")
        self.output = copper.evaluate(self.spec, self.inputs)

    def checked(self, **changes):
        inputs = self.inputs | changes
        result = copper.evaluate(self.spec, inputs)
        review = review_plate(self.targets, inputs, result)
        self.assertTrue(review["ok"], review["reason"])
        json.dumps(review, allow_nan=False)
        return review["metrics"]

    def reject(self, targets, inputs, output):
        review = review_plate(targets, inputs, output)
        self.assertFalse(review["ok"])
        self.assertTrue(review["reason"])
        self.assertEqual(review["metrics"], {})
        json.dumps(review, allow_nan=False)

    def test_independent_recalculation_and_replanning(self):
        original = deepcopy(self.output)
        with patch.object(copper, "evaluate", side_effect=AssertionError("oracle reused")):
            review = review_plate(self.targets, self.inputs, self.output)
        self.assertEqual(original, self.output)
        self.assertTrue(review["ok"])
        case = review["metrics"]
        self.assertTrue(case["candidate"])
        self.assertEqual(case["uniform"], [])
        self.assertAlmostEqual(case["min_utilization"], 80 / (2.5 * .91 * 800 * 200 / 3600))
        self.assertAlmostEqual(case["capacity_kwh"], 80.88888888888889)
        self.assertEqual(case["power_kw"], 60)
        self.assertEqual(case["fraction_range"], [.3, 7/12])
        low = self.checked(utilization=.79)
        self.assertFalse(low["candidate"])
        frac = suggest_fraction(low["fraction_range"], low["fraction"])
        self.assertEqual(frac, .4)
        self.assertTrue(self.checked(fraction=frac, utilization=.79)["candidate"])

    def test_exact_limits_swaps_and_infeasible_utilization(self):
        a = self.checked(eps_a=.9, eps_b=.9, k_a=6.25, k_b=6.25)
        self.assertEqual(a["fraction_range"], [0., 1.])
        self.assertEqual(a["uniform"], ["均匀 A", "均匀 B"])
        self.assertTrue(a["candidate"])
        b = self.checked(eps_a=.97, eps_b=.85, k_a=5, k_b=15)
        self.assertEqual(b["fraction_range"], [5/12, .7])
        c = self.checked(area=1)
        self.assertIsNone(c["fraction_range"])
        self.assertGreater(c["min_utilization"], 1.)
        self.assertFalse(c["candidate"])
        # Capacity permits f <= .3 and steady conduction needs f >= .3.
        d = self.checked(fraction=.3, eps_a=.83, eps_b=.93)
        self.assertEqual(d["fraction_range"], [.3, .3])
        self.assertTrue(d["candidate"])
        self.assertFalse(self.checked(fraction=nextafter(.3, 1.), eps_a=.83, eps_b=.93)["candidate"])

    def test_discharge_peak_and_no_double_counting(self):
        self.spec["periods"] = [dict(hours=5, supply=10, demand=0), dict(hours=1, supply=0, demand=40)]
        self.targets = design.plan(self.spec)["storage_targets"]
        self.assertEqual(self.checked()["uniform"], ["均匀 A", "均匀 B"])

    def test_individual_false_claims_fail_closed(self):
        for field, corrupt in [
                ("targets.charge_kw", 5), ("targets.peak_kw", 30), ("targets.capacity_kwh", 60),
                ("minimum_porosity", 90), ("minimum_conductivity", 0), ("fraction_range", [0, 1]),
                ("fraction_range", [.3, .35]), ("fraction_range", None), ("source", "冒用其他来源"),
                ("status", "feasible"), ("missing", ["k_b"]), ("cases.uniform_a.candidate", True),
                ("cases.uniform_b.power_kw", 40_000), ("cases.layered.candidate", 1),
                ("cases.layered.capacity_kwh", 900), ("cases.layered.porosity", 1.1),
                ("cases.layered.conductivity", 10), ("cases.layered.area_capacity", 3),
                ("cases.layered.area_power", 0), ("cases.layered.area_required", inf),
                ("cases.layered.fraction", nan), ("cases.layered.power_margin_kw", .01),
                ("cases.layered.capacity_margin_kwh", 0), ("cases.layered", {})]:
            with self.subTest(field=field, value=corrupt):
                result = deepcopy(self.output)
                node = result
                *path, key = field.split(".")
                for step in path:
                    node = node[step]
                node[key] = corrupt
                self.reject(self.targets, self.inputs, result)

    def test_reject_table_showing_different_units_or_results(self):
        result = deepcopy(self.output)
        result["table"]["headers"][2] = "导热 W"
        self.reject(self.targets, self.inputs, result)
        result = deepcopy(self.output)
        result["table"]["rows"][2][1] = "80888.9"
        self.reject(self.targets, self.inputs, result)

    def test_reject_missing_invalid_inputs_and_unrelated_station(self):
        for item in [None, {}, self.inputs | {"k_a": False}, self.inputs | {"area": 10**500},
                     self.inputs | {"latent": 200000}, self.inputs | {"thickness": .05},
                     self.inputs | {"utilization": 1.001}, self.inputs | {"density": nan},
                     self.inputs | {"eps_b": 1.1}, self.inputs | {"source": ""}]:
            self.reject(self.targets, item, self.output)
        for update in [dict(missing_kwh=1), dict(capacity_kwh=81), dict(charge_kw=51),
                       dict(discharge_kw=31), dict(charge_kw=inf)]:
            self.reject(self.targets | update, self.inputs, self.output)
        for output in [None, {}, [], {k: v for k, v in self.output.items() if k != "fraction_range"}]:
            self.reject(self.targets, self.inputs, output)


class SuggestionTests(unittest.TestCase):
    def test_narrow_ranges_avoid_rounding_outside_or_repeating(self):
        for bounds in [(.301, .303), (.399999999, .40000001), (.994, 1.), (0, 1e-14)]:
            choice = suggest_fraction(bounds, .5)
            self.assertLess(bounds[0], choice)
            self.assertLess(choice, bounds[1])
        self.assertEqual(suggest_fraction([.3, .3], .5), .3)
        self.assertIsNone(suggest_fraction([.3, .3], .3))
        self.assertNotEqual(suggest_fraction([.2, .8], .5), .5)

    def test_invalid_or_uniform_only_has_no_layered_trial(self):
        for bounds in [None, "ab", [0], [1., 1.], [0., 0.], [.7, .69], [True, 1.],
                       [nan, .9], [0., inf], [-.1, .2], [0, 1.1], [0., 10**500]]:
            self.assertIsNone(suggest_fraction(bounds, .5))
