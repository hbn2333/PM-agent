"""COMSOL macro contracts and opt-in live FEM checks."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile

from scripts import comsol_macro as cm


class MacroTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)
        output=patch.object(cm,'OUTPUT',self.folder)
        output.start()
        self.addCleanup(output.stop)

    def test_numeric_inputs_only(self):
        self.assertEqual(cm.validate({}),cm.DEFAULTS)
        self.assertEqual(cm.validate({'nx':137})['nx'],137)
        with self.assertRaises(ValueError):
            cm.validate(dict(nx=2,fraction=.4))
        for key,value in [('model','new Model()'),('model',[]),('cores',True),('cores',-1),
                          ('nx',1),('ny',2.0),('nx',2**31),('fraction',0),('k_w_mk',float('nan')),
                          ('height_mm',1<<1500),('dp_pa',float('inf')),('inlet_c',-300),
                          ('flux_w_m2',None),('mu_mpa_s','1'),('inputfile','demo.mph'),
                          ('command','java'),('plan',{'cores':1})]:
            with self.subTest(key=key),self.assertRaises(ValueError):
                cm.validate({key:value})

    def test_render_converts_to_si_and_never_interpolates_text(self):
        code=cm._render(cm.validate({'model':'flow'}))
        self.assertNotIn('/*PM_INPUTS_SI*/',code)
        self.assertIn('1.0,0.06,0.01,60.0,20.0,15.0,1000.0,100.0,20.0,1.0,0.01,0.001,4180000.0',code)

    def test_resource_preflight(self):
        with patch.object(cm,'available',return_value=True), \
                patch.object(cm.local_compute,'cpu_info',return_value=dict(usable=8)), \
                patch.object(cm.local_compute,'available_memory',return_value=16<<30):
            small=cm.plan({})
            big=cm.plan({},nx=500,ny=300)
            self.assertTrue(small['ready'])
            self.assertLess(small['cores'],big['cores'])
            self.assertLessEqual(big['cores'],7)
            self.assertEqual(cm.plan({},cores=8)['cores'],8)
            with self.assertRaises(ValueError):
                cm.plan({},cores=9)
            self.assertFalse(cm.plan({},nx=4000,ny=4000)['ready'])
        with patch.object(cm,'available',return_value=False):
            self.assertIn('COMSOL',cm.plan({})['detail'])
            self.assertFalse(cm.plan({})['ready'])

    def _heat(self):
        data=cm.validate(dict(nx=2,ny=2))
        with ZipFile(self.folder/'result.mph','w') as z:
            for name in ('model.xml','mesh1.mphbin','solution1.mphbin'):
                z.writestr(name,b'fixed')
        field='x_m,y_m,value\n'+''.join(
            f'{i*.03},{j*.005},{30+(2-j)/3}\n' for j in range(3) for i in range(3))
        (self.folder/'field.csv').write_text(field)
        log='PMMACRO 0 2 2 4 3 3 30.6666666666667 30.333333333333 60 60 30\nPMMACRO_END\n'
        (self.folder/'console.log').write_text(log)
        return data,log,field

    def test_check_grid_units_energy_and_temperature(self):
        data,_,_=self._heat()
        r=cm._audit(data,self.folder)
        self.assertEqual(len(r['field']['values']),9)
        self.assertEqual(r['metrics']['input_w_m'],60)
        self.assertAlmostEqual(r['metrics']['balance_error'],0)
        self.assertAlmostEqual(r['metrics']['abs_error_k'],0)

    def test_flow_checks_profile_independently_of_integrated_flux(self):
        data,_,_=self._heat()
        data.update(model='flow',dp_pa=.48)
        # u_max = dp H²/(8 mu L) = 0.1, U_mean = 2 u_max/3.
        v=.1*2/3
        q=v*.01
        log=f'PMMACRO 1 2 2 4 3 3 0.1 {v} {q} {q} {v}\nPMMACRO_END\n'
        (self.folder/'console.log').write_text(log)
        field='x_m,y_m,value\n'+''.join(
            f'{i*.03},{j*.005},{.1 if j==1 else 0.}\n' for j in range(3) for i in range(3))
        (self.folder/'field.csv').write_text(field)
        r=cm._audit(data,self.folder)
        self.assertTrue(r['verified'])
        self.assertAlmostEqual(r['metrics']['profile_error'],0)
        (self.folder/'field.csv').write_text(field.replace(',0.1\n',',0.2\n'))
        self.assertFalse(cm._audit(data,self.folder)['verified'])

    def test_channel_keeps_numeric_warnings_if_heat_is_not_conserved(self):
        data,log,_=self._heat()
        data.update(model='channel')
        (self.folder/'console.log').write_text(log.replace('MACRO 0','MACRO 2').replace('60 60','60 55'))
        r=cm._audit(data,self.folder)
        self.assertFalse(r['verified'])
        self.assertAlmostEqual(r['metrics']['balance_error'],5/60)
        self.assertEqual(r['metrics']['outlet_c'],30)

    def test_bad_archive_number_coordinates_or_missing_marker_fail(self):
        data,log,field=self._heat()
        for bad in [log.replace('PMMACRO_END',''),log.replace('4 3 3','5 3 3'),
                    log.replace('60 60','nan 60'),log+log]:
            with self.assertRaises(ValueError):
                (self.folder/'console.log').write_text(bad)
                cm._audit(data,self.folder)
        (self.folder/'console.log').write_text(log)
        for bad in [field.replace('0.0,0.0','1,0'),field.replace('30.0','inf'),field[:70]]:
            with self.assertRaises(ValueError):
                (self.folder/'field.csv').write_text(bad)
                cm._audit(data,self.folder)
        (self.folder/'field.csv').write_text(field)
        with ZipFile(self.folder/'result.mph','w') as z:
            z.writestr('model.xml',b'unfinished')
        with self.assertRaises(ValueError):
            cm._audit(data,self.folder)

    def test_cancellation_does_not_launch_or_publish_results(self):
        token=uuid4().hex
        with patch.object(cm,'available',return_value=True), patch.object(cm,'_execute') as execute:
            result=cm.run(dict(plan=cm.plan({})),run_id=token,progress=lambda _:None,stopped=lambda:True)
            self.assertFalse(result['ok'])
            self.assertEqual(result['status'],'stopped')
            self.assertFalse(execute.called)
            self.assertEqual(json.loads((self.folder/token/'summary.json').read_text(encoding='utf8')),result)
            for existing in [token,'../x','Z'*32]:
                with self.assertRaises(ValueError):
                    cm.run({},run_id=existing,progress=lambda _:None,stopped=lambda:False)

    def test_timeout_and_stop_reap_launched_process(self):
        for stopped,exception in [(lambda:False,subprocess.TimeoutExpired),(lambda:True,cm.Stopped)]:
            with self.assertRaises(exception):
                cm._execute(self.folder,[sys.executable,'-c','import time; time.sleep(20)'],
                            'console.log',.05,stopped,1)

    @unittest.skipUnless(os.environ.get('PM_TEST_COMSOL')=='1','按需运行本机 COMSOL')
    def test_real_models(self):
        for model in ('heat','flow','channel'):
            with self.subTest(model=model):
                values=dict(model=model,nx=43,ny=18,cores=2)
                if model=='channel':
                    values['k_w_mk']=.6
                p=cm.plan({},**values)
                self.assertTrue(p['ready'],p['detail'])
                updates=[]
                run=uuid4().hex
                r=cm.run(dict(values,plan=p),run_id=run,progress=updates.append,stopped=lambda:False)
                self.assertTrue(r['ok'],r['detail'])
                self.assertEqual(r['cores'],2)
                self.assertEqual(len(r['field']['values']),44*19)
                self.assertTrue((self.folder/run/'result.mph').is_file())
                self.assertEqual([u['step'] for u in updates],[1,2,3])
                if model=='flow':
                    self.assertLess(r['metrics']['profile_error'],1e-3)
                else:
                    self.assertLess(r['metrics']['balance_error'],.005)
                    if model=='heat':
                        self.assertLess(r['metrics']['abs_error_k'],1e-3)

