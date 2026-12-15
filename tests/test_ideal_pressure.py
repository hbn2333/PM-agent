"""No LBM run. Synthetic flow audit and the shipped numerical Darcy plugin."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from agent_core import ideal_pressure, routing
from lab import Lab
from workbench import Store


def audit(k=1e-10, **changes):
    metrics = dict(axis="x", study="mesh", groups=3, trials=9, mesh_delta=.03,
                   sample_eligible=False, permeability_m2=k)
    return dict(ok=True, usable=True, metrics=metrics | changes)


class IdealPressureTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lab = Lab(Store(Path(tmp.name)/"study.db"))
        self.lab.host.state = Path(tmp.name)/"runtime"
        spec = dict(kind="cooling", flow=6, pump=22, other=12, inlet=25,
                    load=2, max_temp=65, evidence="missing", candidates=[])
        project = self.lab.store.save(dict(name="串联冷板", spec=spec))["id"]
        self.target = dict(area=20, mu=2, extra=3, l1=6, l2=4, fluid="水", temperature=25,
                           layers=dict(k1=dict(sample="A", direction="x"),
                                       k2=dict(sample="B", direction="X")))
        self.state = dict(project=project, revision=1, spec=spec, hydraulics=self.target,
                          cell=dict(axis="x", ratio=.08, pitch_mm=2))

    def add(self, key, k):
        return self.lab.evidence.add(dict(self.target["layers"][key], material="泡沫铜", fluid="水",
            temperature=25, speed_min=.05, speed_max=.1, permeability=k, source="测试来源", origin="experiment"))

    def plan(self):
        routing.cooling(self.lab, self.state)
        return self.state

    def test_two_missing_layers_bound_to_one_hypothetical_skeleton(self):
        s = self.plan()
        before = deepcopy(s)
        req = ideal_pressure.build(self.lab, s, audit())
        self.assertEqual(req["plugin"], "foam-pressure")
        self.assertIn("理想", req["source"])
        self.assertIn("假设", req["source"])
        self.assertNotIn("references", req)
        self.assertEqual((req["inputs"]["k1"], req["inputs"]["k2"]), (1e-10, 1e-10))
        r = self.lab.start(req)
        self.assertNotIn("evidence", r["result"])
        checked = ideal_pressure.review(self.lab, s, audit(), r)
        self.assertTrue(checked["ok"], checked)
        self.assertFalse(checked["sample_eligible"])
        m = checked["metrics"]
        self.assertFalse(m["sample_eligible"])
        self.assertEqual(m["assumed_layers"], ["k1", "k2"])
        self.assertEqual([m[k] for k in ("speed", "dp1", "dp2", "plate", "margin")], [.05, 6, 4, 13, -3])
        self.assertFalse(m["passes"])
        self.assertAlmostEqual(m["min_k_m2"] * 1e10, 10/7)
        self.assertEqual(self.lab.evidence.list(), [])
        self.assertEqual(self.lab.store.get(s["project"])["spec"], s["spec"])
        self.assertEqual(s, before)

    def test_one_missing_layer_cites_only_real_record(self):
        self.target["layers"]["k1"]["direction"] = "z"
        real = self.add("k1", 2e-10)
        s = self.plan()
        for k, margin in ((1e-10, 0), (2e-10, 2), (5e-11, -4)):
            req = ideal_pressure.build(self.lab, s, audit(k))
            self.assertEqual(req["references"]["layers"], {"k1":dict(sample="A", direction="z", id=real["id"])})
            r = self.lab.start(req)
            self.assertEqual(r["result"]["evidence"]["records"], {"k1":real})
            checked = ideal_pressure.review(self.lab, s, audit(k), r)
            self.assertTrue(checked["ok"], checked)
            m = checked["metrics"]
            self.assertEqual(m["assumed_layers"], ["k2"])
            self.assertEqual((m["margin"], m["min_k_m2"], m["ideal_k_m2"]), (margin, 1e-10, k))
            self.assertFalse(m["sample_eligible"])
            self.assertEqual(m["passes"], margin >= 0)
            self.assertIn("理想", checked["reason"])
        self.assertEqual(self.lab.evidence.list(), [real])

    def test_first_missing_layer_and_stale_evidence(self):
        self.add("k2", 1e-10)
        s = self.plan()
        flow = audit(2e-10)
        r = self.lab.start(ideal_pressure.build(self.lab, s, flow))
        checked = ideal_pressure.review(self.lab, s, flow, r)
        self.assertEqual(checked["metrics"]["min_k_m2"], 2e-10)
        self.add("k1", 2e-10)
        self.assertIsNone(ideal_pressure.build(self.lab, s, flow))
        self.assertFalse(ideal_pressure.review(self.lab, s, flow, r)["ok"])
        self.assertIsNone(ideal_pressure.build(self.lab, self.plan(), flow))

    def test_edited_reference_invalidates_estimate_even_if_k_is_unchanged(self):
        known = self.add("k1", 2e-10)
        s = self.plan()
        r = self.lab.start(ideal_pressure.build(self.lab, s, audit()))
        with self.lab.store.connect() as db:
            db.execute("UPDATE permeability_evidence SET source=? WHERE id=?", ("其他来源", known["id"]))
        self.assertIsNone(ideal_pressure.build(self.lab, s, audit()))
        self.assertFalse(ideal_pressure.review(self.lab, s, audit(), r)["ok"])

    def test_disallow_unmatched_axis_ambiguity_and_known_excess_loss(self):
        self.target["layers"]["k2"]["direction"] = "y"
        self.assertIsNone(ideal_pressure.build(self.lab, self.plan(), audit()))
        self.target["layers"]["k2"]["direction"] = "x"
        self.add("k2", 1e-11)
        s = self.plan()
        self.assertEqual(s["match"]["status"], "blocked")
        self.assertIsNone(ideal_pressure.build(self.lab, s, audit()))
        self.add("k2", 1e-10)
        s = self.plan()
        self.assertEqual(s["match"]["status"], "ambiguous")
        self.assertIsNone(ideal_pressure.build(self.lab, s, audit()))

    def test_unusable_audit_or_mismatched_input_is_not_an_invitation_to_execute(self):
        s = self.plan()
        bad = [audit() | dict(ok=False), audit() | dict(usable=False), audit() | dict(ok=1),
               audit(axis="y"), audit(study="single"), audit(sample_eligible=True), audit(mesh_delta=.051),
               audit(mesh_delta=None), audit(mesh_delta=True), audit(trials=8), audit(groups=1),
               audit(float("nan")), audit(float("inf")), audit(-1), audit(True), audit(0), None]
        for check in bad:
            with self.subTest(check=check):
                self.assertIsNone(ideal_pressure.build(self.lab, s, check))
        for changes in (dict(cell=dict(s["cell"], ratio=.1)), dict(route=dict(s["route"], fingerprint="old")),
                        dict(route=dict(s["route"], tool="foam-pressure")), dict(revision=True),
                        dict(spec=dict(s["spec"], pump=24)), dict(match=dict(s["match"], missing=["k1"]))):
            self.assertIsNone(ideal_pressure.build(self.lab, s | changes, audit()))
        lookup = self.lab.host.lookup
        with patch.object(self.lab.host, "lookup", side_effect=lambda k:
                          lookup(k) if k != "foam-pressure" else dict(lookup(k), fingerprint="fake")):
            self.assertIsNone(ideal_pressure.build(self.lab, s, audit()))
        self.lab.store.save(self.lab.store.get(s["project"]))
        self.assertIsNone(ideal_pressure.build(self.lab, s, audit()))
        self.assertEqual(self.lab.list(s["project"], 1), [])

    def test_independent_review_rejects_edited_record_or_database(self):
        self.add("k1", 2e-10)
        s = self.plan()
        r = self.lab.start(ideal_pressure.build(self.lab, s, audit()))
        for keys, value in [(("state",), "failed"), (("inputs", "k2"), 2e-10),
                            (("result", "source"), "其他来源"), (("result", "values", "margin"), False),
                            (("result", "design_values", "pump"), 0), (("result", "table", "rows", 0, 2), "cm/s"),
                            (("result", "evidence", "records", "k1", "source"), "其他来源")]:
            changed = deepcopy(r)
            node = changed
            for key in keys[:-1]:
                node = node[key]
            node[keys[-1]] = value
            self.assertFalse(ideal_pressure.review(self.lab, s, audit(), changed)["ok"])
        self.assertFalse(ideal_pressure.review(self.lab, s, audit(2e-10), r)["ok"])
        bad = deepcopy(r["result"])
        bad["values"]["margin"] = bad["table"]["rows"][4][1] = 1.0
        with self.lab.store.connect() as db:
            db.execute("UPDATE experiments SET result=? WHERE run=?", (json.dumps(bad), r["run"]))
        check = ideal_pressure.review(self.lab, s, audit(), self.lab.read(r["run"]))
        self.assertFalse(check["ok"])
        self.assertFalse(check["usable"])
        self.assertFalse(check["sample_eligible"])
        self.assertEqual(check["metrics"], {})
