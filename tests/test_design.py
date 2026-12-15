"""Regression cases for supply-led thermal design decisions."""

import json
import unittest

from design import plan


def storage(*net, **changes):
    periods = [{"hours": h, "supply": max(p, 0), "demand": max(-p, 0)}
               for h, p in net] or [
        {"hours": 3, "supply": 120, "demand": 80},
        {"hours": 2, "supply": 40, "demand": 80},
    ]
    return {"kind": "storage", "periods": periods, "efficiency": 0.8,
            "limit": 40, "capacity": 80, "evidence": "tested", **changes}


def cooling(**changes):
    return {"kind": "cooling", "load": 2, "flow": 10, "pump": 50, "other": 32,
            "max_temp": 65, "inlet": 25, "evidence": "tested", "candidates": [
                {"name": "现有冷板", "resistance": 0.018, "drop": 22},
                {"name": "分层泡沫铜", "resistance": 0.019, "drop": 15},
            ], **changes}


def metrics(result):
    return {item["name"]: item["value"] for item in result["requirements"]}


class DesignTest(unittest.TestCase):
    def test_web_result_contract(self):
        for spec in [storage(), cooling(), storage(evidence="none"), cooling(evidence="layers")]:
            result = plan(spec)
            json.dumps(result, allow_nan=False)
            for key in ["title", "summary", "strategy", "next"]:
                self.assertIsInstance(result[key], str)
                self.assertTrue(result[key])
            for key in ["components", "checks"]:
                self.assertTrue(result[key])
                self.assertTrue(all(isinstance(s, str) for s in result[key]))
            self.assertTrue(metrics(result))
            self.assertTrue(result["steps"])
            for step in result["steps"]:
                self.assertIn(step["state"], ("ok", "warn", "skip"))
                self.assertTrue(step["name"] and step["detail"])
            for row in result["table"]["rows"]:
                self.assertEqual(len(row), len(result["table"]["headers"]))

    def test_storage_charges_only_needed_heat_and_counts_loss_once(self):
        result = plan(storage())
        self.assertEqual(result["status"], "feasible")
        self.assertEqual(metrics(result)["所需可用容量"], "80 kWh")
        self.assertEqual(result["table"]["rows"], [
            [1, 3, 40, 100, 0, 80, 20, 0],
            [2, 2, -40, 0, 80, 0, 0, 0],
        ])
        self.assertIn("复用", result["summary"])
        self.assertIn("2.5 h", str(result))
        self.assertIn("skip", str(result["steps"]))

    def test_storage_does_not_borrow_from_future(self):
        result = plan(storage((1, -20), (2, 40)))
        self.assertEqual(result["status"], "infeasible")
        first, last = result["table"]["rows"]
        self.assertEqual(first[-1], 20)
        self.assertEqual(last[3], 0)
        self.assertIn("20 kWh", result["summary"])

    def test_capacity_is_peak_inventory_not_cumulative_deficit(self):
        result = plan(storage((2, 40), (1, -40), (0.5, 40), (1, -40), (3, 40)))
        self.assertEqual(metrics(result)["所需可用容量"], "64 kWh")
        self.assertEqual([r[5] for r in result["table"]["rows"]], [64, 24, 40, 0, 0])
        self.assertEqual(result["status"], "feasible")

    def test_shortage_respects_capacity_and_both_power_limits(self):
        for spec, missing in [(storage(capacity=50), 30),
                              (storage((1, 100), (2, -40)), 48),
                              (storage((4, 40), (1, -80)), 40)]:
            with self.subTest(spec=spec):
                result = plan(spec)
                self.assertEqual(result["status"], "infeasible")
                self.assertEqual(result["table"]["rows"][-1][-1], missing)
                self.assertEqual(result["table"]["rows"][-1][5], 0)

    def test_storage_needs_no_module_if_supply_already_suffices(self):
        result = plan(storage((1, 0), (2, 3), evidence="none"))
        self.assertEqual(result["status"], "feasible")
        self.assertIn("直供", result["summary"])
        self.assertEqual(metrics(result)["所需可用容量"], "0 kWh")

    def test_storage_nameplate_or_assumed_values_do_not_prove_feasibility(self):
        for evidence in ["nameplate", "none"]:
            result = plan(storage(evidence=evidence))
            self.assertEqual(result["status"], "insufficient")
            self.assertIn("温", result["next"])

    def test_supply_and_efficiency_alone_suggest_an_untested_module(self):
        spec = storage(evidence="none")
        del spec["limit"], spec["capacity"]
        result = plan(spec)
        self.assertEqual(result["status"], "insufficient")
        self.assertIn("建议", result["summary"])
        self.assertEqual(metrics(result)["所需可用容量"], "80 kWh")
        self.assertEqual(metrics(result)["所需放热峰值"], "40 kW")
        self.assertEqual(metrics(result)["计划充热峰值"], "40 kW")
        self.assertEqual(result["table"]["rows"][0][3], 100)
        self.assertEqual(result["table"]["rows"][-1][-1], 0)

    def test_sizing_uses_partial_surplus_and_honors_sequence(self):
        spec = storage((1, 500), (3, -20), evidence="none")
        del spec["limit"], spec["capacity"]
        result = plan(spec)
        self.assertEqual(metrics(result)["计划充热峰值"], "75 kW")
        self.assertEqual(metrics(result)["所需可用容量"], "60 kWh")
        spec["periods"].reverse()
        self.assertEqual(plan(spec)["status"], "infeasible")

    def test_roundoff_does_not_create_spurious_waste_or_unmet_heat(self):
        spec = storage((1, 0.1), (1, 0.2), (1, -0.3), efficiency=1)
        rows = plan(spec)["table"]["rows"]
        self.assertTrue(all(row[-2:] == [0, 0] for row in rows))

    def test_no_existing_cold_plate_starts_with_design_limits(self):
        result = plan(cooling(candidates=[], evidence="missing"))
        self.assertEqual(result["status"], "insufficient")
        self.assertEqual(result["table"]["rows"], [])
        self.assertEqual(metrics(result)["冷板压降预算"], "18 kPa")
        self.assertEqual(metrics(result)["热阻上限"], "0.020 K/W")
        self.assertIn("现有", result["next"])
        self.assertNotIn("未通过", result["summary"])
        impossible = plan(cooling(candidates=[], evidence="missing", pump=30))
        self.assertEqual(impossible["status"], "infeasible")

    def test_cooling_masks_unreachable_temperature_with_pressure_verdict(self):
        result = plan(cooling())
        self.assertEqual(result["status"], "feasible")
        self.assertEqual(metrics(result)["冷板压降预算"], "18 kPa")
        self.assertEqual(metrics(result)["热阻上限"], "0.020 K/W")
        first, second = result["table"]["rows"]
        self.assertEqual(first[2:5], [61, 22, 54])
        self.assertEqual(second[2:5], [63, 15, 47])
        self.assertIn("超", first[-1])
        self.assertIn("分层泡沫铜", result["summary"])

    def test_cooling_stops_on_first_matching_component_including_boundary(self):
        for evidence in ["tested", "missing", "layers"]:
            result = plan(cooling(pump=54, max_temp=61, evidence=evidence))
            self.assertEqual(result["status"], "feasible")
            self.assertEqual(len(result["table"]["rows"]), 1)
            self.assertIn("现有冷板", result["summary"])
            self.assertIn("skip", str(result["steps"]))

    def test_cooling_distinguishes_exhausted_candidates_and_missing_evidence(self):
        self.assertEqual(plan(cooling(pump=45))["status"], "infeasible")
        self.assertEqual(plan(cooling(max_temp=60))["status"], "infeasible")
        self.assertEqual(plan(cooling(other=51, evidence="missing"))["status"], "infeasible")
        for evidence in ["layers", "missing"]:
            result = plan(cooling(evidence=evidence))
            self.assertEqual(result["status"], "insufficient")
            self.assertEqual(len(result["table"]["rows"]), 1)
            self.assertIn("分层", str(result))
        self.assertIn("均匀", str(plan(cooling(evidence="layers"))))

    def test_invalid_input_gives_domain_error(self):
        for invalid in [None, {}, {"kind": "bad"}, {"kind": "storage"},
                        storage(periods=[]), storage(periods=[None]), storage((0, 1)),
                        storage(limit=-1), storage(capacity=False), storage(efficiency=0),
                        storage(efficiency=1.01), storage(evidence="invalid"),
                        cooling(load=0), cooling(flow=float("nan")), cooling(pump=float("inf")),
                        cooling(candidates=[]), cooling(candidates=[{}]),
                        cooling(candidates=[{"name": " ", "resistance": 0.1, "drop": 2}]),
                        cooling(candidates=[{"name": "a", "resistance": -0.1, "drop": 2}])]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                plan(invalid)
