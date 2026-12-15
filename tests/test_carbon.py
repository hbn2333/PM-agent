import json
import unittest

import carbon


def spec(evidence="filled", **changes):
    props = {"kx": 30, "ky": 20, "kz": 10} if evidence == "filled" else {}
    return {"kind": "carbon", "hot_area": 25, "load": 100, "limit": 65,
            "evidence": evidence, **props, **changes}


class CarbonTest(unittest.TestCase):
    def test_contract_and_heat_flux(self):
        for evidence in ("filled", "bare", "micro"):
            result = carbon.plan(spec(evidence))
            json.dumps(result, allow_nan=False)
            self.assertEqual(result["status"], "insufficient")
            for item in ("title", "summary", "strategy", "next", "components", "checks", "steps"):
                self.assertTrue(result[item])
            req = {v["name"]: v["value"] for v in result["requirements"]}
            self.assertEqual(req["平均热流密度"], "40000 W/m²")
            self.assertEqual(req["热点温限"], "65 °C")
            self.assertTrue(all(step["state"] in ("ok", "skip", "warn")
                                and step["name"] and step["detail"] for step in result["steps"]))
            table = result["table"]
            self.assertEqual(len(table["rows"]), 2)
            for row in table["rows"]:
                self.assertEqual(len(row), len(table["headers"]))

    def test_right_handed_rotation_reuses_single_tensor(self):
        result = carbon.plan(spec())
        first, second = result["table"]["rows"]
        self.assertEqual(first[1:4], [30, 20, 10])
        self.assertEqual(second[1:4], [10, 20, 30])
        self.assertIn("+z", second[-1])
        self.assertIn("−x", second[-1])
        self.assertIn("热源", str(result["checks"]))
        self.assertIn("温限", result["next"])
        self.assertIn("skip", str(result["steps"]))

    def test_isotropic_and_indistinguishable_orientations_skip_redundant_solve(self):
        for ky in (4, 10):
            result = carbon.plan(spec(kx=4, ky=ky, kz=4))
            self.assertIn("相同", result["summary"])
            self.assertIn("一组", result["next"])
            if ky == 4:
                self.assertIn("各向同性", result["summary"])
            else:
                self.assertNotIn("各向同性", result["summary"])

    def test_bare_and_micro_do_not_copy_stale_tensor_values(self):
        for evidence in ("bare", "micro"):
            result = carbon.plan(spec(evidence, kx=888, ky=777, kz=666))
            self.assertNotIn("888", str(result))
            self.assertIn("填充态", str(result))
            for row in result["table"]["rows"]:
                self.assertEqual(row[1:4], ["待补"] * 3)
        bare = carbon.plan(spec("bare"))
        self.assertNotIn("微观", bare["next"])
        self.assertIn("填充态", bare["next"])
        micro = carbon.plan(spec("micro"))
        for word in ("排序", "装配", "无法直接", "方向"):
            self.assertIn(word, micro["next"])

    def test_invalid_conditions(self):
        for bad in (None, {}, spec("unknown"), spec(kind="cooling"), spec(kx=0), spec(ky=-1),
                    spec(kz=None), spec(ky=True), spec(load=0), spec(hot_area=0), spec(load=-1),
                    spec(hot_area=float("inf")), spec(limit=float("nan")), spec(limit=-300),
                    spec(load=1e308), spec(hot_area=1e-320)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                carbon.plan(bad)
        self.assertIn("-5 °C", str(carbon.plan(spec(limit=-5))))
