"""Conservation, limiting solutions and controls for the independent flow/heat model."""
import json
from math import expm1
import unittest


BASE = dict(side=.1, face=.001, depth=.01, flow=.0001, inlet=25., power=200.,
            k_cu=390., cv_cu=3450000., cv_f=4180000., k=4.68158826, cv=4154603.27,
            fraction=.5, pulse=.5, n=32)


def model(**params):
    from scripts.cht_reference import solve
    result = solve(**(BASE | params))
    json.dumps(result, allow_nan=False)
    return result


class ReferenceTests(unittest.TestCase):
    def test_3d_face_assembly_and_exact_time_evolution_on_small_grid(self):
        """No modal separation, time stepping or sparse Kronecker products."""
        import numpy as np
        from scipy.sparse.linalg import expm_multiply

        n = 8
        dx = BASE['side']/n
        dz = np.array([.001, .01/(1+np.exp(2)), .01/(1+np.exp(-2))])
        kxy = [390., 7.6, 7.6]
        kz = [390., BASE['k'], BASE['k']]
        cells = np.arange(3*n*n).reshape(3,n,n)
        conductance = np.zeros((cells.size,cells.size))
        capacity = np.repeat(dx**2*dz*[BASE['cv_cu'], BASE['cv'], BASE['cv']], n*n)
        source = np.zeros_like(cells, dtype=float)
        source[0,2:6,2:6] = 200/16
        adv = 4180000*.1

        def connect(i,j,heat):
            for a,b in ((i,j),(j,i)):
                conductance[a,a] += heat
                conductance[a,b] -= heat

        for z,y,x in np.ndindex(cells.shape):
            i = cells[z,y,x]
            if x:
                connect(i,cells[z,y,x-1], kxy[z]*dz[z])
            if y:
                connect(i,cells[z,y-1,x], kxy[z]*dz[z])
            if z:
                connect(i,cells[z-1,y,x], 2*dx**2/(dz[z]/kz[z]+dz[z-1]/kz[z-1]))
                if y==0:
                    flux = {i:1+adv*dx/(adv*dx+2*kxy[z])}
                elif y==n-1:
                    flux = {i:1.5, i-n:-.5}
                else:
                    flux = {i-n:-1/6, i:5/6, i+n:1/3}
                for neighbor,weight in flux.items():
                    conductance[i,neighbor] += adv*dx*dz[z]*weight
                    if y<n-1:
                        conductance[i+n,neighbor] -= adv*dx*dz[z]*weight
        stationary = np.linalg.solve(conductance,source.ravel())
        at_pulse = stationary - expm_multiply(-.5*conductance/capacity[:,None],stationary)
        def bottom(field):
            return 25 + field.reshape(cells.shape)[0] + source[0]*dz[0]/(2*dx**2*kz[0])
        result = model(n=n, k_plane=kxy[1])
        self.assertAlmostEqual(result['steady_c'],bottom(stationary).max(),places=10)
        self.assertAlmostEqual(result['mean_c'],bottom(stationary).mean(),places=10)
        self.assertAlmostEqual(result['pulse_c'],bottom(at_pulse).max(),delta=result['time_error_c'])

    def test_unresolved_coarse_transport_is_not_reported_as_negative_exported_heat(self):
        with self.assertRaises(ValueError):
            model(n=16,flow=.00005)

    def test_total_inlet_flux_and_pulse_energy_close_at_both_flows(self):
        for flow in (1.e-4, 5.e-5):
            reference = 25+200/(4180000*flow)
            totals = []
            for fraction in (1., .5):
                r = model(flow=flow, fraction=fraction)
                self.assertAlmostEqual(r['outlet_c'],reference,places=8)
                self.assertEqual(r['balance'],max(r['steady_balance'],r['pulse_balance']))
                self.assertLess(r['balance'],1.e-9)
                self.assertAlmostEqual(r['stored_j']+r['exported_j'],100.,places=7)
                self.assertGreater(r['stored_j'],0.)
                self.assertGreater(r['exported_j'],0.)
                self.assertGreater(r['steady_c'], r['pulse_c'])
                self.assertGreater(r['steady_c'], r['mean_c'])
                self.assertGreater(r['pulse_c'], r['pulse_mean_c'])
                self.assertGreater(r['steady_y_m'],.05)
                totals.append(r)
            self.assertGreater(totals[1]['steady_c'],totals[0]['steady_c'])
            self.assertGreater(totals[1]['pulse_c'],totals[0]['pulse_c'])

    def test_uniform_high_conductivity_limit_has_one_lumped_heat_capacity(self):
        r = model(k=1.e7, k_cu=1.e7, fraction=1.)
        capacity = (.001*3450000+.01*4154603.27)*.1**2
        flow_capacity = 4180000*.0001
        rise = 200/flow_capacity
        self.assertAlmostEqual(r['steady_c'],25+rise,delta=.005)
        self.assertAlmostEqual(r['pulse_c'],25-rise*expm1(-.5*flow_capacity/capacity),delta=.003)

    def test_temperature_rise_scales_with_power_at_constant_properties(self):
        a, b = model(), model(power=2000., inlet=10.)
        for name in ('steady_c','pulse_c','mean_c','outlet_c','pulse_outlet_c','pulse_mean_c'):
            self.assertAlmostEqual((a[name]-25)*10, b[name]-10,places=8)
        self.assertEqual((a['pulse_y_m'], a['steady_y_m']), (b['pulse_y_m'], b['steady_y_m']))

    def test_counterfactuals_separate_capacity_and_in_plane_conductivity(self):
        baseline, cap = model(), model(cv=4139899.9)
        spread, both = model(k_plane=8.13191551), model(k=8.13191551)
        self.assertEqual(baseline, model(k_plane=BASE['k']))
        self.assertAlmostEqual(cap['steady_c'],baseline['steady_c'],places=11)
        self.assertGreater(cap['pulse_c'],baseline['pulse_c'])
        self.assertEqual(spread['k_plane'],8.13191551)
        self.assertNotAlmostEqual(spread['steady_c'],both['steady_c'],places=3)
        self.assertNotAlmostEqual(spread['steady_c'],baseline['steady_c'],places=5)
        self.assertGreater(model(flow=.00005)['steady_c'],baseline['steady_c'])

    def test_refinement_and_independent_time_check(self):
        coarse, fine = model(n=32), model(n=64)
        self.assertEqual(fine['n'],64)
        self.assertGreater(fine['steps'],coarse['steps'])
        self.assertLess(fine['time_error_c'],.005)
        self.assertLess(abs(coarse['steady_c']-fine['steady_c'])/(fine['steady_c']-25),.05)
        self.assertLess(abs(coarse['pulse_c']-fine['pulse_c'])/(fine['pulse_c']-25),.05)

    def test_invalid_geometry_and_flow_are_rejected(self):
        for name, value in [('flow',0), ('depth',0), ('face',-.01), ('side',False), ('power',0),
                            ('cv_f',float('inf')), ('k',0), ('k_plane',True), ('k_plane',-1),
                            ('fraction',1.2), ('pulse',0), ('n',32.), ('n',30)]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                model(**{name:value})
