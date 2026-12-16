"""The same versioned tools must serve chat and the manual lab."""
import json
import tempfile
from uuid import uuid4
import unittest
from pathlib import Path
from unittest.mock import patch

import codex_bridge
import topics
from lab import Lab
from workbench import Store


def example(topic, question=None, **kwargs):
    inputs={'flow':{'goal':'validation'},'convection':{'goal':'benchmark'}}.get(topic,{})
    question=question or {'flow':'我要一个泊肃叶流的案例，参数你根据常用的定',
                          'convection':'瑞利贝纳德对流'}.get(topic,'验证一维基准')
    return dict(name=topic,spec=dict(kind='research',topic=topic,question=question,inputs=inputs|kwargs))


class MesoTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store=Store(Path(tmp.name)/'new.sqlite')
        self.lab=Lab(self.store)
        self.p=self.store.save(example('flow'))

    def test_each_meso_topic_has_a_version_scoped_local_model(self):
        keys={i['id'] for i in topics.catalog() if i['layer']=='meso'}
        self.assertEqual(keys,{'flow','heat','mass','phase','convection'})
        for key in keys:
            p=self.store.save(example(key))
            cap=p['result']['compute']
            name=cap['plugin']
            self.assertTrue(self.lab.host.lookup(name)['enabled'])
            self.assertFalse(cap['reference'])
            opts=cap['defaults']|dict(width=137,height=71)
            with patch('lab.threading.Thread'),patch('scripts.rbc.toolchain',return_value={}):
                rec=self.lab.start(dict(id=p['id'],revision=1,plugin=name,inputs=opts))
            plan=rec['inputs']['plan']
            self.assertEqual((plan['nx'],plan['ny']),(137,71))
            self.assertTrue(plan['auto'])
            self.lab.gate.release()

    def test_old_studies_expose_compute_without_rewriting(self):
        p=self.p
        legacy=p['result'].copy()
        legacy.pop('compute')
        with self.store.connect() as db:
            db.execute('UPDATE designs SET result=? WHERE id=?',(json.dumps(legacy),p['id']))
        self.assertEqual(self.store.get(p['id'])['result']['compute']['plugin'],'poiseuille-mpi')
        with self.store.connect() as db:
            self.assertEqual(json.loads(db.execute('SELECT result FROM designs WHERE id=?',(p['id'],)).fetchone()[0]),legacy)

    def test_foreign_model_and_implicit_substitution_are_rejected(self):
        p=self.store.save(example('flow','圆管三维 Poiseuille 流'))
        c=p['result']['compute']
        self.assertTrue(c['reference'])
        r=dict(id=p['id'],revision=1,plugin=c['plugin'],inputs=c['defaults'])
        with self.assertRaisesRegex(ValueError,'对照'):
            self.lab.start(r)
        with self.assertRaises(ValueError):
            self.lab.start(dict(r,plugin='mass-mpi'))
        self.assertFalse(self.lab.list(p['id'],1))

    def consult(self,text,auto=True):
        return self.store.consult(self.p['id'],1,text,lab=self.lab,compute=auto)

    def test_plan_launch_read_review_and_followup_uses_versioned_results(self):
        p=self.p
        inputs=p['result']['compute']['defaults']|dict(width=139,height=67)
        def model(question,ctx,thread,**options):
            task=ctx['local_compute']
            if task['phase']=='plan':
                self.assertEqual(options['output_schema']['additionalProperties'],False)
                return dict(thread_id='t',text=json.dumps(dict(action='run',text='已选定条件',inputs=inputs)))
            self.assertEqual(thread,'t')
            self.assertEqual(task['latest']['last']['mean_speed'],.02)
            self.assertNotIn('field',task['latest'])
            return dict(thread_id='t',text=json.dumps(dict(action='answer',text='已有计算结果',inputs=inputs)))
        def solve(opts,**kw):
            self.assertEqual(opts['plan']['nx'],139)
            return dict(ok=True,status='poiseuille_result',step=100000,detail='完成',history=[dict(step=100000,mean_speed=.02)],field={'test':1})
        with patch.object(codex_bridge,'ask',side_effect=model),patch('scripts.rbc.toolchain',return_value={}),patch('scripts.poiseuille.run',side_effect=solve) as run:
            m=self.consult('用 139×67 跑一次并分析')['messages'][-1]
            self.assertEqual(self.lab.read(m['run'])['state'],'finished')
            self.assertIn('已有计算结果',m['answer'])
            self.assertNotIn('"action"',m['answer'])
            self.consult('只分析刚才的数据',False)
            self.assertEqual(run.call_count,1)
        self.assertEqual(self.store.ask_status(p['id'],1),{'phase':'idle'})

    def test_disabled_or_invalid_tool_call_cannot_execute(self):
        p=self.p
        raw=dict(action='run',text='请求',inputs=p['result']['compute']['defaults']|{'command':'x'})
        with patch.object(codex_bridge,'ask',return_value=dict(thread_id='t',text=json.dumps(raw))),patch.object(self.lab,'start') as start:
            self.consult('不要运行',False)
            self.consult('跑个案例')
            self.assertFalse(start.called)
        self.assertFalse(self.lab.list(p['id'],1))

    def test_review_outage_and_lost_browser_ack_do_not_relaunch(self):
        p=self.p
        raw=dict(action='run',text='请求',inputs=p['result']['compute']['defaults'])
        def solve(opts,**kw):
            return dict(ok=True,status='poiseuille_result',step=100,detail='试算成功',history=[dict(step=100,mean_speed=.02)])
        with patch.object(codex_bridge,'ask',side_effect=[dict(thread_id='t',text=json.dumps(raw)),codex_bridge.ConnectionFailure('连接中断')]),patch('scripts.rbc.toolchain',return_value={}),patch('scripts.poiseuille.run',side_effect=solve):
            req=dict(lab=self.lab,compute=True,request_id=uuid4().hex)
            m=self.store.consult(p['id'],1,'跑一次',**req)['messages'][-1]
            again=self.store.consult(p['id'],1,'跑一次',**req)
            self.assertEqual(again['messages'],[m])
            self.assertEqual(len(self.lab.list(p['id'],1)),1)
            self.assertIn('试算成功',m['answer'])
            self.assertTrue(m['run'])
            with self.assertRaises(ValueError):
                self.store.consult(p['id'],1,'不同的请求',**req)

    def test_latest_stopped_run_is_not_masked_by_earlier_success(self):
        from agent_core.computation import latest
        p=self.p
        with self.store.connect() as db:
            for state in ('finished','interrupted'):
                db.execute("INSERT INTO experiments VALUES(?,?,?,'','',?,?,?,?)",
                           (uuid4().hex,p['id'],1,state,json.dumps(dict(id='poiseuille-mpi',mode='pilot')),'{}','{}'))
        self.assertEqual(latest(self.lab,p['id'],1,'poiseuille-mpi')['state'],'interrupted')
        self.assertIsNone(latest(self.lab,p['id'],2,'poiseuille-mpi'))

    def test_unsupported_mode_is_not_offered_and_grid_is_not_reset(self):
        from agent_core.computation import schema
        for mode in ('forced','mixed'):
            p=self.store.save(example('convection','通道流',regime=mode))
            inp=p['result']['compute']['defaults']
            self.assertEqual(inp['mode'],mode)
            self.assertEqual(schema(inp)['properties']['inputs']['properties']['mode']['enum'],[mode])
        p=self.store.save(example('convection','RBC 317 × 125'))
        self.assertEqual(p['result']['benchmark']['grid'],[317,125])
        self.assertEqual(p['result']['compute']['defaults']['width'],317)
