import hashlib
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from lab import Lab
from plugin_host import Host
from scripts import hotspot
from workbench import BUSY, Store


class HotspotPluginTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.files = root / 'scripts'
        self.files.mkdir()
        self.sources = ('hotspot.py', 'kelvin.py', 'kelvin_heat.py', 'thermal_plate.py')
        for name in self.sources:
            (self.files / name).write_bytes(name.encode())
        catalog_root = patch('plugin_host.ROOT', root)
        catalog_root.start()
        self.addCleanup(catalog_root.stop)
        entry = patch.object(hotspot, 'run')
        self.solve = entry.start()
        self.addCleanup(entry.stop)
        db = Store(root / 'test.db')
        spec = dict(kind='cooling', load=1, inlet=20, max_temp=75, flow=6, pump=20,
                    other=4, evidence='missing', candidates=[])
        key = db.save(dict(name='冷板', spec=spec))['id']
        self.lab = Lab(db)
        self.lab.host = Host(root / 'plugins', root / 'state')
        inputs = dict(power=500, inlet=20, thickness=.01, axis='x',
                      ratios=[.08, .10], fraction=.5, pulse=1.)
        self.request = dict(id=key, revision=1, plugin='copper-hotspot', inputs=inputs)

    def finish(self, record):
        self.assertTrue(self.lab.gate.acquire(timeout=5))
        self.lab.gate.release()
        return self.lab.read(record['run'])

    def test_builtin_fingerprints_entire_solver_and_requires_all_files(self):
        plugins, _ = self.lab.host.discover()
        self.assertIn('copper-hotspot', plugins)
        plugin = plugins['copper-hotspot']
        self.assertEqual((plugin['origin'], plugin['layer'], plugin['mode']),
                         ('builtin', 'component', 'transient'))
        self.assertTrue(plugin['enabled'])
        digest = hashlib.sha256(b'\0'.join(name.encode() for name in self.sources)).hexdigest()
        self.assertEqual(plugin['fingerprint'], digest)
        file = self.files / 'thermal_plate.py'
        file.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, '已更新'):
            self.lab.start(dict(self.request, fingerprint=digest), from_study=True)
        file.unlink()
        with self.assertRaisesRegex(ValueError, '未启用'):
            self.lab.start(self.request, from_study=True)
        self.solve.assert_not_called()

    def test_only_study_may_submit_and_invalid_inputs_do_not_create_a_run(self):
        with self.assertRaisesRegex(ValueError, '研究计划'):
            self.lab.start(dict(self.request, from_study=True))
        with self.assertRaises(ValueError):
            self.lab.start(dict(self.request, inputs={'path':'bad'}), from_study=True)
        self.assertEqual(self.lab.list(self.request['id'], 1), [])

    def test_background_uses_validated_inputs_run_id_and_common_solver_lock(self):
        entered, resume = threading.Event(), threading.Event()

        def solve(args, *, run_id):
            entered.set()
            if not resume.wait(5):
                raise RuntimeError('测试超时')
            return dict(ok=True, source=hotspot.SOURCE, headers=['温度'], rows=[[57.2]])

        self.solve.side_effect = solve
        record = self.lab.start(self.request, from_study=True)
        try:
            self.assertTrue(entered.wait(5))
            self.assertEqual(record['state'], 'running')
            self.assertTrue(BUSY.locked())
            self.assertEqual(record['inputs'], hotspot.validate(self.request['inputs']))
            self.solve.assert_called_once_with(record['inputs'], run_id=record['run'])
            with self.assertRaisesRegex(ValueError, '运行其他插件'):
                self.lab.start(self.request, from_study=True)
        finally:
            resume.set()
            record = self.finish(record)
        self.assertEqual(record['state'], 'finished')
        self.assertEqual(record['result']['table'], dict(headers=['温度'], rows=[[57.2]]))
        self.assertEqual(self.lab.list(self.request['id'], 1)[0]['source'], hotspot.SOURCE)
        self.assertFalse(BUSY.locked())

    def test_solver_busy_or_failure_is_recorded_and_releases_gate(self):
        with BUSY:
            record = self.finish(self.lab.start(self.request, from_study=True))
            self.assertEqual(record['state'], 'failed')
            self.assertIn('运行其他求解器', record['result']['detail'])
            self.solve.assert_not_called()
        self.solve.side_effect = [dict(ok=False, detail='热量不平衡'), RuntimeError('数值异常')]
        for reason in ('热量不平衡', '数值异常'):
            record = self.finish(self.lab.start(self.request, from_study=True))
            self.assertEqual(record['state'], 'failed')
            self.assertEqual(record['result']['detail'], reason)
            self.assertFalse(BUSY.locked())

    @unittest.skipUnless(shutil.which('node'), '需 Node 检查前端入口')
    def test_plugin_panel_routes_to_correct_study_without_run_form(self):
        source = (Path(__file__).resolve().parents[1] / 'web/lab.js').read_text(encoding='utf-8')
        ui = """
const item={id:'test',revision:1, latest:1}, $=()=>({}), esc=String, btn=id=>id
const api=async()=>({layers:{}, plugins:['copper-hotspot','pcm-transient'].map(id=>
  ({id, mode:'transient', enabled:true, layer:'component', fingerprint:'sha'}))})
const modal=(_, html)=>console.log(html)
const materials={report:()=>''}, pill=String
lab.action('plugin:copper-hotspot').then(()=>lab.action('plugin:pcm-transient'))
   .then(()=>lab.openRecord({project:item.id, revision:1, started:'2026-01-01', state:'finished',
     plugin:{id:'copper-hotspot',mode:'transient',inputs:[]}, inputs:{}, result:{source:'理想骨架试算'}}))
"""
        result = subprocess.run(['node', '-'], input=source + ui, encoding='utf-8',
                                capture_output=True, check=True)
        panels = result.stdout.split('id="labPane"')
        self.assertIn('比较两种杆径', panels[1])
        self.assertIn('research/open', panels[1])
        self.assertIn('储热站', panels[2])
        self.assertIn('理想骨架试算', panels[3])
        self.assertNotIn('<form', result.stdout)
