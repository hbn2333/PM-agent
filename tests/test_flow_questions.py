"""Scientific decisions and dispatch boundaries for paired permeability studies."""
from copy import deepcopy
import unittest
from unittest.mock import patch

import test_flow_pair as pairing
import test_agent_tools as tools
from agent_core import flow_questions as questions, voxel_probe, flow_advisor
from workbench import Conflict


def arm(r, k, loss, porosity):
    return dict(cell=dict(ratio=r, axis='y', pitch_mm=2), seconds=80,
                plate_kpa=3+loss/1000, margin_kpa=3-loss/1000, porous_pa=loss,
                grids=[dict(size=n, k_m2=k, porosity=porosity, steps=n*100)
                       for n in (24,32,48,64)], mask_hashes=['same']+[str(r)]*3,
                drive_k=[k, k*1.001, k*.999])


class QuestionTests(unittest.TestCase):
    def setUp(self):
        self.pair = dict(digest='verified', arms=[arm(.08, 1e-7, 10, .9652099609375),
                                                 arm(.10, 5e-8, 20, .945068359375)])
        self.spec = dict(kind='cooling',flow=6, pump=18, other=12, load=2, inlet=25, max_temp=65)
        self.h = dict(tools.TARGET)

    def analyze(self, **kw):
        return questions.analyze(self.pair, self.spec, self.h, **kw)

    def test_archive_can_rule_out_a_narrow_claim_not_grid_independence(self):
        c = self.analyze()
        facts = {h['id']:h for h in c['hypotheses']}
        self.assertEqual([facts[k]['verdict'] for k in ('grid','drive','pump')], ['against']*3)
        self.assertIn('24³', facts['grid']['evidence'])
        self.assertEqual(facts['ordering']['verdict'],'open')
        self.assertEqual(c['pivot'], dict(lower_pa=5980, upper_pa=5990, extra_pa=3000,
                                          width_pa=10, switches=False))
        self.assertEqual(c['selected'], 'voxel')
        self.assertEqual([t['state'] for t in c['tests'][:2]], ['done','recommended'])
        self.assertEqual(c['context'], flow_advisor.context(c))

    def test_pass_at_zero_margin_and_disjoint_or_empty_intervals(self):
        for loss, switches in [(5.98,False), (5.984,True), (5.99,True), (5.991,False)]:
            self.h['extra'] = loss
            self.assertIs(self.analyze()['pivot']['switches'], switches)
        self.spec['pump'] = 12
        self.assertEqual(self.analyze()['pivot']['width_pa'],0)
        self.assertFalse(self.analyze()['pivot']['switches'])
        self.spec['pump'] = 18
        self.pair['arms'][0]['grids'][-1]['k_m2'] = 5e-8
        self.assertEqual(self.analyze()['pivot']['width_pa'],0)

    def test_exact_lower_boundary_even_when_layer_sum_is_inexact(self):
        self.h.update(mu=1.504, extra=5.98496)
        a,b=self.pair['arms']
        a.update(porous_pa=7.52,margin_kpa=.00752)
        b.update(porous_pa=1000*(.009024+.006016),margin_kpa=0)
        self.assertGreater(b['porous_pa'],15.04)
        self.assertFalse(self.analyze()['pivot']['switches'])

    def test_conflicting_archives_force_a_different_plan(self):
        a, b = self.pair['arms']
        a['grids'][2]['k_m2'] = 4e-8
        b['drive_k'][1] = 1.01e-7
        c = self.analyze()
        facts = {h['id']:h for h in c['hypotheses']}
        self.assertEqual(facts['grid']['verdict'],'consistent')
        self.assertEqual(facts['drive']['verdict'],'limited')
        self.assertEqual(c['selected'], 'review')
        self.assertNotIn('voxel', [t['id'] for t in c['tests'] if t['state']=='recommended'])

    def test_phase_screens_geometry_only_and_next_test_depends_on_objective(self):
        v = voxel_probe.run(*(a['cell'] for a in self.pair['arms']))
        c = self.analyze(voxel=v)
        facts = {h['id']:h for h in c['hypotheses']}
        self.assertEqual(facts['phase']['verdict'],'against')
        self.assertEqual(facts['ordering']['verdict'],'open')
        self.assertEqual(c['selected'],'blank')
        self.assertIn('4.5',c['protocol']['controls'])
        m = self.analyze(focus='mechanism',voxel=v)
        self.assertEqual(m['selected'],'shift')
        test = next(t for t in m['tests'] if t['state']=='recommended')
        self.assertIn('160',test['cost'])
        self.assertTrue(any(test['offset']))
        self.assertIn('64³',m['protocol']['controls'])
        self.assertEqual(c['hypotheses'],m['hypotheses'])
        self.h['extra'] = 5.985
        self.assertEqual(self.analyze(voxel=v)['selected'],'thermal')
        v['rows'][0]['porosity'][1] = .99
        with self.assertRaises(ValueError):
            self.analyze(voxel=v)


