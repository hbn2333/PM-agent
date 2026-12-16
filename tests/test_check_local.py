import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class LocalCheckTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / '工作台 副本'
        self.root.mkdir()
        for folder in ('scripts', 'agent_core', 'web', 'tools', 'plugins', 'examples'):
            shutil.copytree(ROOT / folder, self.root / folder,
                            ignore=shutil.ignore_patterns('__pycache__'))
        for file in [*ROOT.glob('*.py'), ROOT / 'templates.json', ROOT / 'start.cmd']:
            shutil.copyfile(file, self.root / file.name)

    def check(self, status=0):
        # No site packages or tools on PATH. Run from a different directory.
        cmd = [sys.executable, '-S', '-X', 'utf8', self.root / 'tools/check_local.py', '--json']
        result = subprocess.run(cmd, cwd=self.root.parent, encoding='utf-8', timeout=15,
                                capture_output=True, env={**os.environ, 'PATH':''})
        self.assertEqual(result.returncode, status, result.stderr + result.stdout)
        report = json.loads(result.stdout)
        self.assertEqual(report['ok'], status == 0)
        self.assertEqual(Path(report['root']), self.root.resolve())
        return report['checks']

    def test_core_without_scientific_packages_or_external_tools(self):
        checks = self.check()
        for key in ('python', 'sqlite', 'server', 'web'):
            self.assertTrue(checks[key]['ok'] and checks[key]['required'])
        for key in ('numpy', 'scipy', 'g++', 'rbc-mpi', 'codex', 'node'):
            self.assertFalse(checks[key]['ok'] or checks[key]['required'])
        self.assertFalse((self.root / '.runtime').exists())
        self.assertFalse(list(self.root.rglob('*.pyc')))

    def test_missing_page_dependency_or_invalid_template_fails_core(self):
        (self.root / 'web/app.js').unlink()
        (self.root / 'web/vendor/katex.min.js').unlink()
        (self.root / 'templates.json').write_text('{', encoding='utf-8')
        checks = self.check(1)
        self.assertIn('app.js', checks['web']['detail'])
        self.assertIn('katex.min.js', checks['web']['detail'])
        self.assertFalse(checks['templates']['ok'])
        self.assertFalse((self.root / '.runtime').exists())

    def test_optional_comsol_component_and_modified_plugin_do_not_block_startup(self):
        (self.root / 'scripts/PmConjugate.java').unlink()
        (self.root / 'plugins/foam-pressure/run.py').write_text('raise SystemExit(99)')
        checks = self.check()
        self.assertFalse(checks['comsol-cht']['ok'])
        self.assertIn('PmConjugate.java', checks['comsol-cht']['detail'])
        self.assertFalse(checks['plugins']['ok'])
        self.assertIn('foam-pressure', checks['plugins']['detail'])

    def test_no_opening_project_database_starting_processes_or_network(self):
        guard = '''
import runpy, sys
def audit(event, args):
    if event in ('socket.connect', 'socket.bind', 'subprocess.Popen', 'os.system'):
        raise SystemExit(90)
    if event == 'sqlite3.connect' and args[0] != ':memory:':
        raise SystemExit(91)
    if event == 'open' and 'workbench.sqlite' in str(args[0]):
        raise SystemExit(92)
sys.addaudithook(audit)
runpy.run_path('tools/check_local.py', run_name='__main__')
'''
        result = subprocess.run([sys.executable, '-B', '-X', 'utf8', '-c', guard],
                                cwd=self.root, encoding='utf-8', capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        for name in ('COMSOL', 'Codex', 'g++', '许可证', 'workbench.sqlite'):
            self.assertIn(name, result.stdout)
