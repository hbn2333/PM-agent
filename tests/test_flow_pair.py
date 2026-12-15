"""Two independent Kelvin studies in a temporary lab, with synthetic raw fields."""
from copy import deepcopy
from functools import cache, partial
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import test_agent_tools as tools
import test_flow_review as raw
from agent_core import flow_review, ideal_pressure, routing
from scripts import kelvin


class FlowPairTests(unittest.TestCase):
    save = tools.ToolStudyTests.save
    go = tools.ToolStudyTests.go
    wait = tools.ToolStudyTests.wait
    add = tools.ToolStudyTests.add

    @classmethod
    def setUpClass(cls):
        # The same eight deterministic masks are used in every test. Keep file
        # access, monitoring and velocity integration uncached for damage tests.
        original, descriptions = kelvin.describe, {}
        def describe(mask, axis):
            key = (axis, mask.shape, mask.tobytes())
            if key not in descriptions:
                descriptions[key] = original(mask, axis)
            return descriptions[key].copy()
        cls.enterClassContext(patch.object(kelvin, 'mask', cache(kelvin.mask)))
        cls.enterClassContext(patch.object(kelvin, 'describe', describe))

    def setUp(self):
        tools.ToolStudyTests.setUp(self)
        self.output = self.db.path.parent
        self.enterContext(patch.dict('lab.PILOTS', {'copper-flow': SimpleNamespace(
            validate=raw.pore_study.validate, run=self.synthetic)}))
        for name in ('review_flow', 'review_refinement'):
            check = getattr(flow_review, name)
            self.enterContext(patch.object(flow_review, name, partial(check, output=self.output)))

    def synthetic(self, params, **kwargs):
        def scale(size, force):
            k = .0025 if size < 48 else .00225
            if size == 32 and force < 0:
                k *= 1.007
            if size == 64 and force == 2e-6:
                k *= 1.002
            return k * (.8 if params['ratio'] == .10 else 1)
        result = raw.FlowReviewTests.synthetic(self.output, params, scale, **kwargs)
        if params['size'] == 64 and params['ratio'] == .08:
            for i, trial in enumerate(result['groups'][0]['trials']):
                trial['solver_seconds'] = 1.25 + i
        return result

    def run_plan(self, request):
        plan = self.core.start(request)
        done = self.go(plan, 'launch' if plan['status'] == 'solver' else 'step')
        return self.wait(done) if done['status'] == 'running' else done

    def store_state(self, state):
        with self.db.connect() as db:
            db.execute('UPDATE studies SET state=? WHERE study=?',
                       (json.dumps(state), state['study']))

    def arm(self, ratio, legacy=False):
        start = self.run_plan(dict(self.key, hydraulics=tools.TARGET,
                                   cell=dict(tools.CELL, ratio=ratio), chain=True))
        self.assertEqual(start['diagnosis']['action'], 'refine')
        if legacy:
            start['audit']['metrics'].pop('grids')
            self.store_state(start)
        final = self.run_plan(dict(self.key, parent=start['study'], refinement=True, budget=2))
        self.assertTrue(final['component']['audit']['ok'])
        return self.core.read(final['study'])

    def test_ordered_pair_reaudits_both_studies_and_returns_original_drives(self):
        from agent_core import flow_pair
        a, b = self.arm(.08, legacy=True), self.arm(.10)
        with patch.object(self.lab, 'start', side_effect=AssertionError('no execution')), \
                patch.object(routing, 'audit', wraps=routing.audit) as audit, \
                patch.object(ideal_pressure, 'review', wraps=ideal_pressure.review) as review:
            self.assertEqual(flow_pair.find(self.lab, a), b['study'])
            self.assertFalse(audit.called or review.called)
            result = flow_pair.verify(self.lab, b, a)
            self.assertEqual((audit.call_count, review.call_count), (4, 2))
        self.assertRegex(result['digest'], r'^[0-9a-f]{64}$')
        first, second = result['arms']
        self.assertEqual([first['study'], second['study']], [a['study'], b['study']])
        self.assertEqual(first['mask_hashes'][0], second['mask_hashes'][0])
        self.assertNotEqual(first['mask_hashes'][-1], second['mask_hashes'][-1])
        self.assertEqual(first['seconds'], 6.75)
        self.assertIsNone(second['seconds'])
        for arm, study in zip(result['arms'], [a, b]):
            metrics = study['component']['audit']['metrics']
            self.assertEqual(arm['base_run'], study['baseline']['run'])
            self.assertEqual(arm['pressure_run'], study['component']['run'])
            self.assertEqual(arm['cell'], study['cell'])
            self.assertEqual(arm['grids'], study['audit']['metrics']['grids'])
            self.assertAlmostEqual(arm['relative_drive_error'], .007)
            self.assertEqual(arm['plate_kpa'], metrics['plate'])
            self.assertEqual(arm['margin_kpa'], metrics['margin'])
            self.assertAlmostEqual(arm['porous_pa'], 1000*(metrics['dp1']+metrics['dp2']))
            groups = self.lab.read(arm['base_run'])['result']['groups']
            groups += self.lab.read(arm['fine_run'])['result']['groups']
            self.assertEqual(arm['mask_hashes'], [g['geo']['mask_sha256'] for g in groups])
            self.assertEqual(arm['drive_k'], [t['k_m2'] for t in groups[-1]['trials']])
        b.update(followups=[{}], next_test=None, timing={'seconds': 9999}, diagnosis={})
        self.assertEqual(result, flow_pair.verify(self.lab, a, b))

    def test_hint_chooses_latest_independent_ratio_and_skips_mixed_conditions(self):
        from agent_core import flow_pair
        a = self.arm(.08)
        self.assertIsNone(flow_pair.find(self.lab, a))
        b = self.arm(.10)
        follow = self.run_plan(dict(self.key, parent=b['parent'], refinement=True, budget=2))
        self.assertEqual(flow_pair.find(self.lab, a), follow['study'])
        with self.assertRaises(ValueError):
            flow_pair.verify(self.lab, b, follow)
        for path, value in [
                (('cell','axis'), 'y'), (('cell','pitch_mm'), 1),
                (('hydraulics','l1'), 7), (('spec','other'), 13),
                (('match','missing'), ['k1']), (('audit','ok'), 1),
                (('audit','metrics','trials'), 11), (('audit','metrics','axis'), 'z'),
                (('component','audit','metrics','ideal_k_m2'), 2),
                (('component','audit','metrics','assumed_layers'), ['k1']),
                (('route','inputs','max_steps'), 6000), (('refinement',), 1),
                (('baseline','run'), a['baseline']['run'])]:
            mixed = deepcopy(follow)
            field = mixed
            for key in path[:-1]:
                field = field[key]
            field[path[-1]] = value
            self.store_state(mixed)
            with self.subTest(path=path):
                self.assertEqual(flow_pair.find(self.lab, a), b['study'])
                with self.assertRaises(ValueError):
                    flow_pair.verify(self.lab, a, mixed)

    def test_verification_rejects_forged_states_and_modified_experiment_records(self):
        from agent_core import flow_pair
        a, b = self.arm(.08), self.arm(.10)
        fake = deepcopy(a)
        fake['audit']['metrics']['max_mass_error'] = 0
        with self.assertRaises(ValueError):
            flow_pair.verify(self.lab, fake, b)
        for action in ('anchor', 'launch', 'component'):
            fake = deepcopy(a)
            next(e for e in fake['events'] if e['action']==action)['run'] = 'c'*32
            self.store_state(fake)
            with self.subTest(action=action), self.assertRaises(ValueError):
                flow_pair.verify(self.lab, fake, b)
        self.store_state(a)
        fake = deepcopy(a)
        fake['component']['audit']['metrics']['margin'] = 1
        self.store_state(fake)
        with self.assertRaises(ValueError):
            flow_pair.verify(self.lab, fake, b)
        self.store_state(a)
        run = a['component']['run']
        with self.db.connect() as db:
            db.execute("UPDATE experiments SET result=json_set(result,'$.values.plate',0) WHERE run=?", (run,))
        with self.assertRaises(ValueError):
            flow_pair.verify(self.lab, a, b)

    def test_damage_to_either_archive_or_new_evidence_stops_comparison(self):
        from agent_core import flow_pair
        a, b = self.arm(.08), self.arm(.10)
        for event in ('anchor','audit'):
            run = next(e['run'] for e in a['events'] if e['action']==event)
            path = next((self.output/run).glob('case-*/monitor.csv'))
            data = path.read_bytes()
            path.write_bytes(b'damaged')
            with self.subTest(event=event), self.assertRaises(ValueError):
                flow_pair.verify(self.lab, a, b)
            path.write_bytes(data)
        self.add('A', 2e-10)
        with self.assertRaises(ValueError):
            flow_pair.verify(self.lab, a, b)
