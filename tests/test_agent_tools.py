import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import threading
import unittest
from unittest.mock import patch

from agent_core.orchestrator import Research
from lab import Lab
from workbench import Store, Conflict

PLATE = dict(area=50,thickness=50,fraction=.5,eps_a=.85,eps_b=.97,k_a=15,k_b=5,
             density=800,latent=200,utilization=.8,delta=8,source='演示假设')
TARGET = dict(area=20,mu=2,l1=6,l2=4,extra=3,fluid='水',temperature=25,
              layers={'k1':dict(sample='A',direction='x'),'k2':dict(sample='B',direction='x')})
CELL = dict(axis='x',pitch_mm=2,ratio=.08)
THERMAL = dict(htc=1000,pcm_cp=2000)


class ToolStudyTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db=Store(Path(tmp.name)/'study.db')
        self.lab=Lab(self.db)
        self.core=Research(self.lab)
        self.examples=json.loads(Path('templates.json').read_text(encoding='utf-8'))
        self.spec=dict(kind='cooling',flow=6,load=2,inlet=25,max_temp=65,pump=22,other=12,
                       evidence='missing',candidates=[])
        self.key=self.save(dict(name='测试冷板',spec=self.spec))

    def save(self,design):
        d=self.db.save(design)
        return dict(id=d['id'],revision=1)

    def go(self,s,action,**kwargs):
        return self.core.advance(dict(study=s['study'],seq=s['seq'],action=action,**kwargs))

    def add(self,sample,K):
        return self.lab.evidence.add(dict(sample=sample,material='Cu',direction='x',fluid='水',
            temperature=25,speed_min=.05,speed_max=.1,permeability=K,origin='experiment',source='fixture'))

    def storage(self):
        key=self.save(self.examples[2])
        seed=self.lab.start(dict(key,plugin='copper-pcm',inputs=PLATE))
        source=self.core.start(dict(key,seed=seed['run'],lower=.79))
        source=self.go(self.go(source,'auto'),'approve')
        self.assertEqual(source['status'],'conditional')
        return dict(key,parent=source['study'],thermal=THERMAL)

    def test_no_solver_without_gap_or_eligible_geometry(self):
        met=self.save(self.examples[1])
        with patch.object(self.lab,'start',side_effect=AssertionError('solver')):
            s=self.core.start(dict(met,hydraulics=TARGET,cell=CELL))
            self.assertEqual(s['status'],'met')
            no_cell=self.core.start(dict(self.key,hydraulics=TARGET))
            self.assertEqual(no_cell['status'],'waiting')
            self.assertEqual(no_cell['used'],0)
            self.add('A',1e-11)
            blocked=self.core.start(dict(self.key,hydraulics=TARGET,cell=CELL))
            self.assertEqual(blocked['status'],'blocked')
            self.assertFalse(blocked['options'])

    def test_local_records_win_over_pore_solver_and_are_audited(self):
        self.add('A',2e-10)
        self.add('B',1e-10)
        s=self.core.start(dict(self.key,hydraulics=TARGET,cell=CELL))
        self.assertEqual(s['status'],'ready')
        self.assertEqual(s['options'][0]['tool'],'foam-pressure')
        done=self.go(s,'auto')
        self.assertEqual(done['status'],'conditional')
        self.assertEqual(done['audit']['metrics']['margin'],0)
        self.assertTrue(done['audit']['metrics']['passes'])
        self.assertEqual(done['used'],1)
        self.assertEqual(self.db.get(self.key['id'])['spec'],self.spec)
        self.assertEqual(len(self.lab.list(self.key['id'],1)),1)
        self.assertNotIn('copper-flow',[e.get('tool') for e in done['events']])

    def test_conflicts_and_new_evidence_before_launch(self):
        req=dict(self.key,hydraulics=TARGET,cell=CELL)
        self.add('A',2e-10)
        s=self.core.start(req)
        self.assertEqual(s['status'],'solver')
        self.assertEqual(s['route']['tool'],'copper-flow')
        self.assertAlmostEqual(s['match']['min_k']['k2'],1e-10)
        b=self.add('B',1e-10)
        with patch.object(self.lab,'start',side_effect=AssertionError('stale action')):
            s=self.go(s,'launch')
        self.assertEqual(s['status'],'ready')
        self.assertEqual(s['used'],0)
        self.add('B',2e-10)
        self.assertEqual(self.core.start(req)['status'],'waiting')
        req['hydraulics']=dict(TARGET,layers={**TARGET['layers'],'k2':dict(TARGET['layers']['k2'],id=b['id'])})
        self.assertEqual(self.core.start(req)['status'],'ready')

    def test_running_recover_review_no_implicit_retry(self):
        req=dict(self.key,hydraulics=TARGET,cell=CELL)
        s=self.core.start(req)
        for action in ['auto','step','approve']:
            with self.assertRaises(ValueError):
                self.go(s,action)
        with self.assertRaises(ValueError):
            self.go(s,'launch',inputs={'pitch_mm':1})
        release=threading.Event()
        def delayed(*args,**kwargs):
            release.wait(5)
            return {'ok':True,'detail':'missing raw data'}
        with patch('scripts.pore_study.run',side_effect=delayed):
            running=self.go(s,'launch')
            release.set()
            self.assertEqual(running['status'],'running')
            self.assertEqual(running['used'],1)
            self.assertEqual(running['route']['inputs']['study'],'mesh')
            with self.assertRaises(Conflict):
                self.go(s,'launch')
            self.core=Research(self.lab)
            done=self.wait(running)
            self.assertEqual(done['status'],'review')
            self.assertFalse(done['audit']['ok'])
            self.assertEqual(len(self.lab.evidence.list()),0)
            again=self.core.start(req)
            self.assertEqual(again['status'],'ready')
            done=self.go(again,'auto')
            self.assertEqual(done['status'],'review')
            self.assertEqual(len(self.lab.list(self.key['id'],1)),1)

    def wait(self,s):
        for _ in range(100):
            s=self.go(s,'collect')
            if s['status']!='running':
                return s
            time.sleep(.02)
        self.fail('did not finish')

    def test_thermal_uses_reviewed_candidate_not_original_design(self):
        request=self.storage()
        low=self.core.start(dict(request,thermal=dict(THERMAL,htc=10)))
        self.assertEqual(low['status'],'blocked')
        self.assertEqual(low['used'],0)
        self.assertAlmostEqual(low['window']['upper_kwh'],6.4)
        s=self.core.start(request)
        self.assertEqual(s['status'],'solver')
        self.assertEqual(s['route']['tool'],'pcm-transient')
        args=s['route']['inputs']
        self.assertEqual((args['fraction'],args['utilization']),(.4,.79))
        self.assertEqual((args['hours'],args['charge_kw']),(2,50))
        self.assertEqual(s['window']['required_kwh'],80)
        parent=self.core.read(request['parent'])
        self.assertEqual(parent['used'],4)
        self.assertEqual({item['study'] for item in parent['followups']},{low['study'],s['study']})
        with self.assertRaises(ValueError):
            self.core.start(dict(request,thermal=THERMAL|dict(charge_kw=1000)))
        with self.assertRaises(ValueError):
            self.core.start(dict(request,id=self.key['id']))
        with self.assertRaises(ValueError):
            self.lab.start(dict(self.key,plugin='pcm-transient',inputs=args))

    def test_solver_refuses_lost_revision(self):
        s=self.core.start(dict(self.key,hydraulics=TARGET,cell=CELL))
        self.db.save(self.db.get(self.key['id']))
        with self.assertRaises(Conflict):
            self.go(s,'launch')
        self.assertTrue(self.core.read(s['study'])['readonly'])

    def test_server_collects_failed_job_without_an_open_page(self):
        self.core=Research(self.lab,auto_review=True)
        s=self.core.start(dict(self.key,hydraulics=TARGET,cell=CELL))
        release=threading.Event()
        def delayed(*args,**kwargs):
            release.wait(5)
            return {'ok':False,'detail':'模拟求解中断'}
        with patch('scripts.pore_study.run',side_effect=delayed):
            running=self.go(s,'launch')
            release.set()
            self.assertEqual(running['status'],'running')
            for _ in range(120):
                done=self.core.read(s['study'])
                if done['status']!='running':
                    break
                time.sleep(.025)
        self.assertEqual(done['status'],'review')
        self.assertIn('模拟求解中断',done['summary'])
        self.assertEqual(done['used'],1)
        self.assertEqual(len(self.lab.list(s['project'],1)),1)

    def test_extra_solver_parameters_rejected(self):
        for req in [dict(hydraulics=TARGET,cell=CELL|dict(size=128)),dict(cell=CELL),
                    dict(hydraulics=TARGET,cell=dict(CELL,axis='z')),dict(thermal=THERMAL),
                    dict(hydraulics=TARGET,parent='0'*32)]:
            with self.assertRaises(ValueError):
                self.core.start(dict(self.key,**req))
