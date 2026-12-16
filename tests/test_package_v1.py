import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile


ROOT = Path(__file__).resolve().parents[1]
PREFIX = 'pm-agent-4.2/'


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue((ROOT / 'tools/package_v1.py').is_file())
        from tools import package_v1
        self.package = package_v1
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / '临时副本'
        self.target = self.root / '.runtime/reports/pm-agent-4.2.zip'
        for name in package_v1.FILES:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, path)

    def test_allowlist_manifest_and_reproducible_bytes(self):
        private = ['.runtime/workbench.sqlite', '.runtime/reports/summary.json', '.env',
                   'scripts/__pycache__/test.pyc', 'scripts/private.py', 'local.py',
                   'tools/log.json', 'examples/user.csv', 'docs/notes.md', 'docs/.hidden.md',
                   'web/log.js', 'tests/test_private.py', 'plugins/other/run.py',
                   'plugins/foam-pressure/credentials.json', 'scripts/solver.exe', 'web/field.bin']
        for name in private:
            path = self.root / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text('PRIVATE')
        report = self.package.build(self.root, self.target)
        first = self.target.read_bytes()
        self.assertEqual(report['sha256'], hashlib.sha256(first).hexdigest())
        with zipfile.ZipFile(self.target) as archive:
            self.assertIsNone(archive.testzip())
            names = archive.namelist()
            self.assertEqual(len(names), len(set(names)))
            self.assertTrue(all(n.startswith(PREFIX) for n in names))
            manifest = archive.read(PREFIX + 'SHA256SUMS').decode().splitlines()
            actual = {name for name in names if name != PREFIX + 'SHA256SUMS'}
            self.assertEqual({PREFIX + line[66:] for line in manifest}, actual)
            for line in manifest:
                digest, name = line.split('  ', 1)
                data = archive.read(PREFIX + name)
                self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
                self.assertEqual(data, (self.root / name).read_bytes())
                self.assertNotIn(name, private)
            for name in ['server.py', 'start.cmd', 'README.md', 'requirements.txt',
                         'agent_core/orchestrator.py', 'docs/install.md', 'examples/cooling.csv',
                         'scripts/PmConjugate.java', 'scripts/pore_flow.cpp', 'web/app.js',
                         'scripts/PmMacro.java','scripts/comsol_macro.py','agent_core/computation.py',
                         'web/comsol.js','web/comsol.css','docs/comsol-41.md','tests/test_macro41.py',
                         'web/builder.js','web/builder.css','docs/modeling-42.md','tests/test_modeling.py',
                         'scripts/PmBuilder.java','scripts/model_spec.py','scripts/comsol_model.py','agent_core/modeling.py',
                         'scripts/rbc.py', 'scripts/local_compute.py', 'scripts/rbc_mpi.cpp', 'web/rbc.js',
                         'scripts/scalar.py', 'scripts/poiseuille.py', 'scripts/scalar_mpi.cpp',
                         'scripts/poiseuille_mpi.cpp','scripts/lbm_mpi.hpp','agent_core/mesoscale.py',
                         'scripts/kelvin_mpi.cpp','scripts/kelvin_mpi.py','tests/test_meso4.py',
                         'tests/test_rbc.py', 'tests/test_rbc_ui.cjs', 'tests/test_local_compute.py',
                         'web/markdown.js', 'web/markdown.css', 'web/vendor/katex.min.js',
                         'web/vendor/markdown-it.min.js', 'web/vendor/LICENSES.txt', 'tests/test_markdown_ui.cjs',
                         'tools/check_local.py', 'tools/package_v1.py', 'tests/test_package_v1.py',
                         'topics.py', 'scripts/structures.py','web/project.js','web/entry.css','web/entry.js',
                         'web/project.css','docs/research-29.md','docs/research-30.md','tools/package_release.py',
                         'agent_core/decisions.py','agent_core/storage_replay.py','tests/test_decisions30.py',
                         'tests/test_storage_replay.py','tests/test_revision30.py','docs/extension-31.md',
                         'agent_core/contracts.py','agent_core/extensions.py','tests/test_extension31.py',
                         'tests/test_contracts31.py','tests/test_round_tube31.py','tests/test_contract_ui.cjs']:
                self.assertIn(PREFIX + name, names)
            self.assertEqual({n.split('/')[2] for n in names if n.startswith(PREFIX + 'plugins/')},
                             {'axis-projection', 'series-layers', 'foam-pressure', 'round-tube', 'surface-resistance'})
        os.utime(self.root / 'README.md', (1000000000, 1000000000))
        self.package.build(self.root, self.target)
        self.assertEqual(self.target.read_bytes(), first)

    def test_missing_binary_or_changed_plugin_leaves_previous_release_intact(self):
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(b'previous')
        for name, replacement in [('web/app.js', None), ('docs/install.md', b'\x00binary'),
                                  ('plugins/foam-pressure/run.py', b'raise SystemExit(1)')]:
            path = self.root / name
            path.unlink()
            if replacement is not None:
                path.write_bytes(replacement)
            with self.subTest(name=name), self.assertRaises((ValueError, OSError)):
                self.package.build(self.root, self.target)
            self.assertEqual(self.target.read_bytes(), b'previous')
            shutil.copyfile(ROOT / name, path)

    def test_cli_defaults_and_unpacked_preflight(self):
        def run(script, *args):
            return subprocess.run([sys.executable, '-B', '-S', '-X', 'utf8', script, *args],
                                  capture_output=True, cwd=self.root.parent, encoding='utf-8',
                                  check=True, timeout=20)
        cli = run(self.root / 'tools/package_v1.py')
        self.assertIn(hashlib.sha256(self.target.read_bytes()).hexdigest(), cli.stdout)
        with zipfile.ZipFile(self.target) as archive:
            archive.extractall(self.root.parent)
        unpacked = self.root.parent / PREFIX
        report = json.loads(run(unpacked / 'tools/check_local.py', '--json').stdout)
        self.assertTrue(report['ok'])
        self.assertTrue(report['checks']['plugins']['ok'])
        self.assertFalse((unpacked / '.runtime').exists())
