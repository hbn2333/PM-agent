"""Geometry-only controls on the sampling origin of a Kelvin cell."""
from copy import deepcopy
from itertools import product
import json
import unittest
from unittest.mock import patch

import numpy as np

from agent_core import voxel_probe
from scripts import kelvin, pore_study


A = dict(axis='x', pitch_mm=2, ratio=.06)
B = A | dict(ratio=.10)


def reference(offset, axis, ratios):
    # Full-volume reference in voxel units. Project onto segments from their
    # start points instead of cropping around their midpoints.
    xyz = [coord + .5 + shift for coord, shift in zip(np.ogrid[:64, :64, :64], offset)]
    nearest = np.full((64, 64, 64), np.inf)
    for start, direction in kelvin._edges():
        v = [(coord-16*s+32) % 64 - 32 for coord, s in zip(xyz, start)]
        u = np.clip(sum(x*d for x, d in zip(v, direction))/2, 0, 16)
        squared = sum((x-u*d)**2 for x, d in zip(v, direction))
        np.minimum(nearest, squared, out=nearest)
    transverse = tuple(i for i, a in enumerate('xyz') if a != axis)
    open_cells = [nearest > (32*r)**2 for r in ratios]
    return ([float(mask.mean()) for mask in open_cells],
            [float(mask.mean(axis=transverse).min()) for mask in open_cells])


class VoxelProbeTests(unittest.TestCase):
    def test_uses_exactly_eight_paired_origins_and_orders_by_diameter(self):
        before = deepcopy([A, B])
        with patch.object(pore_study, 'run', side_effect=AssertionError('unexpected LBM')):
            result = voxel_probe.run(B, A)
        self.assertEqual([A, B], before)
        self.assertEqual(result['size'], 64)
        self.assertEqual(result['phases'], 8)
        self.assertEqual(result['ratios'], [.06, .1])
        self.assertEqual(result['axis'], 'x')
        self.assertEqual(result['pitch_mm'], 2)
        self.assertTrue(result['origin_verified'])
        self.assertFalse(result['sample_eligible'])
        self.assertIn('渗透率', result['scope'])
        rows = result['rows']
        self.assertEqual([tuple(r['offset']) for r in rows], list(product((0, .5), repeat=3)))
        for r in rows:
            self.assertEqual(len(r['porosity']), 2)
            self.assertEqual(len(r['min_open']), 2)
            for porosity, narrowest in zip(r['porosity'], r['min_open']):
                self.assertTrue(0 < narrowest <= porosity < 1)
            self.assertGreaterEqual(r['min_open'][0], r['min_open'][1])
        self.assertEqual(json.loads(json.dumps(result, allow_nan=False)), voxel_probe.run(A, B))

    def test_axis_and_offset_order_match_uncropped_reference(self):
        for axis, offset in [('x', [0, 0, 0]), ('z', [.5, 0, 0]), ('y', [0, .5, .5])]:
            result = voxel_probe.run(A | dict(axis=axis, ratio=.08), B | dict(axis=axis))
            row = next(r for r in result['rows'] if r['offset'] == offset)
            expected = reference(offset, axis, result['ratios'])
            self.assertEqual((row['porosity'], row['min_open']), expected)

    def test_envelope_and_paired_statistics_are_computed_independently(self):
        result = voxel_probe.run(A, B | dict(ratio=.08))
        small, large = zip(*(row['porosity'] for row in result['rows']))
        differences = [a-b for a, b in zip(small, large)]
        self.assertEqual(result['min_gap'], min(differences))
        self.assertEqual(result['max_gap'], max(differences))
        self.assertEqual(result['spans'], [max(small)-min(small), max(large)-min(large)])
        self.assertIs(result['overlap'], min(small) <= max(large) and min(large) <= max(small))
        self.assertIs(result['stable'], all(x > 0 for x in differences))

    def test_overlap_can_coexist_with_strict_pairwise_order(self):
        rows = [dict(porosity=[.96, .95]), dict(porosity=[.95, .93])] * 4
        with patch.object(voxel_probe, '_phase', side_effect=rows):
            result = voxel_probe.run(A, B)
        self.assertIs(result['overlap'], True)
        self.assertIs(result['stable'], True)
        for value in (.95, .94):
            rows[0] = dict(porosity=[value, .95])
            with patch.object(voxel_probe, '_phase', side_effect=rows):
                result = voxel_probe.run(A, B)
            self.assertEqual(result['min_gap'], value - .95)
            self.assertIs(result['stable'], False)

    def test_zero_phase_checks_bytes_even_if_counts_are_identical(self):
        original = kelvin.mask
        for bad in (.06, .10):
            def shifted(n, ratio):
                m = original(n, ratio)
                return np.roll(m, 1, axis=0) if ratio == bad else m
            with patch.object(kelvin, 'mask', shifted), self.assertRaises(ValueError):
                voxel_probe.run(A, B)

    def test_rejects_extra_fields_defaults_wrong_types_and_unpaired_geometry(self):
        for invalid in ([], None, {}, B | dict(size=64), B | dict(axis='y'), B | dict(pitch_mm=3),
                        B | dict(ratio=.06), B | dict(pitch_mm=True), B | dict(ratio=.09),
                        B | dict(ratio=float('nan')), B | dict(axis=['x'])):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    voxel_probe.run(A, invalid)
                with self.assertRaises(ValueError):
                    voxel_probe.run(invalid, A)
