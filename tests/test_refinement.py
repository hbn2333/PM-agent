"""A diagnosed mesh problem can consume at most one authorized extension."""
import unittest
from unittest.mock import patch
from functools import partial
import test_research_memory as base
from agent_core import flow_review, solver_memory
from workbench import Conflict


class RefineStudyTests(unittest.TestCase):
    setUp=base.FlowChainTests.setUp
    go=base.FlowChainTests.go
    save=base.FlowChainTests.save
    add=base.FlowChainTests.add
    wait=base.FlowChainTests.wait
    simulate=base.FlowChainTests.simulate

    def prepare(self, chain=True):
        source=self.simulate(False,chain=chain)
        self.source=source
        self.extension=dict(self.key,parent=source['study'],refinement=True,budget=2)
        self.assertEqual(source['diagnosis']['action'],'refine')
        self.assertEqual(source['diagnosis']['cost']['drives'],3)
        self.assertEqual(source['diagnosis']['cost']['max_steps'],12000)
        self.assertEqual([g['size'] for g in source['diagnosis']['grids']],[24,32,48])
        self.enterContext(patch('agent_core.flow_review.review_refinement',
            partial(flow_review.review_refinement,output=self.db.path.parent)))
        return self.core.start(self.extension)

    def launch(self,planned,scale=.00225):
        self.engine.side_effect=partial(base.raw.FlowReviewTests.synthetic,self.db.path.parent,
                                        scale=lambda size,force:scale)
        result=self.go(planned,'launch')
        return self.wait(result) if result['status']=='running' else result

    def test_match_64_only_after_confirmed_diagnosis_then_reuse(self):
        planned=self.prepare()
        self.assertEqual(planned['status'],'solver')
        self.assertEqual(planned['used'],0)
        self.assertEqual(planned['route']['inputs'],dict(base.tools.CELL,
             size=64,study='single',reuse=False,max_steps=12000))
        self.assertEqual(self.engine.call_count,1)
        for action in ('auto','step'):
            with self.assertRaises(ValueError):
                self.go(planned,action)
        with self.assertRaises(ValueError):
            self.lab.start(dict(self.key,plugin='copper-flow',inputs=planned['route']['inputs']))
        paused=self.go(planned,'pause')
        resumed=self.go(paused,'resume')
        done=self.launch(resumed)
        self.assertEqual(done['status'],'waiting',done['summary'])
        self.assertEqual(done['audit']['metrics']['trials'],12)
        self.assertEqual(done['diagnosis']['action'],'finish')
        self.assertEqual(done['used'],2)
        self.assertEqual(self.engine.call_count,2)
        self.assertFalse(done['component']['audit']['sample_eligible'])
        self.assertAlmostEqual(done['component']['audit']['metrics']['plate'],3+1e-6/1.8e-10/1000)
        self.assertEqual(done['next_test']['priority'],'porous')
        self.assertAlmostEqual(done['next_test']['porous_loss_pa'],1e-6/1.8e-10)
        self.assertEqual(self.lab.evidence.list(),[])
        self.assertEqual(self.core.read(self.source['study'])['followups'][0]['study'],done['study'])
        with self.assertRaises(Conflict):
            self.go(resumed,'launch')
        again=self.core.start(dict(self.extension,budget=1))
        self.assertEqual(again['status'],'ready')
        audit=self.go(again,'step')
        self.assertTrue(audit['audit']['usable'])
        self.assertNotIn('component',audit)
        self.assertEqual(self.engine.call_count,2)

    def test_disagreeing_grids_stop_and_cannot_nest(self):
        done=self.launch(self.prepare(),.0025)
        self.assertEqual(done['diagnosis']['action'],'stop')
        self.assertEqual(done['used'],1)
        self.assertEqual(done['status'],'review')
        self.assertFalse(done['audit']['usable'])
        self.assertNotIn('permeability_m2',done['audit']['metrics'])
        self.assertNotIn('component',done)
        with self.assertRaises(ValueError):
            self.core.start(dict(self.extension,parent=done['study']))

    def test_do_not_escalate_when_base_already_usable_or_input_is_forged(self):
        passed=self.simulate()
        self.assertEqual(passed['diagnosis']['action'],'finish')
        req=dict(self.key,parent=passed['study'],refinement=True)
        for arg in [req,dict(req,refinement=1),dict(req,cell=base.tools.CELL),
                    dict(req,chain=True),dict(req,size=128)]:
            with self.assertRaises(ValueError):
                self.core.start(arg)
        self.assertEqual(self.engine.call_count,1)

    def test_changed_evidence_pauses_before_spending(self):
        planned=self.prepare()
        self.add('A',2e-10)
        self.add('B',2e-10)
        changed=self.go(planned,'launch')
        self.assertEqual(changed['status'],'waiting')
        self.assertNotIn('route',changed)
        self.assertEqual(self.engine.call_count,1)

    def test_raw_field_change_blocks_launch(self):
        planned=self.prepare()
        folder=self.db.path.parent/planned['baseline']['run']
        next(folder.glob('case-*/velocity.npy')).write_bytes(b'damaged')
        with self.assertRaises(ValueError):
            self.go(planned,'launch')
        self.assertEqual(self.engine.call_count,1)

    def test_no_automatic_pressure_if_original_authorization_was_absent(self):
        done=self.launch(self.prepare(chain=False))
        self.assertEqual(done['used'],1)
        self.assertTrue(done['audit']['usable'])
        self.assertNotIn('component',done)

    def test_interruption_does_not_lock_out_a_new_authorized_attempt(self):
        planned=self.prepare()
        self.engine.side_effect=lambda p,**kw:dict(ok=True,run_id=kw['run_id'],status='stopped',detail='请求停止')
        pending=self.go(planned,'launch')
        done=self.wait(pending) if pending['status']=='running' else pending
        self.assertEqual(done['status'],'stopped')
        self.assertNotIn('component',done)
        run=next(e['run'] for e in done['events'] if e['action']=='audit')
        self.assertEqual(self.lab.read(run)['state'],'interrupted')
        with self.db.connect() as db:
            db.execute("UPDATE experiments SET state='finished' WHERE run=?",(run,))
        again=self.core.start(self.extension)
        self.assertEqual(again['status'],'solver')
        self.assertIsNone(again['route']['reuse'])
        self.assertEqual(self.engine.call_count,2)

    def test_damage_to_base_during_run_blocks_transfer(self):
        planned=self.prepare()
        folder=self.db.path.parent/planned['baseline']['run']
        solve=partial(base.raw.FlowReviewTests.synthetic,self.db.path.parent,scale=lambda n,f:.00225)
        def tampered(*args,**kw):
            result=solve(*args,**kw)
            next(folder.glob('case-*/monitor.csv')).write_bytes(b'damaged')
            return result
        self.engine.side_effect=tampered
        pending=self.go(planned,'launch')
        done=self.wait(pending) if pending['status']=='running' else pending
        self.assertFalse(done['audit']['ok'])
        self.assertNotIn('component',done)
        self.assertEqual(done['status'],'review')


