"""Scalar controls and opt-in checks against diffusion and isothermal phase change."""
import math
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from scripts import rbc, scalar


DEFAULTS = dict(width=128,height=64,processes=0,max_steps=20000,diffusivity=.1)


class ScalarTests(unittest.TestCase):
    def test_input_contract_and_project_binding(self):
        with self.assertRaises(ValueError):
            scalar.Scalar('flow')
        for topic in ('heat','mass','phase'):
            solver=scalar.Scalar(topic)
            spec=dict(kind='research',topic=topic)
            inputs=DEFAULTS | (dict(latent=1.) if topic=='phase' else {})
            self.assertEqual(solver.validate(inputs),inputs)
            for invalid in (dict(diffusivity=.004),dict(diffusivity=.31),dict(diffusivity=True),
                            dict(diffusivity=math.nan),dict(width=2),dict(processes=-1),
                            dict(height=7.5),dict(max_steps=99),dict(plan={}),dict(latent=.001)):
                with self.subTest(topic=topic,invalid=invalid),self.assertRaises(ValueError):
                    solver.validate(inputs | invalid)
            with self.assertRaises(ValueError):
                solver.validate(DEFAULTS if topic=='phase' else DEFAULTS | dict(latent=1.))
            with self.assertRaises(ValueError):
                solver.plan(dict(spec,topic='flow'),64,0)
            with self.assertRaises(ValueError):
                solver.plan(spec,64,0,latent=math.inf)
            with patch.object(rbc,'toolchain',return_value={}):
                plan=solver.plan(spec,71,0,width=103)
                self.assertTrue(plan['ready'])
                self.assertEqual((plan['nx'],plan['ny']),(103,71))
                self.assertEqual(plan['latent'],1 if topic=='phase' else 0)
            with patch.object(rbc,'toolchain',side_effect=ValueError('缺少编译器')):
                self.assertFalse(solver.plan(spec,64,0)['ready'])

    def test_invalid_cells_cannot_pass_with_a_valid_monitor(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'field.csv'
            for row in ('1,0,0,0','0,0,nan,0','0,0,0,0.1','0,0,0,0\n0,0,0,0'):
                path.write_text('x,y,value,liquid\n'+row+'\n')
                with self.assertRaises(ValueError):
                    scalar.read_field(path,1,1,'heat')

    def test_two_dimensional_preview_preserves_cell_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'field.csv'
            path.write_text('x,y,value,liquid\n'+''.join(
                f'{x},{y},{1-(y+.5)/129},0\n' for y in range(129) for x in range(265)))
            field,checks=scalar.read_field(path,265,129,'mass')
            self.assertEqual((field['width'],field['height']),(89,65))
            self.assertAlmostEqual(checks['mean'],.5)
            self.assertEqual(len(field['concentration']),89*65)
            self.assertGreater(field['concentration'][0],field['concentration'][-1])

    def test_early_diffusion_undershoot_is_disclosed_without_clipping(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp)/'field.csv').write_text('x,y,value,liquid\n0,0,0.2,0\n0,1,-0.01,0\n')
            result=dict(nx=1,ny=2,history=[dict(mean=.095,linear_error=.55,
                                               liquid_fraction=0,balance_error=1e-10)])
            scalar.Scalar('mass')._finish(Path(tmp),result)
            self.assertIn('超出',result['detail'])
            self.assertTrue(result['warnings'])
            self.assertEqual(result['field']['concentration'],[.2,-.01])


@unittest.skipUnless(os.environ.get('PM_TEST_MPI')=='1','按需运行本机 Windows MPI')
class RealScalarTests(unittest.TestCase):
    def solve(self,topic,ny,steps,ranks):
        solver=scalar.Scalar(topic)
        p=solver.plan(dict(kind='research',topic=topic),ny,ranks,width=29)
        self.assertTrue(p['ready'],p['detail'])
        args=dict(DEFAULTS,width=29,height=ny,processes=ranks,max_steps=steps)
        if topic=='phase':
            args['latent']=1.
        with tempfile.TemporaryDirectory() as tmp, patch.object(scalar,'OUTPUT',Path(tmp)):
            run=uuid4().hex
            result=solver.run(dict(solver.validate(args),plan=p),progress=lambda _:None,
                              stopped=lambda:False,run_id=run)
            self.assertTrue(result['ok'],result['detail'])
            self.assertEqual(result['step'],steps)
            self.assertEqual(result['status'],topic+'_result')
            self.assertLess(result['balance_error'],1e-9)
            return result,(Path(tmp)/(topic+'-mpi')/run/'field.csv').read_bytes()

    def test_transient_diffusion_and_uneven_partitions(self):
        # Unit step at the lower plate. Compare at fixed Fourier number 0.05.
        def error(height):
            result,_=self.solve('heat',height,height**2//2,1)
            def exact(y):
                s=(y+.5)/height
                return 1-s-sum(2*math.sin(m*math.pi*s)/(m*math.pi)*math.exp(-.05*(m*math.pi)**2)
                               for m in range(1,30))
            return max(abs(t-exact(i//29)) for i,t in enumerate(result['field']['temperature']))
        coarse,fine=error(16),error(32)
        self.assertLess(fine,coarse/3)
        self.assertLess(fine,.0004)
        ranks=min(3,scalar.Scalar('mass').plan(dict(kind='research',topic='mass'),16,0,29)['max_processes'])
        mass,raw=self.solve('mass',16,10000,ranks)
        self.assertIn('concentration',mass['field'])
        self.assertLess(mass['linear_error'],1e-10)
        self.assertAlmostEqual(mass['lower_flux'],.1/16,places=10)
        self.assertAlmostEqual(mass['upper_flux'],.1/16,places=10)
        _,reference=self.solve('heat',16,10000,1)
        self.assertEqual(raw,reference)

    def test_latent_energy_delays_heating(self):
        phase,_=self.solve('phase',16,1000,0)
        sensible,_=self.solve('heat',16,1000,0)
        self.assertLess(phase['mean'],sensible['mean'])
        self.assertTrue(0 < phase['liquid_fraction'] < .5)
        for value,f in zip(phase['field']['temperature'],phase['field']['liquid']):
            self.assertTrue(value==.5 or (value<.5 and f==0) or (value>.5 and f==1))
