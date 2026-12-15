"""New proposals can be generated without granting the model execution rights."""
import json
import unittest
from unittest.mock import patch
import test_exploration as fixtures
from workbench import Conflict

QUESTION = dict(question='材料用量不变，考察几何是否影响充热。',metric='conservative_kwh',
                gain_kwh=1,fixed_material=True)

def proposal(factor='aspect',value=58.7):
    return dict(hypothesis='缩短导热距离可提高库存。',mechanism='面积增大且同步减薄，降低热阻。',
                falsifier='保守库存增量未达到预设值。',factor=factor,value=value)

class InquiryTests(unittest.TestCase):
    setUp=fixtures.ExplorationTests.setUp
    go=fixtures.ExplorationTests.go
    wait=fixtures.ExplorationTests.wait

    def draft(self,parent=None,**change):
        return self.core.start(dict(self.key,parent=parent or self.parent['study'],budget=2,inquiry=QUESTION|change))

    def mock(self,*items):
        self.enterContext(patch('agent_core.exploration.estimate',side_effect=fixtures.surrogate))
        return self.enterContext(patch('codex_bridge.ask',return_value={
            'text':json.dumps(dict(proposals=list(items or [proposal()])),ensure_ascii=False)}))

    def test_review_context_then_generate_then_authorize_then_reuse(self):
        ai=self.mock(proposal(),proposal('area',67),proposal('evidence',None))
        d=self.draft()
        self.assertEqual(d['status'],'draft')
        self.assertFalse(ai.called)
        with self.assertRaises(ValueError):
            self.go(d,'launch')
        s=self.go(d,'generate')
        self.assertEqual(ai.call_count,1)
        ctx=ai.call_args.args[1]
        self.assertEqual(ctx,d['campaign']['context'])
        for key in ('history','ranges','bounds','inputs','capabilities','question'):
            self.assertIn(key,ctx)
        for secret in (self.key['id'],self.parent['study'],fixtures.BASE['source'],'source',d['name']):
            self.assertNotIn(secret,json.dumps(ctx,ensure_ascii=False))
        self.assertEqual(s['status'],'solver')
        self.assertEqual(s['route']['inputs']['area'],58.7)
        self.assertAlmostEqual(s['route']['inputs']['thickness']*58.7,2500)
        self.assertEqual(s['campaign']['candidates'][0]['changes']['pcm_change_pct'],0)
        self.assertEqual(len(s['campaign']['excluded']),2)
        self.assertEqual(s['used'],0)
        self.assertEqual(self.solver.call_count,1)
        for action in ('generate','auto'):
            with self.assertRaises(ValueError):
                self.go(s,action)
        with self.assertRaises(ValueError):
            self.go(s,'launch',inputs={'area':900})
        with self.assertRaises(Conflict):
            self.go(d,'generate')
        done=self.wait(self.go(s,'launch'))
        self.assertEqual(done['status'],'tested')
        self.assertEqual(self.solver.call_count,2)
        self.assertTrue(done['campaign']['trials'][0]['supported'])
        self.assertEqual(done['used'],1)
        cached=self.go(self.draft(),'generate')
        self.assertEqual(cached['status'],'ready')
        self.assertTrue(self.go(cached,'step')['campaign']['trials'][0]['reused'])
        self.assertEqual(self.solver.call_count,2)
        next_round=self.draft(done['study'],gain_kwh=.7)
        self.assertEqual(next_round['campaign']['base']['inputs'],done['route']['inputs'])
        self.assertEqual(next_round['campaign']['base']['run'],done['campaign']['trials'][0]['run'])
        self.assertIn(next_round['study'],[r['study'] for r in self.core.read(done['study'])['followups']])

    def test_previous_campaign_can_become_a_control_and_is_rechecked(self):
        ai=self.mock()
        before=self.wait(self.go(self.core.start(self.req),'launch'))
        d=self.draft(before['study'],gain_kwh=1)
        self.assertEqual(d['status'],'draft')
        self.assertEqual(d['campaign']['context']['inputs']['area'],55)
        self.assertAlmostEqual(d['campaign']['baseline_kwh'],before['audit']['metrics']['conservative_kwh'])
        run=before['campaign']['trials'][0]['run']
        (fixtures.pcm.OUTPUT/run/'console.log').write_text('invalid')
        with self.assertRaises(ValueError):
            self.go(d,'generate')
        self.assertFalse(ai.called)

    def test_bound_and_unsupported_proposals_stop_without_compute(self):
        ai=self.mock(proposal('area',63),proposal('evidence',None),proposal('aspect',50000))
        blocked=self.draft(gain_kwh=14)
        self.assertEqual(blocked['status'],'blocked')
        self.assertFalse(ai.called)
        d=self.draft()
        s=self.go(d,'generate')
        self.assertEqual(s['status'],'waiting')
        self.assertFalse(s['options'])
        self.assertNotIn('route',s)
        self.assertEqual(len(s['campaign']['excluded']),3)
        self.assertEqual(self.solver.call_count,1)

    def test_two_distinct_levels_are_selectable_duplicates_are_not(self):
        self.mock(proposal(),proposal('aspect',61),proposal())
        s=self.go(self.draft(),'generate')
        self.assertEqual(len(s['campaign']['excluded']),1)
        self.assertEqual(len(s['campaign']['candidates']),2)
        alt=next(o['id'] for o in s['options'] if o['id'] not in (s['campaign']['selected'],'pause'))
        changed=self.go(s,'choose',choice=alt)
        self.assertNotEqual(changed['route']['inputs'],s['route']['inputs'])
        self.assertEqual(self.solver.call_count,1)

    def test_researcher_can_submit_local_hypothesis_after_unavailable_model(self):
        ai=self.mock()
        ai.side_effect=RuntimeError('unavailable')
        d=self.draft()
        with self.assertRaises(RuntimeError):
            self.go(d,'generate')
        self.assertEqual(self.core.read(d['study'])['seq'],d['seq'])
        with self.assertRaises(ValueError):
            self.go(d,'submit',proposal=proposal()|dict(command='danger'))
        s=self.go(d,'submit',proposal=proposal())
        self.assertEqual(s['status'],'solver')
        self.assertEqual(s['campaign']['author'],'researcher')
        self.assertEqual(self.solver.call_count,1)

    def test_user_settings_are_typed(self):
        ai=self.mock()
        for change in [dict(question=''),dict(question='test\nx'),dict(fixed_material=0),dict(metric='other'),
                       dict(gain_kwh=True),dict(gain_kwh=0),dict(gain_kwh=float('nan')),dict(launcher='cmd')]:
            with self.assertRaises(ValueError):
                self.draft(**change)
        self.assertFalse(ai.called)

    def test_local_pair_and_late_failure_preserve_first_result(self):
        ai=self.mock()
        d=self.draft()
        with self.assertRaises(ValueError):
            self.go(d,'submit',proposal=proposal('htc',2000),match_wall=True)
        planned=self.go(d,'submit',proposal=proposal('aspect',100),match_wall=True)
        self.assertFalse(ai.called)
        self.assertEqual(planned['campaign']['pair_offer']['ua_w_k'],100000)
        pair=self.go(planned,'pair')
        with patch('agent_core.inquiry.check_prior',side_effect=[False,ValueError('上次运行未完成')]):
            done=self.wait(self.go(pair,'launch'))
        self.assertEqual(done['status'],'review')
        self.assertEqual(done['used'],1)
        self.assertEqual(len(done['campaign']['trials']),1)
        self.assertTrue(done['campaign']['trials'][0]['audit']['ok'])
        self.assertFalse(done['options'])
        self.assertNotIn('pending',done)

    def test_comparing_equal_wall_conductance_needs_two_separate_approvals(self):
        self.mock(proposal('aspect',100),proposal('htc',2000))
        s=self.go(self.draft(),'generate')
        self.assertEqual(s['campaign']['selected'],'idea_1')
        self.assertAlmostEqual(s['campaign']['pair_offer']['ua_w_k'],100000)
        pair=self.go(s,'pair')
        self.assertEqual(pair['used'],0)
        self.assertEqual(self.solver.call_count,1)
        with self.assertRaises(ValueError):
            self.go(pair,'choose',choice='idea_2')
        first=self.wait(self.go(pair,'launch'))
        self.assertTrue(first['campaign']['trials'][0]['supported'])
        self.assertEqual(first['status'],'solver')
        self.assertEqual(first['campaign']['selected'],'idea_2')
        self.assertEqual(first['route']['inputs']['area'],50)
        self.assertEqual(first['route']['inputs']['htc'],2000)
        self.assertEqual(self.solver.call_count,2)
        with self.assertRaises(ValueError):
            self.go(first,'auto')
        done=self.wait(self.go(first,'launch'))
        self.assertEqual(done['status'],'tested')
        self.assertEqual(done['used'],2)
        self.assertEqual(self.solver.call_count,3)
        self.assertEqual(done['campaign']['comparison']['winner'],'aspect')
        self.assertAlmostEqual(done['campaign']['comparison']['gap_kwh'],(99-92)*.91*.79)
        self.assertFalse(done['options'])
        follow=self.draft(done['study'],gain_kwh=.7)
        self.assertEqual(follow['campaign']['base']['run'],done['campaign']['trials'][0]['run'])
        self.assertAlmostEqual(follow['campaign']['base']['inputs']['area'],100)
        probe=self.go(done,'probe')
        self.assertEqual(probe['campaign']['supply_probe']['based_on'],done['campaign']['trials'][0]['run'])
        self.assertEqual(probe['used'],2)
        self.assertEqual(self.solver.call_count,3)

    def test_unverified_first_arm_stops_second_submission(self):
        self.mock(proposal('aspect',100),proposal('htc',2000))
        pair=self.go(self.go(self.draft(),'generate'),'pair')
        first=self.wait(self.go(pair,'launch'))
        run=first['campaign']['trials'][0]['run']
        (fixtures.pcm.OUTPUT/run/'console.log').write_text('corrupt')
        with self.assertRaises(ValueError):
            self.go(first,'launch')
        self.assertEqual(self.solver.call_count,2)

    def test_unmatched_or_underbudget_comparisons_cannot_be_forced(self):
        ai=self.mock(proposal('aspect',75),proposal('htc',2000))
        s=self.go(self.draft(),'generate')
        with self.assertRaises(ValueError):
            self.go(s,'pair')
        ai.return_value={'text':json.dumps(dict(proposals=[proposal('aspect',100),proposal('htc',2000)]))}
        d=self.core.start(dict(self.key,parent=self.parent['study'],budget=1,inquiry=QUESTION))
        one=self.go(d,'generate')
        with self.assertRaises(ValueError):
            self.go(one,'pair')
        self.assertEqual(self.solver.call_count,1)
