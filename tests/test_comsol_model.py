"""Resource planning, solver evidence and optional live checks for COMSOL models."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile

from scripts import comsol_model as cm
from scripts.model_spec import example


class BuilderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.use(patch.object(cm,'OUTPUT',self.root))

    def use(self, mock):
        self.addCleanup(mock.stop)
        return mock.start()

    def test_preflight_uses_mesh_dimension_and_system_resources(self):
        self.use(patch.object(cm,'available',return_value=True))
        self.use(patch.object(cm.local_compute,'cpu_info',return_value={'usable':8}))
        self.use(patch.object(cm.local_compute,'available_memory',return_value=32<<30))
        two,three = example(),example('heat',3)
        coarse=cm.plan({},**dict(two,mesh_mm=2))
        refined=cm.plan({},**dict(two,mesh_mm=.2))
        self.assertGreater(refined['elements'],coarse['elements'])
        self.assertGreater(refined['cores'],coarse['cores'])
        self.assertLessEqual(refined['cores'],7)
        self.assertEqual(cm.plan({},**dict(three,cores=6))['cores'],6)
        self.assertGreater(cm.plan({},**dict(three,mesh_mm=.2))['estimated_bytes'],refined['estimated_bytes'])
        with self.assertRaises(ValueError):
            cm.plan({},**dict(two,cores=9))
        with patch.object(cm.local_compute,'available_memory',return_value=200<<20):
            self.assertFalse(cm.plan({},**two)['ready'])
        with patch.object(cm,'available',return_value=False):
            self.assertFalse(cm.plan({},**two)['ready'])
        self.assertFalse(cm.plan({},**dict(three,mesh_mm=1e-9))['ready'])

    def _results(self):
        model=example('electric')
        left,right,bottom,top,_,_=cm.bounds(model)
        volume=(right-left)*(top-bottom)/1e6
        with ZipFile(self.root/'result.mph','w') as z:
            for name in ('model.xml','mesh1.mphbin','solution1.mphbin'):
                z.writestr(name,b'test')
        log=f'PM_THREADS 2\nPMBUILDER 2 2 201 1 129 97 0 0 1 0.5 {volume} {volume/2} 0 0 0.5\nPMBUILDER_END\n'
        (self.root/'console.log').write_text(log)
        with (self.root/'field.csv').open('w') as f:
            f.write('x_m,y_m,z_m,value\n')
            for j in range(97):
                for i in range(129):
                    value='' if (i,j)==(64,48) else i/128
                    f.write(f'{(left+(right-left)*i/128)/1000},{(bottom+(top-bottom)*j/96)/1000},0,{value}\n')
        return model,log

    def test_audit_has_mask_extrema_and_measured_geometry(self):
        model,_=self._results()
        audited=cm._audit(model,self.root,2)
        self.assertIsNone(audited['field']['values'][48*129+64])
        self.assertAlmostEqual(audited['metrics']['mean'],.5)
        self.assertEqual(audited['metrics']['balance_error'],0)
        self.assertAlmostEqual(audited['extrema_mm']['max'][0],cm.bounds(model)[1])
        self.assertEqual(audited['elements'],201)
        self.assertEqual(audited['domains'],1)

    def test_invalid_marker_shape_number_or_archive_is_not_evidence(self):
        model,log=self._results()
        for invalid in [log*2,log.replace('PMBUILDER_END',''),log.replace('2 2 201','3 2 201'),
                        log.replace('2 2 201','2 1 201'),log.replace('0.5','nan'),
                        log.replace('PM_THREADS 2','PM_THREADS 1'),log.replace('201 1','0 1')]:
            (self.root/'console.log').write_text(invalid)
            with self.assertRaises(ValueError):
                cm._audit(model,self.root,2)
        (self.root/'console.log').write_text(log)
        field=self.root/'field.csv'
        values=field.read_text().splitlines()
        values[-1]=values[-1].rsplit(',',1)[0]+',1.01'
        field.write_text('\n'.join(values))
        with self.assertRaises(ValueError):
            cm._audit(model,self.root,2)
        (self.root/'field.csv').write_text('x_m,y_m,z_m,value\n0,0,0,inf\n')
        with self.assertRaises(ValueError):
            cm._audit(model,self.root,2)
        self._results()
        with ZipFile(self.root/'result.mph','w') as z:
            z.writestr('model.xml',b'no solved data')
        with self.assertRaises(ValueError):
            cm._audit(model,self.root,2)

    def test_imbalance_is_a_warning_not_a_false_convergence(self):
        model,log=self._results()
        (self.root/'console.log').write_text(log.replace(' 0 0 0.5\n',' 0 0.35 0.5\n'))
        audit=cm._audit(model,self.root,2)
        self.assertFalse(audit['verified'])
        self.assertTrue(audit['warnings'])
        self.assertAlmostEqual(audit['metrics']['balance_error'],.7)
        model.update(physics='heat',advection=[1,0,0])
        (self.root/'console.log').write_text(log.replace('2 2 201','2 0 201'))
        self.assertNotIn('balance_error',cm._audit(model,self.root,2)['metrics'])

    def test_cancellation_and_pinned_plan(self):
        self.use(patch.object(cm,'available',return_value=True))
        solver=self.use(patch.object(cm,'_execute'))
        model=example()
        token=uuid4().hex
        plan=cm.plan({},**model)
        def run(request):
            return cm.run(request,run_id=token,progress=lambda _:None,stopped=lambda:True)
        with self.assertRaises(ValueError):
            run(dict(model,plan=plan,mesh_mm=model['mesh_mm']/2))
        stopped=run(dict(model,plan=plan))
        self.assertEqual(stopped['status'],'stopped')
        self.assertFalse(solver.called)
        self.assertEqual(json.loads((self.root/token/'model.json').read_text(encoding='utf8')),model)
        with self.assertRaises(ValueError):
            run(model)

    def test_boundary_failure_has_safe_diagnostic(self):
        def execute(folder,cmd,name,*unused):
            if name=='compile.log':
                (folder/'PmBuilder.class').touch()
                return
            (folder/name).write_text('PMBUILD_ERROR boundary 2\nPrivate D:/secrets.txt')
            raise ValueError('arbitrary exception with private fields')
        with patch.object(cm,'available',return_value=True), patch.object(cm,'_execute',side_effect=execute):
            result=cm.run(example(),run_id=uuid4().hex,progress=lambda _:None,stopped=lambda:False)
        self.assertEqual(result['status'],'failed')
        self.assertEqual(result['error_kind'],'boundary')
        self.assertIn('2',result['detail'])
        self.assertNotIn('secret',result['detail'])
        self.assertNotIn('private',result['detail'])
        self.assertNotIn('field',result)

    @unittest.skipUnless(os.environ.get('PM_TEST_COMSOL')=='1','按需运行本机 COMSOL')
    def test_live_generalized_models(self):
        plate=example()
        plate['shapes'].append(dict(op='subtract',kind='ball',x=20,y=8,z=0,dx=0,dy=0,dz=0,r=2))
        for p in (plate,example('electric',3)):
            with self.subTest(physics=p['physics']):
                steps=[]
                preflight=cm.plan({},**p)
                result=cm.run(dict(p,plan=preflight),progress=steps.append,stopped=lambda:False,run_id=uuid4().hex)
                self.assertTrue(result['ok'],result['detail'])
                self.assertGreater(result['elements'],0)
                self.assertGreater(result['metrics']['measure'],0)
                self.assertAlmostEqual(result['metrics']['min'],0,delta=1e-5)
                self.assertAlmostEqual(result['metrics']['max'],1,delta=1e-5)
                self.assertTrue((self.root/result['run_id']/'result.mph').is_file())
                self.assertEqual([s['step'] for s in steps],[1,2,3])
                if p is plate:
                    self.assertIn(None,result['field']['values'])
                    self.assertAlmostEqual(result['metrics']['measure'],(800-4*3.14159265)*1e-6,delta=1e-7)
                else:
                    self.assertAlmostEqual(result['metrics']['mean'],.5,delta=1e-5)
                    self.assertAlmostEqual(result['metrics']['measure'],8e-6,delta=1e-12)
