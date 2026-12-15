import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from agent_core.orchestrator import Research
from lab import Lab
from workbench import Store, Conflict

PLATE = dict(area=50,thickness=50,fraction=.5,eps_a=.85,eps_b=.97,k_a=15,k_b=5,
             density=800,latent=200,utilization=.8,delta=8,source='演示假设，填充态参数未经实测')


class AgentTests(TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store=Store(Path(temp.name)/'design.sqlite')
        self.lab=Lab(self.store)
        self.agent=Research(self.lab)
        self.rows=json.loads(Path('templates.json').read_text(encoding='utf-8'))
        self.project=self.store.save(self.rows[2])
        self.key=dict(id=self.project['id'],revision=1)
        self.seed=self.lab.start(dict(self.key,plugin='copper-pcm',inputs=PLATE))
        self.request=dict(self.key,seed=self.seed['run'],lower=.79,budget=5)

    def start(self, **kw):
        return self.agent.start(self.request|kw)

    def advance(self,s,action='auto',**kw):
        return self.agent.advance(dict(study=s['study'],seq=s['seq'],action=action,**kw))

    def test_decision_loop_confirmation_and_replay(self):
        with patch('codex_bridge.ask',side_effect=AssertionError('no implicit model')) as ask:
            s=self.start()
            self.assertEqual(s['status'],'ready')
            self.assertEqual(s['options'][0]['id'],'baseline')
            s=self.advance(s)
            self.assertEqual(s['status'],'approval')
            self.assertEqual(s['proposed'],.4)
            self.assertTrue(s['facts']['baseline']['candidate'])
            self.assertFalse(s['facts']['challenge']['candidate'])
            self.assertAlmostEqual(s['facts']['baseline']['min_utilization'],.79120879)
            self.assertEqual(len(self.lab.list(self.key['id'],1)),2)
            with self.assertRaises(ValueError):
                self.advance(s)
            with self.assertRaises(ValueError):
                self.advance(s,'approve',fraction=.55)
            s=self.advance(s,'approve')
            self.assertEqual(s['status'],'conditional')
            self.assertTrue(s['replay']['feasible'])
            self.assertEqual(s['replay']['missing_kwh'],0)
            self.assertAlmostEqual(s['facts']['adjust']['capacity_kwh'],2.5*.922*800*200*.79/3600)
            self.assertEqual(len(s['replay']['rows']),4)
            self.assertEqual(s['used'],4)
            self.assertEqual(self.store.get(self.key['id'])['result'],self.project['result'])
            self.assertFalse(ask.called)

    def test_spend_only_on_needed_actions_and_reuse(self):
        s=self.advance(self.start(lower=.795))
        self.assertEqual(s['status'],'conditional')
        self.assertNotIn('adjust',s['facts'])
        self.assertAlmostEqual(s['facts']['challenge']['utilization'],.795)
        count=len(self.lab.list(self.key['id'],1))
        second=self.advance(self.start(lower=.795))
        self.assertEqual(len(self.lab.list(self.key['id'],1)),count)
        self.assertTrue(next(e for e in second['events'] if e['action']=='challenge')['reused'])
        self.assertEqual(len(self.agent.index(self.key['id'],1)['sources']),1)

    def test_stop_with_insufficient_or_sufficient_evidence(self):
        empty=self.start(seed=None,lower=None)
        self.assertEqual(empty['status'],'waiting')
        for row in self.rows[:2]:
            design=self.store.save(row)
            s=self.agent.start(dict(id=design['id'],revision=1))
            self.assertEqual(s['status'],'met')
            self.assertEqual(s['used'],0)
            self.assertFalse(s['options'])
        low=self.advance(self.start(lower=.5))
        self.assertEqual(low['status'],'waiting')
        self.assertFalse(low['facts']['challenge']['candidate'])

    def test_version_and_credential_boundaries(self):
        s=self.start()
        with self.assertRaises(ValueError):
            self.advance(s,'shell')
        with self.assertRaises(ValueError):
            self.advance(s,'step',inputs={'fraction':.4})
        other=self.store.save(self.rows[2])
        with self.assertRaises(ValueError):
            self.start(id=other['id'])
        self.store.save(self.project)
        with self.assertRaises(Conflict):
            self.advance(s)
        self.assertTrue(self.agent.read(s['study'])['readonly'])

    def test_restart_budget_and_repeated_request(self):
        s=self.start(budget=1)
        first=self.advance(s)
        self.assertEqual(first['status'],'budget')
        self.assertEqual(first['used'],1)
        with self.assertRaises(Conflict):
            self.advance(s,'step')
        self.agent=Research(Lab(self.store))
        again=self.agent.read(first['study'])
        self.assertEqual(again['events'],first['events'])
        paused=self.advance(again,'extend')
        self.assertEqual(paused['status'],'ready')
        paused=self.advance(paused,'pause')
        self.assertEqual(paused['status'],'paused')
        resumed=self.advance(paused,'resume')
        self.assertEqual(resumed['status'],'ready')
        self.assertEqual(self.advance(resumed,'stop')['status'],'stopped')

    def test_bad_evidence_or_fingerprint_cannot_drive_design(self):
        with self.store.connect() as db:
            db.execute("""UPDATE experiments SET result=json_set(result,'$.cases.layered.capacity_kwh',9999)
                       WHERE run=?""",(self.seed['run'],))
        s=self.advance(self.start())
        self.assertEqual(s['status'],'review')
        self.assertFalse(s['options'])
        with self.store.connect() as db:
            db.execute("""UPDATE experiments SET plugin=json_set(plugin,'$.fingerprint','old')""")
        with self.assertRaises(ValueError):
            self.start()

    def test_model_may_propose_but_not_execute(self):
        s=self.advance(self.start(),'step')
        self.assertIn('challenge',[o['id'] for o in s['options']])
        answer=dict(choice='challenge',reason='可用比例低时可能改变结论。',hypothesis='容量不足。')
        with patch('agent_core.advisor.propose',return_value=answer) as propose:
            adv=self.advance(s,'advise')
            self.assertEqual(adv['advice']['choice'],'challenge')
            self.assertEqual(adv['used'],s['used'])
            self.assertNotIn(PLATE['source'],str(propose.call_args))
            self.assertNotIn(self.key['id'],str(propose.call_args))
        with patch('agent_core.advisor.propose',return_value=answer|{'choice':'copper-flow'}):
            with self.assertRaises(ValueError):
                self.advance(adv,'advise')
        self.assertEqual(len(self.lab.list(self.key['id'],1)),1)

    def test_explicit_only_floor_bounds(self):
        for kw in [dict(budget=True),dict(budget=40),dict(lower=.81),dict(lower=0),dict(lower='0.79'),
                   dict(override=True)]:
            with self.assertRaises(ValueError):
                self.start(**kw)
        s=self.advance(self.start(lower=None))
        self.assertNotIn('challenge',s['facts'])
        self.assertEqual(s['status'],'conditional')

    def test_replan_when_charge_peak_can_be_reduced(self):
        periods=[dict(hours=h,supply=a,demand=b) for h,a,b in [(3,40,0),(1,100,0),(2,0,40)]]
        spec=dict(kind='storage',evidence='none',efficiency=.8,periods=periods)
        p=self.store.save(dict(name='允许提前充热',spec=spec))
        seed=self.lab.start(dict(id=p['id'],revision=1,plugin='copper-pcm',inputs=PLATE))
        s=self.advance(self.start(id=p['id'],seed=seed['run'],lower=None))
        self.assertEqual(s['targets']['charge_kw'],100)
        self.assertFalse(s['facts']['baseline']['candidate'])
        self.assertTrue(s['retime']['feasible'])
        self.assertEqual(s['status'],'conditional')
        self.assertEqual(s['selected'],'均匀 B')
        self.assertEqual([r[5] for r in s['replay']['rows']],[48,80,0])
        self.assertEqual(len(self.lab.list(p['id'],1)),1)

    def test_choose_uniform_when_available(self):
        r=self.lab.start(dict(self.key,plugin='copper-pcm',inputs=PLATE|dict(area=60)))
        s=self.advance(self.start(seed=r['run'],lower=None))
        self.assertEqual(s['selected'],'均匀 A')
        self.assertTrue(s['replay']['feasible'])

    def test_model_and_dispatch_receive_same_selected_plate(self):
        from agent_core.planner import model_input
        inputs=PLATE|dict(fraction=.9,k_b=8)
        run=self.lab.start(dict(self.key,plugin='copper-pcm',inputs=inputs))
        s=self.advance(self.start(seed=run['run'],lower=None),'step')
        data=model_input(s)[1]
        self.assertEqual(data['fraction'],0)
        self.assertEqual(data['power_estimate'],64)
        self.assertNotIn('min_utilization',data)
        self.assertEqual(self.advance(s)['replay']['name'],'均匀 B')

    def test_explicit_alternate_and_no_approval_bypass(self):
        s=self.advance(self.start(),'step')
        s=self.advance(s,'step',choice='nominal')
        self.assertTrue(s['nominal']['feasible'])
        self.assertEqual(s['status'],'ready')
        s=self.advance(s)
        self.assertEqual(s['status'],'approval')
        after=self.advance(self.advance(s,'pause'),'resume')
        self.assertEqual(after['status'],'approval')
        with self.assertRaises(ValueError):
            self.advance(after,'step',choice='adjust')
        self.assertEqual(self.advance(after,'approve',fraction=.42)['facts']['adjust']['fraction'],.42)
