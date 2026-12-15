import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from scripts import pore_study as study


class CopperPoreTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.calls = []

    def fake(self, mask, axis, force, steps, interval):
        self.calls.append((axis, force))
        return self.solution(mask,axis,force,steps,interval)

    def solution(self, mask, axis, force, steps, interval,scale=1):
        velocity=force*mask.shape[0]**2/10*scale
        tail=[dict(step=j,drift=1e-7,mean_velocity=velocity) for j in (1100,1200)]
        return dict(axis=axis, force=force, steps_requested=steps, steps=1200,nu=.2,lambda_trt=3/16,
                    mask_sha256=hashlib.sha256(mask).hexdigest(), source_sha256=study.kernel_hash(),
                    interval=interval, mean_velocity=velocity, history=tail,
                    flux_min=velocity-abs(velocity)*1e-4,flux_max=velocity+abs(velocity)*1e-4,
                    max_speed=.001, mass_error=1e-12, density_error=1e-5,
                    flux_spread=.0001, drift=1e-7, converged=True, ok=True)

    def run_study(self, inputs=None, **kwargs):
        kwargs.setdefault('solve', self.fake)
        return study.run({'study':'single', **(inputs or {})}, output=self.root, **kwargs)

    def test_lock_parameters_and_preview_bits(self):
        for key, val in [('path','E:'), ('axis', 'q'), ('pitch_mm',True), ('ratio',.07),
                         ('reuse','false'), ('max_steps',40000), ('size',32.0), ('study',[])]:
            with self.assertRaises(ValueError):
                study.validate({key:val})
        import base64
        geo=study.preview({})
        self.assertEqual(geo['spacing_um'],62.5)
        bits=np.unpackbits(np.frombuffer(base64.b64decode(geo['bits']),np.uint8),bitorder='little')
        self.assertEqual(hashlib.sha256(bits).hexdigest(),geo['mask_sha256'])
        with self.assertRaises(ValueError):
            study.preview({'source':'other'})

    def test_force_reversal_dimension_and_mesh(self):
        r=self.run_study({'study':'mesh'})
        self.assertTrue(r['ok'])
        self.assertEqual(len(r['groups']),3)
        self.assertEqual(self.calls,[('x',g) for g in study.FORCES]*3)
        self.assertLess(r['mesh_delta'],1e-12)
        for group in r['groups']:
            self.assertAlmostEqual(group['k_m2'],.2*.1*.002**2,places=17)
        self.assertTrue((self.root/r['run_id']/'summary.json').is_file())

    def test_cache_rechecks_and_does_not_cross_conditions(self):
        r=self.run_study()
        self.calls.clear()
        repeat=self.run_study(prior=[r])
        self.assertEqual(repeat['groups'][0]['reused_from'],r['run_id'])
        self.assertEqual(self.calls,[])
        for params in [{'pitch_mm':3},{'max_steps':2000},{'axis':'z'},{'ratio':.10},{'reuse':False}]:
            self.run_study(params,prior=[r])
        self.assertEqual(len(self.calls),15)
        r['groups'][0]['trials'][1]['mass_error']=.2
        self.run_study(prior=[r])
        self.assertEqual(len(self.calls),18)

    def test_bad_physics_stop_the_current_group(self):
        for changes in [dict(mass_error=.01),dict(max_speed=.3),dict(converged=False),
                        dict(mean_velocity=-.1),dict(flux_spread=None),dict(density_error=.02),
                        dict(source_sha256='changed'),dict(drift=float('nan'))]:
            with self.subTest(changes=changes):
                self.calls.clear()
                r=self.run_study(solve=lambda *args:self.fake(*args)|changes)
                self.assertEqual(len(self.calls),1)
                self.assertIsNone(r['groups'][0]['k_m2'])
                self.assertTrue(r['groups'][0]['reason'])

    def test_non_linear_or_nonreciprocal_do_not_become_evidence(self):
        for bad in [-1e-6,2e-6]:
            def response(*args):
                return self.solution(*args,scale=1.3 if args[2]==bad else 1)
            r=self.run_study(solve=response)
            self.assertIsNone(r['groups'][0]['k_m2'])
            self.assertEqual(r['status'],'pore_review')

    def test_stop_retains_partial_controls(self):
        r=self.run_study(stopped=lambda:len(self.calls)>0)
        self.assertEqual(r['status'],'stopped')
        self.assertEqual(len(r['groups'][0]['trials']),1)
        self.assertIsNone(r['groups'][0]['k_m2'])

    def test_resolution_can_hide_distinct_strut_diameters(self):
        r=self.run_study({'study':'ratios','size':32})
        self.assertTrue(r['ok'])
        self.assertEqual(r['executions'],6)
        self.assertIsNone(r['groups'][1]['k_m2'])
        self.assertIn('体素相同',r['groups'][1]['reason'])
        self.assertEqual(r['status'],'pore_review')

    def test_grid_warning_remains_even_when_all_velocity_fields_stabilize(self):
        def sensitive(*args):
            return self.solution(*args,scale=.9 if args[0].shape[0]==48 else 1)
        r=self.run_study({'study':'mesh'},solve=sensitive)
        self.assertTrue(all(g['k_m2'] for g in r['groups']))
        self.assertAlmostEqual(r['mesh_delta'],1/9)
        self.assertEqual(r['status'],'pore_review')
        self.assertIn('网格影响',r['warnings'][0])
        single=self.run_study(prior=[r])
        self.assertEqual(single['executions'],0)
        self.assertEqual(single['status'],'pore_review')
        self.assertIn('网格影响',single['warnings'][0])

    def test_missing_winding_or_disconnected_copper_blocks_solver(self):
        from scripts import kelvin
        describe=kelvin.describe
        for key in ['solid_connected','periodic_connected','connected','solid_winds_all_axes']:
            with patch.object(kelvin,'describe',lambda mask,axis:describe(mask,axis)|{key:False}):
                r=self.run_study()
                self.assertFalse(r['groups'][0]['geo']['eligible'])
                self.assertIsNone(r['groups'][0]['k_m2'])
                self.assertEqual(self.calls,[])

    def test_reject_inconsistent_cached_monitors(self):
        for key in ['flux_min','flux_max','nu','monitor_tail']:
            r=self.run_study()
            t=r['groups'][0]['trials'][0]
            t[key]=[] if key=='monitor_tail' else t[key]*2
            self.assertEqual(self.run_study(prior=[r])['executions'],3)

    def test_transient_windows_lock_only_retries_the_publish(self):
        replace=Path.replace
        locked=[]
        def share_violation(path,target):
            if not locked and target.name=='summary.json':
                locked.append(path)
                exc=PermissionError('sharing violation')
                exc.winerror=32
                raise exc
            return replace(path,target)
        with patch.object(Path,'replace',share_violation):
            r=self.run_study()
        self.assertEqual(len(locked),1)
        self.assertEqual(len(self.calls),3)
        self.assertFalse(locked[0].exists())
        self.assertTrue((self.root/r['run_id']/'summary.json').is_file())
