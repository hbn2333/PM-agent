"""Paired thermal design, raw calculations, review and lifecycle."""
from copy import deepcopy
import json
import time
import unittest
from unittest.mock import patch

import test_flow_pair as pairing
from agent_core import hotspot_trial as trial, flow_advisor
from scripts import hotspot
from workbench import Conflict

RIVALS=[dict(test='thermal',claim='横向导热能减小集中加热热点。',mechanism='等总功率切换热源分布。',
             falsifier='集中热源的稳态优势未扩大。'),
        dict(test='thermal',claim='仅靠热容增大能降低短脉冲峰温。',mechanism='持续加热后热点逐渐相同。',
             falsifier='稳态优势仍然存在。')]
CHOICE=dict(spread=0,storage=1,pulse_tau=.2,rationale='以相同负载对照两种分布，在短时间与稳态分别观察。')
SPEC=dict(kind='cooling',load=2,inlet=25,max_temp=65,flow=6)
H=dict(l1=6,l2=4,temperature=25,fluid='水')


def create():
    from scripts import kelvin
    import hashlib
    arms=[]
    for r in (.08,.1):
        masks=[kelvin.mask(n,r) for n in (24,32,48,64)]
        arms.append(dict(cell=dict(axis='y',ratio=r,pitch_mm=2),
                         mask_hashes=[hashlib.sha256(m.tobytes()).hexdigest() for m in masks],
                         grids=[dict(porosity=1-float(m.mean())) for m in masks]))
    return dict(spec=SPEC,hydraulics=H,rivals=RIVALS,comparison=dict(arms=arms))


class HotspotTests(unittest.TestCase):
    def test_model_selects_only_known_mechanisms_and_pulse_scale(self):
        s=create()
        s['comparison']['private']='private'
        s['rivals']=list(reversed(s['rivals']))
        def ask(prompt, ctx):
            self.assertNotIn('private',json.dumps(ctx))
            return dict(text=json.dumps(dict(CHOICE,spread=1,storage=0)))
        selection=trial.design(s,ask)
        plan=trial.plan(s,selection)
        self.assertEqual(plan['hypotheses'][0]['claim'], RIVALS[0]['claim'])
        self.assertEqual(plan['conditions']['fraction'],.5)
        self.assertEqual(plan['conditions']['power'],2000)
        for invalid in (dict(CHOICE,storage=0),dict(CHOICE,spread=False),dict(CHOICE,pulse_tau=-1),
                        dict(CHOICE,command='bad'),{},dict(CHOICE,rationale='')):
            with self.assertRaises(ValueError):
                trial.design(s,lambda *a:dict(text=json.dumps(invalid)))
        for extra in (dict(fluid='油'),):
            with self.assertRaises(ValueError):
                trial.plan(dict(s,hydraulics=dict(H,**extra)),CHOICE)

    def test_exact_geometry_controls_and_audit_reject_tampering(self):
        s=create()
        plan=trial.plan(s,CHOICE)
        raw=hotspot.run(plan['inputs'],run_id='a'*32)
        self.assertTrue(raw['ok'])
        reviewed=trial.review(s,plan,raw)
        self.assertTrue(reviewed['audit']['ok'])
        self.assertEqual([c['id'] for c in reviewed['cases']],['uniform','spot','capacity','conductivity'])
        self.assertLess(reviewed['media'][1]['cv'],reviewed['media'][0]['cv'])
        self.assertEqual(reviewed['revisions'][1]['verdict'],'模型内不支持')
        self.assertFalse(reviewed['sample_eligible'])
        for path in [('media',1,'k_w_mk'), ('cases',1,'b','steady_c'),
                     ('cases',2,'a','series',1,'pulse_c'),('cases',0,'b','balance')]:
            bad=deepcopy(raw)
            cursor=bad
            for k in path[:-1]:
                cursor=cursor[k]
            cursor[path[-1]]+=10
            with self.assertRaises(ValueError,msg=path):
                trial.review(s,plan,bad)
        with self.assertRaises(ValueError):
            hotspot.validate(dict(plan['inputs'],selector='arbitrary'))
        s['comparison']['arms'][0]['mask_hashes'][-1]='0'*64
        with self.assertRaises(ValueError):
            trial.review(s,plan,raw)

    def test_different_signals_change_the_updates(self):
        def outcomes(steady,peak,capacity):
            return [r['verdict'] for r in trial.revise(
                [dict(spread=steady,steady=steady,peak=peak,capacity=capacity,
                      conductivity=steady,cv_delta=1,k_delta=1,grid_error=0)]*2,.01)]
        self.assertEqual(outcomes(.4,-.1,-.1),['模型内支持','模型内不支持'])
        self.assertEqual(outcomes(.001,.2,.2),['未分辨','模型内支持'])
        self.assertEqual(outcomes(-.4,.2,.2),['模型内不支持','模型内不支持'])


