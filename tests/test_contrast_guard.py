import json
from math import inf, nan
import unittest

from agent_core.contrast_guard import check_contrast


BASE = dict(area=50, thickness=50, fraction=.4, eps_a=.85, eps_b=.97, k_a=15, k_b=5,
            density=800, latent=200, delta=8, utilization=.79, hours=2, charge_kw=50,
            htc=1000, pcm_cp=2000, source='基准')


def reverse(p):
    return p | dict(fraction=1-p['fraction'], eps_a=p['eps_b'], eps_b=p['eps_a'],
                    k_a=p['k_b'], k_b=p['k_a'])


class ContrastGuardTests(unittest.TestCase):
    def reject(self, base, trial, factor):
        result = check_contrast(base, trial, factor)
        self.assertIs(result['ok'], False, result)
        self.assertTrue(result['reason'])
        self.assertEqual(result['metrics'], {})

    def test_order_only_reverses_layers_and_conserves_each_material(self):
        base = BASE.copy()
        trial = reverse(base) | dict(source='换序')
        result = check_contrast(base, trial, 'order')
        self.assertTrue(result['ok'], result)
        metrics = result['metrics']
        self.assertAlmostEqual(metrics['base']['pcm_m3'], 2.305)
        self.assertAlmostEqual(metrics['base']['copper_m3'], .195)
        self.assertAlmostEqual(metrics['base']['capacity_kwh'], 80.9311111111)
        self.assertEqual(metrics['base'], metrics['trial'])
        for key in ('copper_change_pct', 'pcm_change_pct', 'capacity_change_pct'):
            self.assertEqual(metrics[key], 0)
        self.assertEqual(base, BASE)
        self.assertEqual(trial, reverse(BASE) | dict(source='换序'))
        json.dumps(result, allow_nan=False)

    def test_order_tolerates_only_roundoff_in_complement(self):
        p = BASE | dict(fraction=.8)
        trial = reverse(p) | dict(fraction=.2)
        self.assertTrue(check_contrast(p, trial, 'order')['ok'])
        for changes in (dict(fraction=.200001), dict(fraction=.8), dict(eps_a=.85),
                        dict(k_a=15), dict(hours=3), dict(area=55), dict(htc=999.9999999999)):
            with self.subTest(changes=changes):
                self.reject(p, trial | changes, 'order')

    def test_reject_physically_null_order_changes(self):
        for changes in (dict(fraction=0), dict(fraction=1), dict(eps_b=.85, k_b=15)):
            p = BASE | changes
            self.reject(p, reverse(p), 'order')
        for changes in (dict(fraction=.5), dict(k_b=15), dict(eps_b=.85)):
            p = BASE | changes
            self.assertTrue(check_contrast(p, reverse(p), 'order')['ok'])

    def test_single_changes_track_signed_material_and_capacity_differences(self):
        for key, new, pct in [('htc', 2000, 0), ('area', 62.5, 25), ('thickness', 40, -20)]:
            trial = BASE | {key: new}
            del trial['source']
            result = check_contrast(BASE, trial, key)
            self.assertTrue(result['ok'], result)
            m = result['metrics']
            for field in ('copper_change_pct', 'pcm_change_pct', 'capacity_change_pct'):
                self.assertAlmostEqual(m[field], pct)
            self.assertAlmostEqual(m['trial']['capacity_kwh'], m['base']['capacity_kwh']*(1+pct/100))
            self.reject(BASE, trial | dict(delta=7), key)
            self.reject(BASE, BASE | dict(source='换标签'), key)

    def test_invalid_inputs_are_not_admitted(self):
        trial = BASE | dict(htc=1200)
        for k, v in [('htc', True), ('htc', 0), ('htc', nan), ('htc', inf),
                     ('htc', 10000001), ('htc', '1200'), ('latent', 1 << 4096),
                     ('power', 22), ('source', 0), ('fraction', .00001)]:
            with self.subTest(field=k):
                self.reject(BASE, trial | {k: v}, 'htc')
                self.reject(BASE | {k: v}, trial, 'htc')
        for factor in (None, ['htc'], 'hours', 'source', 'area', 'order', True):
            self.reject(BASE, trial, factor)
        for bad in (None, [], {}, {k: v for k, v in BASE.items() if k != 'htc'}):
            self.reject(bad, trial, 'htc')
            self.reject(BASE, bad, 'htc')
