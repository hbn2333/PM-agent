"""Version binding, interruption and evidence validity across plugin execution."""
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from lab import Lab
from workbench import Store, Conflict
from scripts import flow_pilot


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db=Store(Path(tmp.name)/'example.db')
        self.lab=Lab(self.db)
        s=dict(kind='cooling',load=1,inlet=20,max_temp=75,flow=6,pump=22,other=12,
               evidence='missing',candidates=[])
        self.design=self.db.save(dict(name='压降',spec=s))
        self.inputs=dict(flow=6,pump=22,other=12,extra=3,area=20,mu=2,l1=6,l2=4,k1=2e-10,k2=1e-10)
        self.request=dict(id=self.design['id'],revision=1,inputs=self.inputs,plugin='foam-pressure')
        self.item=dict(sample='A',material='Cu',direction='x',fluid='水',temperature=25,
                    speed_min=.05,speed_max=.1,permeability=2e-10,origin='experiment',source='测试记录')
        self.row=self.lab.evidence.add(self.item)
        self.refs=dict(fluid='水',temperature=25,layers={'k1':dict(id=self.row['id'],sample='A',direction='x')})

    def test_reuse_bound_to_actual_condition_and_value(self):
        proposal=self.lab.match(dict(flow=6,area=20,references=self.refs))
        self.assertEqual(proposal['speed'],.05)
        run=self.lab.start(dict(self.request,references=self.refs))
        self.assertEqual(run['result']['evidence'],proposal)
        self.assertEqual(run['result']['values']['margin'],0)
        self.assertEqual(self.db.get(self.design['id'])['result'],self.design['result'])
        for override in [dict(k1=1e-10),dict(flow=13),dict(area=10.0/2),dict(area=0),dict(k1=None)]:
            with self.assertRaises(ValueError):
                self.lab.start(dict(self.request,inputs=self.inputs|override,references=self.refs))
        self.assertEqual(len(self.lab.list(self.design['id'],1)),1)

    def test_bad_match_rejected(self):
        demo=self.lab.evidence.add(self.item | {'origin':'demo'})
        for props in [dict(fluid='其他'),dict(temperature=24),dict(layers={}),
                      dict(layers={'k3':self.refs['layers']['k1']}),
                      dict(layers={'k1':dict(id=demo['id'],sample='A',direction='x')})]:
            with self.assertRaises(ValueError):
                self.lab.match(dict(flow=6,area=20,references=self.refs|props))
        with self.assertRaises(ValueError):
            self.lab.start(dict(self.request,plugin='flow',inputs={},references=self.refs))

    def test_pause_and_trace_remain_on_original_revision(self):
        ready=threading.Event()
        def mocked(inputs, *,progress,stopped,run_id):
            progress(dict(run_id=run_id,current={'height':12},cases=[]))
            ready.set()
            for _ in range(400):
                if stopped():
                    return dict(run_id=run_id,status='stopped',ok=True,detail='停止')
                time.sleep(.01)
            raise RuntimeError('测试未停止')
        with patch.object(flow_pilot,'run',side_effect=mocked):
            job=self.lab.start(dict(self.request,plugin='flow-pilot',inputs={}))
            self.assertTrue(ready.wait(timeout=3))
            self.assertEqual(self.lab.read(job['run'])['result']['current']['height'],12)
            with self.assertRaises(ValueError):
                self.lab.start(dict(self.request,plugin='flow-pilot',inputs={}))
            self.db.save(self.design)
            self.lab.stop(job['run'])
            for _ in range(100):
                r=self.lab.read(job['run'])
                if r['state']!='running': break
                time.sleep(.01)
            self.assertEqual(r['result']['status'],'stopped')
            self.assertEqual(self.lab.list(self.design['id'],2),[])
            with self.assertRaises(ValueError):
                self.lab.stop(job['run'])
            with self.assertRaises(Conflict):
                self.lab.start(dict(self.request,plugin='flow-pilot',inputs={}))

    def test_reject_invalid_configuration(self):
        with self.assertRaises(ValueError):
            self.lab.start(dict(self.request,plugin='flow-pilot',inputs={'budget':30}))
        with self.assertRaises(ValueError):
            self.lab.start(dict(self.request,plugin='flow-pilot',inputs={'path':'other'}))
        self.assertEqual(self.lab.list(self.design['id'],1),[])
