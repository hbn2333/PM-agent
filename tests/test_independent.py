"""Independent research and safe reuse of a system version, using an isolated store."""
from pathlib import Path
import json
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lab import Lab
from workbench import Store, Conflict
from agent_core.orchestrator import Research
import test_flow_pair as pairing
import test_plugins as plugins


class Independent(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db=Store(Path(tmp.name)/'new.sqlite')
        self.lab=Lab(self.db)
        self.core=Research(self.lab)
        self.project=dict(name='样品',spec=dict(kind='research',topic='custom',question='是否能满足要求？',inputs={}))

    def test_legacy_convection_get_consult_and_study_share_a_read_only_proposal(self):
        spec=dict(kind='research',topic='convection',question='LBM 瑞利伯纳德对流研究',
                  inputs=dict(fluid='参数未知，请先帮我拟定一组'))
        saved=self.db.save(dict(name='对流',spec=spec))
        key=saved['id']
        # Recreate the old undifferentiated estimate prompt, preserving the saved input.
        import topics
        from agent_core import decisions
        old=topics.evaluate(spec,legacy_convection=True)
        old['plan']=decisions._decision(spec,old)
        self.assertIn('估算还需',old['next'])
        with self.db.connect() as db:
            db.execute('UPDATE designs SET result=? WHERE id=?',(json.dumps(old),key))
        p=self.db.get(key)
        self.assertEqual(p['spec'],spec)
        self.assertEqual(p['result']['plan']['state'],'proposed')
        self.assertFalse(p['result']['plan']['verified'])
        with patch('codex_bridge.ask',return_value={'text':'建议','thread_id':'thread'}) as ask:
            self.db.consult(key,1,'下一步？')
            self.assertEqual(ask.call_args.args[1]['result'],p['result'])
        with patch.object(self.lab,'start',side_effect=AssertionError):
            study=self.core.start(dict(id=key,revision=1))
        self.assertEqual(study['status'],'proposed')
        self.assertEqual(study['used'],0)
        self.assertNotIn('route',study)
        self.assertEqual(study['topic_plan'],p['result'])
        with self.db.connect() as db:
            self.assertEqual(json.loads(db.execute('SELECT result FROM designs WHERE id=?',(key,)).fetchone()[0]),old)
            db.execute('UPDATE designs SET result=? WHERE id=?',(json.dumps(dict(old,summary='changed')),key))
        with self.assertRaisesRegex(ValueError,'保存新版本'):
            self.core.start(dict(id=key,revision=1))
        self.db.save(dict(id=key,name='新版',spec=spec,revision=1))
        self.assertEqual(self.db.get(key,1)['result']['summary'],'changed')

    def test_draft_and_parent_version(self):
        origin=self.db.save(dict(name='回路',spec=dict(kind='cooling',pump=18,other=12,load=2,
                    inlet=25,flow=6,max_temp=65,candidates=[],evidence='missing')))
        link=dict(id=origin['id'],revision=1)
        self.project['spec']['origin']=link
        child=self.db.save(self.project)
        self.assertEqual(self.db.get(child['id'])['spec']['origin'],link)
        self.assertEqual(self.db.list()[0]['kind'],'research')
        with self.assertRaises(ValueError):
            self.db.save(dict(self.project,spec=dict(self.project['spec'],origin=dict(link,revision=2**64))))
        with self.assertRaises(ValueError):
            self.db.save(dict(self.project,spec=dict(self.project['spec'],origin=dict(link,revision=2))))
        changed=self.db.save(dict(origin,name='新回路'))
        self.assertEqual(changed['revision'],2)
        self.assertEqual(self.db.get(child['id'])['spec']['origin']['revision'],1)
        with self.assertRaises(ValueError):
            self.db.save(dict(self.project,spec=dict(self.project['spec'],origin=dict(link,extra=1))))
        with self.assertRaises(ValueError):
            self.db.save(dict(self.project,spec=dict(self.project['spec'],arbitrary='solver')))

    def test_removed_project_preserves_the_study_but_cannot_advance_it(self):
        project=self.db.save(self.project)
        state=self.core.start(dict(id=project['id'],revision=1))
        self.db.lifecycle(project['id'],1,'delete','active')
        self.assertTrue(self.core.read(state['study'])['readonly'])
        with patch.object(self.core,'_advance',side_effect=AssertionError), self.assertRaises(Conflict):
            self.core.advance(dict(study=state['study'],seq=state['seq'],action='step'))
        self.db.lifecycle(project['id'],1,'restore','deleted')
        self.assertFalse(self.core.read(state['study'])['readonly'])

    def test_no_implicit_execution_or_cross_task_payloads(self):
        project=self.db.save(self.project)
        key=dict(id=project['id'],revision=1)
        with patch.object(self.lab,'start',side_effect=AssertionError):
            state=self.core.start(key)
            self.assertEqual(state['goal'],project['spec']['question'])
            self.assertEqual(state['used'],0)
            self.assertEqual(state['summary'],project['result']['summary'])
            self.assertEqual(self.core.read(state['study'])['topic_plan'],project['result'])
            for arg in (dict(hydraulics={}),dict(cell={}),dict(parent='1'*32,ltne=True)):
                with self.assertRaises(ValueError):
                    self.core.start(dict(key,**arg))
            with self.assertRaises(ValueError):
                self.core.advance(dict(study=state['study'],seq=state['seq'],action='launch'))
        self.db.save(dict(self.project,**key))
        self.assertTrue(self.core.read(state['study'])['readonly'])
        with self.assertRaises(Conflict):
            self.core.start(key)

    def test_component_designs_bind_to_revision_without_starting_solvers(self):
        options=[
            ('general-heat',dict(load_kw=2,inlet_c=25,max_temp_c=65,resistance_k_w=.019,measured_match='yes'),'met'),
            ('general-flow',dict(flow_l_min=6,limit_kpa=6,measured_kpa=7,measured_match='yes'),'blocked'),
            ('general-storage',dict(capacity_kwh=80,charge_h=4,discharge_h=2),'waiting'),
            ('foam-flow',dict(fluid='水',flow_l_min=6,area_cm2=50,length_mm=10,limit_kpa=3,structure='kelvin'),'waiting'),
        ]
        with patch.object(self.lab,'start',side_effect=AssertionError):
            for topic,inputs,status in options:
                with self.subTest(topic=topic):
                    spec=dict(kind='research',topic=topic,question='部件目标能否达到？',inputs=inputs)
                    p=self.db.save(dict(spec=spec,name=topic,source='单元测试数据'))
                    study=self.core.start(dict(id=p['id'],revision=p['revision']))
                    self.assertEqual(study['status'],status)
                    self.assertEqual(study['used'],0)
                    self.assertEqual(study['topic_plan'],p['result'])
                    self.assertNotIn('route',study)


class DirectFlow(unittest.TestCase):
    save=pairing.FlowPairTests.save
    go=pairing.FlowPairTests.go
    wait=pairing.FlowPairTests.wait
    synthetic=pairing.FlowPairTests.synthetic
    setUp=pairing.FlowPairTests.setUp
    run_plan=pairing.FlowPairTests.run_plan

    def test_reviewed_mesh_returns_only_an_ideal_estimate_to_the_original_loop(self):
        loop=self.save(dict(name='原回路',spec=dict(self.spec,pump=18)))
        geometry=dict(structure='kelvin',axis='x',ratio=.08,pitch_mm=2)
        foam=self.save(dict(name='流动设计',source='示例假设',spec=dict(kind='research',
            topic='foam-flow',question='本体压降满足预算吗？',origin=loop,
            inputs=dict(geometry,fluid='水',flow_l_min=6,area_cm2=50,length_mm=10,
                        viscosity_mpa_s=1,limit_kpa=6,ideal_darcy='yes'))))
        project=self.save(dict(name='流动研究',source='示例几何',spec=dict(kind='research',
            topic='flow',question='网格敏感性？',origin=foam,inputs=dict(geometry,goal='permeability'))))
        first=self.run_plan(project)
        self.assertEqual(first['diagnosis']['action'],'refine')
        self.assertNotIn('feedback',first)
        fine=self.run_plan(dict(project,parent=first['study'],refinement=True,budget=1))
        self.assertEqual(fine['status'],'tested')
        out=self.core.read(fine['study'])['feedback']
        self.assertEqual(out['links'],[foam,loop])
        self.assertEqual(out['origin'],loop)
        self.assertFalse(out['sample_eligible'])
        self.assertEqual(out['evidence'],'ideal')
        self.assertEqual(out['gaps'],['whole','thermal'])
        self.assertAlmostEqual(out['margin_kpa'],6-out['drop_kpa'])
        for ref in (loop,foam):
            self.assertEqual(self.core.index(ref['id'],1)['feedback'][0]['study'],fine['study'])
        self.assertEqual(self.db.get(loop['id'])['spec']['candidates'],[])

    def test_direct_mesh_and_refinement_do_not_require_cooling(self):
        spec=dict(kind='research',topic='flow',question='沿 x 方向的理想渗透率？',
                  inputs=dict(goal='permeability',structure='kelvin',axis='x',ratio=.08,pitch_mm=2))
        project=self.save(dict(spec=spec,name='独立渗透率',source='测试几何'))
        registered=self.core.start(project)
        self.assertEqual(registered['status'],'solver')
        self.assertEqual(registered['route']['inputs']['axis'],'x')
        self.assertNotIn('hydraulics',registered)
        with self.assertRaises(ValueError):
            self.go(registered,'auto')
        pending=self.go(registered,'launch')
        first=self.wait(pending) if pending['status']=='running' else pending
        self.assertEqual(first['diagnosis']['action'],'refine',first['summary'])
        self.assertEqual(first['status'],'review')
        fine=self.run_plan(dict(project,parent=first['study'],refinement=True,budget=1))
        self.assertTrue(fine['audit']['usable'],fine['summary'])
        self.assertEqual(fine['status'],'tested')
        self.assertIn('理想',fine['hint'])
        self.assertFalse(fine['audit']['metrics']['sample_eligible'])
        self.assertEqual(self.core.index(fine['project'],fine['revision'])['history'][0]['status'],'tested')
        self.assertNotIn('component',fine)
        self.assertNotIn('compare_peer',self.core.read(fine['study']))
        with patch.object(self.lab,'start',side_effect=AssertionError):
            reused=self.run_plan(project)
            self.assertTrue(reused['route']['reuse'])
            self.assertEqual(reused['audit'],first['audit'])


class MethodRegistration(unittest.TestCase):
    setUp=plugins.PluginTests.setUp
    write=plugins.PluginTests.write

    def test_unit_bound_extension_appears_only_for_eligible_approved_inputs(self):
        self.data.update(layer='meso')
        port=self.data['inputs'][0]
        port.update(fromDesign='research.heat.delta_k',max=20)
        self.write()
        design=dict(kind='research',topic='heat',inputs={'delta_k':10})
        self.assertEqual(self.host.suggestions(design),[])
        self.host.enable('example')
        self.assertEqual(self.host.suggestions(design)[0]['id'],'example')
        for wrong in (dict(inputs={'delta_k':40}),dict(topic='convection'),dict(inputs={})):
            self.assertFalse(self.host.suggestions(dict(design,**wrong)))
        port['unit']='kPa'
        self.write()
        self.assertFalse(self.host.suggestions(design))
        self.assertTrue(self.host.discover()[1])
