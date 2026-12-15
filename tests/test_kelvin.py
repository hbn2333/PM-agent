"""Geometry, six-link connectivity, and seam winding checks."""
import hashlib
import unittest

import numpy as np

from scripts import kelvin


class KelvinTests(unittest.TestCase):
    def test_periodic_graph_in_quarter_cell_units(self):
        edges = kelvin._edges()
        self.assertEqual(len(edges), 24)
        degree = {}
        for start, delta in edges:
            self.assertEqual(sum(v*v for v in delta), 2)
            end = tuple((s+d) % 4 for s, d in zip(start, delta))
            for v in (start, end):
                degree[v] = degree.get(v, 0) + 1
        self.assertEqual(len(degree), 12)
        self.assertEqual(set(degree.values()), {4})

    def test_geometries_and_solid_resolution(self):
        for n in (24, 32, 48):
            previous = np.zeros((n, n, n), dtype=np.uint8)
            for ratio in (.06, .08, .10):
                with self.subTest(n=n, ratio=ratio):
                    m = kelvin.mask(n, ratio)
                    self.assertEqual(m.dtype, np.uint8)
                    self.assertTrue(m.flags.c_contiguous)
                    self.assertTrue(np.all(previous <= m))
                    self.assertGreater(m.sum(), 0)
                    self.assertTrue(np.array_equal(m, m.transpose(1, 2, 0)))
                    self.assertTrue(np.array_equal(m, m[::-1]))
                    self.assertTrue(np.array_equal(m, np.roll(m, (n//2,)*3, (0, 1, 2))))
                    previous = m
                    d = kelvin.describe(m, "y")
                    self.assertEqual(d["mask_sha256"], hashlib.sha256(m.tobytes()).hexdigest())
                    self.assertEqual(d["porosity"], 1 - m.mean())
                    self.assertTrue(d["connected"] and d["periodic_connected"])
                    self.assertTrue(d["fully_periodic_connected"])
                    self.assertEqual(d["solid_connected"], (n, ratio) != (24, .06))
                    self.assertEqual(d["solid_winds_all_axes"], d["solid_connected"])

    def test_voxel_aliasing_and_resolved_diameters(self):
        # Different continuum diameters may sample to the identical lattice.
        np.testing.assert_array_equal(kelvin.mask(24, .08), kelvin.mask(24, .10))
        np.testing.assert_array_equal(kelvin.mask(32, .06), kelvin.mask(32, .08))
        self.assertEqual(kelvin.describe(kelvin.mask(24, .06), "x")["solid_components"], 108)
        self.assertEqual([int(kelvin.mask(48, r).sum()) for r in (.06, .08, .10)],
                         [1632, 4224, 6144])

    def test_mid_strut_section_in_voxel_units(self):
        # At Z=0 the edge (0, 12, 24)→(0, 24, 12) in a 48-cell box lies
        # on y+x=36. Compare samples away from both endpoint junctions.
        z, y, x = np.indices((4, 6, 6)) + .5
        distance2 = z*z + (x + y + 30 - 36)**2 / 2
        for ratio in (.06, .08, .10):
            actual = kelvin.mask(48, ratio)[:4, 15:21, 15:21]
            np.testing.assert_array_equal(actual, distance2 <= (24*ratio)**2)

    def test_two_end_pockets_do_not_create_a_periodic_path(self):
        m = np.ones((3, 3, 6), dtype=np.uint8)
        m[1, 1, [0, -1]] = 0
        d = kelvin.describe(m, "x")
        self.assertEqual(d["seam_open"], 1/9)
        for key in ("connected", "periodic_connected", "fully_periodic_connected"):
            self.assertFalse(d[key])
        m[1, 1, :] = 0
        self.assertTrue(kelvin.describe(m, "x")["periodic_connected"])
        self.assertFalse(kelvin.describe(m, "z")["connected"])

    def test_transverse_periodicity_changes_axial_winding(self):
        m = np.ones((3, 5, 6), dtype=np.uint8)
        m[1, 0, :3] = 0
        m[1, 4, 2:5] = 0
        m[1, 0, 4:] = 0
        d = kelvin.describe(m, "x")
        self.assertFalse(d["connected"])
        self.assertFalse(d["periodic_connected"])
        self.assertTrue(d["fully_periodic_connected"])

    def test_validate_inputs(self):
        for args in ((16, .08), (True, .08), (32, .05), (32, "0.08"), (32, np.nan)):
            with self.assertRaises(ValueError):
                kelvin.mask(*args)
        for data, axis in (([[1]], "x"), (np.zeros((2, 2, 2)), "yy"),
                           (np.full((2, 2, 2), 2), "x"), (np.empty((0, 1, 1)), "z")):
            with self.assertRaises(ValueError):
                kelvin.describe(data, axis)