class CompatibilityTests(unittest.TestCase):
    def test_specific_driver_upgrade_is_directional(self):
        prior=solver_memory.FLOW_V1
        current=solver_memory.FLOW_V2
        args=base.raw.pore_study.validate(base.tools.CELL)
        allowed=solver_memory.compatible
        self.assertNotEqual(prior,current)
        self.assertTrue(allowed('copper-flow',prior,current,args))
        for name,old,new,p in [
            ('pcm-transient',prior,current,args),
            ('copper-flow',current,prior,args),
            ('copper-flow',prior,'a'*64,args),
            ('copper-flow',prior,current,dict(args,size=64)),
            ('copper-flow',prior,current,dict(args,study='single'))]:
            self.assertFalse(allowed(name,old,new,p))
        from plugin_host import catalog
        self.assertEqual(catalog()['copper-flow']['fingerprint'],current)

    def test_timing_estimate_uses_48_cubed_and_whole_windows(self):
        from agent_core.flow_cost import estimate
        stats=[dict(steps=3500,solver_seconds=v) for v in (3.,4.,5.)]
        budget=estimate(stats)
        self.assertEqual(budget['estimated_steps'],6300)
        self.assertEqual(budget['cell_updates'],64**3*6300*3)
        self.assertAlmostEqual(budget['estimated_seconds'],51.2,places=1)
        self.assertEqual(budget['timeout_seconds'],720)
        self.assertIsNone(estimate([dict(steps=3500)]*3)['estimated_seconds'])
        self.assertEqual(estimate([dict(steps=6000)]*3)['estimated_steps'],10700)

    def test_only_timing_is_calibrated_with_the_fine_run(self):
        from agent_core.flow_cost import calibrate,estimate
        old=estimate([dict(steps=3800,solver_seconds=6)]*3)
        reference=[dict(steps=5700,solver_seconds=t) for t in (26,26,26)]
        updated=calibrate(old,'d'*32,reference)
        self.assertAlmostEqual(updated['estimated_seconds'],93.1)
        self.assertEqual(updated['estimated_steps'],6800)
        self.assertEqual(updated['basis_run'],'d'*32)
        self.assertEqual(old['max_steps'],updated['max_steps'])
        self.assertEqual(old,calibrate(old,'d'*32,reference[:2]))
        for value in (0,-5,True,float('inf'),241):
            self.assertEqual(old,calibrate(old,'d'*32,reference[:2]+[dict(steps=30,solver_seconds=value)]))

    def test_diagnosis_distinguishes_mesh_reversal_and_loss_budget(self):
        from agent_core.next_test import pressure_priority
        from agent_core.refinement import trend
        data=dict(grids=[dict(k_m2=k) for k in (6e-8,5.4e-8,5.8e-8,5.79e-8)])
        self.assertEqual(trend(data),'reversal')
        self.assertNotEqual(trend(dict(grids=data['grids'][:2])),'reversal')
        a=dict(ok=True,usable=True,sample_eligible=False,metrics=dict(dp1=.01,dp2=.007,plate=3.017,margin=2.983,sample_eligible=False))
        r=pressure_priority(a)
        self.assertEqual(r['priority'],'extra')
        self.assertAlmostEqual(r['porous_loss_pa'],17)
        self.assertAlmostEqual(r['porous_share'],.017/3.017)
        self.assertFalse(pressure_priority(dict(a,ok=False)))
