import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lab import Lab
from workbench import Store, Conflict, _warnings


class LabTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db=Store(Path(tmp.name)/'example.db')
        self.data=self.db.save(dict(name='试验',spec=dict(kind='storage',efficiency=.8,
                    evidence='none',periods=[{'hours':1,'demand':2,'supply':3}])))
        self.key=self.data['id']
        self.lab=Lab(self.db)
        self.payload={'inputs':dict(axial=1,transverse=2,angle=90),'plugin':'axis-projection',
                      'id':self.key,'revision':1}

    def test_runs_persist_per_revision(self):
        run=self.lab.start(self.payload)
        self.assertEqual(run['state'],'finished')
        saved=Lab(self.db).read(run['run'])
        self.assertEqual(saved['result']['values'],{'k_dir':2})
        self.assertIn('fingerprint',saved['plugin'])
        self.assertNotIn('inputs',self.lab.list(self.key,1)[0])
        self.db.save(self.data)
        with self.assertRaises(Conflict):
            self.lab.start(self.payload)
        self.assertEqual(self.lab.list(self.key,2),[])
        self.assertEqual(self.lab.list(self.key,1)[0]['run'],run['run'])

    def test_invalid_log_not_promoted(self):
        r=self.lab.start(dict(self.payload,plugin='monitor',inputs=dict(csv='step,residual\n1,nan',
                      mode='steady',rtol=1e-4,balance_tol=1e-3)))
        self.assertEqual(r['result']['status'],'invalid')
        self.assertEqual(self.db.get(self.key)['result'],self.data['result'])

    def test_built_in_wrong_layer_no_run(self):
        with self.assertRaises(ValueError):
            self.lab.start(dict(self.payload,plugin='carbon',inputs={}))
        with self.assertRaises(ValueError):
            self.lab.start(dict(self.payload,plugin='comsol',inputs={'file':'bad'}))
        self.assertFalse(self.lab.list(self.key,1))

    def test_failure_is_visible(self):
        with patch('plugin_host.Host.execute',side_effect=RuntimeError('计算出错')):
            run=self.lab.start(self.payload)
        self.assertEqual(run['state'],'failed')
        self.assertIn('计算出错',run['result']['detail'])

    def test_monitor_fields(self):
        result=self.lab.start(dict(self.payload,plugin='monitor',inputs=dict(
            csv=Path('examples/monitor-drift.csv').read_text(encoding='utf-8'),
            source='示例 · 无量纲',rtol=.0001,balance_tol=.001,mode='steady')))
        self.assertEqual(result['result']['status'],'unsettled')
        self.assertEqual(result['inputs']['source'],'示例 · 无量纲')
        with self.assertRaises(ValueError):
            self.lab.start(dict(self.payload,plugin='monitor',inputs={'command':'bad'}))
        with self.assertRaises(ValueError):
            self.lab.start(dict(self.payload,plugin='monitor',inputs={'source':42}))

    def test_transient_warning_survives_later_valid_frames(self):
        summary={'ok':True,'mpi':{'four_phase':{'10':{'negative_count':16},
                                               '10000':{'negative_count':0}}}}
        self.assertTrue(_warnings('mass',summary))
        self.assertFalse(_warnings('flow',{'ok':True}))

    def test_restart_does_not_repeat_a_run(self):
        with patch('lab.threading.Thread') as worker:
            run=self.lab.start(dict(self.payload,plugin='flow-debug',inputs={}))
            self.assertEqual(run['state'],'running')
            restarted=Lab(self.db)
            restarted.recover()
            self.assertEqual(restarted.read(run['run'])['state'],'interrupted')
            self.assertEqual(worker.call_count,1)

    def test_repeat_design_uses_saved_input(self):
        run=self.lab.start(dict(self.payload,plugin='storage',inputs={}))
        self.assertEqual(run['result']['table'],self.data['result']['table'])
        self.assertEqual(run['inputs']['spec'],self.data['spec'])

    def test_scenario_logs_design_values_and_overrides(self):
        s=dict(kind='cooling',load=1,inlet=20,max_temp=75,flow=6,pump=20,other=4,
               evidence='missing',candidates=[])
        design=self.db.save(dict(name='压降测试',spec=s))
        inputs=dict(flow=6,pump=15,other=4,area=10,mu=1,l1=2,k1=1e-9,l2=3,k2=1e-10,extra=1)
        run=self.lab.start(dict(id=design['id'],revision=1,plugin='foam-pressure',
                                inputs=inputs,source='试算参数'))
        self.assertEqual(run['result']['design_values'],dict(flow=6,pump=20,other=4))
        self.assertEqual(run['result']['source'],'试算参数')
        self.assertEqual(run['inputs']['pump'],15)
        self.assertEqual(self.db.get(design['id'])['spec'],s)

    def test_compare_only_successful_runs_with_same_digest_and_design_version(self):
        a=self.lab.start(dict(self.payload,source='样本 A'))
        self.assertEqual(a['state'],'finished',a['result'])
        self.assertIsNone(a.get('previous'))
        self.assertEqual(self.lab.list(self.key,1)[0]['source'],'样本 A')
        bad=self.lab.start(dict(self.payload,inputs={}))
        self.assertEqual(bad['state'],'failed')
        b=self.lab.start(dict(self.payload,source='样本 B'))
        self.assertEqual(b['state'],'finished',b['result'])
        self.assertEqual(b['previous'],a['run'])
        self.assertIsNone(self.lab.read(a['run']).get('previous'))
        with self.db.connect() as db:
            db.execute("UPDATE experiments SET plugin=json_set(plugin,'$.fingerprint','outdated')")
        self.assertIsNone(self.lab.start(self.payload).get('previous'))
        self.db.save(self.data)
        self.assertIsNone(self.lab.start(dict(self.payload,revision=2)).get('previous'))
