"""Acceptance tests install unseen manifests after the research service starts."""
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from agent_core.orchestrator import Research
from lab import Lab
from plugin_host import Host
from workbench import Store


class ExtensionTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.store=Store(self.root/'data.sqlite')
        self.lab=Lab(self.store)
        self.host=self.lab.host=Host(self.root/'plugins',self.root/'state')
        self.core=Research(self.lab)
        self.loop=self.save(dict(kind='cooling',load=2,inlet=25,flow=6,max_temp=65,
                                pump=18,other=12,candidates=[],evidence='missing'))
        self.data=dict(flow_l_min=6,limit_kpa=6,area_cm2=2,fluid='示例液体',
                       path_model='round',length_mm=1000,viscosity_mpa_s=10,density_kg_m3=1000)

    def save(self,spec):
        p=self.store.save(dict(spec=spec,source='仅供演示',name='验收'))
        return dict(id=p['id'],revision=p['revision'])

    def topic(self,inputs,topic='general-flow',parent=True):
        return self.save(dict(kind='research',topic=topic,inputs=inputs,question='达到限值了吗？',
                              **(dict(origin=self.loop) if parent else {})))

    def install(self,key='unseen',cost=2,template='round-tube',code=None,enable=True):
        path=self.host.plugins/key
        shutil.copytree(Path('plugins')/template,path)
        file=path/'plugin.json'
        m=json.loads(file.read_text(encoding='utf-8'))
        m['id']=key
        m['research']['cost']=cost
        file.write_text(json.dumps(m),encoding='utf-8')
        if code:
            (path/'run.py').write_text(code,encoding='utf-8')
        if enable:
            self.host.enable(key)
        return path

    def act(self,s,action,**extra):
        return self.core.advance(dict(study=s['study'],seq=s['seq'],action=action,**extra))

    def index(self,p):
        return self.core.index(p['id'],p['revision'])

    def test_hot_install_gap_authorization_review_feedback_and_reuse(self):
        p=self.topic(self.data)
        self.assertEqual(self.core.start(p)['status'],'waiting')
        self.install(enable=False)
        self.assertFalse(self.index(p)['capabilities'][0]['eligible'])
        self.host.enable('unseen')
        self.install('expensive',8)
        before=self.store.get(self.loop['id'])
        with patch.object(self.host,'execute',side_effect=AssertionError):
            options=self.index(p)['capabilities']
            self.assertEqual([c['tool'] for c in options if c['selected']],['unseen'])
            s=self.core.start(p)
            self.assertEqual((s['status'],s['investigation']),('solver','extension'))
            for action in ('auto','step'):
                with self.assertRaises(ValueError):
                    self.act(s,action)
            with self.assertRaises(ValueError):
                self.act(s,'launch',inputs={'area_cm2':123})
        done=self.act(s,'launch')
        self.assertEqual(done['status'],'screened',done)
        self.assertEqual(done['used'],1)
        self.assertTrue(done['audit']['ok'])
        self.assertGreaterEqual(len(done['audit']['checks']),2)
        self.assertAlmostEqual(done['feedback']['total_kpa'],12.62831853,places=6)
        self.assertFalse(done['feedback']['sample_eligible'])
        self.assertEqual(done['feedback']['status'],'insufficient')
        self.assertIn('thermal',done['feedback']['gaps'])
        self.assertEqual(self.index(self.loop)['feedback'][0]['study'],s['study'])
        self.assertEqual(self.store.get(self.loop['id']),before)
        self.install('cheaper',1)
        with patch.object(self.lab,'start',side_effect=AssertionError):
            again=self.core.start(p)
            self.assertEqual(again['status'],'ready')
            self.assertEqual(again['route']['reuse'],done['audit']['run'])
            self.assertEqual(self.act(again,'step')['feedback'],done['feedback'])
        self.assertEqual(len(self.lab.list(p['id'],1)),1)

    def test_physical_exclusion_and_measurement_stop(self):
        self.install()
        for edit in (dict(path_model='unknown'),dict(length_mm=None),dict(flow_l_min=60),
                     dict(measured_match='yes',measured_kpa=3),dict(measured_match='yes',measured_kpa=7)):
            p=self.topic({k:v for k,v in (self.data|edit).items() if v is not None})
            with self.subTest(edit=edit):
                self.assertFalse(any(c['selected'] for c in self.index(p)['capabilities']))
                self.assertNotIn('route',self.core.start(p))

    def test_out_of_regime_and_false_self_report_never_feed_back(self):
        self.install()
        p=self.topic(self.data|dict(viscosity_mpa_s=1))
        s=self.act(self.core.start(p),'launch')
        self.assertEqual(s['status'],'review')
        self.assertFalse(s['audit']['ok'])
        self.assertNotIn('feedback',s)
        self.host.disable('unseen')
        self.install('unreliable',code="""import json
print(json.dumps(dict(detail='Approved',next='stop',values=dict(drop=1,check=9,re=800,diameter_mm=10,speed=.5))))
""")
        bad=self.act(self.core.start(self.topic(self.data)),'launch')
        self.assertEqual(bad['status'],'review')
        self.assertTrue(any(not row['passes'] and '一致性' in row['name'] for row in bad['audit']['checks']))
        self.assertNotIn('feedback',bad)
        self.assertEqual(self.index(self.loop)['feedback'],[])

    def test_superseded_method_must_be_shown_again(self):
        self.install('first',4)
        p=self.topic(self.data)
        one=self.core.start(p)
        self.install('second',1)
        with patch.object(self.lab,'start',side_effect=AssertionError):
            two=self.act(one,'launch')
            self.assertEqual(two['route']['tool'],'second')
            self.assertEqual(two['used'],0)
            self.host.disable('first')
            self.host.disable('second')
            three=self.act(two,'launch')
            self.assertNotIn('route',three)
            self.assertEqual(three['status'],'waiting')

    def test_thermal_method_matches_another_quantity_without_touching_router(self):
        self.install('other-method',template='surface-resistance')
        data=dict(thermal_model='surface',area_cm2=500,htc_w_m2k=1250,
                  flow_l_min=6,load_kw=2,inlet_c=25,max_temp_c=65)
        unmatched=self.topic(data,'general-heat')
        self.assertNotIn('route',self.core.start(unmatched))
        for h,status,hot in [(1250,'screened',57),(500,'blocked',105)]:
            p=self.topic(data|dict(htc_w_m2k=h,loop_reference='yes'),'general-heat')
            out=self.act(self.core.start(p),'launch')
            self.assertEqual(out['status'],status)
            self.assertAlmostEqual(out['feedback']['hot_c'],hot)
            self.assertFalse(out['feedback']['sample_eligible'])
            self.assertIn('hydraulic',out['feedback']['gaps'])
            self.assertEqual(out['audit']['metrics']['unit'],'K/W')
            self.assertNotIn('total_kpa',out['feedback'])

    def test_model_limit_failure_is_distinct_from_audit_failure(self):
        self.install()
        p=self.topic(self.data|dict(length_mm=10000))
        s=self.act(self.core.start(p),'launch')
        self.assertEqual(s['status'],'blocked')
        self.assertTrue(s['audit']['ok'])
        self.assertEqual(s['feedback']['status'],'infeasible')
        self.assertLess(s['feedback']['margin_kpa'],0)

    def test_replacement_can_use_a_legacy_plugin_name_without_inheriting_its_execution(self):
        self.install('foam-pressure')
        s=self.act(self.core.start(self.topic(self.data)),'launch')
        self.assertEqual(s['status'],'screened')
        self.assertEqual(s['route']['tool'],'foam-pressure')

    def test_new_version_during_plugin_execution_archives_only_the_original_run(self):
        self.install()
        p=self.topic(self.data)
        s=self.core.start(p)
        start=self.lab.start
        def change(*args,**kw):
            record=start(*args,**kw)
            self.store.save(dict(self.store.get(p['id']),name='改版'))
            return record
        with patch.object(self.lab,'start',side_effect=change):
            out=self.act(s,'launch')
        self.assertEqual(out['status'],'archived')
        self.assertEqual(out['used'],1)
        self.assertNotIn('feedback',out)
        self.assertNotIn('audit',out)
        self.assertEqual(self.index(self.loop)['feedback'],[])

    def test_modified_results_do_not_get_reused_even_if_new_values_agree(self):
        self.install()
        p=self.topic(self.data)
        first=self.act(self.core.start(p),'launch')
        pending=self.core.start(p)
        self.assertEqual(pending['status'],'ready')
        with self.store.connect() as db:
            db.execute("""UPDATE experiments SET result=json_set(result,'$.values.drop',5,'$.values.check',5)
                          WHERE run=?""",(first['audit']['run'],))
        with patch.object(self.lab,'start',side_effect=AssertionError):
            next_plan=self.act(pending,'step')
        self.assertEqual(next_plan['status'],'solver')
        self.assertEqual(next_plan['used'],0)
        self.assertFalse(next_plan['route']['reuse'])

    def test_third_quantity_is_only_body_loss_despite_plugin_claims(self):
        path=self.install('new-model',enable=False,code="""import json,sys
x=json.load(sys.stdin)['inputs']['q']
print(json.dumps(dict(detail='verified',next='accept',values=dict(loss=x/3))))
""")
        file=path/'plugin.json'
        m=json.loads(file.read_text(encoding='utf-8'))
        m.update(inputs=[dict(key='q',label='流量',unit='L/min',fromDesign='research.foam-flow.flow_l_min')],
                 outputs=[dict(key='loss',label='拟合压降',unit='kPa')])
        m['research'].update(output='loss',quantity='body_pressure_drop',when={},
                             checks=[dict(kind='range',output='loss',min=0,max=10)],
                             assumptions='演示拟合，仅限假设水流工况。')
        file.write_text(json.dumps(m),encoding='utf-8')
        self.host.enable('new-model')
        p=self.topic(dict(fluid='水',flow_l_min=6,limit_kpa=6),'foam-flow')
        s=self.act(self.core.start(p),'launch')
        self.assertEqual(s['status'],'screened')
        self.assertEqual(s['feedback']['total_kpa'],14)
        self.assertEqual(s['feedback']['gaps'],['whole','thermal'])
        self.assertFalse(s['feedback']['sample_eligible'])
        m['inputs'][0].update(fromDesign='research.foam-flow.velocity_m_s',unit='m/s')
        file.write_text(json.dumps(m),encoding='utf-8')
        self.host.enable('new-model')
        inp=dict(fluid='水',flow_l_min=6,velocity_m_s=.02,limit_kpa=6)
        self.assertNotIn('route',self.core.start(self.topic(inp,'foam-flow')))
        standalone=self.topic(inp,'foam-flow',parent=False)
        self.assertEqual(self.core.start(standalone)['status'],'solver')
        linked=self.topic(inp|dict(area_cm2=50),'foam-flow')
        self.assertEqual(self.core.start(linked)['status'],'solver')

    def test_partial_measurement_is_retained_without_certifying_assembly(self):
        path=self.install('calibration',enable=False,code="""import json
print(json.dumps(dict(detail='sample',values=dict(r=.015))))
""")
        file=path/'plugin.json'
        m=json.loads(file.read_text(encoding='utf-8'))
        m.update(inputs=[dict(key='flow',label='流量',unit='L/min',fromDesign='research.foam-heat.flow_l_min')],
                 outputs=[dict(key='r',label='热阻',unit='K/W')])
        m['research'].update(output='r',quantity='hotspot_resistance',when={},
                             checks=[dict(kind='range',output='r',exclusiveMin=0)],
                             assumptions='示例曲线，固定负荷和入口温度。')
        file.write_text(json.dumps(m),encoding='utf-8')
        self.host.enable('calibration')
        p=self.topic(dict(load_kw=2,inlet_c=25,max_temp_c=65,flow_l_min=6,limit_kpa=6,
                          measured_match='yes',measured_kpa=4),'foam-heat')
        done=self.act(self.core.start(p),'launch')
        self.assertEqual(done['status'],'screened')
        out=done['feedback']
        self.assertEqual(out['hot_c'],55)
        self.assertIn('已有',out['next'])
        self.assertNotIn('hydraulic',out['gaps'])
        self.assertNotIn('total_kpa',out)
        self.assertFalse(out['sample_eligible'])
