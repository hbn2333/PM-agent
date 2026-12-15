"""A separately installed numeric extension can describe and check its model estimates."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from plugin_host import Host, manifest


def example():
    return dict(api=1, id='trial', name='示例', version='1.0.0', layer='component', description='测试清单',
                inputs=[dict(key='q', label='流量', unit='L/min', fromDesign='research.general-flow.flow_l_min')],
                outputs=[dict(key='dp', label='压降', unit='kPa'),
                         dict(key='ref', label='对照', unit='kPa'),
                         dict(key='re', label='Re', unit='1', min=0)],
                research=dict(quantity='component_pressure_drop', output='dp', when={},
                              checks=[dict(kind='range', output='re', exclusiveMin=0, max=1200),
                                      dict(kind='agreement', output='dp', reference='ref', rtol=.01, atol=0)],
                              assumptions='仅适用于假设工况', cost=10))


class ResearchContract(unittest.TestCase):
    def test_research_plugin_is_checked_and_does_not_bypass_research_selection(self):
        with TemporaryDirectory() as tmp:
            host=Host(Path(tmp)/'plugins', Path(tmp)/'state')
            folder=host.plugins/'trial'
            folder.mkdir(parents=True)
            path=folder/'plugin.json'
            data=example()
            path.write_text(json.dumps(data), encoding='utf-8')
            (folder/'run.py').write_text("raise RuntimeError('禁止在发现时执行')", encoding='utf-8')
            host.enable('trial')
            self.assertTrue(host.lookup('trial')['enabled'])
            design=dict(kind='research',topic='general-flow',inputs=dict(flow_l_min=6))
            self.assertEqual(host.suggestions(design),[])
            data['research']['cost']=8
            path.write_text(json.dumps(data),encoding='utf-8')
            self.assertFalse(host.lookup('trial')['enabled'])
            data.pop('research')
            path.write_text(json.dumps(data),encoding='utf-8')
            host.enable('trial')
            self.assertEqual(host.suggestions(design)[0]['id'],'trial')

    def test_gate_requires_declared_select_options_for_the_same_topic(self):
        from agent_core import contracts
        m=example()
        m['inputs'][0]['fromDesign']='research.foam-flow.flow_l_min'
        m['research'].update(quantity='body_pressure_drop',when={'structure':['kelvin'],'axis':['x','y']})
        self.assertEqual(contracts.topic(manifest(m,'trial')),'foam-flow')
        for when in ({'axis':['x','x']},{'axis':['X']},{'axis':[]},{'axis':'x'},{'axis':[{}]},
                     {'fluid':['水']},{'flow_l_min':['6']},{'measured_match':['yes']},
                     {'injected':['a']},{'goal':['permeability']},{'ideal_darcy':['yes']},None):
            with self.subTest(when=when),self.assertRaises(ValueError):
                manifest(dict(m,research=dict(m['research'],when=when)),'trial')

    def test_hidden_model_inputs_must_be_guarded_by_their_own_selector(self):
        for topic,field,unit,quantity,selector,value in [
                ('general-flow','length_mm','mm','component_pressure_drop','path_model','round'),
                ('general-heat','htc_w_m2k','W/(m²·K)','hotspot_resistance','thermal_model','surface'),
                ('foam-flow','pitch_mm','mm','body_pressure_drop','structure','kelvin'),
                ('foam-flow','k_m2','m²','body_pressure_drop','darcy','yes')]:
            m=example()
            m['inputs'][0].update(fromDesign=f'research.{topic}.{field}',unit=unit)
            if quantity!='hotspot_resistance':
                m['inputs'].append(dict(key='flow',label='流量',unit='L/min',
                                        fromDesign=f'research.{topic}.flow_l_min'))
            m['research'].update(quantity=quantity)
            if quantity=='hotspot_resistance':
                for p in m['outputs'][:2]:
                    p.update(unit='K/W')
            for bad in ({},{selector:[value,'unknown']}):
                m['research']['when']=bad
                with self.subTest(topic=topic,field=field,when=bad),self.assertRaises(ValueError):
                    manifest(m,'trial')
            m['research']['when']={selector:[value]}
            manifest(m,'trial')

    def test_pressure_plugin_must_receive_the_operating_point(self):
        for quantity,topic in [('component_pressure_drop','general-flow'),('body_pressure_drop','foam-flow')]:
            m=example()
            m['inputs'][0].update(fromDesign=f'research.{topic}.area_cm2',unit='cm²')
            m['research']['quantity']=quantity
            with self.assertRaises(ValueError):
                manifest(m,'trial')

    def test_duplicate_json_properties_cannot_change_a_gate_or_result(self):
        with TemporaryDirectory() as tmp:
            host=Host(Path(tmp)/'plugins', Path(tmp)/'state')
            folder=host.plugins/'trial'
            folder.mkdir(parents=True)
            file=folder/'plugin.json'
            text=json.dumps(example())
            file.write_text(text.replace('"cost": 10','"cost": 5, "cost": 10'),encoding='utf-8')
            (folder/'run.py').write_text("""print('{"detail":"ok","values":{"dp":-1,"dp":2,"ref":2,"re":500}}')""",
                                         encoding='utf-8')
            self.assertTrue(host.discover()[1])
            file.write_text(text,encoding='utf-8')
            host.enable('trial')
            with self.assertRaises(ValueError):
                host.execute('trial',{'q':6})

    def test_only_operating_inputs_may_cross_the_contract(self):
        m=example()
        for ref,unit in [('cooling.flow','L/min'), ('research.general-flow.measured_kpa','kPa'),
                         ('research.general-flow.limit_kpa','kPa'),('research.foam-heat.flow_l_min','L/min'),
                         ('research.general-flow.flow_l_min','L/min'), ('research.foam-heat.max_temp_c','°C'),
                         ('research.foam-heat.resistance_k_w','K/W'), ('research.general-flow.area_cm2','m²')]:
            inputs=m['inputs']+[dict(key='x',label='不可读取',unit=unit,fromDesign=ref)]
            with self.subTest(ref=ref),self.assertRaises(ValueError):
                manifest(dict(m,inputs=inputs),'trial')
        with self.assertRaises(ValueError):
            manifest(dict(m,inputs=[dict(key='x',label='未绑定',unit='1')]),'trial')

    def test_strict_quantity_and_check_schemas(self):
        m=example()
        with self.assertRaises(ValueError):
            manifest(dict(m,layer=['component']),'trial')
        rules=m['research']['checks']
        bad=[dict(quantity='hotspot_resistance'), dict(quantity='body_pressure_drop'),dict(quantity='measured'),
             dict(output='other'),dict(output='re'),dict(assumptions='  '),dict(cost=0),dict(cost=True),
             dict(cost=101),dict(cost=1.5),dict(approved=True),dict(checks=[]),dict(checks=rules*2)]
        bad_rules=[None,{},dict(kind='python',output='dp'),dict(kind='range',output='dp'),
                   dict(rules[0],min=0),dict(rules[0],exclusiveMin=1200),dict(rules[0],max=True),
                   dict(rules[0],max=float('inf')),dict(rules[0],output='not_found'),
                   dict(rules[1],reference='dp'),dict(rules[1],reference='re'),dict(rules[1],atol=-1),
                   dict(rules[1],rtol=.101),dict(rules[1],rtol=float('nan')),dict(rules[1],pass_if=True)]
        for change in bad+[dict(checks=[r]) for r in bad_rules]:
            with self.subTest(change=change),self.assertRaises(ValueError):
                manifest(dict(m,research=dict(m['research'],**change)),'trial')
        for k in m['research']:
            with self.subTest(missing=k),self.assertRaises(ValueError):
                manifest(dict(m,research={key:v for key,v in m['research'].items() if key!=k}),'trial')

    def test_audit_revalidates_the_entire_output_set_and_fixed_physical_bounds(self):
        from agent_core import contracts
        m=example()
        good=dict(dp=1.01,ref=1,re=1200)
        for values in [good, dict(good,dp=.99),dict(good,dp=0,ref=0)]:
            result=contracts.audit(m,values)
            self.assertTrue(result['ok'],result)
            self.assertTrue(all(r['passes'] for r in result['checks']))
        for values in [None,{},dict(good,bypass=1),dict(good,re=-1),dict(good,re=0),
                       dict(good,re=1200.1),dict(good,dp=1.01000001),dict(good,dp=-1,ref=-1),
                       dict(good,dp=True),dict(good,ref=float('nan')),dict(good,dp=float('inf'))]:
            with self.subTest(values=values):
                result=contracts.audit(m,values)
                self.assertFalse(result['ok'],result)
                self.assertTrue(any(not r['passes'] for r in result['checks']))
                self.assertTrue(result['reason'])
                json.dumps(result,allow_nan=False)

    def test_failed_limit_includes_the_actual_offending_value(self):
        from agent_core import contracts
        m=example()
        result=contracts.audit(m,dict(dp=1,ref=1,re=1200.000000001))
        failed=[c for c in result['checks'] if not c['passes']]
        self.assertEqual(len(failed),1)
        self.assertIn('1200.000000001',failed[0]['value'])
        self.assertIn('Re',failed[0]['name'])

    def test_audit_rejects_damaged_port_metadata_even_without_discovery(self):
        from agent_core import contracts
        for updates in [dict(label=''),dict(label=['bad']),dict(unit='mPa'),dict(min=float('nan')),
                        dict(exclusiveMin=0,min=0),dict(fromDesign='cooling.pump')]:
            m=example()
            m['outputs'][0].update(updates)
            with self.subTest(updates=updates):
                with self.assertRaises(ValueError):
                    contracts.validate_manifest(m)
                self.assertFalse(contracts.audit(m,dict(dp=1,ref=1,re=500))['ok'])

    def test_agreement_uses_the_original_decimal_boundary_and_cannot_overflow(self):
        from agent_core import contracts
        m=example()
        m['research']['checks'][1].update(rtol=.1,atol=.01)
        for dp,reference,ok in [(.12,.1,True),(.12000000001,.1,False),(.01,0,True),
                                (1.6e308,1.5e308,True),(1.6e308,-1.5e308,False)]:
            result=contracts.audit(m,dict(dp=dp,ref=reference,re=40))
            self.assertEqual(result['ok'],ok,result)
            json.dumps(result,allow_nan=False)
