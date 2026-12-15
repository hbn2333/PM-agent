"""A solver result can transfer. Its old project verdict cannot."""
import json
from functools import partial
from types import SimpleNamespace
from unittest.mock import Mock, patch
import unittest

import test_exploration as archive
import test_agent_tools as tools
import test_flow_review as raw
from agent_core import routing

class ThermalTransferTests(unittest.TestCase):
    setUp=archive.ExplorationTests.setUp
    wait=archive.ExplorationTests.wait
    go=archive.ExplorationTests.go

    def other(self,htc=1000):
        spec=dict(kind='storage',evidence='none',efficiency=.87,periods=[
            dict(hours=2,supply=100,demand=50),dict(hours=2,supply=0,demand=38)])
        row=self.db.save(dict(name='另一套供需',spec=spec))
        self.second=dict(id=row['id'],revision=1)
        seed=self.lab.start(dict(self.second,plugin='copper-pcm',inputs=archive.BASE|dict(source='新版条件')))
        control=self.go(self.core.start(dict(self.second,seed=seed['run'])),'auto')
        self.assertEqual(control['status'],'conditional')
        self.assertEqual(control['replay']['name'],'分层 A+B')
        self.request=dict(self.second,parent=control['study'],thermal=dict(htc=htc,pcm_cp=2000))
        return self.core.start(self.request)

    def test_different_dispatch_reuses_raw_model_and_recomputes_verdict(self):
        s=self.other()
        self.assertEqual(s['status'],'ready')
        old=self.parent['events'][-1]['run']
        self.assertEqual(s['route']['reuse'],old)
        self.assertNotEqual(s['route']['inputs']['source'],self.parent['route']['inputs']['source'])
        self.assertEqual(s['route']['memory']['exact']['scope'],'project')
        self.assertEqual(s['window']['required_kwh'],76)
        with self.assertRaises(ValueError):
            self.go(s,'launch')
        result=self.go(s,'step')
        self.assertEqual(result['status'],'conditional')
        self.assertEqual(result['events'][-1]['origin']['run'],old)
        self.assertEqual(result['audit']['metrics']['upper_kwh'],90*.87)
        self.assertEqual(result['impact']['missing_kwh'],0)
        plan=result['next_test']
        self.assertEqual(plan['action'],'measure_release')
        self.assertEqual(plan['minimum_kwh'],76)
        self.assertLess(plan['conservative_ceiling_kwh'],76)
        self.assertGreater(plan['minimum_input_kwh'],100)
        self.assertTrue(plan['supply_limited'])
        self.assertEqual(plan['binding_period'],2)
        self.assertAlmostEqual(plan['conservative_gap_kwh'],76-90*.91*.79)
        self.assertEqual(self.parent['next_test']['action'],'change_charge')
        self.assertEqual(self.core.read(s['study'])['next_test'],plan)
        self.assertAlmostEqual(self.parent['impact']['missing_kwh'],8)
        self.assertEqual(self.solver.call_count,1)
        self.assertFalse(any(r['name'].startswith('COMSOL') for r in self.lab.list(s['project'],1)))
        with patch('agent_core.exploration.estimate',side_effect=archive.surrogate):
            follow=self.core.start(dict(self.second,parent=result['study'],inquiry=dict(
                question='能否继续改善？',metric='conservative_kwh',gain_kwh=1,fixed_material=True)))
        self.assertEqual(follow['campaign']['base']['run'],old)
        self.assertEqual(follow['campaign']['base']['window']['efficiency'],.87)
        self.assertNotIn(self.key['id'],json.dumps(follow['campaign']['context']))

    def test_physics_change_is_explained_and_never_borrowed(self):
        changed=self.other(1001)
        self.assertEqual(changed['status'],'solver')
        self.assertIsNone(changed['route']['reuse'])
        self.assertIn('htc',changed['route']['memory']['near'][0]['fields'])
        prior=self.lab.read(self.parent['events'][-1]['run'])
        with self.assertRaises(ValueError):
            routing.audit(self.lab,changed,prior)
        self.assertEqual(self.solver.call_count,1)

    def test_damage_after_selection_stops_without_restarting(self):
        s=self.other()
        old=self.parent['events'][-1]['run']
        (archive.pcm.OUTPUT/old/'console.log').write_text('changed')
        result=self.go(s,'step')
        self.assertEqual(result['status'],'review')
        self.assertFalse(result['audit']['ok'])
        self.assertEqual(self.solver.call_count,1)
        self.assertNotIn('impact',result)
        self.assertNotIn('next_test',result)

    def test_later_surplus_cannot_repair_an_earlier_deficit(self):
        from agent_core.next_test import heat
        periods=[dict(hours=2,supply=50,demand=0),
                 dict(hours=1,supply=0,demand=45),dict(hours=2,supply=50,demand=0),
                 dict(hours=1,supply=0,demand=35)]
        p=self.parent['route']['inputs']
        w=self.parent['window']
        plan=heat(dict(efficiency=.8,periods=periods),w,p,47,44)
        self.assertEqual(plan['minimum_kwh'],45)
        self.assertEqual(plan['binding_period'],2)
        self.assertEqual(plan['conservative_gap_kwh'],1)
        self.assertEqual(heat(dict(efficiency=.8,periods=periods),w,p,51,45)['action'],'verify_power')

    def test_broken_archive_never_converts_into_a_new_solver_request(self):
        old=self.parent['events'][-1]['run']
        for raw in ('{','null','[]'):
            with self.subTest(raw=raw):
                with self.db.connect() as db:
                    db.execute("UPDATE experiments SET result=? WHERE run=?",(raw,old))
                s=self.go(self.other(),'step')
                self.assertEqual(s['status'],'review')
                self.assertFalse(s['audit']['ok'])
                self.assertEqual(s['events'][-1]['run'],old)
                self.assertEqual(self.solver.call_count,1)

    @patch('agent_core.exploration.estimate',side_effect=archive.surrogate)
    def test_cached_below_target_trial_stops_if_original_review_disappears(self,est):
        source=self.wait(self.go(self.core.start(self.req),'launch'))
        heat=self.go(self.other(),'step')
        branch=self.core.start(dict(self.second,parent=heat['study'],inquiry=dict(question='增加板面积',
           metric='conservative_kwh',gain_kwh=7.4,fixed_material=False)))
        proposal=dict(hypothesis='增大迎热面积',mechanism='增大受热面',falsifier='无提升',factor='area',value=55)
        planned=self.go(branch,'submit',proposal=proposal)
        self.assertEqual(planned['status'],'ready')
        with self.db.connect() as db:
            db.execute('DELETE FROM studies WHERE study=?',(source['study'],))
        revised=self.go(planned,'step')
        self.assertEqual(revised['status'],'waiting')
        self.assertNotIn('route',revised)
        with self.assertRaises(ValueError):
            self.go(revised,'launch')
        self.assertEqual(self.solver.call_count,2)

    @patch('agent_core.exploration.estimate',side_effect=archive.surrogate)
    def test_cross_project_trial_can_seed_a_later_inquiry(self,est):
        tested=self.wait(self.go(self.core.start(self.req),'launch'))
        heat=self.go(self.other(),'step')
        branch=self.core.start(dict(self.second,parent=heat['study'],inquiry=dict(question='增加板面积',
           metric='conservative_kwh',gain_kwh=1,fixed_material=False)))
        proposal=dict(hypothesis='增大迎热面积',mechanism='增大受热面',falsifier='无提升',factor='area',value=55)
        selected=self.go(branch,'submit',proposal=proposal)
        self.assertEqual(selected['status'],'ready')
        done=self.go(selected,'step')
        self.assertEqual(done['status'],'tested')
        t=done['campaign']['trials'][0]
        self.assertEqual(t['run'],tested['campaign']['trials'][0]['run'])
        self.assertTrue(t['reused'])
        self.assertEqual(t['origin']['scope'],'project')
        child=self.core.start(dict(self.second,parent=done['study'],inquiry=branch['inquiry']|dict(gain_kwh=.6)))
        self.assertEqual(child['campaign']['base']['run'],t['run'])
        self.assertEqual(self.solver.call_count,2)


