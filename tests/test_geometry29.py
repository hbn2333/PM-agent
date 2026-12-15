"""A second procedural geometry must never fall back to the Kelvin flow model."""
import base64
import hashlib
import unittest
import numpy as np
from scripts import structures


class OrderedStructure(unittest.TestCase):
    def test_orthogonal_struts_are_one_periodic_skeleton(self):
        p=dict(size=32,axis='x',ratio=.08,pitch_mm=2,structure='orthogonal')
        g=structures.preview(p)
        data=np.unpackbits(np.frombuffer(base64.b64decode(g['bits']),dtype=np.uint8),bitorder='little')
        self.assertEqual(hashlib.sha256(data.tobytes()).hexdigest(),g['mask_sha256'])
        self.assertTrue(g['solid_connected'] and g['solid_winds_all_axes'])
        self.assertTrue(g['connected'] and g['fully_periodic_connected'])
        self.assertNotEqual(g['mask_sha256'],structures.preview(dict(p,structure='kelvin'))['mask_sha256'])
        self.assertEqual(g['mask_sha256'],structures.preview(dict(p,axis='y'))['mask_sha256'])
        self.assertGreater(g['porosity'],structures.preview(dict(p,ratio=.1))['porosity'])
        self.assertFalse(g['flow_enabled'])

    def test_geometry_whitelist(self):
        p=dict(size=32,ratio=.08,axis='z',pitch_mm=2,structure='kelvin')
        for bad in [dict(size=4096),dict(structure='unknown'),dict(axis='X'),dict(filename='external')]:
            with self.assertRaises(ValueError):
                structures.preview(dict(p,**bad))
