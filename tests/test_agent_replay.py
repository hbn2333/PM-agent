import copy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import design
from agent_core.replay import replay


def station(*periods, efficiency=.8):
    return dict(kind='storage', efficiency=efficiency, evidence='none', periods=[
        dict(hours=h, supply=max(net, 0), demand=max(-net, 0)) for h, net in periods
    ])


class ReplayTests(unittest.TestCase):
    def setUp(self):
        data = Path(__file__).resolve().parents[1] / 'templates.json'
        self.spec = json.loads(data.read_text(encoding='utf-8'))[2]['spec']
        self.targets = design.plan(self.spec)['storage_targets']
        self.metrics = dict(capacity_kwh=80.92888888888889, power_kw=54.54545454545455)

    def test_reuses_full_periods_without_overwriting_design_or_promoting_evidence(self):
        self.spec.update(evidence='tested', capacity=80, limit=50)
        self.targets = design.plan(self.spec)['storage_targets']
        before = copy.deepcopy((self.spec, self.targets, self.metrics))
        with patch('design.plan', wraps=design.plan) as plan:
            r = replay(self.spec, self.targets, self.metrics)
        self.assertEqual((self.spec, self.targets, self.metrics), before)
        self.assertTrue(r['ok'], r)
        self.assertTrue(r['feasible'])
        self.assertEqual(plan.call_args[0][0]['evidence'], 'none')
        self.assertEqual(plan.call_args[0][0]['limit'], self.metrics['power_kw'])
        self.assertEqual(plan.call_args[0][0]['capacity'], self.metrics['capacity_kwh'])
        self.assertEqual([row[5] for row in r['rows']], [80, 20, 60, 0])
        self.assertEqual(sum(row[3] for row in r['rows']), 150)
        self.assertEqual(sum(row[4] for row in r['rows']), 120)
        self.assertEqual(r['missing_kwh'], 0)
        self.assertEqual(r['end_kwh'], 0)
        self.assertIn('瞬态', r['caution'])
        json.dumps(r, allow_nan=False)

    def test_energy_power_or_timing_shortfalls_are_valid_reviews(self):
        cases = [
            (self.spec, 79.87777777777778, 60, .12222222222222),
            (station((1, 100), (2, -40)), 100, 40, 48),
            (station((4, 40), (1, -80)), 100, 40, 40),
            (station((1, -20), (1, 100)), 100, 100, 20),
            (station((4, 40), (1, -80)), 100, 0, 80),
        ]
        for spec, cap, power, gap in cases:
            with self.subTest(gap=gap):
                r = replay(spec, design.plan(spec)['storage_targets'],
                           dict(capacity_kwh=cap, power_kw=power))
                self.assertTrue(r['ok'], r)
                self.assertIs(r['feasible'], False)
                self.assertAlmostEqual(r['missing_kwh'], gap)

    def test_reschedules_larger_power_instead_of_comparing_only_target_capacity(self):
        # Original 50 kW charge limit needs 80 kWh. Relaxing the limit lets
        # the last 1 h surplus cover 60 kWh without carrying 20 kWh over.
        spec = station((3, 50), (2, -30), (1, 100), (2, -30))
        spec['limit'] = 50
        targets = design.plan(spec)['storage_targets']
        self.assertEqual(targets['capacity_kwh'], 80)
        r = replay(spec, targets, dict(capacity_kwh=60, power_kw=75))
        self.assertTrue(r['ok'], r)
        self.assertTrue(r['feasible'])
        self.assertEqual([row[5] for row in r['rows']], [60, 0, 60, 0])

    def test_earlier_charging_can_relax_a_planned_peak(self):
        spec = station((3, 40), (1, 100), (2, -40))
        targets = design.plan(spec)['storage_targets']
        self.assertEqual(targets['charge_kw'], 100)
        r = replay(spec, targets, dict(capacity_kwh=80.88888889, power_kw=60))
        self.assertTrue(r['ok'], r)
        self.assertTrue(r['feasible'])
        self.assertEqual([row[3] for row in r['rows']], [40, 60, 0])
        self.assertEqual([row[5] for row in r['rows']], [32, 80, 0])

    def test_unrounded_missing_and_eight_significant_digit_rounding(self):
        spec = station((1.234567891, 48.1234567801), (1, -28.78999999),
                       (0.123456789, 0.001123456789), (3, -25.783267), efficiency=.84445874257)
        r = replay(spec, design.plan(spec)['storage_targets'], self.metrics)
        self.assertTrue(r['ok'], r)
        self.assertIs(r['feasible'], False)
        self.assertEqual(r['missing_kwh'], design.plan(
            spec | dict(capacity=self.metrics['capacity_kwh'], limit=self.metrics['power_kw'])
        )['storage_targets']['missing_kwh'])

    def test_invalid_inputs_do_not_generate_measurements(self):
        for spec, targets, metrics in [
            ({'kind': 'cooling'}, self.targets, self.metrics),
            (self.spec, self.targets | {'capacity_kwh': 90}, self.metrics),
            (self.spec, {}, self.metrics),
            (self.spec, self.targets, self.metrics | {'capacity_kwh': -1}),
            (self.spec, self.targets, self.metrics | {'capacity_kwh': True}),
            (self.spec, self.targets, self.metrics | {'power_kw': float('nan')}),
            (self.spec, self.targets, {}),
        ]:
            with self.subTest(metrics=metrics):
                r = replay(spec, targets, metrics)
                self.assertFalse(r['ok'])
                self.assertIsNone(r['feasible'])
                self.assertEqual(r['rows'], [])
                json.dumps(r, allow_nan=False)

    def test_rejects_corrupted_period_rows_or_status(self):
        original = design.plan
        for name in ('headers', 'short', 'order', 'hour', 'net', 'charge', 'draw',
                     'stock', 'waste', 'gap', 'nan', 'total', 'status', 'idle'):
            def corrupt(spec):
                r = original(spec)
                if 'capacity' not in spec:
                    return r
                rows = r['table']['rows']
                if name == 'headers':
                    r['table']['headers'][1] = '时长 s'
                elif name == 'short':
                    rows.pop()
                elif name == 'order':
                    rows[0][0] = 2
                elif name == 'nan':
                    rows[0][2] = float('nan')
                elif name == 'total':
                    r['storage_targets']['missing_kwh'] = 4
                elif name == 'status':
                    r['status'] = 'infeasible'
                elif name == 'idle':
                    # A zero-flow report can balance every row while failing
                    # to deliver available heat. A forward check must catch it.
                    for row in rows:
                        row[3:] = [0, 0, 0, max(row[2], 0)*row[1], max(-row[2], 0)*row[1]]
                    r['storage_targets']['missing_kwh'] = 120
                    r['storage_targets']['charge_kw'] = 0
                    r['status'] = 'infeasible'
                else:
                    idx = ['hour', 'net', 'charge', 'draw', 'stock', 'waste', 'gap'].index(name)+1
                    rows[0][idx] += 1
                return r
            with self.subTest(corruption=name), patch('design.plan', side_effect=corrupt):
                r = replay(self.spec, self.targets, self.metrics)
                self.assertFalse(r['ok'])
                self.assertIsNone(r['feasible'])
                self.assertEqual(r['rows'], [])


if __name__ == '__main__':
    unittest.main()
