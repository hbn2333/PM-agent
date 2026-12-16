"""Arbitrary Kelvin grids retain the historical geometry and collision operator."""
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from scripts import kelvin_mpi as solver, local_compute, rbc


def spec(**changes):
    return dict(kind='research',topic='flow',inputs=dict(goal='permeability',structure='kelvin')|changes)


class KelvinMpiTests(unittest.TestCase):
    def test_grid_and_binding(self):
        inputs=dict(size=37,processes=0,max_steps=2000)
        self.assertEqual(solver.validate(inputs),inputs)
        for bad in (dict(size=2),dict(size=True),dict(size=23.5),dict(size=1024),dict(ratio=.10),
                    dict(max_steps=500001),dict(max_steps=1),dict(processes=-1),dict(processes=True)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                solver.validate(inputs|bad)
        with patch.object(rbc,'toolchain',return_value={}):
            p=solver.plan(spec(),37,0)
            self.assertCountEqual(p['assumed'],['axis','pitch_mm','ratio'])
            old=dict(spec(),inputs=dict(goal='permeability'))
            self.assertIn('structure',solver.plan(old,32,0)['assumed'])
            self.assertEqual(p['processes'],local_compute.plan(37,37**2)['processes'])
            p=solver.plan(spec(axis='z',pitch_mm=3,ratio=.10),41,1)
            self.assertEqual((p['axis'],p['pitch_mm'],p['ratio']),('z',3,.10))
            self.assertFalse(p['assumed'])
            self.assertAlmostEqual(p['spacing_um'],3000/41)
            for invalid in (spec(structure='other'),spec(goal='validation'),
                            dict(spec(),topic='heat'),spec(axis='q'),spec(ratio=float('nan'))):
                with self.assertRaises(ValueError):
                    solver.plan(invalid,32,0)
            with self.assertRaisesRegex(ValueError,'杆径'):
                solver.plan(spec(),11,0)
            with patch.object(local_compute,'available_memory',return_value=2**20),self.assertRaisesRegex(ValueError,'内存'):
                solver.plan(spec(),65,0)

    @unittest.skipUnless(importlib.util.find_spec('numpy'),'NumPy required for voxel masks')
    def test_old_masks_and_nonmultiples_of_four(self):
        import numpy as np
        from scripts import kelvin
        for size,ratio in ((24,.08),(32,.10),(48,.06),(64,.08)):
            self.assertTrue(np.array_equal(solver.mask(size,ratio),kelvin.mask(size,ratio)))
        # Cubic symmetry including reflections must hold for odd grids too.
        for n in (29,30,31,33):
            m=solver.mask(n,.08)
            self.assertEqual(m.shape,(n,n,n))
            self.assertTrue(np.array_equal(m,m.transpose()))
            self.assertTrue(np.array_equal(m,m[::-1]))
            self.assertTrue(m.any() and not m.all())


@unittest.skipUnless(os.environ.get('PM_TEST_MPI')=='1','按需运行本机 Windows MPI')
class RealKelvinMpiTests(unittest.TestCase):
    def compute(self,root,size,ranks,steps,axis):
        p=solver.plan(spec(axis=axis),size,ranks)
        self.assertTrue(p['ready'],p['detail'])
        run=uuid4().hex
        args=dict(size=size,processes=ranks,max_steps=steps,plan=p)
        with patch.object(solver,'OUTPUT',root):
            result=solver.run(args,progress=lambda _:None,stopped=lambda:False,run_id=run)
        self.assertTrue(result['ok'],result['detail'])
        self.assertEqual(result['step'],steps)
        self.assertGreater(result['k_m2'],0)
        self.assertLess(result['max_mass_error'],1e-8)
        self.assertEqual(result['field']['width'],size)
        return result,(root/run/'velocity.raw').read_bytes()

    def test_serial_equals_uneven_mpi_and_legacy(self):
        import numpy as np
        from scripts import kelvin, pore_engine
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            old=pore_engine.PoreEngine(root/'old').run(kelvin.mask(24,.08),'y',1e-6,300,10)
            new,field=self.compute(root,24,1,300,'y')
            self.assertEqual(old['steps'],300)
            self.assertAlmostEqual(old['mean_velocity'],new['mean_velocity'],places=12)
            np.testing.assert_allclose(np.frombuffer(field,dtype=np.float64),
                np.load(root/'old'/old['case_dir']/'velocity.npy').ravel(),rtol=1e-6,atol=1e-12)
            serial,reference=self.compute(root,31,1,480,'z')
            ranks=min(3,solver.plan(spec(),31,0)['max_processes'])
            if ranks>1:
                parallel,gathered=self.compute(root,31,ranks,480,'z')
                self.assertEqual(reference,gathered)
                self.assertAlmostEqual(serial['k_m2'],parallel['k_m2'],places=18)
