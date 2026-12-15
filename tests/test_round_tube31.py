"""Straight-tube model, automatic unit bindings, and admissibility checks."""
import math
from pathlib import Path
import shutil
import tempfile
import unittest

from plugin_host import Host, bindings
import topics


class RoundTubeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        folder = Path(__file__).resolve().parents[1] / 'plugins' / 'round-tube'
        shutil.copytree(folder, root / 'plugins' / 'round-tube')
        cls.host = Host(root / 'plugins', root / 'state')
        cls.host.enable('round-tube')
        cls.meta = cls.host.lookup('round-tube')
        # A 20 mm bore, 1 m run and 0.05 m/s mean speed at 1 mPa·s.
        cls.data = dict(flow_l_min=.3*math.pi, area_cm2=math.pi, length_mm=1000,
                        viscosity_mpa_s=1, density_kg_m3=1000)

    def report(self, **changes):
        return self.host.execute('round-tube', self.data | changes)

    def test_optional_model_binds_only_the_five_physical_inputs(self):
        spec = dict(kind='research', topic='general-flow', question='压降可接受吗？',
                    inputs=self.data | dict(path_model='round', limit_kpa=6, fluid='示例液体'))
        fields = {f['key']: f for topic in topics.catalog() if topic['id']=='general-flow'
                  for f in topic['fields']}
        self.assertEqual(fields['path_model']['default'], 'unknown')
        for key in ('length_mm', 'viscosity_mpa_s', 'density_kg_m3'):
            self.assertEqual(fields[key]['when'], {'key':'path_model', 'value':'round'})
        self.assertEqual(self.meta['research']['when'], {'path_model':['round']})
        self.assertEqual(bindings(spec, self.meta['inputs']), self.data)
        self.assertEqual({i['key']:i['unit'] for i in self.meta['inputs']},
                         dict(flow_l_min='L/min', area_cm2='cm²', length_mm='mm',
                              viscosity_mpa_s='mPa·s', density_kg_m3='kg/m³'))
        with self.assertRaises(ValueError):
            topics.evaluate(spec, '')
        self.assertEqual(topics.evaluate(spec, '演示工况')['decision'], 'targets')

    def test_known_pressure_and_reynolds_number(self):
        report = self.report()
        self.assertEqual(report['status'], 'estimate')
        values = report['values']
        self.assertAlmostEqual(values['re'], 1000)
        self.assertAlmostEqual(values['diameter_mm'], 20)
        self.assertAlmostEqual(values['speed'], .05)
        # The mean wall shear is 0.02 Pa and the force balance gives 4 Pa.
        for key in ('drop', 'check'):
            self.assertAlmostEqual(values[key], .004, places=12)

    def test_pressure_scales_with_length_flow_and_viscosity_not_density(self):
        for changes, factor in [({'length_mm':2500}, 2.5), ({'flow_l_min':.15*math.pi}, .5),
                                ({'viscosity_mpa_s':3}, 3), ({'density_kg_m3':500}, 1),
                                ({'area_cm2':4*math.pi}, 1/16)]:
            with self.subTest(changes=changes):
                values = self.report(**changes)['values']
                for key in ('drop','check'):
                    self.assertAlmostEqual(values[key], .004*factor, places=12)

    def test_reynolds_screen_and_cross_check_are_executable_by_the_host(self):
        from agent_core.contracts import audit
        at_limit = self.report(flow_l_min=.6*math.pi)['values']
        self.assertAlmostEqual(at_limit['re'], 2000)
        self.assertTrue(audit(self.meta, at_limit)['ok'])
        self.assertTrue(audit(self.meta, dict(at_limit, re=2000))['ok'])
        self.assertFalse(audit(self.meta, dict(at_limit, re=2000.000001))['ok'])
        self.assertFalse(audit(self.meta, dict(at_limit, check=.009))['ok'])
        above = self.report(flow_l_min=.60001*math.pi)
        self.assertIn('仅供诊断', above['detail'])
        self.assertFalse(audit(self.meta, above['values'])['ok'])

    def test_nonpositive_nonfinite_and_unrepresentable_inputs_fail(self):
        for key in self.data:
            for invalid in (0, -1, True, float('nan'), float('inf')):
                with self.subTest(key=key, value=invalid), self.assertRaises(ValueError):
                    self.report(**{key:invalid})
        for key in ('flow_l_min','area_cm2'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.report(**{key:5e-324})
