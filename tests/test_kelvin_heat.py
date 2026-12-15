"""Analytical checks on the stationary, cell-centred Kelvin conduction experiment."""
from hashlib import sha256
import json
import unittest
from unittest.mock import patch

import numpy as np

from scripts import kelvin, kelvin_heat


class KelvinHeatTests(unittest.TestCase):
    def test_equal_phases_give_the_material_value_and_preserve_full_mask(self):
        m = kelvin.mask(24, .08)
        result = kelvin_heat.solve(24, .08, k_s=2.5, k_f=2.5)
        self.assertEqual(set(result), {'size','ratio','axis','porosity','k_w_mk','iterations',
                                       'residual','balance','mask_hash'})
        self.assertEqual(result['axis'], 'x')
        self.assertEqual(result['porosity'], 1-m.mean())
        self.assertEqual(result['mask_hash'], sha256(m.tobytes()).hexdigest())
        self.assertAlmostEqual(result['k_w_mk'], 2.5, places=10)
        self.assertLessEqual(result['residual'], 1e-10)
        self.assertLessEqual(result['balance'], 1e-7)
        self.assertEqual(json.loads(json.dumps(result, allow_nan=False)), result)

    def test_symmetric_laminate_reaches_series_and_parallel_limits(self):
        for normal in 'xyz':
            # Two 6-voxel copper slabs surrounding a 12-voxel fluid slab.
            m = np.zeros((24,)*3, np.uint8)
            layer = np.moveaxis(m, 'zyx'.index(normal), 0)
            layer[:6] = layer[-6:] = 1
            with patch.object(kelvin, 'mask', return_value=m):
                for axis in 'xyz':
                    with self.subTest(layer=normal, axis=axis):
                        result = kelvin_heat.solve(24, .08, axis, 390, .60)
                        expected = 2/(1/390 + 1/.6) if axis == normal else (390+.6)/2
                        self.assertAlmostEqual(result['k_w_mk']/expected, 1, places=7)
                        self.assertLessEqual(result['balance'], 1e-7)
                        self.assertLessEqual(result['residual'], 1e-10)

    def test_kelvin_bounds_rotations_and_joint_scaling(self):
        results = [kelvin_heat.solve(32, .10, axis) for axis in 'xyz']
        k = results[0]['k_w_mk']
        for r in results:
            porosity = r['porosity']
            self.assertGreater(r['k_w_mk'], 1/((1-porosity)/390 + porosity/.60))
            self.assertLess(r['k_w_mk'], (1-porosity)*390 + porosity*.60)
            self.assertAlmostEqual(r['k_w_mk']/k, 1, places=7)
            self.assertGreater(r['iterations'], 0)
            self.assertLessEqual(r['residual'], 1e-10)
            self.assertLessEqual(r['balance'], 1e-7)
        scaled = kelvin_heat.solve(32, .10, k_s=39, k_f=.06)
        self.assertAlmostEqual(10*scaled['k_w_mk']/k, 1, places=7)

    def test_reject_invalid_conditions_before_solve(self):
        for bad in (dict(size=48.),dict(size=16),dict(size=True),dict(axis='Q'),dict(axis=[]),
                    dict(ratio=.09),dict(ratio=False),dict(axis='xy'),dict(k_f=0),dict(k_s=-1),
                    dict(k_f=True),dict(k_s=float('nan')),dict(k_f=float('inf')),
                    dict(k_s=10**400),dict(k_s='390')):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                kelvin_heat.solve(**(dict(size=24, ratio=.08) | bad))

    def test_asymmetric_geometry_invalidates_symmetry_reduction(self):
        m = kelvin.mask(24, .08)
        m[0, 0, 0] ^= 1
        with patch.object(kelvin, 'mask', return_value=m), self.assertRaises(ValueError):
            kelvin_heat.solve(24, .08)
