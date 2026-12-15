import json
from pathlib import Path
import unittest

import copper


def storage(**changes):
    templates = json.loads((Path(__file__).resolve().parents[1] / "templates.json").read_text(encoding="utf-8"))
    return {**templates[2]["spec"], **changes}


def material(**changes):
    return dict({"area": 50, "thickness": 50, "fraction": 0.5,
                 "eps_a": 0.85, "eps_b": 0.97, "k_a": 15, "k_b": 5,
                 "density": 800, "latent": 200, "utilization": 0.8, "delta": 8,
                 "source": "演示假设，填充态参数未经实测"}, **changes)


class CopperScreenTests(unittest.TestCase):
    def test_system_stops_without_consulting_material_inputs(self):
        tested = storage(evidence="tested", capacity=80, limit=50)
        direct = storage(periods=[{"hours": 2, "supply": 5, "demand": 5}])
        late = storage(periods=list(reversed(storage()["periods"])))
        for spec, expected, text in [(tested, "feasible", "复用"), (direct, "feasible", "直供"),
                                     (late, "infeasible", "缺热"),
                                     (storage(capacity=79, limit=50), "infeasible", "缺热")]:
            with self.subTest(text=text):
                result = copper.evaluate(spec, {"k_a": -1})
                self.assertEqual(result["status"], expected)
                self.assertIn(text, result["detail"])
                self.assertFalse(result["cases"])
                self.assertFalse(result["missing"])

    def test_station_inventory_and_charge_efficiency_counted_once(self):
        result = copper.evaluate(storage(), material())
        self.assertEqual(result["targets"], {"capacity_kwh": 80, "charge_kw": 50,
                                             "discharge_kw": 30, "peak_kw": 50})
        self.assertEqual(result["status"], "candidate")
        self.assertEqual(result["source"], material()["source"])
        a, b, mix = (result["cases"][key] for key in ("uniform_a", "uniform_b", "layered"))
        self.assertAlmostEqual(a["capacity_kwh"], 50*0.05*0.85*800*200*0.8/3600)
        self.assertEqual(a["power_kw"], 120)
        self.assertEqual(b["power_kw"], 40)
        self.assertAlmostEqual(mix["porosity"], 0.91)
        self.assertEqual(mix["conductivity"], 7.5)
        self.assertAlmostEqual(mix["capacity_kwh"], 80.88888888888889)
        self.assertEqual(mix["power_kw"], 60)
        self.assertEqual([v["candidate"] for v in (a, b, mix)], [False, False, True])
        self.assertAlmostEqual(mix["area_capacity"], 50*80/mix["capacity_kwh"])
        self.assertAlmostEqual(mix["area_power"], 50*50/60)
        self.assertAlmostEqual(mix["area_required"], mix["area_capacity"])
        self.assertAlmostEqual(b["area_required"], 62.5)
        self.assertIn("稳态", str(result["findings"]))
        self.assertIn("充放", result["next"])

    def test_discharge_can_be_larger_than_charge(self):
        periods = [{"hours": 5, "supply": 10, "demand": 0}, {"hours": 1, "supply": 0, "demand": 40}]
        result = copper.evaluate(storage(periods=periods), material())
        self.assertEqual(result["targets"]["peak_kw"], 40)
        self.assertEqual(result["targets"]["charge_kw"], 10)
        self.assertTrue(result["cases"]["uniform_b"]["candidate"])
        self.assertIn("均匀", result["next"])

    def test_mixed_fraction_range_and_reversibility(self):
        base = copper.evaluate(storage(), material(fraction=0.4))
        reverse = copper.evaluate(storage(), material(fraction=0.6, eps_a=0.97, eps_b=0.85,
                                                      k_a=5, k_b=15))
        for key in ("capacity_kwh", "power_kw", "conductivity", "porosity", "area_required"):
            self.assertAlmostEqual(base["cases"]["layered"][key], reverse["cases"]["layered"][key])
        lo, hi = base["fraction_range"]
        self.assertAlmostEqual(lo, 0.3)
        self.assertAlmostEqual(hi, 7/12)
        self.assertIn("层序", str(base["findings"]))

    def test_no_forced_gradient_and_no_claim_of_physical_failure(self):
        tied = copper.evaluate(storage(), material(eps_a=0.9, eps_b=0.9, k_a=6.25, k_b=6.25))
        self.assertEqual(tied["fraction_range"], [0, 1])
        self.assertTrue(all(c["candidate"] for c in tied["cases"].values()))
        self.assertIn("均匀", tied["next"])
        small = copper.evaluate(storage(), material(area=1))
        self.assertEqual(small["status"], "estimate")
        self.assertIsNone(small["fraction_range"])
        self.assertFalse(any(c["candidate"] for c in small["cases"].values()))
        wrong_fraction = copper.evaluate(storage(), material(fraction=0.8))
        self.assertEqual(wrong_fraction["status"], "estimate")
        self.assertIsNotNone(wrong_fraction["fraction_range"])
        self.assertIn("占比", wrong_fraction["next"])

    def test_missing_inputs_are_not_filled_from_unrelated_samples(self):
        empty = copper.evaluate(storage(), None)
        self.assertEqual(empty["status"], "insufficient")
        self.assertFalse(empty["cases"])
        partial = material(k_b=None)
        result = copper.evaluate(storage(evidence="nameplate", capacity=80, limit=50), partial)
        self.assertEqual(result["missing"], ["k_b"])
        self.assertIn("B", result["next"])
        self.assertNotIn("密度", result["next"])
        self.assertEqual(copper.evaluate(storage(), material(source=" "))["missing"], ["source"])

    def test_bad_material_inputs(self):
        for key, invalid in (("area", True), ("k_a", float("nan")), ("k_b", float("inf")),
                             ("thickness", 0), ("fraction", 0), ("fraction", 1),
                             ("eps_a", 1), ("eps_b", -1), ("delta", 0), ("density", "850"),
                             ("utilization", 1.1), ("source", "假"*201), ("latent", 10**500)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                copper.evaluate(storage(), material(**{key: invalid}))
        with self.assertRaises(ValueError):
            copper.evaluate({"kind": "cooling"}, material())

    def test_all_statuses_fit_the_lab_result_contract(self):
        for spec, inputs in ((storage(), material()), (storage(), None),
                             (storage(), material(area=1)), (storage(capacity=1), None),
                             (storage(evidence="tested", capacity=80, limit=50), None)):
            result = copper.evaluate(spec, inputs)
            json.dumps(result, allow_nan=False)
            for key in ("source", "detail", "findings", "next", "status"):
                self.assertTrue(result[key])
            for row in result["table"]["rows"]:
                self.assertEqual(len(row), len(result["table"]["headers"]))
