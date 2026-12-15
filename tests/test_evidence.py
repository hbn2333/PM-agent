"""Permeability provenance is append-only and does not change design verdicts."""
import json
import math
from datetime import datetime
from pathlib import Path
import tempfile
import unittest

from evidence import Evidence, applicability
from workbench import Store


def data(**changes):
    return dict(sample="CF-053-A", material="泡沫碳", direction="沿厚度", fluid="水",
                temperature=25, speed_min=0.01, speed_max=0.05, permeability=1.2e-9,
                origin="experiment", source="虚构台架记录，第 3 表") | changes


def reasons(row, **changes):
    target = dict(sample="CF-053-A", direction="沿厚度", fluid="水", temperature=25, speed=.02)
    return applicability(row, **(target | changes))


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(Path(temp.name) / "work.db")
        self.library = Evidence(self.store)

    def test_empty_append_order_exact_shape_and_restart(self):
        self.assertEqual(self.library.list(), [])
        original = data()
        a = self.library.add(original)
        b = self.library.add(data(permeability=9.4e-10, note="按同一总截面计算"))
        self.assertEqual(original, data())
        self.assertEqual(set(a), set(original) | {"note", "id", "created"})
        self.assertEqual(a["note"], "")
        self.assertEqual(b["note"], "按同一总截面计算")
        self.assertNotEqual(a["id"], b["id"])
        datetime.fromisoformat(a["created"])
        reopened = Evidence(Store(self.store.path))
        self.assertEqual(reopened.list(), [b, a])
        self.assertEqual(reopened.read(a["id"]), a)
        self.assertEqual(reopened.read(id=b["id"]), b)
        self.assertEqual(reopened.read(a["id"])["permeability"], 1.2e-9)
        json.dumps(reopened.list(), allow_nan=False)
        self.assertEqual(self.store.list(), [])

    def test_no_silent_updates_or_unattributed_rows(self):
        a = self.library.add(data())
        bad = [None, [], {}, data(id=a["id"]), data(created="2020"), data(approved=True),
               data(origin="inferred"), data(origin=[]), data(source="  "), data(note=None)]
        for key in data():
            bad.append({k: v for k, v in data().items() if k != key})
        for key in ("sample", "direction", "material", "fluid", "source"):
            bad.extend(data(**{key: v}) for v in (" ", 2, "\x00", "a" * 5000))
        for record in bad:
            with self.subTest(record=record), self.assertRaises(ValueError):
                self.library.add(record)
        for unknown in (None, [], "", " " + a["id"], "0" * 32):
            with self.subTest(unknown=unknown), self.assertRaises(ValueError):
                self.library.read(unknown)
        self.assertEqual(self.library.list(), [a])

    def test_physical_ranges_and_finite_real_numbers(self):
        for key in ("temperature", "speed_min", "speed_max", "permeability"):
            for value in (True, "1", None, float("inf"), float("-inf"), float("nan"), 10**500):
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    self.library.add(data(**{key: value}))
        for record in (data(temperature=-273.15), data(temperature=-300),
                       data(permeability=0), data(permeability=-1e-10),
                       data(speed_min=-.01), data(speed_max=.001), data(speed_min=0, speed_max=0)):
            with self.subTest(record=record), self.assertRaises(ValueError):
                self.library.add(record)
        self.assertEqual(self.library.list(), [])
        self.library.add(data(temperature=-10, speed_min=0))
        self.library.add(data(speed_min=.03, speed_max=.03))

    def test_each_source_type_and_demo_even_if_all_conditions_match(self):
        for origin in ("experiment", "literature", "simulation"):
            row = self.library.add(data(origin=origin))
            self.assertEqual(reasons(row), [])
        demo = self.library.add(data(origin="demo"))
        self.assertIn("示例", "".join(reasons(demo)))
        self.assertEqual(len(reasons(demo, sample="other")), 2)

    def test_no_aliases_tolerance_or_extrapolation(self):
        row = self.library.add(data())
        for speed in (.01, .05):
            self.assertEqual(reasons(row, speed=speed), [])
        for speed in (math.nextafter(.01, 0), math.nextafter(.05, 1),
                      float("nan"), float("inf"), -1, None, False):
            with self.subTest(speed=speed):
                self.assertIn("速", "".join(reasons(row, speed=speed)))
        mismatches = reasons(row, sample="cf-053-a", direction="z", fluid="水 ",
                             temperature=math.nextafter(25, 26), speed=.08)
        self.assertEqual(len(mismatches), 5)
        for item in ("样品", "方向", "流体", "温度", "速"):
            self.assertIn(item, "".join(mismatches))
        self.assertTrue(reasons(row, temperature="25"))
        self.assertTrue(reasons(self.library.add(data(temperature=1)), temperature=True))
        self.assertEqual(self.library.read(row["id"]), row)

    def test_design_is_unchanged_by_candidate_matching(self):
        design = self.store.save(dict(name="冷板初选", source="", spec=dict(
            kind="cooling", load=2, inlet=25, max_temp=65, flow=10, pump=50, other=32,
            evidence="missing", candidates=[])))
        self.assertEqual(reasons(self.library.add(data())), [])
        self.assertEqual(self.store.get(design["id"]), design)
        self.assertEqual(design["result"]["status"], "insufficient")


if __name__ == "__main__":
    unittest.main()
