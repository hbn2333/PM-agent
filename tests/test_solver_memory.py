"""Isolated experiment snapshots. No local model or solver calls."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from lab import Lab
from scripts import pore_study
from workbench import Store, dump


PCM = dict(area=55, thickness=50, fraction=.4, eps_a=.85, eps_b=.97, k_a=15, k_b=5,
           density=800, latent=200, utilization=.79, delta=8, hours=2, charge_kw=50,
           htc=1000, pcm_cp=2000, source='SECRET 来源信息')
FLOW = pore_study.DEFAULTS | {'axis':'y'}
HEAT, LBM = 'pcm-transient', 'copper-flow'
FP = '3'*64


class SolverMemoryTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.lab = Lab(Store(Path(root.name)/'memory.sqlite'))
        self.local, self.other = uuid4().hex, uuid4().hex
        self.destination = dict(project=self.local, revision=3)
        with self.lab.store.connect() as db:
            db.execute("""CREATE TABLE studies(study TEXT PRIMARY KEY, project TEXT,
                       revision INTEGER, seq INTEGER, updated TEXT, state TEXT)""")

    def save(self, inputs=PCM, tool=HEAT, *, owner=None, revision=3, fp=FP, state='finished', result=None):
        run = uuid4().hex
        plugin = dict(id=tool,mode='transient' if tool==HEAT else 'pilot',fingerprint=fp)
        if result is None:
            result = dict(ok=True,run_id=run,detail='SECRET solver output',value=1)
        with self.lab.store.connect() as db:
            db.execute("INSERT INTO experiments VALUES(?,?,?,?,?,?,?,?,?)",
                       (run, owner or self.local, revision, 'a','b',state,dump(plugin),dump(inputs),dump(result)))
        return run

    def audit(self, run, tool=HEAT, *, ok=True, usable=True, owner=None, revision=None):
        record = self.lab.read(run)
        state = dict(events=[dict(action='audit',tool=tool,run=run,ok=ok)],
                     audit=dict(ok=ok, usable=usable))
        with self.lab.store.connect() as db:
            db.execute("INSERT INTO studies VALUES(?,?,?,?,?,?)",
                       (uuid4().hex,owner or record['project'],revision or record['revision'],1,'now',dump(state)))

    def find(self, inputs=PCM, tool=HEAT):
        from agent_core.solver_memory import lookup
        out = lookup(self.lab,self.local,3,tool,FP,inputs)
        self.assertNotIn('SECRET', dump(out))
        return out

    def selected(self, inputs=PCM, tool=HEAT):
        memory = self.find(inputs,tool)
        chosen = memory['exact']
        self.assertEqual(set(chosen),{'scope','run','project','revision','digest'})
        self.assertRegex(chosen['digest'],r'^[0-9a-f]{64}$')
        route = dict(inputs=inputs,tool=tool,fingerprint=FP,reuse=chosen['run'],memory=memory)
        return route,self.lab.read(chosen['run'])

    def verify(self, route, record, destination=None):
        from agent_core.solver_memory import verify
        return verify(self.lab,destination or self.destination,route,record)

    def test_lookup_prefers_local_then_older_revision_then_other_project(self):
        a=self.save(owner=self.other)
        self.audit(a)
        self.assertEqual(self.find()['exact']['scope'],'project')
        b=self.save(revision=1)
        self.audit(b)
        self.assertEqual(self.find()['exact']['scope'],'revision')
        local=self.save(result={'detail':'damaged result'})
        self.audit(local,ok=False)
        for project,rev in ((self.local,2),(self.other,3)):
            self.audit(self.save(owner=project,revision=rev))
        route,record=self.selected()
        self.assertEqual(route['reuse'],local)
        self.assertEqual(route['memory']['exact']['scope'],'local')
        self.assertTrue(self.verify(route,record))

    def test_only_source_text_is_ignored_in_heat_transfer(self):
        run=self.save(owner=self.other)
        self.audit(run)
        for request in [PCM|{'source':'changed'}, {k:v for k,v in PCM.items() if k!='source'}]:
            route,record=self.selected(request)
            self.assertTrue(self.verify(route,record))
        for field,value in [('utilization',.8),('area',60),('hours',1),('charge_kw',51),
                            ('k_b',5.00000001),('htc',999),('fraction',.5)]:
            miss=self.find(PCM | {field:value})
            self.assertIsNone(miss['exact'])
            self.assertEqual(miss['near'][0]['fields'],[field])

    def test_remote_audit_must_belong_to_owner_version_tool_and_exact_run(self):
        run=self.save(owner=self.other)
        self.audit(run,owner=self.local)
        self.audit(run,revision=1)
        self.audit(run,tool=LBM)
        self.audit(run,ok=1)
        other=self.save(owner=self.other,inputs=PCM|{'area':50})
        self.audit(other)
        result=self.find()
        self.assertIsNone(result['exact'])
        self.assertIn('audit',result['near'][0]['fields'])
        self.audit(run)
        self.assertEqual(self.find()['exact']['run'],run)

    def test_negative_mesh_verdict_reused_even_with_unusable_permeability(self):
        run=self.save(FLOW,LBM,owner=self.other)
        self.audit(run,LBM,ok=True,usable=False)
        route,record=self.selected(FLOW,LBM)
        self.assertEqual(route['reuse'],run)
        self.assertTrue(self.verify(route,record))
        for field,value in [('size',24),('axis','z'),('reuse',False),('pitch_mm',1),
                            ('study','single'),('max_steps',12000),('ratio',.06)]:
            miss=self.find(FLOW|{field:value},LBM)
            self.assertIsNone(miss['exact'])
            self.assertEqual(miss['near'][0]['fields'],[field])

    def test_bad_types_missing_or_extra_inputs_are_not_equal(self):
        for inputs,corrupted,tool in [
                (FLOW,FLOW|{'reuse':1},LBM),
                (FLOW|{'pitch_mm':1},FLOW|{'pitch_mm':True},LBM),
                (PCM|{'hours':1},PCM|{'hours':True},HEAT),
                (PCM,PCM|{'SECRET':42},HEAT)]:
            self.save(corrupted,tool)
            self.assertIsNone(self.find(inputs,tool)['exact'])
            with self.assertRaises(ValueError):
                self.find(corrupted,tool)
        with self.assertRaises(ValueError):
            self.find(PCM,'foam-pressure')

    def test_fingerprint_and_completion_are_required_and_near_is_bounded(self):
        for i in range(10):
            self.save(PCM|{'htc':1100+i,'area':60})
        self.save(fp='old')
        self.save(state='failed')
        self.save(state='running')
        self.save(state='interrupted')
        out=self.find()
        self.assertIsNone(out['exact'])
        self.assertLessEqual(len(out['near']),3)
        fields=[row['fields'] for row in out['near']]
        self.assertIn(['state'],fields)
        self.assertIn(['fingerprint'],fields)

    def test_saved_selection_is_valid_when_a_newer_match_arrives(self):
        original=self.save(owner=self.other)
        self.audit(original)
        route,record=self.selected()
        newer=self.save()
        self.assertEqual(self.find()['exact']['run'],newer)
        self.assertTrue(self.verify(route,record))

    def test_trash_hides_new_matches_but_does_not_revoke_a_pinned_snapshot(self):
        store=self.lab.store
        spec=dict(kind='research',topic='custom',question='对照研究',inputs={})
        key=store.save(dict(name='来源',spec=spec))['id']
        run=self.save(owner=key,revision=1)
        self.audit(run)
        mismatch=self.save(owner=key,revision=1,inputs=PCM|{'area':60})
        store.lifecycle(key,1,'complete','active')
        route,record=self.selected()
        self.assertEqual(route['reuse'],run)
        self.assertEqual(route['memory']['near'][0]['run'],mismatch)
        store.lifecycle(key,1,'delete','completed')
        self.assertEqual(self.find(),dict(exact=None,near=[]))
        self.assertTrue(self.verify(route,record))
        store.lifecycle(key,1,'restore','deleted')
        self.assertEqual(self.find(),route['memory'])

    def test_recheck_blocks_forged_identity_target_and_modified_evidence(self):
        old=self.save(owner=self.other)
        self.audit(old)
        route,record=self.selected()
        for k,v in [('project',self.local),('scope','local'),('revision',True),('digest','a'*64)]:
            fake=deepcopy(route)
            fake['memory']['exact'][k]=v
            with self.assertRaises(ValueError):
                self.verify(fake,record)
        with self.assertRaises(ValueError):
            self.verify(route,record,dict(project=uuid4().hex,revision=3))
        for route_change in [dict(inputs=PCM|dict(utilization=.8)),dict(tool=LBM),
                             dict(reuse=uuid4().hex),dict(fingerprint='old')]:
            with self.assertRaises(ValueError):
                self.verify(route|route_change,record)
        for mod in [dict(project=self.local),dict(state='failed'),
                    dict(result=record['result']|dict(value=True))]:
            with self.assertRaises(ValueError):
                self.verify(route,record|mod)
        with self.lab.store.connect() as db:
            db.execute('UPDATE experiments SET result=? WHERE run=?',(dump({'ok':False}),old))
        with self.assertRaises(ValueError):
            self.verify(route,record)
        with self.assertRaises(ValueError):
            self.verify(route,self.lab.read(old))

    def test_revoked_source_audit_is_not_a_transferable_record(self):
        self.audit(self.save(revision=1))
        route,record=self.selected()
        with self.lab.store.connect() as db:
            db.execute('DELETE FROM studies WHERE project=? AND revision=?',(self.local,1))
        with self.assertRaises(ValueError):
            self.verify(route,record)
        self.assertIsNone(self.find()['exact'])