class TrialIntegration(unittest.TestCase):
    save = pairing.FlowPairTests.save
    wait = pairing.FlowPairTests.wait
    go = pairing.FlowPairTests.go
    synthetic = pairing.FlowPairTests.synthetic
    run_plan = pairing.FlowPairTests.run_plan
    arm = pairing.FlowPairTests.arm
    setUpClass = classmethod(pairing.FlowPairTests.setUpClass.__func__)

    def setUp(self):
        pairing.FlowPairTests.setUp(self)
        a,b=self.arm(.08),self.arm(.10)
        c=self.core.start(dict(self.key,parent=a['study'],compare=b['study'],budget=2))
        c=self.go(c,'step')
        with patch.object(flow_advisor,'generate',return_value=RIVALS):
            self.parent=self.go(c,'generate')
        self.req=dict(self.key,parent=c['study'],hotspot=True,budget=1)
        self.model=self.enterContext(patch.object(trial,'design',return_value=CHOICE))

    def test_one_background_call_only_after_explicit_launch(self):
        p=self.core.start(self.req)
        self.assertEqual((p['status'],p['used']),('solver',0))
        self.assertEqual(self.core.read(self.parent['study'])['thermal_link'],p['study'])
        for op in ['auto','step','generate','approve']:
            with self.assertRaises(ValueError):
                self.go(p,op)
        with patch.object(self.lab,'start',wraps=self.lab.start) as start:
            r=self.go(p,'launch')
            with self.assertRaises(Conflict):
                self.go(p,'launch')
            for _ in range(300):
                if r['status']!='running':
                    break
                time.sleep(.1)
                r=self.go(r,'collect')
            self.assertEqual(start.call_count,1)
        self.assertEqual(r['status'],'tested',r.get('hint'))
        self.assertEqual(r['used'],1)
        self.assertEqual(len(r['trial']['result']['revisions']),2)
        self.assertEqual(self.model.call_count,1)
        with self.assertRaises(ValueError):
            self.go(r,'launch')

    def test_forged_payloads_or_changed_proposals_cannot_launch(self):
        for changes in [dict(hotspot=1),dict(inputs={}),dict(compare=self.parent['study']),dict(budget=2)]:
            with self.assertRaises(ValueError):
                self.core.start(dict(self.req,**changes))
        p=self.core.start(self.req)
        parent=deepcopy(self.parent)
        parent['rivals'][0]['claim']='改变解释'
        pairing.FlowPairTests.store_state(self,parent)
        with patch.object(self.lab,'start',side_effect=AssertionError('do not launch')):
            with self.assertRaises(ValueError):
                self.go(p,'launch')

    def test_preserve_original_hypotheses_after_interrupted_execution(self):
        p=self.core.start(self.req)
        failed=dict(run='a'*32,state='interrupted',result=dict(detail='中断'))
        with patch.object(self.lab,'start',return_value=failed):
            done=self.go(p,'launch')
        self.assertEqual(done['status'],'blocked')
        self.assertFalse(done['trial']['result']['audit']['ok'])
        self.assertNotIn('revisions',done['trial']['result'])
        self.assertEqual(self.core.read(self.parent['study'])['rivals'],RIVALS)
        with self.assertRaises(ValueError):
            self.go(done,'launch')

    def test_parent_link_is_live_even_after_parent_focus_was_saved(self):
        p=self.core.start(self.req)
        parent=self.go(self.parent,'choose',choice='mechanism')
        self.assertEqual(self.core.read(parent['study'])['thermal_link'],p['study'])
        self.go(p,'stop')
        self.assertNotIn('thermal_link',self.core.read(parent['study']))

    def test_conjugate_uses_the_original_records_once_and_blocks_tampering(self):
        import scripts.conjugate as ch
        p=self.core.start(self.req)
        r=self.go(p,'launch')
        self.assertTrue(self.lab.gate.acquire(timeout=25))
        self.lab.gate.release()
        if r['status']=='running':
            r=self.go(r,'collect')
        self.assertEqual(r['status'],'tested')
        req=dict(self.key,parent=r['study'],conjugate=True)
        for extra in [dict(budget=2),dict(inputs={}),dict(parent=p['parent']),dict(conjugate=1)]:
            with self.assertRaises(ValueError):
                self.core.start(dict(req,**extra))
        child=self.core.start(req)
        self.assertEqual(child['status'],'solver')
        self.assertEqual(self.core.read(r['study'])['coupled_link'],child['study'])
        with self.assertRaises(ValueError):
            self.core.start(req)
        for action in ('auto','step','generate','submit'):
            with self.assertRaises(ValueError):
                self.go(child,action)
        with patch.object(ch,'available',return_value=True),patch.object(ch,'run',return_value={
                'ok':True,'status':'comparison','detail':'unverified'}) as plugin:
            job=self.go(child,'launch')
            self.assertTrue(self.lab.gate.acquire(timeout=5))
            self.lab.gate.release()
            if job['status']=='running':
                job=self.go(job,'collect')
            self.assertEqual(job['status'],'blocked')
            self.assertFalse(job['coupled']['result']['audit']['ok'])
            plugin.assert_called_once()
        self.assertNotIn('coupled_link',self.core.read(r['study']))
        r['trial']['result']['media'][0]['k_w_mk']*=2
        pairing.FlowPairTests.store_state(self,r)
        with self.assertRaises(ValueError):
            self.core.start(req)
