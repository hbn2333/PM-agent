import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from agent_core import pressure
from lab import Lab
from workbench import Store


class PressureTests(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.lab = Lab(Store(Path(root.name) / "study.db"))
        self.lab.host.state = Path(root.name) / "runtime"
        self.spec = dict(kind="cooling", flow=6, pump=22, other=12, inlet=25,
                         load=2, max_temp=65, evidence="missing", candidates=[])
        self.project = self.lab.store.save(dict(name="串联冷板", spec=self.spec))["id"]
        self.target = dict(area=20, mu=2, extra=3, l1=6, l2=4, fluid="水", temperature=25,
                           layers=dict(k1=dict(sample="A", direction="Z"),
                                       k2=dict(sample="B", direction="X")))

    def add(self, key, **overrides):
        data = dict(self.target["layers"][key], fluid="水", temperature=25,
                    speed_min=.01, speed_max=.05, material="泡沫铜",
                    permeability={"k1": 2e-10, "k2": 1e-10}[key],
                    source="测试夹具", origin="experiment")
        data.pop("id", None)
        return self.lab.evidence.add(data | overrides)

    def lookup(self):
        return pressure.lookup(self.lab, self.spec, self.target)

    def request(self, match):
        return pressure.request(self.lab, self.project, 1, self.spec, self.target, match)

    def test_evidence_conditions_and_exact_threshold(self):
        self.add("k1")
        for excluded in [dict(origin="demo"), dict(direction="Z"), dict(sample="B1"),
                         dict(temperature=25.1), dict(fluid="乙二醇"), dict(speed_max=.0499)]:
            self.add("k2", **excluded)
        m = self.lookup()
        self.assertEqual(m["speed"], .05)
        self.assertEqual(m["status"], "missing")
        self.assertEqual(m["missing"], ["k2"])
        self.assertEqual(m["choices"]["k2"], [])
        self.assertEqual(m["min_k"], {"k2": 1e-10})
        with self.assertRaises(ValueError):
            self.request(m)
        self.assertFalse(self.lab.list(self.project, 1))

    def test_symmetric_missing_layer_and_impossible_screens(self):
        self.assertEqual(self.lookup()["min_k"], {})
        self.add("k2")
        self.assertEqual(self.lookup()["min_k"], {"k1": 2e-10})
        self.target["extra"] = 6
        self.assertEqual(self.lookup()["status"], "blocked")
        self.target["extra"] = 10
        self.assertEqual(self.lookup()["status"], "blocked")

    def test_multiple_candidates_need_explicit_selection(self):
        self.add("k1")
        a = self.add("k2", origin="literature")
        b = self.add("k2", permeability=5e-11)
        m = self.lookup()
        self.assertEqual(m["status"], "ambiguous")
        self.assertEqual(m["ambiguous"], ["k2"])
        self.assertEqual(m["choices"]["k2"], [b, a])
        self.assertNotIn("k2", m["records"])
        self.target["layers"]["k2"]["id"] = a["id"]
        m = self.lookup()
        self.assertEqual(m["status"], "ready")
        self.assertEqual(self.request(m)["references"]["layers"]["k2"]["id"], a["id"])
        self.target["layers"]["k2"]["id"] = self.add("k2", origin="demo")["id"]
        self.assertEqual(self.lookup()["status"], "blocked")
        with self.assertRaises(ValueError):
            self.request(m)

    def test_identity_conflict_and_repeated_layer_conflict(self):
        self.add("k1")
        row = self.add("k1", permeability=2.2e-10)
        self.target["layers"]["k2"] = dict(self.target["layers"]["k1"], id=row["id"])
        self.target["layers"]["k1"]["id"] = self.add("k1")["id"]
        self.assertEqual(self.lookup()["status"], "blocked")
        self.target["layers"]["k1"]["id"] = row["id"]
        self.assertEqual(self.lookup()["status"], "ready")
        self.add("k1", material="铝")
        self.assertEqual(self.lookup()["status"], "blocked")

    def test_no_arbitrary_inputs_or_invalid_physics(self):
        for bad in [dict(flow=10), dict(k1=2e-10), dict(area=0), dict(l1=-1),
                    dict(mu=True), dict(extra=-1), dict(temperature=30), dict(fluid=""),
                    dict(temperature=float("nan")), dict(layers=[]), dict(layers={"k1": {}})]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                pressure.lookup(self.lab, self.spec, self.target | bad)

    def test_changed_evidence_during_planning_needs_review(self):
        self.add("k1")
        self.add("k2")
        m = self.lookup()
        with self.assertRaises(ValueError):
            self.request(m | dict(records={}))
        with self.assertRaises(ValueError):
            pressure.request(self.lab, self.project, 1, self.spec | dict(pump=30), self.target, m)
        self.target["l1"] = 6.1
        with self.assertRaises(ValueError):
            self.request(m)
        self.target["l1"] = 6
        self.add("k1", permeability=3e-10)
        with self.assertRaises(ValueError):
            self.request(m)

    def test_invalid_library_data_are_not_a_missing_evidence_signal(self):
        record = self.add("k1")
        with self.lab.store.connect() as db:
            db.execute("UPDATE permeability_evidence SET permeability=0 WHERE id=?", (record["id"],))
        self.assertEqual(self.lookup()["status"], "blocked")

    def test_known_layer_already_exhausts_the_budget(self):
        self.add("k1", permeability=8e-11)
        self.assertEqual(self.lookup()["status"], "blocked")
        self.add("k2")
        m = self.lookup()
        r = self.lab.start(self.request(m))
        audit = pressure.review(self.lab, self.spec, self.target, m, r)
        self.assertTrue(audit["ok"])
        self.assertFalse(audit["metrics"]["passes"])
        self.assertIsNone(audit["metrics"]["min_k2"])

    def test_real_plugin_and_independent_review_for_three_margins(self):
        self.add("k1")
        for k2, expected, margin, passed in [
                (1e-10, 4, 0, True), (5e-11, 8, -4, False), (2e-10, 2, 2, True)]:
            self.target["layers"]["k2"]["id"] = self.add("k2", permeability=k2)["id"]
            m = json.loads(json.dumps(self.lookup()))
            r = self.lab.start(self.request(m))
            audit = pressure.review(self.lab, self.spec, self.target, m, r)
            self.assertTrue(audit["ok"], audit)
            self.assertTrue(audit["usable"])
            values = audit["metrics"]
            self.assertEqual(values["speed"], .05)
            self.assertEqual(values["dp1"], 3)
            self.assertEqual(values["dp2"], expected)
            self.assertEqual(values["plate"], 6 + expected)
            self.assertEqual(values["margin"], margin)
            self.assertIs(values["passes"], passed)
            self.assertEqual(values["min_k2"], 1e-10)
            if margin == 0:
                self.assertAlmostEqual(values["keq"] * 1e12, 142.85714285714286)
        self.assertEqual(self.lab.store.get(self.project)["spec"], self.spec)

    def test_tampering_invalidates_the_review(self):
        self.add("k1")
        self.add("k2")
        m = self.lookup()
        r = self.lab.start(self.request(m))
        for path, value in [
            (["state"], "running"), (["plugin", "fingerprint"], "fake"),
            (["inputs", "l2"], 8), (["inputs", "flow"], 7),
            (["result", "design_values", "pump"], 1000),
            (["result", "evidence", "records", "k1", "source"], "新的来源"),
            (["result", "values", "margin"], False),
            (["result", "values", "keq"], 0),
            (["result", "table", "rows", 0, 2], "cm/s"),
        ]:
            copy = deepcopy(r)
            node = copy
            for key in path[:-1]:
                node = node[key]
            node[path[-1]] = value
            with self.subTest(path=path):
                a = pressure.review(self.lab, self.spec, self.target, m, copy)
                self.assertFalse(a["ok"])
                self.assertFalse(a["usable"])
                self.assertEqual(a["metrics"], {})
        # A writer could have supplied a self-consistent table and a wrong result.
        bad = deepcopy(r["result"])
        bad["values"]["dp1"] = 0.3
        bad["table"]["rows"][1][1] = 0.3
        with self.lab.store.connect() as db:
            db.execute("UPDATE experiments SET result=? WHERE run=?", (json.dumps(bad), r["run"]))
        failed = pressure.review(self.lab, self.spec, self.target, m, self.lab.read(r["run"]))
        self.assertFalse(failed["ok"])
        self.assertIn("dp1", failed["reason"])