class FlowChainTests(unittest.TestCase):
    setUp=tools.ToolStudyTests.setUp
    save=tools.ToolStudyTests.save
    add=tools.ToolStudyTests.add
    wait=tools.ToolStudyTests.wait
    go=tools.ToolStudyTests.go

    def simulate(self,usable=True,budget=2,chain=True):
        # Supply synthetic fields in a temporary run directory. Both independent
        # reviewers and the downstream pressure plugin execute their normal code.
        output=self.db.path.parent
        def scale(n,force):
            return .0025 if usable or n!=48 else .00225
        self.engine=Mock(side_effect=partial(raw.FlowReviewTests.synthetic,output,scale=scale))
        self.enterContext(patch.dict('lab.PILOTS',{'copper-flow':SimpleNamespace(
            validate=raw.pore_study.validate,run=self.engine)}))
        self.enterContext(patch('agent_core.flow_review.review_flow',partial(raw.review_flow,output=output)))
        self.request=dict(self.key,hydraulics=tools.TARGET,cell=tools.CELL,budget=budget,chain=chain)
        start=self.core.start(self.request)
        self.assertEqual(start['status'],'solver')
        self.assertEqual(start['used'],0)
        launched=self.go(start,'launch')
        return self.wait(launched) if launched['status']=='running' else launched

    def test_usable_ideal_k_flows_to_pressure_without_material_promotion(self):
        done=self.simulate()
        self.assertEqual(done['used'],2)
        self.assertEqual(done['status'],'waiting')
        self.assertEqual(done['route']['tool'],'copper-flow')
        self.assertEqual(done['component']['tool'],'foam-pressure')
        self.assertTrue(done['component']['audit']['ok'])
        self.assertFalse(done['component']['audit']['metrics']['sample_eligible'])
        self.assertAlmostEqual(done['component']['audit']['metrics']['plate'],8)
        self.assertAlmostEqual(done['component']['audit']['metrics']['margin'],2)
        self.assertEqual(self.lab.evidence.list(),[])
        self.assertEqual(self.engine.call_count,1)
        self.assertEqual(len(self.lab.list(done['project'],1)),2)

    def test_broken_velocity_field_prevents_downstream_reuse(self):
        done=self.simulate()
        other=self.save(dict(name='泵压更改',spec=dict(self.spec,pump=18)))
        ready=self.core.start(self.request|other)
        self.assertEqual(ready['status'],'ready')
        folder=self.db.path.parent/ready['route']['reuse']
        next(folder.glob('case-*/velocity.npy')).write_bytes(b'broken')
        failed=self.go(ready,'step')
        self.assertTrue(done['audit']['ok'])
        self.assertFalse(failed['audit']['ok'])
        self.assertNotIn('component',failed)
        self.assertEqual(self.lab.list(other['id'],1),[])
        self.assertEqual(self.engine.call_count,1)

    def test_negative_lbm_is_reaudited_but_never_promoted(self):
        first=self.simulate(False)
        self.assertEqual(first['status'],'review')
        second=self.save(dict(name='另一冷板',spec=dict(self.spec,pump=33)))
        req=self.request|second
        other=self.core.start(req)
        self.assertEqual(other['status'],'ready')
        reviewed=self.go(other,'step')
        self.assertEqual(reviewed['status'],'review')
        self.assertEqual(reviewed['used'],1)
        self.assertEqual(reviewed['next_test']['max_plate_kpa'],21)
        self.assertAlmostEqual(reviewed['next_test']['min_keq_m2'],1e-6/18000,places=17)
        self.assertNotIn('component',reviewed)
        self.assertEqual(self.lab.list(second['id'],1),[])
        self.assertEqual(self.engine.call_count,1)

    def test_changed_pump_recomputes_the_component_on_reuse(self):
        first=self.simulate()
        second=self.save(dict(name='另一套泵压',spec=dict(self.spec,pump=18)))
        other=self.core.start(self.request|second)
        reviewed=self.go(other,'step')
        self.assertEqual(reviewed['status'],'waiting')
        self.assertAlmostEqual(reviewed['component']['audit']['metrics']['margin'],-2)
        self.assertEqual(len(self.lab.list(second['id'],1)),1)
        self.assertEqual(self.engine.call_count,1)
        self.assertEqual(self.lab.evidence.list(),[])

    def test_pressure_plan_is_valid_without_any_solver_evidence(self):
        s=self.core.start(dict(self.key,hydraulics=tools.TARGET))
        self.assertEqual(s['next_test']['action'],'measure_plate')
        self.assertEqual(s['next_test']['max_plate_kpa'],10)
        self.assertAlmostEqual(s['next_test']['min_keq_m2'],1e-6/7000,places=17)
        self.add('A',1e-11)
        blocked=self.core.start(dict(self.key,hydraulics=tools.TARGET))
        self.assertEqual(blocked['status'],'blocked')
        self.assertNotIn('next_test',blocked)

    def test_boundaries_require_scope_and_budget(self):
        with self.assertRaises(ValueError):
            self.core.start(dict(self.key,hydraulics=tools.TARGET,chain=True))
        with self.assertRaises(ValueError):
            self.core.start(dict(self.key,hydraulics=tools.TARGET,cell=tools.CELL,chain='yes'))
        first=self.simulate(budget=1)
        self.assertNotIn('component',first)
        self.assertEqual(first['used'],1)
        other=self.go(self.core.start(self.request|dict(budget=2,chain=False)),'step')
        self.assertNotIn('component',other)
        self.assertEqual(other['used'],1)
