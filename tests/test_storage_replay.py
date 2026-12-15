"""Storage component decisions bound to the original station and revision."""
from copy import deepcopy
import json
import unittest

import design
import topics
from agent_core import storage_replay


def station(*periods, **changes):
    spec = dict(kind='storage', efficiency=.8, evidence='none',
                periods=[dict(hours=h, supply=max(0, kw), demand=max(0, -kw))
                         for h, kw in periods])
    spec.update(changes)
    return dict(id='a'*32, revision=2, spec=spec, result=design.plan(spec))


def component(parent, topic='general-storage', **changes):
    targets = parent['result']['storage_targets']
    data = {k: targets[k] for k in ('capacity_kwh', 'charge_kw', 'discharge_kw')}
    data.update(available_kwh=80, available_charge_kw=25, available_discharge_kw=20,
                measured_match='yes')
    data.update(changes)
    return dict(kind='research', topic=topic, question='整件能否满足原供需？',
                origin=dict(id=parent['id'], revision=parent['revision']), inputs=data)


class StorageReplayTests(unittest.TestCase):
    def replay(self, parent, spec, status):
        original = topics.evaluate(spec, '同工况整件试验')
        before = deepcopy((parent, spec, original))
        result = storage_replay.evaluate(parent, spec, original)
        self.assertEqual((parent, spec, original), before)
        self.assertEqual(result['status'], status, result)
        self.assertEqual(result['decision'], 'replayed')
        self.assertEqual(result['replay']['status'], status)
        self.assertEqual(result['replay']['summary'], result['summary'])
        self.assertEqual(result['replay']['origin'], spec['origin'])
        self.assertEqual([step['detail'] for step in result['steps']],
                         [spec['question'], result['strategy'], result['summary'], result['next']])
        json.dumps(result, allow_nan=False)
        return result

    def test_charge_deadline_uses_deliverable_energy_after_station_losses(self):
        parent = station((4, 100), (4, -20))
        result = self.replay(parent, component(parent, charge_h=3.5), 'infeasible')
        self.assertIn('充热', result['summary'])
        self.assertEqual(result['replay']['missing_kwh'], 0)
        result = self.replay(parent, component(parent, charge_h=4, discharge_h=4), 'feasible')
        self.assertEqual(result['replay']['end_kwh'], 0)

    def test_splitting_surplus_periods_does_not_raise_a_hard_minimum(self):
        for n in (1, 2, 4):
            parent = station(*([(4/n, 100)]*n), (4, -20))
            for topic in ('general-storage', 'foam-storage'):
                with self.subTest(periods=n, topic=topic):
                    spec = component(parent, topic, charge_basis='plan')
                    result = self.replay(parent, spec, 'feasible')
                    replay = result['replay']
                    self.assertEqual(replay['charge_basis'], 'plan')
                    self.assertEqual(replay['planned_charge_kw'], n*25)
                    self.assertEqual(replay['missing_kwh'], 0)
                    self.assertEqual(replay['end_kwh'], 0)
                    self.assertEqual(replay['headers'], parent['result']['table']['headers'])
                    self.assertEqual([r[3] for r in replay['rows']], [100/n]*n+[0])
                    self.assertEqual(replay['rows'][-1], [n+1, 4, -20, 0, 80, 0, 0, 0])
                    metrics = {r['name']:r['value'] for r in result['requirements']}
                    self.assertEqual(metrics['计划充热峰值'], f'{n*25} kW')
                    self.assertNotIn('充热功率下限', metrics)
                    self.assertEqual(result['methods'], [])

    def test_extra_targets_can_fail_even_when_station_has_no_shortage(self):
        parent = station((3, 100), (1, 100), (4, -20))
        for change in ({}, dict(charge_basis='required'), dict(charge_basis='plan', charge_kw=30),
                       dict(charge_basis='plan', charge_h=1), dict(charge_basis='plan', discharge_h=3),
                       dict(charge_basis='plan', discharge_kw=21), dict(charge_basis='plan', capacity_kwh=81)):
            with self.subTest(change=change):
                result = self.replay(parent, component(parent, **change), 'infeasible')
                replay = result['replay']
                self.assertEqual(replay['missing_kwh'], 0)
                self.assertTrue(replay['failed'])
                if 'charge_kw' in change or change.get('charge_basis') != 'plan':
                    self.assertEqual(replay['charge_basis'], 'required')
                if 'charge_kw' in change:
                    self.assertIn('与原计划峰值不同', result['strategy'])

    def test_asymmetric_limits_and_deficits_respect_the_original_time_order(self):
        for periods, charge, discharge, missing in [
            ([(1, 100), (4, -20)], 100, 20, 0),
            ([(4, 100), (1, -80)], 25, 80, 0),
            ([(4, 100), (1, -80)], 25, 60, 20),
            ([(1, 100), (4, -20)], 80, 20, 16),
            ([(4, -20), (4, 100)], 25, 20, 80),
        ]:
            with self.subTest(periods=periods, charge=charge, discharge=discharge):
                parent = station(*periods)
                spec = component(parent, charge_basis='plan', available_charge_kw=charge,
                                 available_discharge_kw=discharge)
                replay = self.replay(parent, spec, 'infeasible' if missing else 'feasible')['replay']
                self.assertEqual(replay['missing_kwh'], missing)
                self.assertEqual(sum(r[-1] for r in replay['rows']), missing)
                self.assertEqual(replay['end_kwh'], 0)
                stock = 0
                for _, h, net, absorbed, draw, end, spill, gap in replay['rows']:
                    self.assertEqual(absorbed+spill, max(net, 0)*h)
                    self.assertEqual(draw+gap, max(-net, 0)*h)
                    self.assertAlmostEqual(stock+.8*absorbed, draw+end)
                    self.assertLessEqual(absorbed, charge*h)
                    self.assertLessEqual(draw, discharge*h)
                    self.assertLessEqual(end, 80)
                    stock = end

    def test_multiple_loads_need_carryover_and_identify_the_first_shortfall(self):
        periods = [dict(hours=h, supply=s, demand=d) for h,s,d in
                   [(3, 90, 40), (2, 30, 60), (1, 130, 30), (2, 10, 40)]]
        parent = station(periods=periods)
        spec = component(parent, charge_basis='plan', available_charge_kw=50, available_discharge_kw=30)
        replay = self.replay(parent, spec, 'feasible')['replay']
        self.assertEqual([row[5] for row in replay['rows']], [80, 20, 60, 0])
        spec['inputs']['available_charge_kw'] = 40
        replay = self.replay(parent, spec, 'infeasible')['replay']
        self.assertEqual([row[5] for row in replay['rows']], [80, 20, 52, 0])
        self.assertEqual(replay['missing_kwh'], 8)
        self.assertIn('第 4 段', replay['summary'])

    def test_explicit_station_caps_are_preserved_for_more_powerful_candidates(self):
        for limits, gap in [(dict(limit=20), 16), (dict(capacity=65), 15), (dict(limit=0), 80)]:
            with self.subTest(limits=limits):
                parent = station((4, 100), (4, -20), **limits)
                spec = component(parent, charge_basis='plan', available_charge_kw=100)
                replay = self.replay(parent, spec, 'infeasible')['replay']
                self.assertEqual(replay['missing_kwh'], gap)

    def test_zero_power_cannot_cycle_positive_capacity_even_with_no_station_load(self):
        parent = station((1, 10))
        for key in ('available_charge_kw', 'available_discharge_kw'):
            with self.subTest(key=key):
                spec = component(parent, capacity_kwh=80, **{key:0})
                replay = self.replay(parent, spec, 'infeasible')['replay']
                self.assertTrue(replay['failed'])

    def test_no_replay_for_other_revisions_topics_or_unconfirmed_evidence(self):
        parent = station((4, 100), (4, -20))
        spec = component(parent, charge_basis='plan')
        partial = component(parent, charge_basis='plan')
        del partial['inputs']['available_discharge_kw']
        for p, s in [(None, spec), (parent | dict(id='b'*32), spec), (parent | dict(spec=None), spec),
                     (parent | dict(revision=2.), spec),
                     (parent | dict(revision=1), spec), (parent | dict(spec={'kind':'cooling'}), spec),
                     (parent, {k:v for k,v in spec.items() if k!='origin'}),
                     (parent, component(parent, measured_match='unknown')), (parent, partial),
                     (parent, spec | dict(topic='custom', inputs={}))]:
            with self.subTest(parent=p, spec=s):
                result = topics.evaluate(s, '同工况整件试验')
                before = deepcopy(result)
                self.assertEqual(storage_replay.evaluate(p, s, result), before)

    def test_inconsistent_station_record_is_not_proof(self):
        parent = station((4, 100), (4, -20))
        spec = component(parent, charge_basis='plan')
        parent['result']['storage_targets']['capacity_kwh'] = 79
        result = self.replay(parent, spec, 'insufficient')
        self.assertIsNone(result['replay']['missing_kwh'])
        self.assertEqual(result['replay']['rows'], [])
        self.assertEqual(result['methods'][0]['id'], 'edit')

    def test_disappearing_heat_in_floating_point_cannot_pass(self):
        for p in [dict(hours=1e-250, supply=0, demand=1e-250),
                  dict(hours=1, supply=10**20, demand=10**20+20)]:
            with self.subTest(period=p):
                parent = station(periods=[p])
                spec = component(parent, charge_basis='plan')
                result = self.replay(parent, spec, 'insufficient')
                self.assertIsNone(result['replay']['missing_kwh'])

    def test_capacity_and_deadline_comparisons_honor_decimal_boundaries(self):
        parent = station((4, 100), (4, -20))
        spec = component(parent, capacity_kwh=10**28, available_kwh=1e28)
        self.replay(parent, spec, 'feasible')
        spec = component(parent, charge_h=4, available_charge_kw=24.999999999999996)
        result = self.replay(parent, spec, 'infeasible')
        self.assertIn('充热功率下限', result['replay']['failed'])

    def test_feedback_includes_the_correct_followup_and_eligibility(self):
        parent = station((4, 100), (4, -20))
        for kw, status in [(25, 'feasible'), (24, 'infeasible')]:
            with self.subTest(kw=kw):
                result = self.replay(parent, component(parent, available_charge_kw=kw), status)
                replay = result['replay']
                self.assertEqual(replay.get('next'), result['next'])
                self.assertIs(replay['sample_eligible'], status == 'feasible')
