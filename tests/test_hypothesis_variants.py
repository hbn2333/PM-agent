import json
import math
import unittest

from agent_core import hypothesis_variants as variants
from scripts.pcm_transient import validate


BASE = dict(area=55, thickness=50, fraction=.4, eps_a=.85, eps_b=.97, k_a=15, k_b=5,
            density=800, latent=200, delta=8, utilization=.79, hours=2, charge_kw=50,
            htc=1000, pcm_cp=2000, source='基准已核验')


class HypothesisVariantTests(unittest.TestCase):
    def test_numeric_domains_and_model_limits(self):
        fixed = dict(aspect=[27.5, 110], htc=[500, 2000])
        self.assertEqual(variants.ranges(BASE, True), fixed)
        self.assertEqual(variants.ranges(BASE, False),
                         dict(fixed, area=[27.5, 110], thickness=[25, 100], fraction=[.01, .99]))
        p = BASE | dict(area=800000, thickness=.011, htc=.01)
        limits = variants.ranges(p, False)
        self.assertEqual(limits['area'], [400000, 1e6])
        self.assertEqual(limits['aspect'], [400000, 880000])
        self.assertEqual(limits['thickness'], [.01, .022])
        self.assertEqual(limits['htc'], [.01, .02])
        self.assertEqual(variants.build(p, 'aspect', 880000, True)[0]['thickness'], .01)
        self.assertRaises(ValueError, variants.build, p, 'aspect', 880001, True)
        self.assertNotIn('aspect', variants.ranges(BASE | dict(area=1e6, thickness=1e4), True))

    def test_aspect_preserves_copper_pcm_and_capacity(self):
        p = BASE.copy()
        for area in (27.5, 63.148, 88, 110):
            trial, costs, text = variants.build(p, 'aspect', area, True)
            self.assertEqual(trial, BASE | dict(area=area, thickness=2750 / area))
            self.assertEqual(validate(trial), trial)
            self.assertEqual(costs['base'], costs['trial'])
            self.assertEqual(costs['base']['copper_m3'], .2145)
            self.assertEqual(costs['base']['pcm_m3'], 2.5355)
            for name in ('pcm', 'copper', 'capacity'):
                self.assertEqual(costs[name + '_change_pct'], 0)
            for token in ('m²', 'mm', str(area)):
                self.assertIn(token, text)
            json.dumps([trial, costs], allow_nan=False)
        self.assertEqual(BASE, p)

    def test_roundoff_on_inverted_domain_endpoints(self):
        for area, thickness, index, expected in (
                (95.02306796118211, .01881800133502267, 1, .01),
                (69.55708677612684, 5241.328461170125, 0, 10000)):
            p = BASE | dict(area=area, thickness=thickness)
            boundary = variants.ranges(p, True)['aspect'][index]
            trial, changes, _ = variants.build(p, 'aspect', boundary, True)
            self.assertEqual(trial['thickness'], expected)
            self.assertEqual(changes['copper_change_pct'], 0)
            self.assertEqual(changes['pcm_change_pct'], 0)

    def test_order_and_film_only(self):
        p = BASE | dict(fraction=.8)
        trial, costs, cond = variants.build(p, 'order', None, True)
        self.assertEqual(trial, p | dict(fraction=.2, eps_a=.97, eps_b=.85, k_a=5, k_b=15))
        self.assertEqual(costs['base'], costs['trial'])
        self.assertIn('20%', cond)
        trial, costs, cond = variants.build(BASE, 'htc', 1575, True)
        self.assertEqual(trial, BASE | dict(htc=1575))
        self.assertEqual(costs['base'], costs['trial'])
        self.assertIn('1575 W/(m²·K)', cond)

    def test_unsigned_and_signed_material_deltas(self):
        for key, value, delta in [('area', 60.5, 10), ('thickness', 35, -30)]:
            trial, costs, cond = variants.build(BASE, key, value, False)
            self.assertEqual(trial, BASE | {key:value})
            self.assertIn(str(value), cond)
            for name in ('pcm', 'copper', 'capacity'):
                self.assertEqual(costs[name + '_change_pct'], delta)
        trial, costs, text = variants.build(BASE, 'fraction', .6, False)
        self.assertEqual(trial, BASE | dict(fraction=.6))
        self.assertIn('60%', text)
        self.assertAlmostEqual(costs['copper_change_pct'], 100*.024/.078)
        self.assertAlmostEqual(costs['pcm_change_pct'], -100*.024/.922)
        self.assertEqual(costs['capacity_change_pct'], costs['pcm_change_pct'])

    def test_no_new_layers_or_physically_identical_interventions(self):
        for p in (BASE | dict(fraction=0), BASE | dict(fraction=1), BASE | dict(eps_b=.85, k_b=15)):
            self.assertNotIn('fraction', variants.ranges(p, False))
            for key, value in (('fraction', .55), ('order', None)):
                self.assertRaises(ValueError, variants.build, p, key, value, False)
            self.assertEqual(variants.build(p, 'htc', 1550, True)[0]['htc'], 1550)

    def test_rejects_bad_types_extra_fields_unauthorized_or_unchanged_values(self):
        for bad in (None, {}, BASE | dict(path='invalid'), BASE | dict(fraction=False),
                    BASE | dict(source=['invalid']), BASE | dict(htc=math.nan)):
            self.assertRaises(ValueError, variants.ranges, bad, False)
            self.assertRaises(ValueError, variants.build, bad, 'htc', 1600, False)
        for lock in (0, 1, None, 'true', [], {}):
            self.assertRaises(ValueError, variants.ranges, BASE, lock)
            self.assertRaises(ValueError, variants.build, BASE, 'htc', 1600, lock)
        for key, value in (('fraction', .3), ('area', 66), ('thickness', 40)):
            self.assertRaises(ValueError, variants.build, BASE, key, value, True)
        for key, value in ((None, None), ([], None), ('source', 1), ('hours', 1), ('order', 0),
                           ('area', 55), ('htc', 1000), ('thickness', 50), ('aspect', 55),
                           ('area', 111), ('fraction', .4), ('fraction', 1), ('fraction', .001),
                           ('htc', 450), ('thickness', 101), ('aspect', 27.49)):
            self.assertRaises(ValueError, variants.build, BASE, key, value, False)
        for bad in (True, False, None, '78', math.inf, -math.inf, math.nan, 2**4000, [], {'value': 70}):
            self.assertRaises(ValueError, variants.build, BASE, 'aspect', bad, True)
