import copy
import unittest
from scripts import model_spec as ms


class ModelSpecTests(unittest.TestCase):
    def test_steady_scalar_model_with_hole_and_domains(self):
        p=ms.example()
        p['shapes'].append(dict(op='subtract',kind='ball',x=20,y=8,z=0,dx=0,dy=0,dz=0,r=2))
        self.assertEqual(ms.validate(p),p)
        shape=p['shapes'][0]
        self.assertEqual(ms.bounds(p),[0,shape['dx'],0,shape['dy'],0,0])
        source=' '.join('/*PM_'+x+'*/' for x in ('PARAMS','GEOMETRY','BOUNDARIES','REGIONS'))
        java=ms.render(p,source)
        self.assertNotIn('/*PM_',java)
        self.assertIn('0.002',java)
        for physics in ms.PHYSICS:
            for dim in (2,3):
                if dim==3 and physics=='duct':
                    continue
                q=ms.example(physics,dim)
                self.assertEqual(q,ms.validate(q))

    def test_reject_unbounded_or_untyped_inputs(self):
        p=ms.example()
        for edit in [dict(path='C:/temp'),dict(physics='java'),dict(cores=True),
                     dict(mesh_mm=0),dict(coefficient='system()'),dict(source=float('inf')),
                     dict(shapes=[]),dict(boundaries=[]),dict(advection=[1,2,3]),
                     dict(shapes=[dict(p['shapes'][0],op='subtract')]),
                     dict(shapes=p['shapes']+[dict(p['shapes'][0],op='subtract',x=50)]),
                     dict(shapes=[dict(p['shapes'][0],x='0;exit')]),
                     dict(shapes=[dict(p['shapes'][0],dz=10)]),
                     dict(boundaries=[dict(p['boundaries'][0],box=[4,2,1,1,0,0])]),
                     dict(boundaries=[dict(p['boundaries'][0],kind='flux')]),
                     dict(regions=[dict(coefficient=2,source=0,box=[500,550,100,150,0,0])])]:
            with self.subTest(edit=edit),self.assertRaises(ValueError):
                ms.validate(p|edit)

    def test_bad_regions_and_overlapping_constraints(self):
        p=ms.example()
        q=copy.deepcopy(p)
        q['boundaries'].append(q['boundaries'][0])
        with self.assertRaises(ValueError):
            ms.validate(q)
        self.assertEqual(ms.validate(p),p)
