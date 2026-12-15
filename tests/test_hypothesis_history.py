"""The history sent to a planner is a scoped summary, never an archive export."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from lab import Lab
from workbench import Store, dump


P = dict(area=55, thickness=50, fraction=.4, eps_a=.85, eps_b=.97, k_a=15, k_b=5,
         density=800, latent=200, utilization=.79, delta=8, hours=2, charge_kw=50,
         htc=1000, pcm_cp=2000, source='SECRET 文件路径和用户说明')
METRICS = dict(upper_kwh=77.4467, conservative_kwh=69.7937)


class HistoryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lab = Lab(Store(Path(tmp.name)/'history.sqlite'))
        from agent_core.orchestrator import Research
        Research(self.lab)
        self.fp = self.lab.host.lookup('pcm-transient')['fingerprint']
        self.key = uuid4().hex
        self.ids = [self.key]

    def read(self, inputs=P):
        from agent_core.hypothesis_history import gather
        snapshot = gather(self.lab, self.key, 1, inputs)
        encoded = json.dumps(snapshot, allow_nan=False, ensure_ascii=False)
        for item in self.ids + ['SECRET', 'source', 'hypothesis', 'fingerprint']:
            self.assertNotIn(item, encoded)
        self.assertLessEqual(len(encoded), 2048)
        return snapshot

    def run_record(self, inputs=P, state='finished', key=None, rev=1, fp=None):
        run = uuid4().hex
        self.ids.append(run)
        plugin = dict(id='pcm-transient', fingerprint=fp or self.fp, name='SECRET')
        result = dict(ok=state=='finished', run_id=run, inputs=inputs, detail='SECRET', **METRICS)
        with self.lab.store.connect() as db:
            db.execute('INSERT INTO experiments VALUES(?,?,?,?,?,?,?,?,?)',
                       (run, key or self.key, rev, 'start', 'end', state, dump(plugin),
                        dump(inputs), dump(result)))
        return run

    def study(self, run, inputs=P, passed=True, campaign=None, key=None, rev=1, metrics=METRICS):
        sid = uuid4().hex
        self.ids.append(sid)
        s = dict(investigation='heat', name='SECRET', window={'required_kwh':80},
                 route=dict(tool='pcm-transient', inputs=inputs, fingerprint=self.fp),
                 audit=dict(ok=passed, metrics=metrics, reason='SECRET'),
                 events=[dict(action='audit', run=run, ok=passed, tool='pcm-transient')])
        if campaign is not None:
            s.update(investigation='contrast', campaign=campaign)
        with self.lab.store.connect() as db:
            db.execute("INSERT INTO studies VALUES(?,?,?,?,?,?)",
                       (sid, key or self.key, rev, 1, 'now', dump(s)))

    def test_observed_trial_flag_is_distinct_from_system_target(self):
        run = self.run_record()
        c = dict(base=dict(run=run, inputs=P, fingerprint=self.fp),
                 bounds=dict(supply_kwh=100, conservative_ceiling_kwh=72.789, reason='SECRET'),
                 metric='upper_kwh', required_kwh=80, target_kwh=78,
                 candidates=[], trials=[dict(run=run, supported=False, **METRICS)])
        self.study(run, campaign=c)
        result = self.read()
        self.assertEqual(len(result['audited']), 1)
        row = result['audited'][0]
        self.assertFalse(row['trial_met'])
        self.assertEqual(row['target_kwh'], 78)
        self.assertEqual(row['required_kwh'], 80)
        self.assertEqual(row['change'], {})
        self.assertAlmostEqual(row['upper_kwh'], 77.4467, places=3)
        self.assertEqual(result['limits']['conservative_ceiling_kwh'], 72.789)

    def test_shared_material_frame_matches_geometry_but_excludes_other_boundaries(self):
        for field, value in [('hours',2.1), ('charge_kw',51), ('k_a',10), ('density',805),
                             ('utilization',.81), ('htc',1020), ('pcm_cp',2001)]:
            inputs = P | {field:value}
            self.study(self.run_record(inputs), inputs)
        previous = P | dict(area=50)
        self.study(self.run_record(previous), previous)
        self.run_record()
        result = self.read()
        self.assertEqual([v['change'] for v in result['audited']], [{'area':50}])
        self.assertEqual(result['material']['k_a'], 15)

    def test_scope_requires_same_model_and_experiment_and_study_version(self):
        self.study(self.run_record(fp='SECRET'))
        self.study(self.run_record(rev=2))
        self.study(self.run_record(), rev=2)
        self.study(self.run_record(key='OTHER'))
        self.study(self.run_record(), key='OTHER')
        self.run_record(state='failed', key='OTHER')
        result = self.read()
        self.assertFalse(result['audited'])
        self.assertFalse(result['failures'])

    def test_partial_or_malformed_archive_does_not_replace_valid_records(self):
        run = self.run_record()
        self.study(run)
        with self.lab.store.connect() as db:
            db.execute("INSERT INTO studies VALUES(?,?,?,?,?,?)",
                       (uuid4().hex,self.key,1,1,'now',dump(dict(investigation='contrast',
                                campaign=None,events=[None]))))
        out = self.read()
        self.assertEqual(len(out['audited']), 1)

    def test_review_flag_overrides_legacy_comparison_boolean(self):
        run = self.run_record()
        c = dict(base=dict(run=run, inputs=P, fingerprint=self.fp), bounds={},
                 metric='upper_kwh', required_kwh=80, target_kwh=77.4,
                 candidates=[], trials=[dict(run=run, supported=True, borderline=True, **METRICS)])
        self.study(run, campaign=c)
        result = self.read()
        self.assertIsNone(result['audited'][0]['trial_met'])

    def test_failed_solve_and_revoked_audit_cannot_supply_numbers(self):
        run = self.run_record()
        self.study(run)
        self.study(run, passed=False)
        self.run_record(P | dict(area=65), 'failed')
        self.run_record(P | dict(thickness=61), 'interrupted')
        result = self.read()
        self.assertFalse(result['audited'])
        self.assertEqual({v['reason'] for v in result['failures']},
                         {'audit_failed','solver_failed','interrupted'})
        self.assertNotIn('77.4467', str(result['failures']))

    def test_negative_screen_and_reversed_layers_are_only_forecasts(self):
        b = P | dict(area=50)
        run = self.run_record(b)
        rev = b | dict(fraction=.6, eps_a=.97, eps_b=.85, k_a=5, k_b=15)
        cand = dict(factor='order', inputs=rev, predicted_kwh=67.31,
                    gain_kwh=-6.04, hypothesis='SECRET')
        c = dict(base=dict(run=run, inputs=b, fingerprint=self.fp), bounds={},
                 metric='upper_kwh', baseline_kwh=73.35, target_kwh=77,
                 candidates=[cand, cand | dict(predicted_kwh='SECRET'),
                             cand | dict(inputs=rev | dict(density=701))], trials=[])
        self.study(run, b, campaign=c)
        rows = self.read()['screened']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['gain_kwh'], -6.04)
        self.assertEqual(rows[0]['change']['order'], 'reversed')
        self.assertEqual(rows[0]['change']['area'], 50)

    def test_steady_plates_are_kept_separate(self):
        q = {k:v for k,v in P.items() if k not in ('hours','charge_kw','pcm_cp','htc')}
        data = json.loads(Path('templates.json').read_text(encoding='utf8'))[2]
        self.key = self.lab.store.save(data)['id']
        for base in (q, q | dict(eps_a=.81)):
            r = self.lab.start(dict(id=self.key, revision=1, plugin='copper-pcm', inputs=base))
            self.ids.append(r['run'])
        out = self.read()
        self.assertEqual(len(out['steady']), 1)
        self.assertAlmostEqual(out['steady'][0]['capacity_kwh'], 89.024, places=2)
        self.assertFalse(out['audited'])

    def test_no_user_text_and_size_limit_even_with_many_rows(self):
        for i in range(35):
            p = P | dict(area=55+i*.75, thickness=40+i*.25)
            self.study(self.run_record(p), p)
            self.run_record(p, state='failed')
        self.study(self.run_record(),metrics=dict(upper_kwh='SECRET',conservative_kwh=12))
        self.study(self.run_record(),metrics=dict(upper_kwh=True,conservative_kwh=0))
        out = self.read()
        self.assertTrue(out['audited'])
        self.assertTrue(out['failures'])
        self.assertTrue(all(v['upper_kwh']>1 for v in out['audited']))

    def pair(self):
        base = self.run_record()
        aspect = P | dict(area=110, thickness=25)
        film = P | dict(htc=2000)
        a, h = self.run_record(aspect), self.run_record(film)
        pair = dict(aspect='idea_1', htc='idea_2', ua_w_k=110000)
        def proposal(key, p, value, score):
            return dict(factor=pair[key], proposal=dict(factor=key, value=value, mechanism='SECRET'),
                        inputs=p, predicted_kwh=score, gain_kwh=score-70)
        def trial(key, run, value):
            return dict(run=run, factor=pair[key], observed_kwh=value,
                        discrepancy_kwh=.01, supported=True,
                        audit=dict(ok=True, metrics=dict(upper_kwh=80, conservative_kwh=value)))
        c = dict(base=dict(run=base, inputs=P, fingerprint=self.fp),
                 metric='conservative_kwh', tolerance_kwh=.4, target_kwh=71, required_kwh=80,
                 candidates=[proposal('aspect', aspect, 110, 72.24),proposal('htc',film,2000,71.24)],
                 trials=[trial('aspect',a,72.25),trial('htc',h,71.25)], pair=pair,
                 comparison=dict(gap_kwh=1,band_kwh=.8,winner='aspect',summary='SECRET'))
        return dict(investigation='contrast',campaign=c,events=[
            dict(action='audit',run=run,tool='pcm-transient',ok=True) for run in (a,h)])

    def store_pair(self, s):
        with self.lab.store.connect() as db:
            db.execute("INSERT INTO studies VALUES(?,?,?,?,?,?)",
                       (uuid4().hex,self.key,1,1,'now',dump(s)))

    def test_comparison_survives_trimming_when_next_anchor_is_the_winner(self):
        s=self.pair()
        c=s['campaign']
        c['candidates']+=[dict(factor='area',inputs=P | dict(area=50+i),
                               predicted_kwh=70-i,gain_kwh=-1-i) for i in range(4)]
        self.store_pair(s)
        for i in range(12):
            p=P | dict(area=67+i, thickness=105+i)
            self.study(self.run_record(p), p)
            self.run_record(p, state='failed')
        out=self.read(P | dict(area=110, thickness=25))
        self.assertEqual(out['comparison'], dict(metric='conservative_kwh',
            aspect=dict(ua_w_k=110000, observed_kwh=72.25),
            htc=dict(ua_w_k=110000, observed_kwh=71.25),
            gap_kwh=1, band_kwh=.8, winner='aspect'))
        rows=out['audited']
        self.assertTrue(any(a['change']=={} for a in rows))
        self.assertTrue(any(a['change']==dict(area=55,thickness=50,htc=2000) for a in rows))
        self.assertTrue(any(a['change'].get('htc')==2000 for a in out['screened']))
        self.assertTrue(any(a['change']=={} for a in out['screened']))

    def test_only_an_explicit_controlled_htc_trial_may_cross_boundaries(self):
        s=self.pair()
        del s['campaign']['comparison']
        self.store_pair(s)
        independent=P | dict(htc=1800)
        self.study(self.run_record(independent), independent)
        self.run_record(independent, state='failed')
        out=self.read()
        self.assertNotIn('comparison',out)
        self.assertFalse(out['failures'])
        self.assertEqual([a['change']['htc'] for a in out['audited'] if 'htc' in a['change']],[2000])
        self.assertTrue(any(a['change'].get('htc')==2000 for a in out['screened']))

    def test_mislabeled_or_mixed_condition_does_not_unlock_htc(self):
        s=self.pair()
        s['campaign']['candidates'][1]['inputs']['area']=52
        self.store_pair(s)
        out=self.read()
        self.assertNotIn('comparison',out)
        for rows in (out['audited'],out['screened']):
            self.assertFalse(any('htc' in r['change'] for r in rows))

    def test_incomplete_or_inconsistent_comparison_is_not_reconstructed(self):
        for field,value in [('winner','htc'),('gap_kwh',1.2),('band_kwh','SECRET')]:
            s=self.pair()
            s['campaign']['comparison'][field]=value
            self.store_pair(s)
        s=self.pair()
        s['events'][1]['ok']=False
        self.store_pair(s)
        self.assertNotIn('comparison',self.read())
