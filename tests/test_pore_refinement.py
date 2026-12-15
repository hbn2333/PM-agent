"""One opt-in 64³ refinement. These checks never launch a flow solve."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

from scripts import kelvin, pore_engine, pore_study


OLD = 'a4bfec5bc7a086840d23e8c4cb48ab155da4e3a373cc6769977ba03754c1ca6b'
NEW = 'f7fe0467dc2a6595ad6234fec8a67721954ccd3b807b8a2792423f7c6dfd1e35'
REFINE = dict(study='single', size=64, max_steps=12000, reuse=False)


class RefinementTests(unittest.TestCase):
    def test_only_explicit_single_long_study_can_request_64(self):
        validate = pore_study.validate
        for axis in 'xyz':
            for ratio in (.06, .08, .10):
                inputs = REFINE | dict(axis=axis, ratio=ratio)
                self.assertEqual(pore_study._plan(validate(inputs)), [pore_study.DEFAULTS | inputs])
        for invalid in (dict(size=64), dict(size=64, study='single'), dict(size=64, max_steps=12000),
                        REFINE | dict(study='ratios'), REFINE | dict(study='mesh'), REFINE | dict(size=64.0),
                        REFINE | dict(size=63), REFINE | dict(max_steps=6000), REFINE | dict(max_steps=2000)):
            with self.subTest(params=invalid), self.assertRaises(ValueError):
                validate(invalid)

    def test_mesh_ratios_and_masks_are_unchanged(self):
        params = pore_study.validate({})
        self.assertEqual([p['size'] for p in pore_study._plan(params)], [24, 32, 48])
        ratios = pore_study._plan(pore_study.validate(dict(study='ratios')))
        self.assertEqual([(p['size'], p['ratio']) for p in ratios], [(32, .06), (32, .08), (32, .10)])
        for n, expected in [
            (24, '3f98cdf69221344a98b7126fbfeb2a557694f6aea984b1f71c4050b73fc238ae'),
            (32, '89878a80ba3a2e5ffcf593279642c7a27860fc1271d701263ce6df9c76fedc36'),
            (48, 'ee29e5e9927cb188a1a1034b634bb9b7750518d9f68223408c461fe9fb128495'),
        ]:
            data = b''.join(kelvin.mask(n, r).tobytes() for r in (.06, .08, .10))
            self.assertEqual(sha256(data).hexdigest(), expected)

    def test_preview_64_accepts_geometry_only(self):
        g = pore_study.preview(dict(size=64))
        self.assertEqual(g['spacing_um'], 31.25)
        self.assertEqual(g['mask_sha256'], sha256(kelvin.mask(64, .08)).hexdigest())
        self.assertTrue(g['eligible'])
        for bad in (dict(size=64, max_steps=12000), dict(size=64, study='mesh'), dict(size=63)):
            with self.assertRaises(ValueError):
                pore_study.preview(bad)

    def test_only_pair_of_exact_kernels_is_compatible(self):
        self.assertEqual(pore_study.kernel_hash(), NEW)
        self.assertTrue(pore_study.compatible_kernel(NEW))
        self.assertTrue(pore_study.compatible_kernel(OLD))
        for invalid in (None, [], OLD.upper(), '0'*64):
            self.assertFalse(pore_study.compatible_kernel(invalid))
        with patch.object(pore_study, 'kernel_hash', return_value='f'*64):
            self.assertFalse(pore_study.compatible_kernel(OLD))
            self.assertFalse(pore_study.compatible_kernel(NEW))
            self.assertTrue(pore_study.compatible_kernel('f'*64))

    def test_engine_rejects_all_other_larger_shapes_and_changes_only_cube_timeout(self):
        for shape in ((49, 48, 48), (1, 64, 1), (64, 64, 63), (65, 65, 65), (49, 49, 49)):
            with self.subTest(shape=shape), self.assertRaises(ValueError):
                pore_engine._validate(np.zeros(shape, np.uint8), 'x', 1e-6, 12000, 100)
        with TemporaryDirectory() as folder:
            engine = pore_engine.PoreEngine(Path(folder))
            source = pore_engine.SOURCE
            fake = source, NEW, sha256(source.read_bytes()).hexdigest()
            for shape, timeout in (((48, 48, 48), 60), ((64, 64, 64), 240)):
                with patch.object(engine, '_compile', return_value=fake), patch.object(
                        pore_engine, '_execute', side_effect=RuntimeError('intercepted')) as call:
                    with self.assertRaisesRegex(RuntimeError, 'intercepted'):
                        engine.run(np.zeros(shape, np.uint8), 'z', 1e-6, 12000, 100)
                    self.assertEqual(call.call_args.args[-1], timeout)
