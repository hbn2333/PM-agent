"""Independent research uses only applicable evidence, never solver side effects."""
import json
import unittest

import topics


def spec(topic, **inputs):
    return dict(kind='research', topic=topic, question='目标能否满足？', inputs=inputs)


def plan(topic, **inputs):
    return topics.evaluate(spec(topic, **inputs), '试验 A，目标工况')


def methods(result):
    return [m['id'] for m in result['methods']]


def metrics(result):
    return {m['name']: m['value'] for m in result['requirements']}


CELL = dict(axis='x', pitch_mm=2, ratio=.08, structure='kelvin')
FILTER = dict(fluid='水', length_mm=10, velocity_m_s=.02, limit_kpa=3)
DARCY = dict(FILTER, viscosity_mpa_s=1, k_m2=1e-10, darcy='yes')


class TopicTests(unittest.TestCase):
    def test_convection_question_can_request_a_plan_without_measurements(self):
        for name in ('瑞利伯纳德', '瑞利–贝纳德', 'Rayleigh-Bénard', 'RBC', '下热上冷'):
            with self.subTest(name=name):
                s = dict(spec('convection', fluid='参数不清楚，请帮我拟定'), question=f'LBM {name} 对流研究')
                result = topics.evaluate(s)
                self.assertEqual(result['decision'], 'benchmark')
                self.assertIn('瑞利', result['summary'])
                self.assertNotIn('估算还需', str(result))
                self.assertNotIn('edit', methods(result))
                self.assertNotIn('convection', methods(result))  # side-heated cavity only
                self.assertNotIn('assessment', result)
                self.assertIn('Nu', str(result))
                self.assertNotIn('delta_k', s['inputs'])
                b = result['benchmark']
                self.assertEqual(b['case'], 'rayleigh-benard')
                self.assertEqual((b['ra'], b['pr']), (10000, .71))
                self.assertEqual(b['grid'], [200,100])
                self.assertEqual((b['bottom'], b['top']), (1,0))
                self.assertAlmostEqual(b['nu']/b['alpha'], b['pr'])
                self.assertAlmostEqual(b['g_beta']*100**3/(b['nu']*b['alpha']), b['ra'])

    def test_convection_intent_and_estimate_are_independent(self):
        for inputs in ({}, {'fluid':'不知道参数，帮我拟定一下吧'}, {'goal':'benchmark'}):
            result = plan('convection', **inputs)
            self.assertEqual(result['benchmark']['case'], 'natural')
            self.assertNotIn('convection', methods(result))
            self.assertNotIn('方腔', str(result))
            self.assertNotIn('估算还需', str(result))
            self.assertIn('10000', str(result['requirements']))
        s = dict(spec('convection', goal='benchmark', ra=3000, pr=1),question='RBC 对照')
        b = topics.evaluate(s)['benchmark']
        self.assertEqual((b['ra'], b['pr']), (3000,1))
        self.assertAlmostEqual(b['g_beta']*100**3/(b['nu']*b['alpha']), 3000)
        for inputs in ({'delta_k':5}, {'goal':'estimate'}, {'goal':'estimate','delta_k':5}):
            result = plan('convection', **inputs)
            self.assertNotIn('benchmark', result)
            self.assertIn('热流密度', result['next'])
        with self.assertRaisesRegex(ValueError, '来源'):
            topics.evaluate(spec('convection',goal='estimate',delta_k=5,flux_w_m2=100))
        result = plan('convection', goal='estimate',delta_k=5,flux_w_m2=100)
        self.assertEqual(result['assessment']['value'], 20)
        self.assertNotIn('convection', methods(result))

    def test_custom_convection_conditions_take_priority_over_templates(self):
        inputs=dict(goal='benchmark',regime='forced',geometry='波纹管',thermal_boundary='壁面恒热流',
                    flow_boundary='定流量入口',re=250,pr=6)
        s=dict(spec('convection',**inputs),question='我想做强制对流 benchmark')
        p=topics.evaluate(s)
        self.assertEqual(p['benchmark']['case'],'forced')
        self.assertEqual(p['benchmark']['re'],250)
        self.assertNotIn('ra',p['benchmark'])
        for text in ('波纹管','壁面恒热流','定流量入口'):
            self.assertIn(text,str(p))
        for text in ('方腔','下热上冷','热流密度绝对值','估算还需'):
            self.assertNotIn(text,str(p))
        self.assertEqual(methods(p),['monitor'])
        for name,regime in [('管内强迫对流','forced'),('mixed convection','mixed'),('自然对流','natural')]:
            b=topics.evaluate(dict(spec('convection'),question=name))['benchmark']
            self.assertEqual(b['case'],regime)
            self.assertEqual('ra' in b,regime!='forced')
            self.assertEqual('re' in b,regime!='natural')

    def test_convection_respects_written_values_and_partial_boundaries(self):
        s=dict(spec('convection', fluid='水，Pr=6.1'),question='RBC，三维，侧壁绝热，Ra=3e3')
        result=topics.evaluate(s)
        self.assertEqual(result['benchmark']['ra'],3000)
        self.assertEqual(result['benchmark']['pr'],6.1)
        self.assertIn('水',str(result['conditions']))
        self.assertNotIn('二维',str(result))
        self.assertNotIn('左右周期',str(result))
        s.update(question='Rayleigh–Bénard，Pr=0.8',inputs=dict(pr=1,thermal_boundary='下热上冷'))
        result=topics.evaluate(s)
        self.assertEqual(result['benchmark']['pr'],1)
        self.assertEqual(result['benchmark']['case'],'rayleigh-benard')
        self.assertEqual(result['conditions']['thermal_boundary'],'下热上冷')
        self.assertIn('flow_boundary',result['conditions'])
        s.update(question='通道换热',inputs=dict(flow_boundary='速度入口，出口定压'))
        self.assertEqual(topics.evaluate(s)['benchmark']['case'],'forced')
        s['inputs']['ra']=5000
        self.assertEqual(topics.evaluate(s)['benchmark']['case'],'mixed')
        self.assertEqual(plan('convection',velocity_m_s=.02)['benchmark']['case'],'forced')
        self.assertNotIn('估算还需',str(plan('convection',goal='benchmark',velocity_m_s=.02)))
        s.update(question='瑞利贝纳德对流，不知道网格和热流，帮我拟定',inputs={})
        self.assertEqual(topics.evaluate(s)['benchmark']['grid'],[200,100])
        s.update(question='强制对流，Re=200 到 300，Pr=0.7',inputs={})
        self.assertEqual(topics.evaluate(s)['benchmark']['case'],'forced')

    def test_incompatible_convection_fields_cannot_be_silently_ignored(self):
        for data in [dict(goal='estimate',ra=3000),dict(goal='benchmark',delta_k=5),
                     dict(goal='benchmark',regime='forced',ra=1000)]:
            with self.subTest(inputs=data), self.assertRaises(ValueError):
                plan('convection',**data)

    def test_catalog_and_empty_drafts(self):
        catalog = topics.catalog()
        self.assertCountEqual([t['id'] for t in catalog], [
            'storage', 'cooling', 'general-heat', 'general-flow', 'general-storage', 'comsol-model', 'comsol',
            'foam-storage', 'foam-heat', 'foam-flow', 'geometry', 'pressure',
            'flow', 'heat', 'convection', 'mass', 'phase', 'material', 'interface', 'custom'])
        self.assertEqual({t['layer'] for t in catalog}, {'system','component','meso','micro'})
        for topic in catalog:
            with self.subTest(topic=topic['id']):
                self.assertIn(topic['level'], ('ready','limited','benchmark','planned'))
                for name in ('summary','title','output','scope'):
                    self.assertTrue(topic[name])
                keys = [f['key'] for f in topic['fields']]
                self.assertEqual(len(keys), len(set(keys)))
                for field in topic['fields']:
                    self.assertIn(field['type'], ('select', 'text', 'number'))
                    if 'default' in field and field['type'] == 'select':
                        self.assertIn(field['default'], field['options'])
                    if 'when' in field:
                        self.assertIn(field['when']['key'], keys)
                if topic['id'] in ('storage','cooling'):
                    with self.assertRaises(ValueError):
                        plan(topic['id'])
                    continue
                result = topics.evaluate(spec(topic['id']))
                json.dumps(result, allow_nan=False)
                self.assertEqual(result['status'], 'insufficient')
                for name in ('title','summary','next','strategy','decision','requirements','steps','components'):
                    self.assertTrue(result[name])
                for step in result['steps']:
                    self.assertIn(step['state'], ('ok','warn','skip'))
                    self.assertTrue(step['detail'] and step['name'])
                for method in result['methods']:
                    self.assertTrue(method['id'] and method['label'] and method['reason'])
                self.assertNotIn('copper-flow', methods(result))
        catalog[0]['title'] = '污染'
        self.assertNotEqual(topics.catalog()[0]['title'], '污染')

    def test_design_choices_are_general_or_foam_with_filter_as_example_only(self):
        entries = [t for t in topics.catalog() if t['layer']=='component' and t['id']!='custom']
        self.assertEqual([t['title'] for t in entries if t.get('entry')!='example'], [
            '一般传热设计', '一般流动设计', '一般储热设计', 'COMSOL 自主建模', 'COMSOL 宏观仿真',
            '泡沫材料传热设计', '泡沫材料流动设计', '泡沫材料储热设计', '泡沫结构生成'])
        self.assertEqual([t['id'] for t in entries if t.get('entry')=='example'], ['pressure'])
        self.assertEqual(plan('pressure', **DARCY)['title'], '多孔滤芯压降')

    def test_general_heat_does_not_require_fluid_or_foam(self):
        target = dict(load_kw=2, inlet_c=25, max_temp_c=65)
        self.assertEqual(metrics(plan('general-heat', **target))['热阻上限'], '0.02 K/W')
        data = dict(target, resistance_k_w=.02)
        self.assertEqual(plan('general-heat', **data)['status'], 'insufficient')
        hit = plan('general-heat', **data, measured_match='yes')
        self.assertEqual(hit['status'], 'feasible')
        self.assertEqual(metrics(hit)['估算温度'], '65 °C')
        self.assertEqual(plan('general-heat', **target, measured_match='yes',resistance_k_w=.021)['status'], 'infeasible')
        self.assertEqual(plan('general-heat', **(target | dict(max_temp_c=20)))['status'],'infeasible')
        with self.assertRaisesRegex(ValueError, '来源'):
            topics.evaluate(spec('general-heat', **data))

    def test_general_flow_screens_one_operating_point_without_permeability(self):
        d = dict(flow_l_min=6, area_cm2=50, limit_kpa=6)
        target = plan('general-flow', **d, measured_kpa=2, measured_match='no')
        self.assertEqual(target['status'], 'insufficient')
        self.assertEqual(metrics(target)['平均流速'], '0.02 m/s')
        self.assertEqual(metrics(target)['水力功率上限'], '0.6 W')
        self.assertNotIn('压降余量', metrics(target))
        for drop, status in [(0,'feasible'),(6,'feasible'),(6.1,'infeasible')]:
            p = plan('general-flow', flow_l_min=6, limit_kpa=6, measured_kpa=drop, measured_match='yes')
            self.assertEqual(p['status'],status)
            self.assertEqual(methods(p),[])
            self.assertNotIn('达西',str(p))
        for bad in [dict(area_cm2=0),dict(flow_l_min=-1),dict(k_m2=1e-10)]:
            with self.assertRaises(ValueError):
                plan('general-flow', **bad)

    def test_general_storage_targets_and_verified_power(self):
        d = dict(capacity_kwh=60,charge_h=2,discharge_h=4,discharge_kw=20)
        p = plan('general-storage', **d)
        self.assertEqual(metrics(p)['充热功率下限'], '30 kW')
        self.assertEqual(metrics(p)['放热功率下限'], '20 kW')
        p = plan('general-storage', **d, available_kwh=60, available_charge_kw=30,
                 available_discharge_kw=20,measured_match='yes')
        self.assertEqual(p['status'],'feasible')
        self.assertNotIn('泡沫',str(p))

    def test_positive_storage_needs_nonzero_measured_power_in_each_direction(self):
        cycle = dict(capacity_kwh=100, charge_kw=0, discharge_kw=0, available_kwh=100,
                     measured_match='yes')
        for topic in ('general-storage', 'foam-storage'):
            for charge, discharge in ((0, 0), (0, 25), (25, 0)):
                with self.subTest(topic=topic, charge=charge, discharge=discharge):
                    data = dict(cycle, available_charge_kw=charge, available_discharge_kw=discharge)
                    result = plan(topic, **data)
                    self.assertEqual(result['status'], 'infeasible')
                    self.assertIn('0 kW', result['summary'])
                    self.assertEqual(plan(topic, **dict(data, measured_match='no'))['status'], 'insufficient')
                    self.assertEqual(plan(topic, **dict(data, capacity_kwh=0))['status'], 'feasible')

    def test_planned_charge_peak_needs_replay_and_cannot_override_explicit_limits(self):
        cycle = dict(capacity_kwh=80, charge_kw=100, discharge_kw=20, available_kwh=80,
                     available_charge_kw=25, available_discharge_kw=25, measured_match='yes')
        for topic in ('general-storage', 'foam-storage'):
            with self.subTest(topic=topic):
                fields = next(t['fields'] for t in topics.catalog() if t['id'] == topic)
                basis = next((f for f in fields if f['key'] == 'charge_basis'), {})
                self.assertEqual(basis.get('default'), 'required')
                self.assertEqual(plan(topic, **cycle)['status'], 'infeasible')
                self.assertEqual(plan(topic, **cycle, charge_basis='required')['status'], 'infeasible')
                given = dict(cycle, charge_basis='plan')
                p = plan(topic, **given)
                self.assertEqual(p['status'], 'insufficient')
                self.assertIn('回放', p['next'])
                self.assertNotIn('充热功率下限', metrics(p))
                self.assertEqual(metrics(p)['计划充热峰值'], '100 kW')
                for override in (dict(charge_h=1), dict(discharge_kw=30), dict(available_kwh=70),
                                 dict(available_charge_kw=0), dict(available_discharge_kw=0)):
                    self.assertEqual(plan(topic, **(given | override))['status'], 'infeasible')
                with self.assertRaises(ValueError):
                    plan(topic, **cycle, charge_basis='unknown')

    def test_foam_flow_screening_and_structure_choices(self):
        d = dict(fluid='水', flow_l_min=6, area_cm2=50, length_mm=10, limit_kpa=3)
        result = plan('foam-flow', **d, **CELL)
        self.assertEqual(result['decision'], 'structure')
        self.assertIn('LBM',result['next'])
        self.assertNotIn('滤芯',str(result))
        self.assertEqual(metrics(result)['表观流速'],'0.02 m/s')
        d.update(darcy='yes', viscosity_mpa_s=1, k_m2=1e-10)
        estimated = plan('foam-flow', **d)
        self.assertIn('2 kPa', estimated['summary'])
        self.assertEqual(estimated['decision'],'darcy')
        self.assertEqual(plan('foam-flow', **DARCY)['decision'],'darcy')
        failed = plan('foam-flow', **d, measured_kpa=4, measured_match='yes')
        self.assertEqual(failed['decision'],'measured')
        self.assertEqual(failed['status'],'infeasible')
        self.assertNotIn('滤芯', str(failed))
        with self.assertRaisesRegex(ValueError, '流速'):
            plan('foam-flow', **d,velocity_m_s=.1)
        del d['area_cm2']
        self.assertEqual(plan('foam-flow', **d)['status'], 'insufficient')
        del d['length_mm']
        self.assertEqual(plan('foam-flow', **d, measured_kpa=2, measured_match='yes')['status'],'feasible')

    def test_strict_shape_and_provenance(self):
        good = spec('pressure', **FILTER)
        ref = dict(id='a'*32, revision=1)
        topics.evaluate(good | dict(origin=ref))
        for change in [None, dict(kind='storage'), dict(topic=['flow']), dict(topic='copper-flow'),
                       dict(extra=1), dict(question='  '), dict(question='a'*501), dict(inputs=[]),
                       dict(origin=None), dict(origin=ref | dict(revision=True)), dict(origin=ref | dict(name='x')),
                       dict(origin=ref | dict(revision=0)), dict(origin=ref | dict(id='a'))]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                topics.evaluate(good | change if change else None)
        for inputs in [dict(external=True), dict(velocity_m_s=False), dict(velocity_m_s='1'),
                       dict(length_mm=0), dict(k_m2=-1), dict(k_m2=0), dict(limit_kpa=-1),
                       dict(limit_kpa=float('nan')), dict(limit_kpa=float('inf')), dict(k_m2=10**500),
                       dict(darcy=[]), dict(darcy='sure'), dict(fluid=''), dict(fluid='a'*501)]:
            with self.subTest(inputs=inputs), self.assertRaises(ValueError):
                plan('pressure', **inputs)
        for inputs in [dict(measured_kpa=0), dict(k_m2=1e-11), dict(viscosity_mpa_s=1)]:
            with self.subTest(inputs=inputs), self.assertRaisesRegex(ValueError, '来源'):
                topics.evaluate(spec('pressure', **inputs), '   ')
        for source in [None, [], 'a'*501]:
            with self.assertRaises(ValueError):
                topics.evaluate(good, source)

    def test_same_condition_measurement_wins_even_if_it_fails(self):
        for drop, status in [(2.4, 'feasible'), (3,'feasible'), (3.1,'infeasible')]:
            result = plan('pressure', **DARCY, **CELL, measured_kpa=drop, measured_match='yes')
            self.assertEqual(result['decision'], 'measured')
            self.assertEqual(result['status'], status)
            self.assertIn(f'{drop} kPa', result['summary'])
            self.assertEqual(methods(result), [])
        zero = plan('pressure', **FILTER, measured_kpa=0, measured_match='yes')
        self.assertEqual(zero['decision'], 'measured')

    def test_darcy_uses_si_units_and_ignores_unmatched_points(self):
        result = plan('pressure', **DARCY, measured_kpa=5, measured_match='no')
        self.assertEqual(result['decision'], 'darcy')
        self.assertEqual(result['status'], 'feasible')
        self.assertIn('2 kPa', result['summary'])
        self.assertIn('估算', result['summary'])
        self.assertIn('未采用', result['strategy'])
        self.assertNotIn('copper-flow', methods(result))
        result = plan('pressure', **(DARCY | dict(length_mm=15, viscosity_mpa_s=2)))
        self.assertEqual(result['status'], 'infeasible')
        self.assertIn('6 kPa', result['summary'])

    def test_darcy_keeps_model_comparison_separate_from_measurement(self):
        for topic in ('pressure', 'foam-flow'):
            for limit, meets in ((2, True), (1.99, False)):
                with self.subTest(topic=topic, limit=limit):
                    result = plan(topic, **dict(DARCY, limit_kpa=limit))
                    self.assertEqual(result.get('assessment'), dict(
                        evidence='estimate', quantity='pressure_drop', value=2, unit='kPa',
                        operator='<=', threshold=limit, meets=meets))
                    self.assertEqual(result['status'], 'feasible' if meets else 'infeasible')
                    self.assertEqual(result['steps'][-1]['state'], 'warn')
                    self.assertIn('整件', result['next'])
        model = plan('foam-flow', **dict(DARCY, k_m2=3e-10))
        self.assertEqual(model.get('pressure_kpa'), 2/3)
        tested = plan('foam-flow', **DARCY, measured_kpa=4.123456789, measured_match='yes')
        self.assertEqual(tested['pressure_kpa'], 4.123456789)
        self.assertNotEqual(tested.get('assessment', {}).get('evidence'), 'estimate')

    def test_darcy_without_a_limit_reports_only_the_estimate(self):
        data = {k:v for k,v in DARCY.items() if k != 'limit_kpa'}
        for topic in ('flow', 'pressure', 'foam-flow'):
            with self.subTest(topic=topic):
                result = plan(topic, **(dict(data, goal='resistance') if topic == 'flow' else data))
                self.assertEqual(result.get('assessment'), dict(
                    evidence='estimate', quantity='pressure_drop', value=2, unit='kPa',
                    operator=None, threshold=None, meets=None))
                self.assertNotIn('满足', result['summary'])

    def test_ideal_kelvin_hypothesis_cannot_approve_sample_permeability(self):
        fields = next(t['fields'] for t in topics.catalog() if t['id'] == 'foam-flow')
        field = next((f for f in fields if f['key'] == 'ideal_darcy'), {})
        self.assertEqual(field.get('default'), 'unknown')
        self.assertEqual(set(field['options']), {'yes', 'unknown', 'no'})
        data = dict(DARCY, **CELL, ideal_darcy='yes', darcy='unknown')
        self.assertEqual(plan('foam-flow', **data)['decision'], 'missing')
        del data['k_m2']
        self.assertEqual(plan('foam-flow', **data)['decision'], 'structure')
        self.assertEqual(plan('foam-flow', **data, measured_match='yes', measured_kpa=4)['decision'], 'measured')
        with self.assertRaises(ValueError):
            plan('pressure', **data)

    def test_incomplete_or_inapplicable_evidence_never_approves(self):
        for key in DARCY:
            data = DARCY.copy()
            del data[key]
            with self.subTest(missing=key):
                self.assertEqual(plan('pressure', **data)['status'], 'insufficient')
        for inputs in [dict(measured_kpa=2), dict(measured_match='yes'), dict(darcy='yes')]:
            self.assertEqual(plan('pressure', **FILTER, **inputs)['decision'], 'missing')
        result = plan('pressure', **FILTER, structure='other')
        self.assertEqual(result['decision'], 'structure')
        self.assertIn('LBM', result['next'])
        self.assertNotIn('copper-flow', methods(result))
        self.assertEqual(plan('pressure', **(DARCY | dict(darcy='no')))['status'], 'insufficient')

    def test_only_complete_kelvin_permeability_can_use_the_mesh_study(self):
        flow = dict(CELL, goal='permeability')
        self.assertIn('copper-flow', methods(plan('flow', **flow)))
        self.assertIn('geometry-preview', methods(plan('geometry', **CELL)))
        for key in ('pitch_mm','ratio','axis'):
            partial = flow.copy()
            del partial[key]
            self.assertNotIn('copper-flow', methods(plan('flow', **partial)))
        for invalid in [dict(pitch_mm=1.5), dict(ratio=.07), dict(axis='X')]:
            with self.assertRaises(ValueError):
                plan('flow', **(flow | invalid))
        for inputs in [dict(goal='validation'), dict(goal='resistance'), dict(structure='other')]:
            self.assertNotIn('copper-flow', methods(plan('flow', **(flow | inputs))))
        self.assertIn('flow', methods(plan('flow', goal='validation')))
        data = {k:v for k,v in DARCY.items() if k!='limit_kpa'}
        self.assertIn('2 kPa', plan('flow', goal='resistance', **data)['summary'])

    def test_orthogonal_preview_cannot_be_submitted_as_kelvin_flow(self):
        cell = dict(CELL, structure='orthogonal', size=32)
        result = plan('geometry', **cell)
        self.assertIn('geometry-preview', methods(result))
        self.assertIn('正交杆系', result['summary'])
        self.assertNotIn('copper-flow', methods(result))
        del cell['size']
        with self.assertRaises(ValueError):
            plan('flow', goal='permeability', **cell)
        with self.assertRaises(ValueError):
            plan('pressure', **FILTER, **cell)

    def test_heat_design_compares_both_constraints(self):
        targets = dict(load_kw=2, inlet_c=25, max_temp_c=65, flow_l_min=6, limit_kpa=6)
        result = plan('foam-heat', **targets)
        self.assertEqual(metrics(result)['热阻上限'], '0.02 K/W')
        self.assertEqual(result['status'], 'insufficient')
        tested = dict(targets, resistance_k_w=.017, measured_match='yes')
        self.assertEqual(plan('foam-heat', **tested)['status'], 'insufficient')
        self.assertEqual(plan('foam-heat', **tested, measured_kpa=7)['status'], 'infeasible')
        result = plan('foam-heat', **tested, measured_kpa=4.2)
        self.assertEqual(result['status'], 'feasible')
        self.assertIn('59 °C', result['summary'])

    def test_heat_design_only_requests_the_missing_or_failed_evidence(self):
        data = dict(load_kw=2, inlet_c=25, max_temp_c=65, flow_l_min=6, limit_kpa=6, measured_match='yes')
        heat = dict(resistance_k_w=.017123456789)
        flow = dict(measured_kpa=4.123456789)
        thermal = plan('foam-heat', **data, **flow)
        self.assertEqual(thermal.get('gaps'), ['thermal'])
        self.assertEqual(thermal['pressure_kpa'], 4.123456789)
        self.assertNotIn('hot_c', thermal)
        self.assertIn('压降', thermal['summary'])
        self.assertIn('整件热阻', thermal['next'])
        self.assertNotIn('压降', thermal['next'])
        hydraulic = plan('foam-heat', **data, **heat)
        self.assertEqual(hydraulic['gaps'], ['hydraulic'])
        self.assertEqual(hydraulic['hot_c'], 59.246913578)
        self.assertIn('热点', hydraulic['summary'])
        self.assertNotIn('pressure_kpa', hydraulic)
        self.assertIn('整件压降', hydraulic['next'])
        self.assertNotIn('热阻', hydraulic['next'])
        both = plan('foam-heat', **data, **heat, **flow)
        self.assertEqual(both['gaps'], [])
        self.assertEqual(both['hot_c'], hydraulic['hot_c'])
        self.assertEqual(both['pressure_kpa'], thermal['pressure_kpa'])
        for failed, gaps in ((dict(resistance_k_w=.03), ['thermal']),
                             (dict(measured_kpa=7), ['hydraulic']),
                             (dict(resistance_k_w=.03, measured_kpa=7), ['thermal', 'hydraulic'])):
            with self.subTest(failed=failed):
                p = plan('foam-heat', **(data | heat | flow | failed))
                self.assertEqual(p['status'], 'infeasible')
                self.assertEqual(p['gaps'], gaps)

    def test_heat_design_rejects_unmatched_evidence_and_distinguishes_unclear_conditions(self):
        inputs = dict(load_kw=2, inlet_c=25, max_temp_c=65, flow_l_min=6, limit_kpa=6,
                      resistance_k_w=.017, measured_kpa=4.2, measured_match='yes')
        for key in ('measured_match', 'flow_l_min'):
            p = plan('foam-heat', **{k:v for k,v in inputs.items() if k != key})
            self.assertEqual(p['status'], 'insufficient')
            self.assertEqual(p.get('gaps'), ['conditions'])
            self.assertNotIn('pressure_kpa', p)
            self.assertNotIn('hot_c', p)
        self.assertEqual(plan('foam-heat', **dict(inputs, max_temp_c=20))['gaps'], ['boundary'])
        p = plan('foam-heat', **{k:v for k,v in inputs.items() if k != 'limit_kpa'})
        self.assertEqual(p['gaps'], ['conditions'])
        self.assertEqual(p['hot_c'], 59)
        self.assertEqual(p['pressure_kpa'], 4.2)
        p = plan('foam-heat', load_kw=2, inlet_c=25, max_temp_c=65, flow_l_min=6, limit_kpa=6)
        self.assertEqual(p['gaps'], ['thermal', 'hydraulic'])

    def test_storage_targets_and_available_power_are_distinct(self):
        targets = dict(capacity_kwh=80, charge_h=4, discharge_h=2, charge_kw=30)
        result = plan('foam-storage', **targets)
        self.assertEqual(metrics(result)['充热功率下限'], '30 kW')
        self.assertEqual(metrics(result)['放热功率下限'], '40 kW')
        known = dict(targets, available_kwh=80, available_charge_kw=30, measured_match='yes')
        self.assertEqual(plan('foam-storage', **known)['status'], 'insufficient')
        self.assertEqual(plan('foam-storage', **known, available_discharge_kw=39)['status'], 'infeasible')
        self.assertEqual(plan('foam-storage', **known, available_discharge_kw=40)['status'], 'feasible')

    def test_material_projection_needs_a_source_and_both_axes(self):
        values = dict(axial=30, transverse=10, angle=45)
        with self.assertRaisesRegex(ValueError, '来源'):
            topics.evaluate(spec('material', **values))
        self.assertEqual(plan('material', axial=30, angle=45)['status'], 'insufficient')
        self.assertIn('20 W/(m·K)', plan('material', **values)['summary'])
        with self.assertRaises(ValueError):
            plan('material', **(values | dict(angle=181)))

    def test_material_does_not_parse_free_text_as_a_conductivity_target(self):
        s = spec('material', axial=30, transverse=10, angle=45)
        s['question'] = '导热率能否达到 25 W/(m·K)？'
        p = topics.evaluate(s, '试验 A')
        self.assertEqual(p.get('assessment'), dict(
            evidence='estimate', quantity='conductivity', value=20, unit='W/(m·K)',
            operator=None, threshold=None, meets=None))
        self.assertNotIn('满足', p['summary'])
        self.assertIn('下限', p['next'])

    def test_material_compares_projection_with_an_optional_inclusive_minimum(self):
        fields = next(t['fields'] for t in topics.catalog() if t['id'] == 'material')
        field = next((f for f in fields if f['key'] == 'min_conductivity'), {})
        self.assertEqual(field.get('unit'), 'W/(m·K)')
        for minimum, meets in ((25, False), (20.00000001, False), (20, True), (10, True), (0, True)):
            with self.subTest(minimum=minimum):
                result = plan('material', axial=30, transverse=10, angle=135, min_conductivity=minimum)
                self.assertEqual(result['status'], 'feasible' if meets else 'infeasible')
                self.assertEqual(result['assessment'], dict(
                    evidence='estimate', quantity='conductivity', value=20, unit='W/(m·K)',
                    operator='>=', threshold=minimum, meets=meets))
                self.assertIn('达到' if meets else '低于', result['summary'])
                self.assertIn('20 W/(m·K)', result['summary'])
        draft = plan('material', min_conductivity=25)
        self.assertEqual(draft['status'], 'insufficient')
        self.assertEqual(metrics(draft).get('方向导热率下限'), '25 W/(m·K)')
        with self.assertRaises(ValueError):
            plan('material', min_conductivity=-1)

    def test_isotropic_material_at_its_minimum_passes_at_any_angle(self):
        for angle in (3, 45, 90, 170):
            p = plan('material', axial=10, transverse=10, angle=angle, min_conductivity=10)
            self.assertTrue(p['assessment']['meets'], p)

    def test_decimal_conductivity_limits_are_inclusive_without_a_tolerance_band(self):
        values = dict(axial=.7, transverse=.1, angle=45)
        at_limit = plan('material', **values, min_conductivity=.4)
        self.assertTrue(at_limit['assessment']['meets'])
        self.assertEqual(at_limit['assessment']['value'], .4)
        self.assertFalse(plan('material', **values, min_conductivity=.4000000000000001)['assessment']['meets'])

    def test_methods_recommend_only_relevant_evidence(self):
        # The local evidence panel contains directional permeability, not conductivity.
        self.assertNotIn('materials', methods(plan('material')))
        self.assertIn('materials', methods(plan('pressure', **FILTER)))
        self.assertIn('materials', methods(plan('flow', goal='resistance')))
        self.assertNotIn('materials', methods(plan('pressure', **DARCY)))

    def test_user_criteria_remain_visible_without_an_automatic_solver(self):
        result = plan('custom', target='脱附速率', criteria='提高 5%', known='初始数据')
        for value in ['脱附速率', '提高 5%', '初始数据']:
            self.assertIn(value, metrics(result).values())
        self.assertEqual(result['status'], 'insufficient')
        result = plan('flow', goal='validation', reference='解析解', tolerance_pct=0.2)
        self.assertIn('0.2 %', metrics(result).values())
        self.assertIn('解析解', metrics(result).values())
        self.assertEqual(result['status'], 'insufficient')

    def test_inapplicable_linear_model_never_invites_reuse_of_more_k(self):
        result = plan('flow', goal='resistance', darcy='no')
        self.assertNotIn('materials', methods(result))
        self.assertIn('阻力曲线', result['next'])
        self.assertEqual(result['status'], 'insufficient')

    def test_benchmarks_and_planned_fields_cannot_certify_a_design(self):
        for topic, method, values, output in [
            ('heat', 'lbm', dict(length_mm=10, delta_k=5, flux_w_m2=1000), '2 W/(m·K)'),
            ('convection', 'convection', dict(delta_k=5, flux_w_m2=1000), '200 W/(m²·K)'),
            ('mass', 'mass', dict(length_mm=10, delta_mol_m3=2, flux_mol_m2_s=1e-4), '5e-07 m²/s'),
            ('phase', None, dict(mass_kg=2, latent_kj_kg=100), '200 kJ'),
            ('interface', None, dict(delta_k=5, flux_w_m2=1000), '0.005 m²·K/W'),
        ]:
            with self.subTest(topic=topic):
                result = plan(topic, **values)
                self.assertEqual(result['status'], 'insufficient')
                self.assertIn(output, result['summary'])
                self.assertEqual(result.get('assessment', {}).get('evidence'), 'estimate')
                self.assertIsNone(result['assessment']['meets'])
                self.assertIsNone(result['assessment']['threshold'])
                if method:
                    self.assertIn(method, methods(result))
                    self.assertIn('基准', str(result['methods']))
        with self.assertRaises(ValueError):
            plan('phase', onset_c=32, end_c=31)
