"""Synthetic raw fields exercise the independent audit without spawning a solver."""
import csv
import hashlib
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import numpy as np

from agent_core.flow_review import review_flow
from scripts import pore_study


class FlowReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.output = Path(tmp.name)
        self.params = dict(study='mesh', axis='z', ratio=.08, pitch_mm=3)

    def study(self, **options):
        return self.synthetic(self.output, self.params, **options)

    @staticmethod
    def synthetic(output, params, scale=lambda n, force: 1, run_id=None, windows=None, **options):
        run = run_id or uuid4().hex

        def solve(mask, axis, force, steps, interval):
            n = len(mask)
            directory = output / run / ('case-' + uuid4().hex)
            directory.mkdir()
            config = dict(axis=axis, force=force, steps_requested=steps, interval=interval,
                          shape_zyx=list(mask.shape), solid=1, fluid=0, case_dir=directory.name,
                          mask_sha256=hashlib.sha256(mask).hexdigest(),
                          source_sha256=pore_study.kernel_hash(), porosity=float((mask == 0).mean()),
                          nu=.2, lambda_trt=3/16)
            (directory/'config.json').write_text(json.dumps(config), encoding='utf8')
            mask.tofile(directory/'mask.raw')
            # A constructed test field, constant superficial speed across sections.
            speed = n*n * force * scale(n, force) / 10
            transverse = tuple(i for i, a in enumerate('zyx') if a != axis)
            fluid = mask == 0
            u = np.zeros((*mask.shape, 3))
            u[..., 'xyz'.index(axis)] = speed * fluid / fluid.mean(axis=transverse, keepdims=True)
            np.save(directory/'velocity.npy', u, allow_pickle=False)
            last = dict(mean_velocity=speed, mass_error=1.e-12, density_error=1.e-6, drift=1.e-7,
                        max_speed=float(abs(u).max()), flux_min=speed, flux_max=speed)
            count = windows(force) if windows else 3
            rows = [dict(step=i*interval, **last) for i in range(1,count+1)]
            for row in rows[:-2]:
                row['drift'] = 1.
            with (directory/'monitor.csv').open('w', encoding='ascii', newline='') as stream:
                writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
                writer.writeheader()
                writer.writerows(rows)
            return dict(config, **last, steps=count*interval, history=[dict(r,flux_spread=0.) for r in rows],
                        flux_spread=0., ok=True, converged=True)

        return pore_study.run(params, run_id=run, solve=solve, output=output, **options)

    def review(self, result):
        report = review_flow(self.params, result, output=self.output)
        json.dumps(report, allow_nan=False)
        if not report['usable']:
            self.assertNotIn('permeability_m2', report['metrics'])
        return report

    def test_complete_recomputed_synthetic_mesh_and_cache(self):
        result = self.study()
        original = deepcopy(result)
        for data in [result, self.study(prior=[result])]:
            report = self.review(data)
            self.assertTrue(report['ok'] and report['usable'], report)
            metrics = report['metrics']
            self.assertAlmostEqual(metrics['permeability_m2'], .2*.003**2 / 10, places=18)
            self.assertLess(metrics['mesh_delta'], 1e-12)
            self.assertEqual(metrics['axis'], 'z')
            self.assertFalse(metrics['sample_eligible'])
            self.assertIn('理想', report['reason'])
        self.assertEqual(result, original)

    def test_stable_mesh_sensitive_study_is_an_inconclusive_result(self):
        result = self.study(scale=lambda n, force: .90 if n==48 else 1.)
        report = self.review(result)
        self.assertTrue(report['ok'], report)
        self.assertFalse(report['usable'])
        self.assertAlmostEqual(report['metrics']['mesh_delta'], 1/9)
        self.assertIn('11.11%', report['reason'])
        result.update(status='pore_local', warnings=[], mesh_delta=.01)
        self.assertFalse(self.review(result)['ok'])

    def test_single_grid_never_establishes_grid_sensitivity(self):
        self.params.update(study='single', axis='y', size=24)
        report = self.review(self.study())
        self.assertTrue(report['ok'], report)
        self.assertFalse(report['usable'])
        self.assertIn('网格', report['next'])

    def test_geometry_and_report_cannot_override_measurements(self):
        self.params.update(study='single', size=24)
        pristine = self.study()
        for destination, values in [
                ('result', {'status':'stopped', 'source_sha256':'invalid', 'source':'实测', 'executions':0,
                            'ok':False, 'table':{}, 'groups':[], 'run_id':'../other'}),
                ('geo', {'bits':'AAAA', 'mask_sha256':'bad', 'connected':False,
                         'pitch_mm':1, 'spacing_um':5, 'porosity':.9}),
                ('group', {'reused_from':'../other', 'reverse_error':.02, 'double_error':.05,
                           'trials':[], 'k_m2':3e-7}),
                ('trial', {'nu':.1, 'force':-1e-6, 'max_speed':float('nan'), 'axis':'x',
                           'steps':100, 'mass_error':1e-4, 'density_error':1e-2, 'drift':1e-6,
                           'flux_min':0, 'flux_spread':True, 'monitor_tail':[], 'k_m2':1e-3,
                           'case_dir':'../other', 'converged':False})]:
            for key, value in values.items():
                with self.subTest(destination=destination, key=key):
                    r = deepcopy(pristine)
                    g = r['groups'][0]
                    target = dict(result=r, geo=g['geo'], group=g, trial=g['trials'][0])[destination]
                    target[key] = value
                    self.assertFalse(self.review(r)['ok'])

    def test_cached_case_requires_matching_original_cell_even_when_voxels_are_identical(self):
        self.params.update(study='single', size=32)
        prior = self.study()
        cached = self.study(prior=[prior])
        self.assertEqual(cached['executions'], 0)
        self.assertTrue(self.review(cached)['ok'])
        path = self.output / prior['run_id'] / 'plan.json'
        plan = json.loads(path.read_text(encoding='utf8'))
        plan['plan'][0]['ratio'] = .06  # same voxel mask as .08 on 32³
        path.write_text(json.dumps(plan), encoding='utf8')
        self.assertFalse(self.review(cached)['ok'])

    def test_time_limited_result_requests_more_steps(self):
        self.params.update(study='single', size=24)
        result = self.study()
        trial = result['groups'][0]['trials'][0]
        path = self.output / result['run_id'] / trial['case_dir'] / 'monitor.csv'
        path.write_text(path.read_text(encoding='ascii').replace('1e-07', '1e-05'), encoding='ascii')
        report = self.review(result)
        self.assertFalse(report['ok'])
        self.assertIn('延长', report['next'])

    def test_missing_and_modified_raw_monitors_or_field_block_reuse(self):
        self.params.update(study='single', axis='x', size=24)
        r = self.study()
        folder = self.output / r['run_id'] / r['groups'][0]['trials'][0]['case_dir']
        path = folder / 'monitor.csv'
        original = path.read_text(encoding='ascii')
        path.write_text(original.replace('1e-12', '0.1', 1), encoding='ascii')
        self.assertFalse(self.review(r)['ok'])
        path.write_text(original, encoding='ascii')
        self.assertTrue(self.review(r)['ok'])
        velocity = folder / 'velocity.npy'
        np.save(velocity, np.load(velocity, allow_pickle=False)*.99)
        self.assertFalse(self.review(r)['ok'])
        velocity.unlink()
        self.assertFalse(self.review(r)['ok'])

    def test_bad_reverse_or_double_force_cannot_be_approved_by_labels(self):
        self.params.update(study='single', size=24)
        for bad in (-1e-6, 2e-6):
            r = self.study(scale=lambda n, force: 1.1 if force == bad else 1)
            r['groups'][0].update(k_m2=.2*.003**2/10, reason='', reverse_error=0, double_error=0)
            for t in r['groups'][0]['trials']:
                t['reason'] = ''
            r.update(status='pore_local', warnings=[])
            self.assertFalse(self.review(r)['ok'])

    def test_malformed_data_never_produces_a_result(self):
        for args in [(None,None), ({'axis':'zz'},{}), ({},[]), ({},{'ok':True})]:
            report = review_flow(*args)
            self.assertFalse(report['ok'] or report['usable'])
            self.assertTrue(report['reason'] and report['next'])


