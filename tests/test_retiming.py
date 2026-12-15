from copy import deepcopy
import json
from pathlib import Path
import unittest

from agent_core.retiming import candidates
from agent_core.replay import replay
import copper
import design


PLATE = dict(area=50, thickness=50, fraction=.5, eps_a=.85, eps_b=.97, k_a=15, k_b=5,
             density=800, latent=200, utilization=.8, delta=8, source='演示假设')


def station(*periods):
    return dict(kind='storage', evidence='none', efficiency=.8, periods=[
        dict(hours=h, supply=max(net, 0), demand=max(-net, 0)) for h, net in periods])


class RetimingTests(unittest.TestCase):
    def checks(self, spec, **changes):
        targets = design.plan(spec)['storage_targets']
        cases = copper.evaluate(spec, PLATE | changes)['cases']
        before = deepcopy((spec, targets, cases))
        options = candidates(spec, targets, cases)
        self.assertEqual((spec, targets, cases), before)
        return options

    def test_original_supply_has_no_unused_power_and_too_little_total_for_b(self):
        spec = json.loads(Path('templates.json').read_text(encoding='utf8'))[2]['spec']
        for u in (.8, .79):
            self.assertEqual(self.checks(spec, utilization=u), [])

    def test_later_charge_can_move_earlier_and_uniform_precedes_layered(self):
        spec = station((3,40), (1,100), (2,-40))
        options = self.checks(spec)
        self.assertEqual([c['name'] for c in options], ['均匀 B', '分层 A+B'])
        for c in options:
            self.assertTrue(replay(spec, design.plan(spec)['storage_targets'], c)['feasible'])

    def test_uniform_can_work_even_when_the_layered_board_needs_resizing(self):
        spec = station((1,50), (2,50), (2,-40))
        for u in (.8,.79):
            self.assertEqual([c['name'] for c in self.checks(spec, utilization=u)], ['均匀 B'])
        self.assertEqual(self.checks(spec, area=60), [])

    def test_larger_power_can_reduce_capacity_requirement(self):
        spec = station((3,50), (2,-30), (1,100), (2,-30)) | {'limit':50}
        options = self.checks(spec, utilization=.79)
        self.assertIn('均匀 A', [c['name'] for c in options])
        self.assertIn('分层 A+B', [c['name'] for c in options])

    def test_power_below_discharge_and_late_surplus_cannot_restore_an_earlier_gap(self):
        self.assertEqual(self.checks(station((2,50), (1, -80))), [])
        self.assertEqual(self.checks(station((2,50), (2,-40), (5,50))), [])