class ComparisonIntegration(unittest.TestCase):
    # Build real temporary records through the plugin and review stack.
    save = pairing.FlowPairTests.save
    wait = pairing.FlowPairTests.wait
    go = pairing.FlowPairTests.go
    synthetic = pairing.FlowPairTests.synthetic
    run_plan = pairing.FlowPairTests.run_plan
    arm = pairing.FlowPairTests.arm
    setUpClass = classmethod(pairing.FlowPairTests.setUpClass.__func__)

    def setUp(self):
        pairing.FlowPairTests.setUp(self)
        self.a, self.b = self.arm(.08), self.arm(.10)
        self.options = dict(self.key, parent=self.a['study'], compare=self.b['study'],budget=2)
        self.enterContext(patch.object(self.lab,'start',side_effect=AssertionError('no solver')))

    def test_separate_budget_readback_and_explicit_advice(self):
        self.assertEqual(self.core.read(self.a['study'])['compare_peer'], self.b['study'])
        with patch.object(flow_advisor,'generate', return_value=[dict(
                claim='待审',mechanism='假设',falsifier='对照',test='other')]) as generate:
            s = self.core.start(dict(self.options,budget=1))
            self.assertEqual(s['status'],'budget')
            self.assertEqual(self.core.read(self.b['study'])['comparison_link'],s['study'])
            with self.assertRaises(ValueError):
                self.go(s, 'step')
            ready = self.go(s,'extend')
            self.assertEqual(ready['status'],'ready')
            done = self.go(ready, 'step')
            self.assertEqual((done['status'],done['used']), ('waiting',2))
            self.assertEqual(done['comparison']['selected'],'blank')
            with self.assertRaises(Conflict):
                self.go(ready,'step')
            for op in ('auto','step','launch','approve','submit'):
                with self.assertRaises(ValueError):
                    self.go(done,op)
            damaged=deepcopy(done)
            damaged['comparison']['voxel']['rows'][2]['porosity']=[.99,.01]
            pairing.FlowPairTests.store_state(self,damaged)
            with self.assertRaises(ValueError):
                self.go(done,'generate')
            pairing.FlowPairTests.store_state(self,done)
            changed = self.go(done,'choose',choice='mechanism')
            self.assertEqual(changed['comparison']['selected'],'shift')
            self.assertFalse(generate.called)
            draft = self.go(changed,'generate')
            generate.assert_called_once_with(changed['comparison']['context'])
            self.assertEqual(draft['comparison'],changed['comparison'])
            self.assertEqual(draft['rival_context'],changed['comparison']['context'])
            self.assertTrue(draft['rivals'])
            with self.assertRaises(ValueError):
                self.go(draft,'generate')
            end = self.go(draft,'stop')
            self.assertEqual(end['status'],'stopped')
            with self.assertRaises(ValueError):
                self.go(end,'step')

    def test_reject_substitution_and_recheck_before_action(self):
        other = self.save(dict(name='另一个项目',spec=self.spec))
        for extra in [dict(compare=self.a['study']),dict(choice='shift'),other,dict(hydraulics={})]:
            with self.assertRaises(ValueError):
                self.core.start(dict(self.options, **extra))
        s = self.core.start(self.options)
        with self.assertRaises(ValueError):
            self.go(s,'step',choice='shift')
        with patch('agent_core.flow_pair.verify',return_value={'digest':'changed','arms':[]}), \
                patch.object(voxel_probe,'run',side_effect=AssertionError('unverified')):
            with self.assertRaises(ValueError):
                self.go(s,'step')
        self.assertEqual(self.core.read(s['study'])['seq'], s['seq'])
