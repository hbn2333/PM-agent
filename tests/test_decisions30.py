"""Acceptance tests for version-bound research decisions and system feedback."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent_core.orchestrator import Research
from lab import Lab
from workbench import Store


def ref(p):
    return dict(id=p['id'], revision=p['revision'])


class Decisions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name)/'decision.sqlite')
        self.lab = Lab(self.store)
        self.core = Research(self.lab)
        self.enterContext(patch.object(self.lab, 'start', side_effect=AssertionError('unexpected solver')))

    def project(self, spec):
        return self.store.save(dict(name='验收', source='演示假设', spec=spec))

    def topic(self, topic, parent=None, **inputs):
        s = dict(kind='research', topic=topic, inputs=inputs, question='目标是否满足？')
        if parent:
            s['origin'] = ref(parent)
        return self.project(s)

    def cooling(self):
        return self.project(dict(kind='cooling', pump=18, other=12, load=2,
                                 inlet=25, flow=6, max_temp=65, candidates=[], evidence='missing'))

    def test_unbounded_estimate_never_answers_free_text(self):
        p = dict(axial=30, transverse=10, angle=45)
        for limits, status in [({},'estimated'),({'min_conductivity':25},'blocked'),
                               ({'min_conductivity':19},'screened')]:
            study = self.core.start(ref(self.topic('material', **p, **limits)))
            self.assertEqual(study['status'], status)
            self.assertFalse(study['topic_plan']['plan']['verified'])
            self.assertEqual(study['used'], 0)

    def test_two_layer_pressure_can_only_screen_system(self):
        loop = self.cooling()
        flow = self.topic('general-flow', loop, flow_l_min=6, limit_kpa=6, area_cm2=50, fluid='水')
        p = self.topic('foam-flow', flow, fluid='水', flow_l_min=6, area_cm2=50, length_mm=10,
                       limit_kpa=6, viscosity_mpa_s=1, k_m2=1e-10, darcy='yes')
        s = self.core.start(ref(p))
        self.assertEqual(s['status'], 'screened')
        out = s['feedback']
        self.assertEqual(out['status'], 'insufficient')
        self.assertAlmostEqual(out['total_kpa'], 14)
        self.assertAlmostEqual(out['margin_kpa'], 4)
        self.assertFalse(out['sample_eligible'])
        self.assertIn('thermal',out['gaps'])
        self.assertEqual(out['origin'], ref(loop))
        for upstream in (flow, loop):
            rows = self.core.index(**dict(key=upstream['id'],revision=1))['feedback']
            self.assertEqual(rows[0]['study'], s['study'])
        self.assertEqual(loop,self.store.get(loop['id']))

    def test_measured_thermal_and_pressure_must_match_system_point(self):
        parent = self.cooling()
        params = dict(load_kw=2,inlet_c=25,max_temp_c=65,flow_l_min=6,limit_kpa=6,
                      measured_match='yes',resistance_k_w=.018,measured_kpa=4)
        for edit, outcome in [({},'feasible'),({'measured_kpa':7},'infeasible'),
                              ({'resistance_k_w':.021},'infeasible'),({'flow_l_min':7},'insufficient')]:
            p = self.topic('foam-heat',parent,**(params|edit))
            study = self.core.start(ref(p))
            out = study['feedback']
            self.assertEqual(out['status'],outcome)
            if 'flow_l_min' in edit:
                self.assertNotIn('total_kpa',out)
                self.assertEqual(study['status'], 'review')
        new = self.store.save(dict(parent,spec=dict(parent['spec'],pump=20)))
        self.assertEqual(self.core.index(new['id'],new['revision'])['feedback'],[])

    def test_trash_filters_feedback_cards_without_erasing_the_saved_report(self):
        loop=self.cooling()
        child=self.topic('general-flow',loop,flow_l_min=6,limit_kpa=6,
                         measured_kpa=2,measured_match='yes')
        study=self.core.start(ref(child))
        key=child['id']
        self.store.lifecycle(key,1,'complete','active')
        cards=self.core.index(loop['id'],1)['feedback']
        self.assertEqual([row['study'] for row in cards],[study['study']])
        self.store.lifecycle(key,1,'delete','completed')
        self.assertEqual(self.core.index(loop['id'],1)['feedback'],[])
        self.assertEqual(self.core.read(study['study'])['feedback'],study['feedback'])
        self.store.lifecycle(key,1,'restore','deleted')
        self.assertEqual(self.core.index(loop['id'],1)['feedback'],cards)

    def test_solver_choice_follows_evidence_gap(self):
        base = dict(flow_l_min=6,load_kw=2,inlet_c=25,max_temp_c=65,limit_kpa=6,measured_match='yes')
        for inp, gap in [(dict(measured_kpa=3),'thermal'),(dict(resistance_k_w=.019),'hydraulic')]:
            r=self.topic('foam-heat',**base,**inp)['result']
            self.assertEqual(r['plan']['gaps'],[gap])
            self.assertEqual(r['plan']['action'],'collect')
            self.assertEqual(r['plan']['evidence'],'partial')

    def test_rounded_input_cannot_overrule_an_exact_loop_limit(self):
        loop = self.project(dict(kind='cooling', pump=1.1234567891236, other=1,
                             load=2, inlet=25, flow=6, max_temp=65, candidates=[], evidence='missing'))
        p = self.topic('foam-heat', loop, load_kw=2, inlet_c=25, max_temp_c=65,
                       flow_l_min=6, limit_kpa=.123456789124, measured_kpa=.123456789124,
                       measured_match='yes', resistance_k_w=.01)
        state = self.core.start(ref(p))
        self.assertEqual(state['feedback']['status'],'infeasible')
        self.assertEqual(state['status'],'blocked')
        self.assertFalse(state['topic_plan']['plan']['verified'])

    def test_heat_return_requires_the_right_temperature_endpoints(self):
        loop = self.cooling()
        data = dict(load_kw=2, flow_l_min=6, inlet_c=25, max_temp_c=65,
                    resistance_k_w=.018, measured_match='yes')
        for edits, eligible in [({},False),({'loop_reference':'yes','load_kw':.2},False),
                                ({'loop_reference':'yes'},True)]:
            p = self.topic('general-heat',loop,**(data|edits))
            s = self.core.start(ref(p))
            if eligible:
                self.assertEqual(s['feedback']['hot_c'],61)
                self.assertEqual(s['feedback']['gaps'],['hydraulic'])
            else:
                self.assertNotIn('hot_c',s['feedback'])
                self.assertEqual(s['status'],'review')

    def test_loop_impossible_inlet_prevents_a_stop_on_pressure_only(self):
        loop=self.project(dict(kind='cooling',pump=18,other=12,load=2,inlet=25,flow=6,
                               max_temp=20,candidates=[],evidence='missing'))
        p=self.topic('general-flow',loop,flow_l_min=6,limit_kpa=6,measured_kpa=2,measured_match='yes')
        s=self.core.start(ref(p))
        self.assertEqual(s['feedback']['status'],'infeasible')
        self.assertEqual(s['status'],'blocked')
        self.assertIn('入口',s['hint'])

    def test_hydraulic_followup_checks_all_versions_and_never_merges_partial_tests(self):
        loop = self.cooling()
        thermal = dict(flow_l_min=6,load_kw=2,inlet_c=25,max_temp_c=65)
        base = self.topic('general-heat',loop,**thermal)
        for changes, material, valid in [({},'铜',True),({},'铝',False),({'load_kw':3},'铜',False)]:
            heat = self.topic('foam-heat',base,**(thermal|changes),limit_kpa=6,
                              material='铜',resistance_k_w=.016,measured_match='yes')
            foam = self.topic('foam-flow',heat,fluid='水',flow_l_min=6,limit_kpa=6,
                              material=material,measured_kpa=2,measured_match='yes')
            study = self.core.start(ref(foam))
            record = study['feedback']
            self.assertEqual(record['links'],list(map(ref,[heat,base,loop])))
            self.assertNotIn('hot_c',record)
            self.assertFalse(record['sample_eligible'])
            if valid:
                self.assertEqual(record['margin_kpa'],4)
                self.assertEqual(record['gaps'],['whole','thermal'])
            else:
                self.assertTrue(record['skipped'])
                self.assertEqual(study['status'],'review')

    def test_replay_uses_original_station_and_not_an_unrelated_peak(self):
        for n in (1,2,4):
            periods=[dict(hours=4/n,supply=100,demand=0) for _ in range(n)]
            periods.append(dict(hours=4,supply=0,demand=20))
            station=self.project(dict(kind='storage',periods=periods,efficiency=.8,evidence='none'))
            peak=station['result']['storage_targets']['charge_kw']
            args=dict(capacity_kwh=80,charge_kw=peak,discharge_kw=20,available_kwh=80,
                      available_charge_kw=25,available_discharge_kw=25,measured_match='yes')
            p=self.topic('general-storage',station,charge_basis='plan',**args)
            q=self.topic('foam-storage',p,charge_basis='plan',**args)
            for module in (p,q):
                study=self.core.start(ref(module))
                self.assertEqual(study['status'],'met',study)
                self.assertEqual(study['feedback']['missing_kwh'],0)
            if n>1:
                hard=self.topic('general-storage',station,charge_basis='required',**args)
                self.assertEqual(hard['result']['status'],'infeasible')

    def test_darcy_replay_needs_audited_geometry_and_explicit_consent(self):
        from agent_core import decisions
        loop=self.cooling()
        base=dict(fluid='水',flow_l_min=6,area_cm2=50,length_mm=10,limit_kpa=6,
                  viscosity_mpa_s=1,structure='kelvin',pitch_mm=2,ratio=.08,axis='y')
        metrics=dict(axis='y',permeability_m2=1e-10,sample_eligible=False)
        check=dict(ok=True,usable=True,metrics=metrics)
        geometry=dict(pitch_mm=2,ratio=.08,axis='y')
        other=self.topic('general-flow',loop,fluid='油',area_cm2=100,flow_l_min=6,limit_kpa=6)
        mismatch=self.topic('foam-flow',other,**base,ideal_darcy='yes')
        child=self.topic('flow',mismatch,goal='permeability',structure='kelvin',**geometry)
        s=dict(kind='research',spec=child['spec'],route=dict(tool='copper-flow',inputs=geometry))
        out=decisions.flow_feedback(self.store,s,check)
        self.assertNotIn('total_kpa',out)
        self.assertEqual(out['links'],[ref(mismatch)])
        standalone=self.topic('foam-flow',**(base|dict(limit_kpa=1)),ideal_darcy='yes')
        child=self.topic('flow',standalone,goal='permeability',structure='kelvin',**geometry)
        out=decisions.flow_feedback(self.store,dict(s,spec=child['spec']),check)
        self.assertEqual(out['status'],'infeasible')
        self.assertIn('超限',out['summary'])
        for consent,axis,usable,valid in [('yes','y',True,True),('unknown','y',True,False),
                                         ('yes','x',True,False),('yes','y',False,False)]:
            foam=self.topic('foam-flow',loop,**base,ideal_darcy=consent)
            p=self.topic('flow',foam,goal='permeability',structure='kelvin',**(geometry|dict(axis=axis)))
            s=dict(kind='research',spec=p['spec'],route=dict(tool='copper-flow',inputs=geometry))
            out=decisions.flow_feedback(self.store,s,dict(check,usable=usable))
            if valid:
                self.assertEqual(out['total_kpa'],14)
                self.assertEqual(out['status'],'insufficient')
                self.assertFalse(out['sample_eligible'])
                self.assertEqual(out['origin'],ref(loop))
                self.assertEqual(len(out['links']),2)
            else:
                self.assertNotIn('total_kpa',out or {})
