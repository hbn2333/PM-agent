"""Checks for the fast design screen. No external solvers are invoked."""
import json
from pathlib import Path
import unittest


CASE = dict(area=50, thickness=50, fraction=.4, eps_a=.85, eps_b=.97, k_a=15,
            k_b=5, density=800, latent=200, utilization=.79, delta=8,
            htc=1000, pcm_cp=2000, hours=2, charge_kw=50)
REFERENCE = Path(__file__).resolve().parents[1] / (
    '.runtime/pcm-transient/99b542efabdb419b8641fb7d9b00daf9/summary.json')


class WindowEstimateTests(unittest.TestCase):
    def setUp(self):
        from agent_core.window_estimate import estimate
        self.estimate = estimate

    def test_saved_fine_mesh_reference_and_derived_energy(self):
        ref = dict(input_kwh=91.69315, latent_kwh=83.69398, sensible_kwh=7.99906,
                   usable_kwh=66.11824)
        if REFERENCE.is_file():
            saved = json.loads(REFERENCE.read_text(encoding='utf-8'))
            self.assertTrue(saved['ok'])
            self.assertTrue(CASE.items() <= saved['inputs'].items())
            ref = {k: saved[k] for k in ref}
        est = self.estimate(CASE)
        for k, v in ref.items():
            self.assertAlmostEqual(est[k], v, delta=.002*v)
        self.assertAlmostEqual(est['input_kwh'], est['latent_kwh']+est['sensible_kwh'], places=8)
        self.assertAlmostEqual(est['usable_kwh'], CASE['utilization']*est['latent_kwh'])
        self.assertLess(est['balance_error'], 1e-9)
        self.assertGreater(est['refinement_error'], 0)
        self.assertLess(est['refinement_error'], .005)

    def test_heat_source_limited_homogeneous_slab(self):
        # With a small prescribed power the latent/sensible partition is exact.
        p = CASE | dict(fraction=1, charge_kw=5)
        est = self.estimate(p)
        latent = .85 * 800 * 200000
        sensible = (.85*800*2000 + .15*3450000)*8
        self.assertAlmostEqual(est['input_kwh'], 10, places=8)
        self.assertAlmostEqual(est['latent_kwh'], 10*latent/(latent+sensible), places=8)
        self.assertAlmostEqual(est['sensible_kwh'], 10*sensible/(latent+sensible), places=8)
        self.assertAlmostEqual(self.estimate(p | dict(htc=1))['input_kwh'], .8, delta=.01)

    def test_uniform_material_is_invariant_to_labelling(self):
        a = self.estimate(CASE | dict(fraction=1))
        b = self.estimate(CASE | dict(fraction=0, k_b=15, eps_b=.85))
        both = self.estimate(CASE | dict(fraction=.223, k_b=15, eps_b=.85))
        self.assertEqual(a,b)
        self.assertEqual(a,both)

    def test_order_and_geometry_affect_unsteady_response(self):
        base = self.estimate(CASE)['input_kwh']
        reversed_plate = CASE | dict(k_a=5,k_b=15,eps_a=.97,eps_b=.85,fraction=.6)
        self.assertLess(self.estimate(reversed_plate)['input_kwh'], base)
        self.assertGreater(self.estimate(CASE | dict(htc=2000))['input_kwh'], base)
        self.assertGreater(self.estimate(CASE | dict(area=62.5))['input_kwh'], base)
        self.assertNotAlmostEqual(self.estimate(CASE | dict(thickness=62.5))['input_kwh'], base)

    def test_no_heat_above_capacity_and_input_power(self):
        p = CASE | dict(hours=200)
        est = self.estimate(p)
        full = 2.5 * (.85*.4 + .97*.6) * 800 * 200 / 3600
        self.assertAlmostEqual(est['latent_kwh'], full, places=8)
        self.assertLessEqual(est['input_kwh'], p['hours']*p['charge_kw'])
        self.assertLess(est['balance_error'], 1e-9)

    def test_bad_input_rejected(self):
        for bad in [dict(hours=0),dict(fraction=True),dict(k_a=-1),dict(area=float('nan')),
                    dict(htc=float('inf')),dict(eps_a=1.001),dict(unlisted='value')]:
            with self.assertRaises(ValueError):
                self.estimate(CASE | bad)
