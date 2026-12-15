"""Pre-registered LTNE batch, evidence integrity and stopping decisions."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent_core import ltne
from agent_core.evidence import digest
from scripts import ltne_study as batch
import test_agent_tools as base


def fixture():
    p=dict(side=.1,face=.001,depth=.01,flow=.0001,inlet=25.,cv_f=4.18e6,k_cu=390.,
           cv_cu=3.45e6,k=[4.,8.],power=2000.,probe_power=200.,pulse=.5,fraction=.5,
           ratios=[.08,.10],cv=[4150800.,4136200.])
    media=[dict(porosity=e,ratio=r) for e,r in zip([.96,.94],p['ratios'])]
    return ltne.plan(dict(inputs=p,limit_c=65.),media)


def solve(**kw):
    k=kw['k']
    g=kw.get('g',1e12)
    rise=(13 if k==4 else 10)+(6 if g<=1e6 else 0)
    return dict(n=kw['n'],steady_c=25.+rise,pulse_c=30.,delta_steady_k=3.,delta_pulse_k=2.,
        outlet_c=25.+kw['power']/kw['cv_f']/kw['flow'],stored_j=kw['power']*kw['pulse'],
        exported_j=0.,balance=0.,steady_balance=0.,pulse_balance=0.,time_error_c=.001)


class LTNEStudy(unittest.TestCase):
    def setUp(self):
        self.plan=fixture()
        self.p=self.plan['inputs']
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        tmp=patch.object(batch,'OUTPUT',Path(folder.name))
        tmp.start()
        self.addCleanup(tmp.stop)

    def batch(self):
        with patch.object(batch,'_solve',side_effect=solve):
            raw=batch.run(self.p)
        self.assertTrue(raw['ok'],raw)
        self.record=dict(run=raw['run_id'],result=raw)
        self.ref=[dict(name='spot_'+letter,conditions=dict(n=48),
                       values=solve(k=k,power=200,flow=.0001,cv_f=4.18e6,pulse=.5,n=48))
                  for letter,k in zip('ab',self.p['k'])]
        return raw

    def review(self):
        return ltne.review(self.plan,self.ref,self.record)

    def test_no_silent_model_or_workload_changes(self):
        self.assertAlmostEqual(self.p['challenge']['flow']*60000,4.5)
        for change in (dict(g_values=[1e6]),dict(override=True),dict(eps=[.99,1.1]),
                       dict(limit=25.),dict(flow=True),dict(challenge={'power':700})):
            with self.assertRaises(ValueError):
                batch.validate(dict(self.p,**change))
        with self.assertRaises(ValueError):
            batch.run(self.p,run_id='../other')

    def test_stop_is_target_specific_and_does_not_require_equal_g(self):
        self.batch()
        report=self.review()
        self.assertTrue(report['audit']['ok'])
        self.assertEqual(report['action'],'reject_both')
        self.assertEqual(report['scenarios'][0]['action'],'pass_both')
        self.assertEqual(report['challenge']['action'],'measure')
        self.assertEqual(report['ranking'],'conditional')
        self.assertFalse(report['sample_eligible'])
        self.assertEqual(len(report['rows']),4)
        self.assertEqual(report['rows'][-1]['arms'][1]['limit_w'],800)

    def test_corrupt_archive_or_record_rejected(self):
        raw=self.batch()
        first=deepcopy(raw['samples'][0])
        raw['samples'][0]['values']['steady_c']+=1
        with self.assertRaises(ValueError):
            self.review()
        raw['samples'][0]=first
        path=batch.OUTPUT/raw['run_id']/'samples.json'
        path.write_text('[]',encoding='utf-8')
        with self.assertRaises(ValueError):
            self.review()

    def test_wrong_lte_limit_or_bad_energy_blocks_decision(self):
        raw=self.batch()
        self.ref[0]['values']['steady_c']+=2
        with self.assertRaises(ValueError):
            self.review()
        rows=raw['samples']
        for changes in (dict(stored_j=0),dict(outlet_c=25),dict(time_error_c=1),
                        dict(steady_c=float('nan')),dict(delta_pulse_k=-1),dict(pulse_balance=.1)):
            bad=deepcopy(rows)
            bad[0]['values'].update(changes)
            with self.assertRaises(ValueError):
                batch.verify_samples(self.p,bad)
        for bad in (rows[:-1],list(reversed(rows))):
            with self.assertRaises(ValueError):
                batch.verify_samples(self.p,bad)

    def test_independent_screening_and_boundary_equality(self):
        self.assertEqual(ltne.screen(700,[[650,680],[700,730]])['action'],'keep_one')
        self.assertEqual(ltne.screen(700,[[650,680],[699,730]])['action'],'measure')
        self.assertEqual(ltne.screen(700,[[650,680],[640,680]])['action'],'reject_both')


class RegisteredStudy(unittest.TestCase):
    save=base.ToolStudyTests.save
    go=base.ToolStudyTests.go

    def setUp(self):
        base.ToolStudyTests.setUp(self)
        self.enterContext(patch.object(batch,'OUTPUT',self.db.path.parent/'ltne'))
        self.enterContext(patch.object(batch,'_solve',side_effect=solve))
        plan=fixture()
        p=plan['inputs']
        previous=dict(inputs=dict(p,cv=[4150800.,4136200.]),limit_c=65.)
        old=dict(trial=dict(result=dict(media=[dict(porosity=e,ratio=r) for e,r in zip(p['eps'],p['ratios'])])))
        self.enterContext(patch.object(self.core,'_coupled_anchor',return_value=(old,previous)))
        ref=[dict(name='spot_'+letter,conditions=dict(n=48),
                  values=solve(k=k,power=200,flow=.0001,cv_f=4.18e6,pulse=.5,n=48))
             for letter,k in zip('ab',p['k'])]
        result=dict(reference=ref)
        reviewed=dict(audit=dict(ok=True),raw_digest=digest(result))
        self.enterContext(patch('agent_core.coupled.review',return_value=reviewed))
        run='1'*32
        prior=self.core.start(self.key)
        parent=dict(prior,anchor='baseline',status='tested',investigation='conjugate',
                    coupled=dict(result=reviewed,run=run),fingerprint='cht',used=1,
                    events=[dict(action='launch',run=run)])
        self.core._save(parent)
        self.request=dict(self.key,ltne=True,parent=parent['study'])
        self.record=dict(run=run,project=parent['project'],revision=1,state='finished',
                         plugin=dict(id='copper-cht',fingerprint='cht'),inputs=previous['inputs'],result=result)
        read=self.lab.read
        self.enterContext(patch.object(self.lab,'read',side_effect=lambda key:self.record if key==run else read(key)))

    def test_single_budget_parent_link_and_review(self):
        for invalid in (dict(ltne=1),dict(budget=2),dict(inputs={}),dict(parent='2'*32)):
            with self.assertRaises(ValueError):
                self.core.start(dict(self.request,**invalid))
        with self.assertRaisesRegex(ValueError,'双温'):
            self.lab.start(dict(self.key,plugin='copper-ltne'))
        child=self.core.start(self.request)
        self.assertEqual(self.core.read(self.request['parent'])['ltne_link'],child['study'])
        with self.assertRaises(ValueError):
            self.core.start(self.request)
        with self.assertRaises(ValueError):
            self.go(child,'auto')
        job=self.go(child,'launch')
        if job['status']=='running':
            self.assertTrue(self.lab.gate.acquire(timeout=5))
            self.lab.gate.release()
            job=self.go(job,'collect')
        self.assertEqual(job['status'],'tested',job['hint'])
        self.assertEqual(job['ltne']['result']['action'],'reject_both')
        self.assertEqual(job['events'][-1]['action'],'decide')
        self.assertEqual(job['used'],1)
        with self.assertRaises(ValueError):
            self.go(job,'launch')

    def test_changed_source_before_launch_and_release_on_stop(self):
        child=self.core.start(self.request)
        self.record['plugin']['fingerprint']='changed'
        with self.assertRaisesRegex(ValueError,'原流热'):
            self.go(child,'launch')
        self.assertEqual(self.go(child,'stop')['status'],'stopped')
        self.assertNotIn('ltne_link',self.core.read(self.request['parent']))
