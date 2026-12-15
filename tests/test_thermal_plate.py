"""Independent lumped and small finite-volume references for the thin plate."""
import json
from math import exp, expm1
import unittest

import numpy as np


CASE = dict(k=8., cv=4.15e6, side=.1, thickness=.01, h=10000., inlet=25.,
            power=2000., fraction=.5, pulse=.5, n=64)


def run_case(**changes):
    from scripts import thermal_plate
    result = thermal_plate.solve(**(CASE | changes))
    json.dumps(result, allow_nan=False)
    return result


def reference(p):
    """Assemble heat flows across individual interfaces, in W per cell."""
    n = p['n']
    area = (p['side']/n)**2
    system = np.eye(n*n) * p['h'] * area
    rhs = np.zeros(n*n)
    width = int(n*p['fraction'])
    for j in range(n):
        for i in range(n):
            cell = j*n+i
            if max(abs(i+.5-n/2), abs(j+.5-n/2)) < width/2:
                rhs[cell] = p['power']/width**2
            for other in ([cell+1] if i+1 < n else []) + ([cell+n] if j+1 < n else []):
                for a, b in ((cell, other), (other, cell)):
                    system[a,a] += p['k']*p['thickness']
                    system[a,b] -= p['k']*p['thickness']
    vals, vecs = np.linalg.eigh(system)
    steady = (vecs.T @ rhs)/vals
    rates = vals/(p['cv']*p['thickness']*area)
    def peak(t, off=False):
        response = steady * -np.expm1(-rates*(min(t,p['pulse']) if off else t))
        if off and t > p['pulse']:
            response *= np.exp(-rates*(t-p['pulse']))
        return p['inlet'] + (vecs @ response).max()
    return p['inlet'] + np.linalg.solve(system, rhs).max(), peak


class ThermalPlateTests(unittest.TestCase):
    def test_uniform_plate_matches_lumped_solution_at_every_sample(self):
        for pulse in (.25, .5, 1., 2.):
            r = run_case(fraction=1, pulse=pulse)
            self.assertAlmostEqual(r['tau_s'], 4.15)
            self.assertAlmostEqual(r['steady_c'], 45.)
            self.assertAlmostEqual(r['pulse_c'], 25 - 20*expm1(-pulse/4.15))
            self.assertLess(r['balance'], 1e-10)
            for row in r['series']:
                t = row['t_s']
                pulse_rise = -20*expm1(-min(t,pulse)/4.15)*exp(-max(0,t-pulse)/4.15)
                self.assertAlmostEqual(row['step_c'], 25 - 20*expm1(-t/4.15), places=10)
                self.assertAlmostEqual(row['pulse_c'], 25 + pulse_rise, places=10)

    def test_hotspot_agrees_with_independent_full_cell_system(self):
        for fraction in (.25, .5, .75):
            p = dict(CASE, k=65., n=8, h=5000., fraction=fraction, inlet=-5.)
            steady, peak = reference(p)
            r = run_case(**p)
            self.assertAlmostEqual(r['steady_c'], steady, places=9)
            self.assertAlmostEqual(r['pulse_c'], peak(p['pulse']), places=9)
            for row in r['series']:
                self.assertAlmostEqual(row['step_c'], peak(row['t_s']), places=9)
                self.assertAlmostEqual(row['pulse_c'], peak(row['t_s'], True), places=9)

    def test_time_alignment_after_switch_off_and_global_heat_balance(self):
        for pulse in (.25,.5,1.,2.):
            common = None
            for n,fraction,h,cv,k in [(32,.25,5000,4.2e6,5), (64,.5,10000,4e6,12),
                                      (128,.75,20000,3.8e6,8), (256,1.,10000,4.15e6,6.)]:
                r = run_case(n=n, fraction=fraction, pulse=pulse, h=h, cv=cv, k=k)
                self.assertEqual(r['n'], n)
                rows = r['series']
                times = [row['t_s'] for row in rows]
                self.assertLessEqual(len(rows), 70)
                self.assertEqual(times, sorted(set(times)))
                self.assertEqual(times, common or times)
                common = times
                self.assertEqual(rows[0], dict(t_s=0., step_c=25., pulse_c=25.))
                self.assertEqual(rows[times.index(pulse)]['pulse_c'], r['pulse_c'])
                self.assertEqual(r['pulse_c'], max(row['pulse_c'] for row in rows))
                for a,b in zip(rows, rows[1:]):
                    self.assertLessEqual(a['step_c'], b['step_c']+1e-11)
                    if a['t_s'] >= pulse:
                        self.assertGreaterEqual(a['pulse_c']+1e-11, b['pulse_c'])
                rise = 2000/(.01*h)
                self.assertAlmostEqual(r['steady_mean_c'], 25+rise)
                self.assertAlmostEqual(r['pulse_mean_c'], 25-rise*expm1(-pulse*h/(.01*cv)))
                self.assertGreaterEqual(r['steady_c']+1e-10, r['steady_mean_c'])
                self.assertLess(r['balance'], 1e-9)
                self.assertLess(r['tail_error'], 1e-10)

    def test_center_temperature_converges_on_aligned_finite_volume_meshes(self):
        results = [run_case(n=n, fraction=.25, k=12., h=5000., pulse=2.)
                   for n in (32,64,128,256)]
        for key in ('steady_c', 'pulse_c'):
            gaps = [abs(a[key]-b[key]) for a,b in zip(results,results[1:])]
            self.assertGreater(gaps[0], 1e-7)
            self.assertLess(gaps[2], .4*gaps[1])
            self.assertLess(gaps[1], .5*gaps[0])

    def test_invalid_units_or_unaligned_grids_never_return_nonfinite_json(self):
        for key,value in [('n',30), ('n',32.), ('n',True), ('k',0), ('cv',-1), ('side',0),
                          ('h',0), ('power',-2), ('thickness',float('inf')), ('inlet',float('nan')),
                          ('pulse',0), ('fraction',True), ('fraction',1.1), ('fraction',0)]:
            with self.subTest(key=key,value=value), self.assertRaises(ValueError):
                run_case(**{key:value})
