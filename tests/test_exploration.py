"""End-to-end research on a deterministic, invented two-grid trace (no COMSOL needed)."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from agent_core.orchestrator import Research
from lab import Lab
from scripts import pcm_transient as pcm
from workbench import Store, Conflict

BASE = dict(area=50,thickness=50,fraction=.4,eps_a=.85,eps_b=.97,k_a=15,k_b=5,
            density=800,latent=200,utilization=.79,delta=8,source='演示测试')
SETTINGS=dict(objective='diagnose',factors=['order','htc','area','thickness'],recovery=.5)


def fake_solver(p,run_id):
    # 90 kWh gross at baseline, 99 with the larger area. Linear inlet profile.
    end=99 if p['area']>50 else 92 if p['htc']>1000 else 90
    lines=[]
    for n in pcm.GRIDS:
        lines.append('PMPCM_SHAPE 4 513')
        for i in range(513):
            x=(i/512)**2
            q=(50-(100-end)*x)*1000/p['area']
            total=(100*x-(100-end)*x*x)*3.6e6/(p['area']*p['thickness']/1000)
            lines.append(f'PMPCM {n} {i} {x} {q} {total*.91} {total*.09}')
    log='\n'.join(lines+['PMPCM_END'])
    folder=pcm.OUTPUT/run_id
    folder.mkdir()
    code=pcm._render(p).encode()
    (folder/'PmPcm.java').write_bytes(code)
    (folder/'console.log').write_text(log,encoding='utf8')
    return dict(ok=True,run_id=run_id,inputs=p,model_sha256=hashlib.sha256(code).hexdigest(),
                **pcm._audit(p,log))


def surrogate(p,area_heat=99):
    q=area_heat if p['area']>50 else 92 if p['htc']>1000 else 90
    return dict(input_kwh=q,latent_kwh=q*.91,sensible_kwh=q*.09,usable_kwh=q*.91*p['utilization'],
                balance_error=0,refinement_error=0)


class ExplorationTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        self.enterContext(patch.object(pcm,'OUTPUT',root))
        self.enterContext(patch.object(pcm,'available',return_value=True))
        self.solver=self.enterContext(patch.object(pcm,'run',side_effect=fake_solver))
        self.db=Store(root/'test.sqlite')
        self.lab=Lab(self.db)
        self.core=Research(self.lab)
        d=self.db.save(json.loads(Path('templates.json').read_text(encoding='utf8'))[2])
        self.key=dict(id=d['id'],revision=1)
        plate=self.lab.start(dict(self.key,plugin='copper-pcm',inputs=BASE))
        initial=self.go(self.core.start(dict(self.key,seed=plate['run'])),'auto')
        heat=self.core.start(dict(self.key,parent=initial['study'],thermal={'htc':1000,'pcm_cp':2000}))
        self.parent=self.wait(self.go(heat,'launch'))
        self.assertEqual(self.parent['status'],'blocked')
        self.req=dict(self.key,parent=self.parent['study'],explore=SETTINGS,budget=2)

    def go(self,s,action,**kw):
        return self.core.advance(dict(study=s['study'],seq=s['seq'],action=action,**kw))

    def wait(self,s):
        for _ in range(160):
            if s['status']!='running':
                return s
            time.sleep(.02)
            s=self.go(s,'collect')
        self.fail('review not complete')

    def test_supply_limit_prevents_wasted_solver(self):
        s=self.core.start(dict(self.req,explore=SETTINGS|dict(objective='conservative')))
        self.assertEqual(s['status'],'blocked')
        self.assertEqual(s['used'],0)
        self.assertLess(s['campaign']['bounds']['conservative_ceiling_kwh'],80)
        self.assertEqual(self.solver.call_count,1)

    @patch('agent_core.exploration.estimate',side_effect=surrogate)
    def test_forecast_before_permission_then_feedback_and_reuse(self,est):
        s=self.core.start(self.req)
        self.assertEqual(s['status'],'solver')
        self.assertEqual(s['campaign']['selected'],'area')
        self.assertEqual(s['campaign']['target_kwh'],76)
        self.assertEqual(self.solver.call_count,1)
        self.assertTrue(s['campaign']['candidates'][0]['hypothesis'])
        with self.assertRaises(ValueError):
            self.go(s,'auto')
        with self.assertRaises(ValueError):
            self.go(s,'launch',area=200)
        done=self.wait(self.go(s,'launch'))
        self.assertEqual(done['status'],'tested')
        t=done['campaign']['trials'][0]
        self.assertTrue(t['supported'])
        self.assertAlmostEqual(t['upper_kwh'],79.2)
        self.assertAlmostEqual(t['missing_kwh'],.8)
        self.assertEqual(done['used'],1)
        self.assertEqual(self.solver.call_count,2)
        self.assertIn(s['study'],[c['study'] for c in self.core.read(self.parent['study'])['followups']])
        again=self.core.start(self.req)
        self.assertEqual(again['status'],'ready')
        copy=self.go(again,'step')
        self.assertEqual(copy['status'],'tested')
        self.assertTrue(copy['campaign']['trials'][0]['reused'])
        self.assertEqual(self.solver.call_count,2)

    @patch('agent_core.exploration.estimate',side_effect=surrogate)
    def test_reselect_after_negative_and_pause(self,est):
        s=self.core.start(self.req)
        s=self.go(s,'choose',choice='htc')
        self.assertEqual(s['used'],0)
        self.assertEqual(s['campaign']['selected'],'htc')
        s=self.go(self.go(s,'pause'),'resume')
        self.assertEqual(s['campaign']['selected'],'htc')
        s=self.wait(self.go(s,'launch'))
        self.assertEqual(s['status'],'solver')
        self.assertEqual(s['campaign']['selected'],'area')
        self.assertFalse(s['campaign']['trials'][0]['supported'])
        self.assertEqual(s['route']['inputs']['htc'],1000)
        self.assertNotIn('audit',s)
        self.assertNotIn('impact',self.core.read(s['study']))
        self.assertEqual(s['used'],1)
        self.assertEqual(self.solver.call_count,2)
        done=self.wait(self.go(s,'launch'))
        self.assertEqual(done['status'],'tested')
        self.assertEqual(done['used'],2)
        self.assertEqual(self.solver.call_count,3)
        with self.assertRaises(Conflict):
            self.go(s,'launch')

    @patch('agent_core.exploration.estimate',side_effect=surrogate)
    def test_version_mismatch_and_bad_baseline_are_blocked(self,est):
        s=self.core.start(self.req)
        run=self.parent['events'][-1]['run']
        (pcm.OUTPUT/run/'console.log').write_text('changed')
        with self.assertRaises(ValueError):
            self.go(s,'launch')
        self.assertEqual(self.solver.call_count,1)
        with self.assertRaises(ValueError):
            self.core.start(self.req)
        self.db.save(self.db.get(self.key['id']))
        with self.assertRaises(Conflict):
            self.go(s,'launch')

    def test_strict_user_constraints(self):
        for value in [dict(factors=['shell']),dict(factors=[]),dict(factors=['area','area']),
                      dict(recovery=True),dict(recovery=1.1),dict(objective='run'),dict(charge_kw=90)]:
            with self.assertRaises(ValueError):
                self.core.start(dict(self.req,explore=SETTINGS|value))
        with self.assertRaises(ValueError):
            self.core.start(dict(self.req,parent=self.parent['parent']))
        self.assertEqual(self.solver.call_count,1)

    @patch('agent_core.exploration.estimate',side_effect=surrogate)
    def test_codex_may_recommend_but_not_authorize(self,est):
        s=self.core.start(self.req)
        advice=dict(choice='htc',reason='控制材料用量。',hypothesis='库存受膜阻限制。')
        with patch('codex_bridge.ask',return_value={'text':json.dumps(advice)}) as ai:
            s=self.go(s,'advise')
            sent=str(ai.call_args)
            self.assertNotIn(self.key['id'],sent)
            self.assertNotIn(BASE['source'],sent)
            self.assertIn('trial_target_kwh',sent)
        self.assertEqual(s['campaign']['selected'],'area')
        self.assertEqual(s['advice'],advice)
        self.assertEqual(self.solver.call_count,1)
        with self.assertRaises(ValueError):
            self.go(s,'choose',choice='order')
        s=self.go(s,'choose',choice='htc')
        self.assertEqual(s['status'],'solver')
        self.assertEqual(s['used'],0)

    def test_screen_depends_on_baseline_and_estimates(self):
        with patch('agent_core.exploration.estimate',side_effect=lambda p:surrogate(p|dict(area=50))):
            wrong=self.core.start(self.req)
        self.assertEqual(wrong['campaign']['selected'],'htc')
        with patch('agent_core.exploration.estimate',side_effect=lambda p:surrogate(p|dict(area=55))):
            self.assertEqual(self.core.start(self.req)['status'],'review')
        valid=surrogate(BASE|dict(htc=1000))
        for invalid in [{'input_kwh':90},valid|dict(latent_kwh=30),valid|dict(usable_kwh=20),
                        {k:v for k,v in valid.items() if k!='refinement_error'}]:
            with patch('agent_core.exploration.estimate',return_value=invalid):
                self.assertEqual(self.core.start(self.req)['status'],'review')
        self.assertEqual(self.solver.call_count,1)

    @patch('agent_core.exploration.estimate',side_effect=surrogate)
    def test_failed_second_audit_preserves_only_the_first_valid_trial(self,est):
        s=self.go(self.core.start(self.req),'choose',choice='htc')
        s=self.wait(self.go(s,'launch'))
        def altered(p,run_id):
            result=fake_solver(p,run_id)
            (pcm.OUTPUT/run_id/'PmPcm.java').write_text('changed')
            return result
        self.solver.side_effect=altered
        done=self.wait(self.go(s,'launch'))
        self.assertEqual(done['status'],'review')
        self.assertFalse(done['audit']['ok'])
        self.assertNotIn('impact',done)
        self.assertIsNone(done['campaign']['selected'])
        self.assertEqual([t['factor'] for t in done['campaign']['trials']],['htc'])
        self.assertAlmostEqual(done['campaign']['trials'][0]['impact']['missing_kwh'],6.4)

    @patch('agent_core.exploration.estimate',side_effect=lambda p:surrogate(p,94))
    def test_misprediction_stops_replanning(self,est):
        s=self.core.start(self.req)
        self.assertEqual(s['campaign']['selected'],'area')
        done=self.wait(self.go(s,'launch'))
        self.assertEqual(done['status'],'review')
        self.assertTrue(done['audit']['ok'])
        trial=done['campaign']['trials'][0]
        self.assertAlmostEqual(trial['predicted_kwh'],75.2)
        self.assertAlmostEqual(trial['observed_kwh'],79.2)
        self.assertAlmostEqual(trial['discrepancy_kwh'],4)
        self.assertIsNone(trial['supported'])
        self.assertFalse(done['options'])
        with self.assertRaises(ValueError):
            self.go(done,'launch')
        self.assertEqual(self.solver.call_count,2)

    @patch('agent_core.exploration.estimate',side_effect=surrogate)
    def test_borderline_does_not_decide_by_roundoff(self,est):
        s=self.core.start(dict(self.req,explore=SETTINGS|dict(recovery=.9)))
        done=self.wait(self.go(s,'launch'))
        self.assertEqual(done['status'],'review')
        trial=done['campaign']['trials'][0]
        self.assertTrue(trial['borderline'])
        self.assertIsNone(trial['supported'])
        self.assertFalse(done['options'])

    @patch('agent_core.exploration.estimate',side_effect=surrogate)
    def test_budget_stops_even_when_another_candidate_remains(self,est):
        s=self.core.start(dict(self.req,budget=1))
        s=self.go(s,'choose',choice='htc')
        done=self.wait(self.go(s,'launch'))
        self.assertEqual(done['status'],'tested')
        self.assertFalse(done['options'])
        self.assertEqual(self.solver.call_count,2)

    @patch('agent_core.exploration.estimate',side_effect=surrogate)
    def test_supply_probe_rechecks_evidence_and_never_resubmits(self,est):
        s=self.core.start(self.req)
        with self.assertRaises(ValueError):
            self.go(s,'probe')
        done=self.wait(self.go(s,'launch'))
        with self.assertRaises(ValueError):
            self.go(done,'probe',charge_kw=80)
        with patch('agent_core.exploration.estimate',side_effect=lambda p:surrogate(p,94)):
            with self.assertRaises(ValueError):
                self.go(done,'probe')
        final=self.go(done,'probe')
        self.assertIn('supply_probe',final['campaign'])
        self.assertEqual(final['status'],'tested')
        for field in ('used','spec','window','route','summary','impact'):
            self.assertEqual(done[field],final[field])
        self.assertEqual(self.solver.call_count,2)
        with self.assertRaises(ValueError):
            self.go(final,'probe')
        copy=self.go(self.core.start(self.req),'step')
        (pcm.OUTPUT/copy['campaign']['trials'][0]['run']/'PmPcm.java').write_text('changed')
        with self.assertRaises(ValueError):
            self.go(copy,'probe')


class SupplyProbeTests(unittest.TestCase):
    def test_forecast_does_not_conflate_gross_and_net_heat(self):
        from agent_core.exploration import supply_probe
        p=BASE|dict(area=55,htc=1000,pcm_cp=2000,hours=2,charge_kw=50)
        result=supply_probe(p,.8,80,.4,dict(conservative_kwh=69.794,upper_kwh=77.447,input_kwh=96.808))
        self.assertEqual(p['hours'],2)
        self.assertEqual(p['charge_kw'],50)
        self.assertEqual(result['recommended'],'hours')
        hours=result['hours']
        self.assertAlmostEqual(hours[-1]['value'],2.8)
        self.assertGreater(hours[-1]['conservative_kwh'],80.4)
        self.assertLess(hours[-2]['conservative_kwh'],80)
        self.assertEqual(result['charge_kw'][-1]['value'],100)
        self.assertLess(result['charge_kw'][-1]['conservative_kwh'],80.4)
        self.assertAlmostEqual(hours[-1]['supply_kwh'],140)
        self.assertLess(hours[-1]['input_kwh'],140)