class FlowRefinementTests(unittest.TestCase):
    legacy='a4bfec5bc7a086840d23e8c4cb48ab155da4e3a373cc6769977ba03754c1ca6b'

    @classmethod
    def setUpClass(cls):
        tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root=Path(tmp.name)
        cls.base_p=pore_study.validate(dict(axis='y'))
        cls.fine_p=dict(cls.base_p,study='single',size=64,max_steps=12000,reuse=False)
        with patch.object(pore_study,'kernel_hash',return_value=cls.legacy):
            cls.base=FlowReviewTests.synthetic(cls.root,cls.base_p,
                       scale=lambda n,f:.90 if n==48 else 1.)
        cls.fine=FlowReviewTests.synthetic(cls.root,cls.fine_p,scale=lambda n,f:.94,
                       windows=lambda f:5 if f<0 else 3)

    def combined(self, *, base=None, fine=None, inputs=None):
        from agent_core.flow_review import review_refinement
        report=review_refinement(self.base_p,base or self.base,inputs or self.fine_p,
                                 fine or self.fine,output=self.root)
        json.dumps(report,allow_nan=False)
        if not report['usable']:
            self.assertNotIn('permeability_m2',report['metrics'])
        return report

    def test_only_mesh_warning_can_trigger_extension(self):
        from agent_core.flow_review import can_refine
        check=review_flow(self.base_p,self.base,output=self.root)
        self.assertTrue(check['ok'],check)
        self.assertFalse(check['usable'])
        self.assertTrue(can_refine(self.base_p,self.base,check))
        old=deepcopy(check)
        old['metrics'].pop('grids')
        self.assertTrue(can_refine(self.base_p,self.base,old))
        for warnings in ([],['其他告警'],self.base['warnings']+['另有告警']):
            self.assertFalse(can_refine(self.base_p,dict(self.base,warnings=warnings),check))
        for changes in (dict(max_steps=12000),dict(study='ratios'),dict(axis='z')):
            self.assertFalse(can_refine(self.base_p|changes,self.base,check))
        self.assertFalse(can_refine(self.base_p,self.base,dict(check,ok=False)))
        self.assertFalse(can_refine(self.base_p,self.base,dict(check,usable=True)))
        self.assertFalse(can_refine(None,None,None))

    def test_four_grids_recomputed_with_fine_denominator(self):
        result=self.combined()
        self.assertTrue(result['ok'] and result['usable'],result)
        m=result['metrics']
        self.assertEqual((m['study'],m['axis'],m['groups'],m['trials']),('refinement','y',4,12))
        self.assertFalse(m['sample_eligible'])
        self.assertAlmostEqual(m['permeability_m2'],.2*.002**2*.94/10,places=18)
        self.assertAlmostEqual(m['prior_mesh_delta'],1/9)
        self.assertAlmostEqual(m['mesh_delta'],1-.90/.94)
        self.assertEqual([g['size'] for g in m['grids']],[24,32,48,64])
        self.assertEqual([g['steps'] for g in m['grids']],[300,300,300,500])
        for row,group in zip(m['grids'],self.base['groups']+self.fine['groups']):
            self.assertEqual(row['porosity'],group['geo']['porosity'])
            self.assertAlmostEqual(row['k_m2'],group['k_m2'],places=18)
        check=review_flow(self.fine_p,self.fine,output=self.root)
        self.assertTrue(check['ok'])
        self.assertFalse(check['usable'])
        self.assertNotIn('permeability_m2',check['metrics'])

    def test_grid_delta_limit_is_inclusive_but_larger_gap_is_inconclusive(self):
        for scale,passed in [(.90/.95,True),(1.,False)]:
            fine=FlowReviewTests.synthetic(self.root,self.fine_p,scale=lambda n,f:scale)
            result=self.combined(fine=fine)
            self.assertTrue(result['ok'],result)
            self.assertIs(result['usable'],passed)
            self.assertAlmostEqual(result['metrics']['mesh_delta'],abs(.90/scale-1))

    def test_rejects_other_conditions_and_hidden_warnings(self):
        for changes in (dict(reuse=True),dict(max_steps=6000),dict(study='mesh'),
                        dict(axis='z'),dict(ratio=.06),dict(size=48),dict(pitch_mm=3)):
            self.assertFalse(self.combined(inputs=self.fine_p|changes)['ok'])
        self.assertFalse(self.combined(base=dict(self.base,warnings=self.base['warnings']+['另有告警']))['ok'])
        self.assertFalse(self.combined(fine=dict(self.fine,warnings=['额外告警'],status='pore_review'))['ok'])

    def test_legacy_kernel_cannot_claim_64_or_mix_versions_within_a_run(self):
        with patch.object(pore_study,'kernel_hash',return_value=self.legacy):
            legacy64=FlowReviewTests.synthetic(self.root,self.fine_p)
        self.assertFalse(review_flow(self.fine_p,legacy64,output=self.root)['ok'])
        tampered=deepcopy(self.base)
        tampered['groups'][0]['trials'][0]['source_sha256']=pore_study.kernel_hash()
        self.assertFalse(review_flow(self.base_p,tampered,output=self.root)['ok'])

    def test_each_archive_rechecked_on_combined_review(self):
        for result,artifact in ((self.base,'monitor.csv'),(self.fine,'config.json')):
            t=result['groups'][0]['trials'][0]
            path=self.root/result['run_id']/t['case_dir']/artifact
            original=path.read_bytes()
            try:
                path.write_bytes(b'broken')
                self.assertFalse(self.combined()['ok'])
            finally:
                path.write_bytes(original)
