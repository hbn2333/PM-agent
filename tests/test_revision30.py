"""Regression cases for evidence scope and studies overtaken by a revision."""
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

import test_agent_tools as tools
from agent_core.orchestrator import Research
from lab import Lab
from workbench import Conflict, Store


class EvidenceRevision(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Store(Path(tmp.name) / 'revision.db')
        self.flow = dict(fluid='水 20 °C', flow_l_min=6, limit_kpa=3,
                         measured_kpa=2.4, measured_match='yes')

    def save(self, inputs, topic='foam-flow', **extra):
        spec = dict(kind='research', topic=topic, question='核对部件性能', inputs=inputs)
        return self.db.save(dict(name='样品', spec=spec, source='台架 A') | extra)

    def test_flow_revision_preserves_values_but_cannot_stop_on_old_measurement(self):
        old = self.save(self.flow)
        changed = dict(self.flow, flow_l_min=60)
        new = self.save(changed, id=old['id'], revision=1)
        self.assertEqual(new['spec']['inputs'], changed | dict(measured_match='unknown'))
        self.assertEqual(new['result']['status'], 'insufficient')
        self.assertEqual(changed['measured_match'], 'yes')
        self.assertEqual(self.db.get(old['id'], 1)['spec'], old['spec'])
        study = Research(Lab(self.db)).start(dict(id=old['id'], revision=2))
        self.assertEqual(study['status'], 'waiting')
        confirmed = self.save(changed, id=old['id'], revision=2)
        self.assertEqual(confirmed['result']['decision'], 'measured')

    def test_limits_only_recompare_and_a_history_copy_uses_its_pinned_version(self):
        old = self.save(self.flow)
        ref = dict(id=old['id'], revision=1)
        revised = self.save(dict(self.flow, limit_kpa=2), **ref)
        self.assertEqual(revised['result']['status'], 'infeasible')
        self.assertEqual(revised['result']['decision'], 'measured')
        copy = self.save(dict(self.flow, flow_l_min=60), copy_from=ref)
        self.assertNotEqual(old['id'], copy['id'])
        self.assertEqual(copy['spec']['inputs']['measured_match'], 'unknown')
        self.assertEqual(self.db.get(old['id'])['revision'], 2)
        with self.assertRaises(ValueError):
            self.save(self.flow, copy_from=dict(ref, revision=3))

    def test_geometry_direction_and_source_are_part_of_scope(self):
        base = dict(self.flow, material='铜', area_cm2=50, length_mm=10, axis='x',
                    structure='kelvin', pitch_mm=2, ratio=.08, k_m2=1e-10,
                    viscosity_mpa_s=1, darcy='yes', ideal_darcy='yes')
        for key, value in dict(material='铝', fluid='水 40 °C', area_cm2=20, axis='y',
                               ratio=.10, length_mm=20, pitch_mm=3, source='台架 B').items():
            with self.subTest(key=key):
                old = self.save(base)
                extra = dict(id=old['id'], revision=1)
                changed = dict(base)
                if key == 'source':
                    extra['source'] = value
                else:
                    changed[key] = value
                new = self.save(changed, **extra)
                self.assertEqual(new['spec']['inputs']['measured_match'], 'unknown')
                self.assertEqual(new['spec']['inputs']['darcy'], 'unknown')
                self.assertEqual(new['spec']['inputs']['ideal_darcy'], 'unknown')
                self.assertNotIn(new['result']['decision'], ('measured', 'darcy'))

    def test_fresh_evidence_and_explicit_confirmation_are_specific_to_each_claim(self):
        base = dict(self.flow, area_cm2=50, length_mm=10,
                    k_m2=1e-10, viscosity_mpa_s=1, darcy='yes')
        changed = dict(base, flow_l_min=60)
        for inputs, extra in [(dict(changed, measured_kpa=2.9), dict(source='台架 B')),
                              (changed, dict(reconfirm=['measured_match']))]:
            old = self.save(base)
            new = self.save(inputs, id=old['id'], revision=1, **extra)
            self.assertEqual(new['result']['decision'], 'measured')
            self.assertEqual(new['spec']['inputs']['darcy'], 'unknown')
        old = self.save(base)
        new = self.save(dict(changed, k_m2=1e-9), id=old['id'], revision=1)
        self.assertEqual(new['result']['decision'], 'darcy')
        self.assertEqual(new['spec']['inputs']['measured_match'], 'unknown')
        with self.assertRaises(ValueError):
            self.save(changed, id=old['id'], revision=2, reconfirm='measured_match')

    def test_new_measurement_can_be_confirmed_when_conditions_are_filled_in(self):
        old = self.save(dict(fluid='水 20 °C', limit_kpa=3, measured_match='yes'))
        new = self.save(self.flow, id=old['id'], revision=1)
        self.assertEqual(new['result']['decision'], 'measured')

    def test_partial_replacement_cannot_reconfirm_a_second_unchanged_measurement(self):
        inputs = dict(load_kw=2, inlet_c=25, max_temp_c=70, flow_l_min=6, limit_kpa=5,
                      measured_kpa=3, resistance_k_w=.019, measured_match='yes')
        old = self.save(inputs, 'foam-heat')
        new = self.save(dict(inputs, load_kw=2.1, measured_kpa=4), 'foam-heat',
                        id=old['id'], revision=1)
        self.assertEqual(new['spec']['inputs']['measured_match'], 'unknown')
        self.assertEqual(new['result']['status'], 'insufficient')


class SupersededExperiment(unittest.TestCase):
    setUp = tools.ToolStudyTests.setUp
    save = tools.ToolStudyTests.save
    go = tools.ToolStudyTests.go

    def launch(self, *, auto=False, success=True):
        self.core = Research(self.lab, auto_review=auto)
        plan = self.core.start(dict(self.key, hydraulics=tools.TARGET, cell=tools.CELL, chain=True))
        self.release = threading.Event()

        def delayed(*args, **kwargs):
            self.release.wait(5)
            return dict(ok=success, detail='模拟实验')

        self.enterContext(patch('scripts.pore_study.run', side_effect=delayed))
        self.addCleanup(self.release.set)
        state = self.go(plan, 'launch')
        self.assertEqual(state['status'], 'running')
        self.enterContext(patch.object(self.lab, 'start', side_effect=AssertionError('不能追加计算')))
        return state

    def finish(self):
        self.release.set()
        self.assertTrue(self.lab.gate.acquire(timeout=5))
        self.lab.gate.release()

    def revise(self):
        return self.db.save(dict(self.key, name='新版', spec=dict(self.spec, flow=8)))

    def check_archive(self, before, project, state):
        s = self.core.read(before['study'])
        self.assertEqual(s['status'], 'archived')
        self.assertTrue(s['readonly'])
        self.assertIn('待复核' if state=='finished' else '失败', s['summary'])
        self.assertNotIn('pending', s)
        self.assertEqual(s['events'][-1]['run'], before['pending'])
        self.assertEqual(s['events'][-1]['state'], state)
        self.assertEqual(s['seq'], before['seq']+1)
        self.assertEqual((s['used'], s['budget']), (before['used'], before['budget']))
        self.assertEqual(s['options'], [])
        self.assertNotIn('component', s)
        self.assertEqual(self.db.get(s['project']), project)
        self.assertEqual(self.core.index(s['project'], 2)['history'], [])
        self.assertEqual(len(self.lab.list(s['project'], 1)), 1)
        with self.assertRaises(Conflict):
            self.go(before, 'collect')
        for action in ('auto', 'collect', 'launch', 'extend'):
            with self.assertRaises(Conflict):
                self.go(s, action)

    def test_background_collection_archives_finished_run_without_followup(self):
        running = self.launch(auto=True)
        project = self.revise()
        self.finish()
        for _ in range(100):
            if self.core.read(running['study'])['status'] != 'running':
                break
            time.sleep(.02)
        self.check_archive(running, project, 'finished')

    def test_recovery_only_archives_terminal_runs_and_is_idempotent(self):
        running = self.launch(success=False)
        project = self.revise()
        self.core.recover()
        self.assertEqual(self.core.read(running['study'])['seq'], running['seq'])
        self.finish()
        self.core = Research(self.lab)
        self.core.recover()
        self.core.recover()
        self.check_archive(running, project, 'failed')

    def test_study_cannot_archive_experiment_from_different_revision(self):
        running = self.launch()
        self.revise()
        self.finish()
        with self.db.connect() as db:
            db.execute('UPDATE experiments SET revision=2 WHERE run=?', (running['pending'],))
        self.core.recover()
        self.assertEqual(self.core.read(running['study'])['seq'], running['seq'])

    def test_revision_between_lab_registration_and_study_checkpoint(self):
        original = self.lab.start

        def revise_after_registration(*args, **kwargs):
            record = original(*args, **kwargs)
            self.project = self.revise()
            return record

        with patch.object(self.lab, 'start', side_effect=revise_after_registration):
            running = self.launch()
        self.finish()
        self.assertTrue(running['readonly'])
        self.core.recover()
        self.check_archive(running, self.project, 'finished')

    def test_revision_between_collect_and_save_discards_pending_audit(self):
        running = self.launch(success=False)
        self.finish()
        original = self.lab.read

        def revise_after_reading(run):
            record = original(run)
            self.project = self.revise()
            return record

        with patch.object(self.lab, 'read', side_effect=revise_after_reading):
            self.go(running, 'collect')
        self.check_archive(running, self.project, 'failed')
