"""A separate oracle for geometry, counterfactuals and transient plate records."""
from copy import deepcopy
from hashlib import sha256
import json
import unittest
from unittest.mock import patch

from scripts import hotspot, kelvin


def fixture(**changes):
    inputs = hotspot.validate(dict(dict(power=2000., inlet=25., axis='y', thickness=.01,
                                        ratios=[.08, .10], fraction=.5, pulse=.5), **changes))
    arms = []
    for r in inputs['ratios']:
        masks = [kelvin.mask(size, r) for size in (48, 64)]
        arms.append(dict(cell=dict(ratio=r), mask_hashes=[sha256(m.tobytes()).hexdigest() for m in masks],
                         grids=[dict(porosity=1-float(m.mean())) for m in masks]))
    # The plugin may cache the common reference plate in memory. Serialized
    # copies exist independently in the archive and must all be checked.
    raw = json.loads(json.dumps(hotspot.run(inputs, run_id='a'*32), allow_nan=False))
    return inputs, arms, raw


class HotspotAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inputs, cls.arms, cls.raw = fixture()

    def reject(self, *changes):
        from agent_core.hotspot_audit import check
        for path, value in changes:
            data = deepcopy(self.raw)
            target = data
            for k in path[:-1]:
                target = target[k]
            target[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                check(self.inputs, self.arms, data)

    def test_independent_check_accepts_full_record_without_dispatch(self):
        from agent_core.hotspot_audit import check
        extra = fixture(ratios=[.06,.08], fraction=.25, thickness=.03, pulse=2., axis='x')
        with patch('scripts.thermal_plate.solve', side_effect=AssertionError), \
                patch('scripts.kelvin_heat.solve', side_effect=AssertionError):
            self.assertIsNone(check(self.inputs, self.arms, self.raw))
            self.assertIsNone(check(*extra))

    def test_both_masks_are_bound_to_the_right_raw_material_and_flow_geometry(self):
        from agent_core.hotspot_audit import check
        self.reject((('media',0,'mask_hash'), 'a'*64), (('coarse',1,'axis'), 'x'),
                    (('media',0,'residual'), 1.1e-10), (('coarse',0,'balance'), 1.01e-7),
                    (('media',0,'iterations'), True), (('coarse',1,'porosity'), .9),
                    (('media',0,'cv'), 4.e6), (('media',1,'k_w_mk'), 390.),
                    (('coarse',0,'k_w_mk'), .5), (('conditions','k_f'), .59))
        for index in (-1, -2):
            arms = deepcopy(self.arms)
            raw = deepcopy(self.raw)
            row = raw['media' if index == -1 else 'coarse'][0]
            arms[0]['mask_hashes'][index] = row['mask_hash'] = '0'*64
            with self.assertRaises(ValueError):
                check(self.inputs, arms, raw)
            arms = deepcopy(self.arms)
            arms[1]['grids'][index]['porosity'] -= .01
            with self.assertRaises(ValueError):
                check(self.inputs, arms, self.raw)

    def test_every_primary_and_sensitivity_case_preserves_the_one_factor_controls(self):
        self.reject((('checks',0,'n'), 256), (('checks',1,'size'), 64), (('checks',2,'h'), 40000.),
                    (('checks',3,'cases',3,'b','cv'), self.raw['cases'][1]['b']['cv']),
                    (('cases',2,'b'), self.raw['cases'][1]['b']), (('cases',0,'a','fraction'), .5),
                    (('cases',0,'b','steady_mean_c'), 100.), (('cases',3,'a','n'), 128),
                    (('cases',1,'a','pulse_mean_c'), 25.), (('rows',2,3), 0.), (('checks',), []),
                    (('sample_eligible',), True), (('ok',), 1))
        for group in range(4):
            self.reject((('checks',group,'cases',group,'b','steady_c'), -1.),
                        (('checks',group,'cases',group,'a','pulse_c'), 0.))

    def test_series_values_time_coordinates_and_energy_are_all_validated(self):
        self.reject((('cases',1,'b','balance'), 1.e-4), (('cases',0,'b','balance'), -1.e-12),
                    (('cases',3,'a','tail_error'), .01), (('cases',1,'a','series'), []),
                    (('cases',2,'a','series',0,'t_s'), False),
                    (('cases',3,'b','series',3,'step_c'), float('nan')))
        for i,case in enumerate(self.raw['cases']):
            for arm in ('a','b'):
                rows = case[arm]['series']
                for key,index in [('step_c',5), ('pulse_c',len(rows)-4), ('t_s',17)]:
                    self.reject((('cases',i,arm,'series',index,key), rows[index][key]+10))

    def test_malformed_data_raise_value_error(self):
        from agent_core.hotspot_audit import check
        for inputs, arms, raw in [(None,self.arms,self.raw), (self.inputs,[],self.raw),
                                  (self.inputs,self.arms,{}), (self.inputs,self.arms,None)]:
            with self.assertRaises(ValueError):
                check(inputs,arms,raw)

    def test_lab_table_cannot_disagree_with_checked_temperatures(self):
        from agent_core.hotspot_audit import check
        raw = deepcopy(self.raw)
        raw['table'] = dict(headers=raw['headers'], rows=deepcopy(raw['rows']))
        self.assertIsNone(check(self.inputs, self.arms, raw))
        raw['table']['rows'][1][2] += 10
        with self.assertRaises(ValueError):
            check(self.inputs, self.arms, raw)
        self.reject((('rows', 0, 0), True))
