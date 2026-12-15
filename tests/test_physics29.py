import unittest
from diagnostics import diagnose


def review(field,minimum=0,maximum=1,paired=None,mode='steady'):
    rows=['step,residual,quantity,balance_error,minimum,maximum']
    if paired is not None:
        rows[0]+=',flow_residual,flow_quantity,flow_balance_error'
    for n in range(7):
        rows.append(f'{n},1e-8,10,1e-7,{minimum},{maximum}'+('' if paired is None else f',1e-8,4,{paired}'))
    return diagnose(dict(field=field,mode=mode,csv='\n'.join(rows),rtol=1e-4,balance_tol=.001))


def incomplete_pair(field, step, *, mode='steady', imbalance=0, samples=7):
    columns = ['step','residual','quantity','balance_error','flow_residual','flow_quantity','flow_balance_error']
    rows = [','.join(columns)]
    for n in range(samples):
        values = [str(n), '1e-8', '10', '1e-7', '1e-8', '4', str(imbalance)]
        if n == step or step is None:
            values[columns.index(field)] = ''
        rows.append(','.join(values))
    return diagnose(dict(field='convection', mode=mode, csv='\n'.join(rows), rtol=1e-4, balance_tol=.001))


class Physics(unittest.TestCase):
    def test_material_bounds_are_mandatory_only_for_the_corresponding_field(self):
        self.assertEqual(review('mass',minimum=-.1)['status'],'invalid')
        self.assertEqual(review('mass',minimum='')['status'],'insufficient')
        self.assertEqual(review('heat',minimum=-.1)['status'],'candidate')
        self.assertEqual(review('phase',maximum=1.001,mode='transient')['status'],'invalid')
        self.assertNotEqual(review('phase')['status'],'candidate')
        self.assertEqual(review('phase',mode='transient')['status'],'transient')
        self.assertEqual(review('unknown')['status'],'invalid')

    def test_coupling_needs_two_fields(self):
        self.assertEqual(review('convection')['status'],'insufficient')
        self.assertNotEqual(review('convection',paired=.1)['status'],'candidate')
        self.assertEqual(review('convection',paired=0)['status'],'candidate')
        self.assertIn('质量',''.join(review('flow')['findings']))
        self.assertIn('能量',''.join(review('heat')['findings']))

    def test_missing_convection_sample_never_hides_a_known_mass_imbalance(self):
        for mode in ('steady', 'transient'):
            for field, step in (('flow_quantity', 0), ('flow_balance_error', 5), ('flow_residual', 6),
                                ('residual', 6), ('quantity', 1)):
                with self.subTest(mode=mode, field=field, step=step):
                    result = incomplete_pair(field, step, mode=mode, imbalance=.4)
                    self.assertEqual(result['status'], 'unsettled', result)
                    self.assertIn('守恒', result['detail'])
                    self.assertIn('缺测', result['detail'])
                    self.assertIn('复算', result['next'])
                    findings = ''.join(result['findings'])
                    self.assertIn(field, findings)
                    self.assertIn(f'第 {step} 步', findings)
                    self.assertIn('0.4', findings)
                    self.assertIn('0.001', findings)
                    self.assertTrue(any('流场' in row[0] and row[2] == '0.4' for row in result['table']['rows']))

    def test_incomplete_pair_cannot_pass_even_when_steady_tail_is_complete(self):
        for mode in ('steady', 'transient'):
            for field in ('flow_residual', 'flow_quantity', 'flow_balance_error', 'quantity', 'balance_error'):
                with self.subTest(mode=mode, field=field):
                    result = incomplete_pair(field, 0, mode=mode)
                    self.assertEqual(result['status'], 'insufficient', result)
                    self.assertIn(field, result['next'])
                    self.assertIn('第 0 步', ''.join(result['findings']))

    def test_missing_residual_is_not_zero_or_a_reason_to_drop_other_flow_columns(self):
        result = incomplete_pair('flow_residual', None, imbalance=-.4)
        self.assertEqual(result['status'], 'unsettled')
        rows = [r[0] for r in result['table']['rows'] if '流场' in r[0]]
        self.assertTrue(any('守恒' in name for name in rows))
        self.assertFalse(any('残差最大值' in name for name in rows))
        self.assertIn('-0.4', ''.join(result['findings']))
        short = incomplete_pair('flow_residual', 0, imbalance=.4, samples=2)
        self.assertEqual(short['status'], 'insufficient')
        self.assertIn('守恒', short['detail'])
        self.assertIn('复算', short['next'])

    def test_drift_with_no_flow_residual_cannot_claim_low_residual(self):
        rows = ['step,residual,quantity,balance_error,flow_residual,flow_quantity,flow_balance_error']
        rows.extend(f'{n},1e-8,1,0,,{n},0' for n in range(7))
        out = diagnose(dict(field='convection', mode='steady', csv='\n'.join(rows), rtol=1e-4, balance_tol=.001))
        self.assertEqual(out['status'], 'unsettled')
        self.assertNotIn('残差已低', str(out))
