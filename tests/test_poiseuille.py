"""Controlled local MPI models, including opt-in real precision and partition checks."""
import math
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from scripts import poiseuille as flow, rbc

SPEC = dict(kind='research', topic='flow', question='我要一个泊肃叶流的案例，参数你根据常用的定',
            inputs=dict(goal='validation'))
RBC = dict(kind='research',topic='convection',question='RBC',inputs=dict(goal='benchmark'))
DEFAULTS = dict(width=128, height=64, processes=0, max_steps=100000, nu=.1, umax=.03)


class PoiseuilleTests(unittest.TestCase):
    def test_check_parameters_and_reject_nonfinite_values(self):
        self.assertEqual(flow.validate(DEFAULTS),DEFAULTS)
        for bad in [dict(nu=math.nan),dict(umax=math.inf),dict(umax=True),dict(nu=0),
                    dict(umax=.09),dict(force=.01),dict(processes=False),dict(width=None),
                    dict(width=3),dict(width=2**30,height=512),dict(height=1),dict(height=False),
                    dict(width=128.),dict(processes=-1),dict(max_steps=500001),dict(plan={})]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                flow.validate(DEFAULTS|bad)

    def test_project_binding_and_custom_shape(self):
        with patch.object(flow,'toolchain',return_value={}):
            plan=flow.plan(SPEC,64,0,121)
            self.assertTrue(plan['ready'])
            self.assertEqual((plan['nx'],plan['ny']),(121,64))
            self.assertAlmostEqual(plan['force'],8*.1*.03/64**2)
            self.assertAlmostEqual(plan['re'],12.8)  # Re = mean velocity * H / nu
            with self.assertRaises(ValueError):
                flow.plan(RBC,64,0)
            self.assertTrue(flow.plan(dict(SPEC,inputs=dict(goal='resistance')),64,0)['ready'])
            with self.assertRaises(ValueError):
                flow.plan(SPEC,65,0,128,nu=math.nan)
        with patch.object(flow,'toolchain',side_effect=ValueError('缺少 MPI')):
            self.assertFalse(flow.plan(SPEC,64,0)['ready'])

    def test_rbc_rectangular_cell_with_legacy_default(self):
        opts=dict(mode='convection',height=65,processes=0,max_steps=500000)
        with patch.object(rbc,'toolchain',return_value={}):
            self.assertEqual(rbc.plan(RBC,65,0)['nx'],130)
            self.assertEqual(rbc.plan(RBC,65,0,139)['nx'],139)
        self.assertEqual(rbc.validate(dict(opts,width=139))['width'],139)
        with patch('scripts.local_compute.available_memory',return_value=2**30):
            self.assertEqual(rbc.validate(dict(opts,width=1025,height=513))['height'],513)
        with patch('scripts.local_compute.available_memory',return_value=8192),self.assertRaisesRegex(ValueError,'内存'):
            rbc.validate(dict(opts,width=128))
        for bad in [dict(width=0),dict(width=512,height=2**30),dict(width=1024,height=1),dict(width=False)]:
            with self.assertRaises(ValueError):
                rbc.validate(opts|bad)

    def test_corrupt_field_fails_even_if_monitor_looks_good(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'field.csv'
            for row in ('0,0,0,0,1', '0,0,nan,0,1', '1,0,0,0,1'):
                path.write_text('x,y,ux,uy,rho\n'+row+'\n')
                with self.assertRaises(ValueError):
                    flow.read_field(path,2,1,.03)

    def test_driven_convection_reuses_control_numbers_and_rejects_wrong_case(self):
        for mode in ('forced','mixed'):
            spec=dict(RBC,question='周期通道',inputs=dict(goal='benchmark',regime=mode,re=200,pr=1.2))
            with patch.object(rbc,'toolchain',return_value={}):
                p=rbc.plan(spec,36,0,99)
                self.assertTrue(p['ready'])
                self.assertEqual(p['mode'],mode)
                self.assertEqual(p['ra'],0 if mode=='forced' else 10000)
                self.assertEqual(p['re'],200)
                self.assertAlmostEqual(p['target_speed']*p['ny']/p['nu'],200)
                self.assertAlmostEqual(p['force']*p['ny']**2/(12*p['nu']),p['target_speed'])
                self.assertLessEqual(p['target_speed'],.040001)
                with self.assertRaises(ValueError):
                    rbc.plan(spec,36,0,mode='convection')
                with self.assertRaises(ValueError):
                    rbc.plan(spec,36,0,mode=mode,reference=True)
                calibration=rbc.plan(spec,36,0,mode='conduction',reference=True)
                self.assertTrue(calibration['reference'])
                self.assertEqual(calibration['pr'],.71)
                self.assertEqual(calibration['force'],0)


@unittest.skipUnless(os.environ.get('PM_TEST_MPI')=='1','按需运行本机 Windows MPI')
class RealMpiTests(unittest.TestCase):
    def compute(self,solver,plan,inputs):
        self.assertTrue(plan['ready'],plan['detail'])
        with tempfile.TemporaryDirectory() as tmp,patch.object(solver,'OUTPUT',Path(tmp)):
            run=uuid4().hex
            result=solver.run(dict(inputs,plan=plan),progress=lambda _:None,
                              stopped=lambda:False,run_id=run)
            self.assertTrue(result['ok'],result['detail'])
            self.assertEqual(result['step'],inputs['max_steps'])
            return result,(Path(tmp)/run/'field.csv').read_bytes()

    def test_rectangular_flow_full_field_and_errors(self):
        def solve(ranks,steps):
            p=flow.plan(SPEC,21,ranks,37)
            return self.compute(flow,p,dict(DEFAULTS,width=37,height=21,processes=ranks,max_steps=steps))
        early,_=solve(1,500)
        self.assertFalse(early['verified'])
        serial,field=solve(1,11000)
        self.assertTrue(serial['verified'],serial['detail'])
        self.assertLess(serial['profile_error'],1e-6)
        self.assertEqual(len(serial['profile']),21)
        self.assertAlmostEqual(serial['max_speed'],.03,places=8)
        self.assertAlmostEqual(serial['flow_rate'],21*serial['mean_speed'],places=10)
        ranks=min(flow.plan(SPEC,21,0,37)['max_processes'],3)
        if ranks>1:
            parallel,gathered=solve(ranks,11000)
            self.assertEqual(field,gathered)
            self.assertAlmostEqual(serial['profile_error'],parallel['profile_error'],places=10)

    def test_nonstandard_rbc_aspect_ratio(self):
        p=rbc.plan(RBC,33,0,97)
        result,_=self.compute(rbc,p,dict(width=97,height=33,mode='conduction',processes=0,max_steps=531))
        self.assertLess(result['linear_error'],1e-10)
        self.assertEqual(result['field']['width'],97)

    def test_driven_channel_measures_velocity_without_imposing_a_profile(self):
        for mode in ('forced','mixed'):
            spec=dict(RBC,question='周期通道',inputs=dict(goal='benchmark',regime=mode,re=8,pr=1))
            n=min(2,rbc.plan(spec,18,0,37)['max_processes'])
            p=rbc.plan(spec,18,n,37,mode=mode)
            result,_=self.compute(rbc,p,dict(width=37,height=18,mode=mode,processes=n,max_steps=22000))
            self.assertGreater(result['measured_re'],0)
            self.assertGreater(result['measured_re'],result['history'][0]['measured_re'])
            self.assertEqual(result['re'],8)
            if mode=='forced':
                # Midpoint quadrature of the nodal parabola exceeds the exact mean.
                self.assertAlmostEqual(result['measured_re'],8*(1+.5/18**2),places=6)
                self.assertAlmostEqual(result['history'][-1]['nu_bottom'],1,places=8)
            else:
                self.assertGreater(result['history'][-1]['nu_bottom'],1.1)
