"""Limits, interface elimination and energy closure for the two-temperature reference."""
import json
import unittest

import numpy as np

from scripts import cht_reference


A = dict(side=.1, face=.001, depth=.01, flow=.0001, inlet=25., power=200.,
         k_cu=390., cv_cu=3450000., cv_f=4180000., k=4.68158826,
         eps=.9652099609375, g=1.e6, fraction=.5, pulse=.5, n=32)
B = dict(k=8.13191551, eps=.945068359375)


def run(**changes):
    from scripts import ltne_solver
    result = ltne_solver.solve(**(A | changes))
    json.dumps(result, allow_nan=False)
    if not all(type(x) in (int,float) for x in result.values()):
        raise AssertionError('All reported metrics must be native JSON numbers')
    return result


def equilibrium(**changes):
    p = A | changes
    eps = p.pop('eps')
    p.pop('g')
    p['cv'] = (1-eps)*p['cv_cu'] + eps*p['cv_f']
    return cht_reference.solve(**p)


class LtneTests(unittest.TestCase):
    def test_full_grid_phase_difference_matches_direct_three_dimensional_model(self):
        """Restore the missing x faces explicitly, then integrate without time steps."""
        from scipy import sparse
        from scipy.sparse.linalg import expm_multiply, spsolve
        from scripts import ltne_solver

        n = 8
        dx = A['side']/n
        cu = np.array([A['face']])
        foam = A['depth']*np.array([1/(1+np.exp(2)),1/(1+np.exp(-2))])
        eps = A['eps']
        kf = .6*eps
        cross, sheet = ltne_solver._operator(n,dx,cu,foam,A['k_cu'],A['k']-kf,kf,
                                             A['cv_f']*A['flow']/(A['side']*A['depth']),A['g'])
        delta = np.diff(np.eye(n),axis=0)
        operator = (sparse.kron(sparse.eye(n),cross) +
                    sparse.kron(delta.T @ delta, sparse.diags(sheet/dx**2))).tocsc()
        capacity = np.tile(np.r_[cu*A['cv_cu'],foam*(1-eps)*A['cv_cu'],foam*eps*A['cv_f']], n*n)
        rhs = np.zeros((n,n,5))
        rhs[2:6,2:6,0] = A['power']/(4*dx)**2
        steady = spsolve(operator,rhs.ravel())
        pulse = steady-expm_multiply(sparse.diags(-A['pulse']/capacity) @ operator,steady)
        expected = run(n=n)
        for field, tag, tolerance in ((steady,'steady',1e-9), (pulse,'pulse',.004)):
            values = field.reshape(rhs.shape)
            max_gap = np.abs(values[:,:,1:3]-values[:,:,3:]).max()
            surface = 25+values[:,:,0]+rhs[:,:,0]*A['face']/(2*A['k_cu'])
            self.assertAlmostEqual(expected['delta_'+tag+'_k'],max_gap,delta=tolerance)
            self.assertAlmostEqual(expected[tag+'_c'],surface.max(),delta=tolerance)

    def test_contact_shares_one_interface_and_preserves_heat(self):
        from scripts import ltne_solver
        h = np.array([3.9e6, 1.e5, 1.5e4])
        values = np.array([52., 48., 43.])
        interface = h @ values / h.sum()
        contact = ltne_solver._contact(*h)
        np.testing.assert_allclose(contact @ values, h*(values-interface), rtol=1.e-12)
        np.testing.assert_allclose(contact.sum(axis=1), 0., atol=1.e-9)
        # The combined contact must recover one Cu half-cell in series with
        # two parallel half-cells when the foam temperatures coincide.
        conductance = 1/(1/h[0]+1/(h[1]+h[2]))
        self.assertAlmostEqual((contact @ [1.,0.,0.])[0], conductance)

    def test_heat_storage_export_and_material_partition(self):
        for material in ({}, B):
            for flow in (1.e-4, 5.e-5):
                result = run(flow=flow, **material)
                self.assertAlmostEqual(result['outlet_c'],25+200/(flow*A['cv_f']),places=8)
                self.assertAlmostEqual(result['stored_j']+result['exported_j'],100.,places=7)
                self.assertGreater(result['exported_j'], 0.)
                self.assertLess(result['balance'], 1.e-9)
                self.assertEqual(result['balance'],max(result['pulse_balance'],result['steady_balance']))
                self.assertAlmostEqual(result['k_f'],.6*material.get('eps',A['eps']))
                self.assertAlmostEqual(result['k_f']+result['k_s'],material.get('k',A['k']))
                self.assertGreater(result['steady_c'],result['pulse_c'])
                self.assertGreater(result['pulse_c'],result['pulse_mean_c'])

    def test_strong_exchange_recovers_single_temperature_model(self):
        for material in ({},B):
            expected = equilibrium(**material)
            actual = run(g=1.e13, **material)
            for key in ('steady_c','pulse_c','mean_c','pulse_mean_c'):
                self.assertAlmostEqual(actual[key],expected[key],delta=.001, msg=key)
            for key in ('delta_steady_k','delta_pulse_k'):
                self.assertLess(actual[key],.001)
            self.assertLess(actual['balance'],1.e-7)

    def test_tighter_coupling_reduces_phase_gap_on_both_grids(self):
        coarse = [run(n=32,g=g) for g in (1.e5,1.e6,1.e7,1.e8)]
        fine = [run(n=48,g=g) for g in (1.e5,1.e8)]
        for key in ('delta_steady_k','delta_pulse_k'):
            self.assertTrue(all(a[key]>b[key]>0 for a,b in zip(coarse,coarse[1:])))
            self.assertGreater(fine[0][key],fine[1][key])
        for a,b in zip((coarse[0],coarse[-1]),fine):
            self.assertLess(abs(a['steady_c']-b['steady_c'])/(b['steady_c']-A['inlet']),.05)
            self.assertLess(b['time_error_c'],.005)
            self.assertLess(b['delta_time_error_k'],.005)

    def test_linear_scaling_and_no_reference_temperature_offset_in_gaps(self):
        a = run(fraction=1.)
        b = run(power=400., inlet=10., fraction=1.)
        for name in ('steady_c','pulse_c','mean_c','outlet_c','pulse_outlet_c'):
            self.assertAlmostEqual(2*(a[name]-25), b[name]-10, places=8)
        for name in ('delta_steady_k','delta_pulse_k','stored_j','exported_j'):
            self.assertAlmostEqual(2*a[name], b[name], places=8)

    def test_invalid_data_are_not_solved(self):
        for name,value in [('eps',1.), ('eps',0.), ('eps',True), ('g',-1.), ('g',float('inf')),
                           ('k',.1), ('flow',0.), ('cv_cu',False), ('fraction',1.1), ('n',30)]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                run(**{name:value})

    def test_short_outflow_undershoot_stays_rejected_after_replanning(self):
        with self.assertRaisesRegex(ValueError, '负'):
            run(flow=4.5/60000, pulse=.25, n=48)
        replanned = run(flow=4.5/60000, pulse=1., n=48)
        self.assertGreater(replanned['exported_j'], 0.)
        self.assertLess(replanned['balance'], 1e-9)
