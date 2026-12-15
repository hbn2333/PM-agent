import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import pcm_transient as pcm


CASE = dict(area=50, thickness=50, fraction=.4, eps_a=.85, eps_b=.97, k_a=15, k_b=5,
            density=800, latent=200, delta=8, utilization=.79, hours=2, charge_kw=50,
            htc=1000, pcm_cp=2000, source='demo')


def synthetic():
    # A uniformly porous plate under constant absorbed power. The apparent heat
    # capacity fixes the latent/sensible ratio at every depth, including transients.
    data = CASE | dict(fraction=1, charge_kw=20)
    latent = .85*800*200000
    sensible = (.85*800*2000+.15*3450000)*8
    lines = []
    for cells in (24, 48):
        lines.append('PMPCM_SHAPE 4 513')
        for i in range(513):
            t=(i/512)**2
            total=400*7200*t/.05
            f=latent/(latent+sensible)
            lines.append(f'PMPCM {cells} {i} {t} 400.0 {total*f} {total*(1-f)}')
    return data, '\n'.join(lines+['PMPCM_END'])


class TransientTests(unittest.TestCase):
    def test_validate_only_known_physical_quantities(self):
        for f in (0, .4, 1):
            self.assertEqual(pcm.validate(CASE | {'fraction': f})['fraction'], f)
        for k, v in [('power', 0), ('charge_kw', -1), ('fraction', 1.001),
                     ('hours', float('nan')), ('eps_b', 1), ('delta', True),
                     ('k_a', float('inf')), ('htc', '1e4'), ('pcm_cp', 0), ('latent', 1 << 4096)]:
            with self.subTest(key=k), self.assertRaises(ValueError):
                pcm.validate(CASE | {k:v})
        with self.assertRaises(ValueError):
            pcm.validate({})
        with self.assertRaises(ValueError):
            pcm.run(CASE,run_id='../bad')
        code=pcm._render(CASE | {'source': 'untrusted text and spaces'})
        self.assertNotIn('untrusted',code)
        self.assertIn('200000.0',code)
        self.assertIn('7200.0',code)

    def test_integrated_power_and_melt_are_separate(self):
        data, log = synthetic()
        r = pcm._audit(data,log)
        self.assertEqual(len(r['rows']),17)
        self.assertEqual(len(r['headers']),6)
        self.assertEqual(r['rows'][0],[0,20,0,0,0,0])
        self.assertEqual(r['rows'][-1][0],2)
        self.assertAlmostEqual(r['input_kwh'],40)
        self.assertAlmostEqual(r['latent_kwh']+r['sensible_kwh'],40)
        self.assertAlmostEqual(r['usable_kwh'],.79*r['latent_kwh'])
        self.assertAlmostEqual(r['balance_error'],0)
        self.assertAlmostEqual(r['refinement_error'],0)
        self.assertLess(r['usable_kwh'],r['input_kwh'])

    def test_output_must_be_complete_finite_consistent_and_within_power_cap(self):
        data,log=synthetic()
        for bad in [log.replace('PMPCM_END',''), log.replace('PMPCM 48 7 ','PMPCM 48 9 '),
                    log.replace('400.0 ', '3999.0 ',1),log.replace('400.0 ', 'nan ',1),
                    log.replace('400.0 ', '100.0 '), log.replace('PMPCM 24 0 ', 'PMPCM 48 0 ')]:
            with self.assertRaises(ValueError):
                pcm._audit(data,bad)

    def test_does_not_overwrite_prior_output(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(pcm,'OUTPUT',Path(tmp)):
            (Path(tmp)/('a'*32)).mkdir()
            with self.assertRaises(ValueError):
                pcm.run(CASE,run_id='a'*32)

    @unittest.skipUnless(os.environ.get('PM_TEST_COMSOL')=='1', '按需运行本机 COMSOL')
    def test_comsol_slab(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(pcm,'OUTPUT',Path(tmp)):
            result = pcm.run(CASE)
            self.assertTrue(result['ok'],result['detail'])
            self.assertTrue((Path(tmp)/result['run_id']/'result.mph').is_file())
            self.assertLess(result['balance_error'],.005)
            self.assertLess(result['refinement_error'],.005)
            self.assertAlmostEqual(result['input_kwh'],91.69,delta=.1)
            self.assertAlmostEqual(result['usable_kwh'],66.12,delta=.1)
            self.assertEqual(result['inputs'],CASE)


if __name__ == '__main__':
    unittest.main()
