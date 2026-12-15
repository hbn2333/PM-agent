from copy import deepcopy
import json
from pathlib import Path
import unittest

from agent_core.heat_review import downstream


INPUTS = dict(area=50, thickness=50, fraction=.4, eps_a=.85, eps_b=.97, k_a=15, k_b=5,
              density=800, latent=200, utilization=.79, delta=8, hours=2, charge_kw=50,
              htc=1000, pcm_cp=2000)
WINDOW = dict(index=1, hours=2, efficiency=.8, required_kwh=80)
DEMO = json.loads(Path('templates.json').read_text(encoding='utf-8'))[2]['spec']


def period(hours, net):
    return dict(hours=hours, supply=max(net, 0), demand=max(-net, 0))


class SupplyTests(unittest.TestCase):
    def check(self, spec=DEMO, w=WINDOW, p=INPUTS):
        from agent_core.supply_limits import analyze
        before = deepcopy((spec, w, p))
        result = analyze(spec, w, p)
        self.assertEqual(before, (spec, w, p))
        json.dumps(result, allow_nan=False)
        return result

    def test_demo_energy_shortfall_cannot_be_fixed_by_later_dispatch(self):
        result = self.check()
        self.assertEqual(result['required_floor_kwh'], 80)
        self.assertFalse(result['possible_retiming'])
        self.assertEqual(result['supply_kwh'], 100)
        self.assertEqual(result['prior_surplus_kwh'], 0)
        self.assertEqual(result['ideal_ceiling_kwh'], 80)
        ratio = (800*2000*.97 + .03*3450000)*8 / (.97*800*200000)
        self.assertAlmostEqual(result['sensible_per_latent_min'], ratio)
        self.assertAlmostEqual(result['conservative_ceiling_kwh'], 100*.79/(1+ratio))
        self.assertGreater(result['conservative_ceiling_kwh'], 66.118)
        self.assertAlmostEqual(downstream(DEMO, 1, 73.3545)['missing_kwh'], 6.6455)
        self.assertTrue(result['reason'])

    def test_only_surplus_before_the_deadline_can_lower_required_inventory(self):
        for suffix, expected in [
                ([(2, -40), (5, 50)], 80), ([(1, 50), (2, -40)], 40),
                ([(1, -60), (2, 50), (2, -30)], 60), ([(1, 100)], 0), ([], 0)]:
            with self.subTest(suffix=suffix):
                periods = [period(2, 50)]+[period(h, n) for h, n in suffix]
                spec = DEMO | dict(periods=periods)
                result = self.check(spec)
                self.assertEqual(result['required_floor_kwh'], expected)
                self.assertIs(result['possible_retiming'], expected < 80)
                self.assertAlmostEqual(downstream(spec, 1, expected)['missing_kwh'], 0)
                if expected:
                    self.assertAlmostEqual(downstream(spec, 1, expected-1)['missing_kwh'], 1)

    def test_earlier_surplus_is_separate_and_not_discounted(self):
        spec = DEMO | dict(periods=[period(.5, 40), *DEMO['periods']])
        result = self.check(spec, WINDOW | dict(index=2))
        self.assertEqual(result['prior_surplus_kwh'], 20)
        self.assertEqual(result['required_floor_kwh'], 80)
        self.assertEqual(result['supply_kwh'], 100)
        self.assertFalse(result['possible_retiming'])

    def test_efficiency_is_a_separate_bound_not_a_second_loss(self):
        result = self.check(DEMO | dict(efficiency=.5), WINDOW | dict(efficiency=.5))
        self.assertEqual(result['ideal_ceiling_kwh'], 50)
        self.assertEqual(result['conservative_ceiling_kwh'], 50)
        self.assertEqual(result['required_floor_kwh'], 95)

    def test_global_bound_independent_of_size_order_and_film(self):
        limit = self.check()['conservative_ceiling_kwh']
        for changes in [dict(htc=1), dict(thickness=.1), dict(area=.1),
                        dict(fraction=.6, eps_a=.97, eps_b=.85, k_a=5, k_b=15)]:
            with self.subTest(changes=changes):
                result = self.check(p=INPUTS | changes)
                self.assertEqual(result['conservative_ceiling_kwh'], limit)
                if 'fraction' not in changes:
                    self.assertLess(result['board_ceiling_kwh'], 1)
        self.assertLess(self.check(p=INPUTS | dict(fraction=1))['conservative_ceiling_kwh'], limit)
        self.assertEqual(self.check(p=INPUTS | dict(fraction=0))['conservative_ceiling_kwh'], limit)

    def test_eight_significant_digit_target_does_not_create_false_slack(self):
        spec = DEMO | dict(periods=[period(2, 50), period(1, -79.9999998)])
        self.assertFalse(self.check(spec)['possible_retiming'])

    def test_bad_window_or_mismatched_conditions_are_rejected(self):
        for w in [dict(index=True), dict(index=0), dict(index=5), dict(index=2),
                  dict(hours=3), dict(efficiency=.9), dict(required_kwh=float('nan'))]:
            with self.subTest(w=w), self.assertRaises(ValueError):
                self.check(w=WINDOW | w)
        for p in [dict(charge_kw=200), dict(hours=1), dict(fraction=True), dict(latent=0)]:
            with self.subTest(p=p), self.assertRaises(ValueError):
                self.check(p=INPUTS | p)
        for spec in [dict(periods=[]), dict(periods=[period(2,50), period(1,float('inf'))]),
                     dict(kind='cooling'), dict(efficiency=0), dict(efficiency=True)]:
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                self.check(spec=DEMO | spec)
