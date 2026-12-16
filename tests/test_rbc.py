"""Test project binding, resource selection and observable evidence without a solver licence."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import topics
from lab import Lab
from scripts import rbc
from workbench import Store, Conflict


def spec(question='我想做瑞丽伯纳德对流，参数你帮我定',**inputs):
    return dict(kind='research', topic='convection',question=question,
                inputs=dict(goal='benchmark',regime='auto') | inputs)


class RbcTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store=Store(Path(tmp.name)/'study.sqlite')
        self.lab=Lab(self.store)
        self.p=self.store.save(dict(name='对流',spec=spec()))
        self.options=dict(height=100,processes=0,mode='convection',max_steps=20000)
        self.request=dict(plugin='rbc-mpi', inputs=self.options,id=self.p['id'],revision=1)

    def test_rb_only_for_supported_geometry_and_boundary(self):
        b=self.p['result']['benchmark']
        self.assertEqual(b['local_solver'],'rbc-mpi')
        self.assertEqual(b['case'],'rayleigh-benard')
        self.assertNotIn('外部完成', self.p['result']['strategy'])
        for case in [spec('自然对流'), spec('强制对流'), spec('RBC 三维'),
                     spec('RBC',flow_boundary='滑移边界'),spec('RBC',geometry='圆柱体'),
                     spec('瑞利贝纳德侧壁绝热'),spec('下热上冷方腔'),spec('RBC 正方形'),
                     spec('RBC in a square cavity'),spec('RBC with insulated sidewalls')]:
            self.assertNotIn('local_solver',topics.evaluate(case)['benchmark'])
            item=self.store.save(dict(name='其它',spec=case))
            with self.assertRaises(ValueError):
                self.lab.start(dict(self.request,id=item['id']))

    def test_high_ra_plan_uses_same_lattice_units_as_design(self):
        s=spec('RBC',ra=1e6,pr=.71)
        b=topics.evaluate(s)['benchmark']
        with patch.object(rbc,'toolchain',return_value={}):
            p=rbc.plan(s,100,0)
            coarse=rbc.plan(s,32,0)
        self.assertTrue(p['ready'])
        self.assertFalse(coarse['ready'])
        self.assertLess(p['alpha'],.01)
        for key in ('alpha','nu','g_beta'):
            self.assertEqual(b[key],p[key])
        self.assertNotIn('α = 0.03',topics.evaluate(s)['conditions']['lattice'])

    def test_existing_misspelled_and_standard_plans_upgrade_without_overwriting(self):
        for q in ['瑞丽伯纳德对流','瑞利–贝纳德对流']:
            p=self.store.save(dict(name='旧算例',spec=spec(q)))
            saved=p['result']
            saved['benchmark'].pop('local_solver')
            if '丽' in q:
                saved['benchmark']=dict(case='natural',pr=.71,ra=10000,suggested=['ra','pr'])
            with self.store.connect() as db:
                db.execute('UPDATE designs SET result=? WHERE id=?',(json.dumps(saved),p['id']))
            live=self.store.get(p['id'])
            self.assertEqual(live['result']['benchmark']['local_solver'],'rbc-mpi')
            self.assertEqual(live['spec'],p['spec'])
            with self.store.connect() as db:
                row=db.execute('SELECT result FROM designs WHERE id=?',(p['id'],)).fetchone()
                self.assertEqual(json.loads(row[0]),saved)

    def test_validation_and_project_binding(self):
        for changes in [dict(height=2),dict(max_steps=0),dict(processes=-1),dict(processes=True),
                        dict(mode='command'),dict(ra=100),dict(max_steps=500001),dict(plan={})]:
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                self.lab.start(dict(self.request,inputs=self.options|changes))
        self.assertFalse(self.lab.list(self.p['id'],1))
        target=self.store.save(dict(name='标定',spec=spec('RBC',ra=3500,pr=1.2)))
        with patch.object(rbc,'toolchain',return_value={}),patch('lab.threading.Thread'):
            record=self.lab.start(dict(self.request,id=target['id']))
        plan=record['inputs']['plan']
        self.assertEqual(plan['ra'],3500)
        self.assertEqual(plan['pr'],1.2)
        self.assertGreaterEqual(plan['processes'],1)
        self.assertEqual(record['state'],'running')
        self.assertTrue(self.lab.stop(record['run'])['requested'])
        self.assertTrue(self.lab._stops[record['run']].is_set())
        with self.assertRaises(Conflict):
            self.store.lifecycle(target['id'],1,'delete','active')

    def test_preflight_refuses_stale_revision_missing_tools_and_trash(self):
        with patch.object(rbc,'toolchain',side_effect=ValueError('缺少编译器')):
            p=self.lab.rbc_plan(self.p['id'],1,100,0)
            self.assertFalse(p['ready'])
            with self.assertRaisesRegex(ValueError,'编译器'):
                self.lab.start(self.request)
        self.store.save(self.p)
        with self.assertRaises(Conflict):
            self.lab.rbc_plan(self.p['id'],1,100,0)
        self.store.lifecycle(self.p['id'],2,'delete','active')
        with self.assertRaises(Conflict):
            self.lab.rbc_plan(self.p['id'],2,100,0)

    def test_monitor_and_field_reject_nonfinite_truncation_and_duplicates(self):
        folder=self.store.path.parent
        csv=folder/'monitor.csv'
        csv.write_text('step,nu_bottom,nu_top,max_speed,mass_error\n10,1,1,0,0\n20,0.',encoding='ascii')
        self.assertEqual(len(rbc.monitor(csv,20)),1)
        csv.write_text('step,nu_bottom,nu_top,max_speed,mass_error\n10,nan,1,0,0\n',encoding='ascii')
        with self.assertRaises(ValueError):
            rbc.monitor(csv,20)
        field=folder/'field.csv'
        head='x,y,temperature,ux,uy,rho\n'
        field.write_text(head+'0,0,1,0,0,1\n0,0,1,0,0,1\n')
        with self.assertRaises(ValueError):
            rbc.read_field(field,2,1)
        field.write_text(head+'0,0,1,0,0,1\n')
        with self.assertRaises(ValueError):
            rbc.read_field(field,2,1)

    def test_stopped_record_identifies_mode_grid_and_resource_budget(self):
        with patch.object(rbc,'toolchain',return_value={}), patch.object(rbc,'OUTPUT',self.store.path.parent):
            inputs=self.options | dict(plan=rbc.plan(spec(),100,1))
            result=rbc.run(inputs,progress=lambda _:None,stopped=lambda:True,run_id=uuid4().hex)
        self.assertEqual(result['status'],'stopped')
        self.assertIn('浮力对流',result['source'])
        self.assertIn('200 × 100',result['source'])
        self.assertIn('1 进程',result['source'])

    @unittest.skipUnless(os.environ.get('PM_TEST_MPI')=='1', '按需运行本机 Windows MPI')
    def test_real_mpi_conduction_and_uneven_partition_invariance(self):
        root=self.store.path.parent
        def compute(mode,ranks,steps):
            plan=rbc.plan(spec(),32,ranks)
            self.assertTrue(plan['ready'],plan['detail'])
            inputs=dict(mode=mode,processes=ranks,height=32,max_steps=steps,plan=plan)
            run=uuid4().hex
            with patch.object(rbc,'OUTPUT',root):
                result=rbc.run(inputs,progress=lambda _:None,stopped=lambda:False,run_id=run)
            self.assertTrue(result['ok'], result['detail'])
            self.assertEqual(result['step'],steps)
            return result,(root/run/'field.csv').read_bytes()

        conduction,_=compute('conduction',0,501)
        self.assertLess(conduction['linear_error'],1e-10)
        self.assertAlmostEqual(conduction['history'][-1]['nu_bottom'],1,places=9)
        ranks=min(3,rbc.plan(spec(),32,0)['max_processes'])
        if ranks<2:
            self.skipTest('并行一致性对照需要至少两个可用核心')
        serial,field=compute('convection',1,25000)
        parallel,gathered=compute('convection',ranks,25000)
        self.assertGreater(serial['history'][-1]['nu_bottom'],1.1)
        self.assertEqual(field,gathered)
        for key in ('nu_top','nu_bottom'):
            self.assertAlmostEqual(serial['history'][-1][key],parallel['history'][-1][key],places=9)
