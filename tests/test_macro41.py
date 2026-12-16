"""Project-bound COMSOL experiments, chat and local file delivery."""
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from uuid import uuid4
import json
import os
import unittest

import codex_bridge
from lab import Lab
from server import Web, WorkbenchServer
from workbench import Store


class Macro(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Store(self.root / 'test.sqlite')
        self.lab = Lab(self.store)

    def project(self, topic='comsol', **inputs):
        return self.store.save(dict(name='仿真', spec=dict(kind='research',topic=topic,
                              question='请验证工况',inputs=inputs)))

    def test_discover_and_plan(self):
        for mode in ('heat','flow','channel'):
            p=self.project(goal=mode,nx=77,ny=15)
            cap=p['result']['compute']
            self.assertFalse(cap['reference'])
            self.assertEqual(cap['plugin'],'comsol-macro')
            self.assertTrue(self.lab.host.lookup(cap['plugin'])['enabled'])
            self.assertEqual((cap['defaults']['model'],cap['defaults']['nx']),(mode,77))
            plan=self.lab.compute_plan(p['id'],1,cap['plugin'],**cap['defaults'])
            self.assertTrue(1<=plan['cores']<=plan['max_cores'])
            self.assertFalse(plan['reference'])
        with self.assertRaises(ValueError):
            self.project(goal='heat',nx=4.5)

    def test_model_is_pinned_and_control_requires_opt_in(self):
        for topic in ('general-flow','general-heat','comsol'):
            p=self.project(topic)
            cap=p['result']['compute']
            args=cap['defaults']
            if topic!='comsol':
                self.assertTrue(cap['reference'])
                with self.assertRaisesRegex(ValueError,'对照'):
                    self.lab.compute_plan(p['id'],1,cap['plugin'],**args)
                args=dict(args,reference=True)
            self.lab.compute_plan(p['id'],1,cap['plugin'],**args)
            for extra in [dict(model='channel'),dict(plan={'cores':8}),dict(file='my.mph'),dict(cores=-1)]:
                with self.assertRaises(ValueError):
                    self.lab.start(dict(id=p['id'],revision=1,plugin=cap['plugin'],inputs=args|extra))
            self.assertFalse(self.lab.list(p['id'],1))
        with self.assertRaises(ValueError):
            self.lab.compute_plan(self.project('heat')['id'],1,'comsol-macro',**args)

    def test_plan_solve_review_followup_and_retry(self):
        p=self.project(goal='heat',nx=46)
        seen=[]
        def ask(q,c,t,**opts):
            local=c['local_compute']
            phase=local['phase']
            seen.append(phase)
            rules=codex_bridge._instructions(c)
            self.assertIn('COMSOL',rules)
            self.assertNotIn('MPI',rules)
            if phase=='plan':
                props=opts['output_schema']['properties']['inputs']['properties']
                self.assertEqual(props['model']['enum'],['heat'])
                self.assertEqual(props['length_mm']['type'],'number')
                self.assertEqual(props['cores']['type'],'integer')
                inputs=dict(local['defaults'],nx=43,ny=13)
                return dict(text=json.dumps(dict(action='run',text='',inputs=inputs)),thread_id='t')
            latest=local['latest']
            self.assertEqual(latest['metrics']['max_c'],32.5)
            self.assertEqual(latest['inputs']['nx'],43)
            self.assertNotIn('field',latest)
            self.assertNotIn('plan',latest['inputs'])
            return dict(thread_id='t',text='最高温度 32.5 °C')
        def run(args,progress,**kw):
            self.assertEqual(args['plan']['cores'],2)
            progress(dict(stage='计算中',step=2))
            return dict(ok=True,detail='完成',metrics=dict(max_c=32.5),field=dict(values=[1]),cores=2,
                        run_id=kw['run_id'])
        key=uuid4().hex
        with patch('codex_bridge.ask',side_effect=ask), \
             patch('scripts.comsol_macro.plan',return_value=dict(ready=True,cores=2)), \
             patch('scripts.comsol_macro.run',side_effect=run) as solver:
            for _ in range(2):
                reply=self.store.consult(p['id'],1,'运行',lab=self.lab,compute=True,request_id=key)
            m=reply['messages'][-1]
            self.assertEqual(self.lab.read(m['run'])['state'],'finished')
            self.assertIn('32.5',m['answer'])
            self.assertNotIn('MPI',m['answer'])
            self.store.consult(p['id'],1,'分析',lab=self.lab,compute=False)
            self.assertEqual(solver.call_count,1)
            self.assertEqual(seen,['plan','review','advice'])

    def test_http_preflight_and_artifacts(self):
        p=self.project(goal='flow')
        run=uuid4().hex
        directory=self.root/run
        directory.mkdir()
        (directory/'result.mph').write_bytes(b'model')
        (directory/'field.csv').write_bytes(b'samples')
        with self.store.connect() as db:
            db.execute("INSERT INTO experiments VALUES(?,?,1,'','','finished',?,?,?)",
                       (run,p['id'],json.dumps(dict(mode='pilot',id='comsol-macro')),'{}',
                        json.dumps(dict(ok=True,run_id=run))))
        with WorkbenchServer(('127.0.0.1',0),Web) as server, patch('scripts.comsol_macro.OUTPUT',self.root):
            server.store=self.store
            server.lab=self.lab
            def request(path):
                t=Thread(target=server.handle_request)
                t.start()
                try:
                    conn=HTTPConnection(*server.server_address,timeout=4)
                    conn.request('GET','/api/'+path)
                    response=conn.getresponse()
                    return response.status,response.read(),response.getheader('Content-Disposition','')
                finally:
                    conn.close()
                    t.join(5)
            query=f"comsol-plan?id={p['id']}&revision=1&model=flow&nx=39&ny=17"
            self.assertEqual(request(query)[0],200)
            for param in ('cores=1.5','file=foo','nx=100','reference=bad','dp_pa=NaN'):
                self.assertEqual(request(query+'&'+param)[0],400)
            path=f'comsol-file?run={run}&file='
            code,body,header=request(path+'result.mph')
            self.assertEqual((code,body),(200,b'model'))
            self.assertIn('attachment',header)
            self.assertEqual(request(path+'field.csv')[:2],(200,b'samples'))
            for name in ('console.log','..%2Ftest.sqlite','field.csv&file=result.mph'):
                self.assertEqual(request(path+name)[0],400)
            with self.store.connect() as db:
                db.execute("UPDATE experiments SET state='failed' WHERE run=?",(run,))
            self.assertEqual(request(path+'result.mph')[0],400)

    def test_installation_override(self):
        from scripts.verify_comsol import installation
        with patch.dict(os.environ, PM_COMSOL_HOME=str(self.root)):
            self.assertEqual(installation(),self.root)
