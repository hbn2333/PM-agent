"""Exercise the autonomous loop against a real workbench and an isolated solver double."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

import codex_bridge
from agent_core import modeling
from lab import Lab
from scripts import model_spec as ms
from workbench import Store


def command(model):
    return dict(thread_id='local',text=json.dumps(dict(action='run',text='网格对照',inputs=model)))


def result(args,*,run_id,**kw):
    return dict(ok=True,run_id=run_id,detail='场计算完成。',elements=128,cores=1,
                field=dict(nx=5,ny=5,bounds_mm=[0,40,0,20,0,0],values=[2.]*25),
                metrics=dict(mean=args['mesh_mm']+20),private='local files')


class BuilderTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.store=Store(self.root/'test.sqlite')
        self.lab=Lab(self.store)
        self.p=self.store.save(dict(name='独立模型',spec=dict(kind='research',topic='comsol-model',
                               question='开孔平板温度场',inputs={})))
        self.key=self.p['id']
        self.plugin='comsol-model'
        available=patch('scripts.comsol_model.available',return_value=True)
        available.start()
        self.addCleanup(available.stop)
        mem=patch('scripts.comsol_model.local_compute.available_memory',return_value=8<<30)
        mem.start()
        self.addCleanup(mem.stop)

    def ask(self,compute=True,**kw):
        return self.store.consult(self.key,1,'验证网格误差',lab=self.lab,compute=compute,**kw)['messages'][-1]

    def test_real_loop_state_budget_evidence_and_idempotent_retry(self):
        order=[]
        def generate(q,c,t,**kw):
            x=c['local_compute']
            order.append(x['phase'])
            self.assertIn('COMSOL',codex_bridge._instructions(c))
            if x['phase']=='advice':
                self.assertEqual(len(x['recent']),2)
                return command(ms.example())
            if x['phase']=='review':
                self.assertEqual(x['remaining'],0)
                self.assertEqual(x['history'][1]['change_from_previous']['mean'],-1)
                return dict(thread_id='local',text='平均变化 -1')
            self.assertEqual(kw['output_schema']['additionalProperties'],False)
            if x['history']:
                item=x['history'][0]
                self.assertEqual(t,'local')
                self.assertEqual(item['metrics']['mean'],22)
                self.assertNotIn('private',item)
                self.assertNotIn('field',item)
                self.assertEqual(item['sample']['values'][3][1],2)
            return command(ms.example()|dict(mesh_mm=x['remaining']))
        token=uuid4().hex
        with patch('codex_bridge.ask',side_effect=generate),patch('scripts.comsol_model.run',side_effect=result) as run:
            msg=self.ask(request_id=token,rounds=2)
            self.assertEqual(msg,self.ask(request_id=token,rounds=2))
            self.assertEqual(len(set(msg['runs'])),2)
            self.assertEqual(msg['run'],msg['runs'][-1])
            self.assertIn('平均变化',msg['answer'])
            self.assertNotIn('run',self.ask(False))
            self.assertEqual(run.call_count,2)
        self.assertEqual(order,['plan','plan','review','advice'])
        self.assertEqual(self.store.ask_status(self.key,1),dict(phase='idle'))
        self.assertEqual([x['run'] for x in self.lab.list(self.key,1)],msg['runs'][::-1])

    def test_budget_boundaries_and_topic_pinning(self):
        for invalid in [True,0,6,1.1,'3']:
            with self.assertRaises(ValueError):
                self.ask(rounds=invalid)
        with self.assertRaises(ValueError):
            self.ask(False,rounds=2)
        other=self.store.save(dict(name='标准模型',spec=dict(kind='research',topic='comsol',question='热',inputs={})))
        with self.assertRaises(ValueError):
            self.lab.start(dict(id=other['id'],revision=1,plugin=self.plugin,inputs=ms.example()))
        with self.assertRaises(ValueError):
            self.lab.start(dict(id=self.key,revision=1,plugin=self.plugin,inputs=ms.example()|dict(code='x')))

    def test_repair_and_early_finish(self):
        attempts=[]
        def generate(q,c,t,**kw):
            x=c['local_compute']
            attempts.append(x['phase'])
            if len(attempts)==1:
                return command(ms.example()|dict(mesh_mm=-2))
            if len(attempts)==2:
                self.assertIn('网格',x['validation_error'])
                return command(ms.example())
            self.assertEqual(x['remaining'],3)
            return dict(thread_id='local',text=json.dumps(dict(action='answer',inputs=None,text='达到目标。')))
        with patch('codex_bridge.ask',side_effect=generate),patch('scripts.comsol_model.run',side_effect=result) as run:
            msg=self.ask(rounds=4)
            self.assertEqual(len(msg['runs']),1)
            self.assertEqual(run.call_count,1)
            self.assertIn('达到目标',msg['answer'])

    def test_fail_closed_on_repeated_invalid_or_identical_model(self):
        with patch('codex_bridge.ask',return_value=command(ms.example()|dict(code='run'))), \
                patch('scripts.comsol_model.run',side_effect=result) as run:
            self.assertNotIn('run',self.ask())
            run.assert_not_called()
        with patch('codex_bridge.ask',return_value=command(ms.example())), \
                patch('scripts.comsol_model.run',side_effect=result) as run:
            msg=self.ask()
            self.assertIn('相同模型',msg['answer'])
            self.assertEqual(run.call_count,1)

    def test_compute_diagnostic_reaches_repair_but_no_automatic_license_retry(self):
        calls=[]
        def generate(q,c,t,**kw):
            x=c['local_compute']
            if x['history']:
                self.assertEqual(x['history'][0]['error_kind'],'boundary')
                self.assertNotIn('private',x['history'][0])
            return command(ms.example()|dict(mesh_mm=x['remaining']))
        def fail(args,**kw):
            kind=('boundary','license')[len(calls)]
            calls.append(kind)
            return dict(ok=False,error_kind=kind,detail=kind,private='log')
        with patch('codex_bridge.ask',side_effect=generate),patch('scripts.comsol_model.run',side_effect=fail):
            msg=self.ask(rounds=4)
            self.assertEqual(len(msg['runs']),2)
            self.assertIn('license',msg['answer'])
        with self.assertRaises(ValueError):
            self.lab.comsol_file(msg['runs'][0],'model.json')

    def test_stop_during_solver_blocks_all_following_runs(self):
        def stop(args,*,stopped,**kw):
            status=self.store.ask_status(self.key,1)
            self.assertTrue(status['builder'])
            self.assertEqual(status['rounds'],3)
            with self.assertRaises(ValueError):
                self.store.stop_compute(self.key,2)
            self.store.stop_compute(self.key,1)
            deadline=time.monotonic()+3
            while not stopped() and time.monotonic()<deadline:
                time.sleep(.01)
            self.assertTrue(stopped())
            return dict(ok=False,status='stopped',detail='停止')
        with patch('codex_bridge.ask',return_value=command(ms.example())) as ask, \
                patch('scripts.comsol_model.run',side_effect=stop):
            msg=self.ask(rounds=3)
            self.assertEqual(ask.call_count,1)
            self.assertIn('停止',msg['answer'])
            self.assertEqual(self.lab.read(msg['run'])['state'],'interrupted')

    def test_no_new_launch_when_stop_during_review_or_first_plan(self):
        for number in (1,2):
            calls=[]
            def generate(q,c,t,**kw):
                calls.append(1)
                if len(calls)==number:
                    self.store.stop_compute(self.key,1)
                    self.assertTrue(kw['cancel'].is_set())
                    raise codex_bridge.ConsultationCancelled()
                return command(ms.example())
            with patch('codex_bridge.ask',side_effect=generate),patch('scripts.comsol_model.run',side_effect=result) as run:
                msg=self.ask()
                self.assertIn('停止',msg['answer'])
                self.assertEqual(run.call_count,number-1)

    def test_partial_results_survive_disconnection(self):
        with patch('codex_bridge.ask',side_effect=[command(ms.example()),codex_bridge.ConnectionFailure('断线')]), \
                patch('scripts.comsol_model.run',side_effect=result):
            msg=self.ask(rounds=1)
            self.assertIn('复核未完成',msg['answer'])
            self.assertEqual(self.lab.read(msg['run'])['state'],'finished')
            with patch('scripts.comsol_model.OUTPUT',self.root):
                path=self.root/msg['run']/'model.json'
                path.parent.mkdir()
                path.write_text('{}')
                self.assertEqual(self.lab.comsol_file(msg['run'],'model.json'),path)
