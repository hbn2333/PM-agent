import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from plugin_host import Host


class PluginTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.host = Host(self.root / 'plugins', self.root / 'state')
        self.addon = self.root / 'plugins' / 'example'
        self.addon.mkdir(parents=True)
        self.data = dict(api=1, id='example', version='0.1.0', name='测试',
                         layer='micro', description='读取试验数值',
                         inputs=[dict(key='temp', label='温度', unit='K', min=0)],
                         outputs=[dict(key='result', label='输出', unit='K')])
        self.write()
        self.entry = self.addon / 'run.py'
        self.entry.write_text("""import sys,json
x=json.load(sys.stdin)['inputs']['temp']
print(json.dumps({'detail':'done','values':{'result':x}}))
""", encoding='utf-8')

    def write(self):
        (self.addon / 'plugin.json').write_text(json.dumps(self.data), encoding='utf-8')

    def test_local_install_and_revoke(self):
        self.assertFalse(self.host.lookup('example')['enabled'])
        with self.assertRaises(ValueError):
            self.host.execute('example', {'temp':42})
        self.host.enable('example')
        answer = self.host.execute('example', {'temp':42})
        self.assertEqual(answer['values']['result'],42)
        self.host.disable('example')
        self.assertFalse(self.host.lookup('example')['enabled'])

    def test_code_and_unit_changes_need_review(self):
        self.host.enable('example')
        old = self.entry.read_bytes()
        self.entry.write_bytes(old+b'\n')
        self.assertFalse(self.host.lookup('example')['enabled'])
        self.entry.write_bytes(old)
        self.data['inputs'][0]['unit']='C'
        self.write()
        self.assertFalse(self.host.lookup('example')['enabled'])

    def test_invalid_isolated_and_cannot_replace_builtin(self):
        self.data['layer']='other'
        self.write()
        plugins, errors = self.host.discover()
        self.assertTrue(errors)
        self.assertIn('lbm',plugins)
        self.assertNotIn('example',plugins)
        self.data.update(layer='meso',id='lbm')
        self.write()
        self.assertEqual(self.host.lookup('lbm')['mode'],'check')

    def test_schema_rejects_input_and_output_errors(self):
        self.host.enable('example')
        for bad in [{'temp':-1}, {'temp':True}, {'temp':float('inf')}, {}, {'path':'bad'}]:
            with self.assertRaises(ValueError):
                self.host.execute('example',bad)
        self.entry.write_text("print('{\"detail\":\"ok\",\"values\":{\"result\":NaN}}')",encoding='utf-8')
        self.host.enable('example')
        with self.assertRaises(ValueError):
            self.host.execute('example',{'temp':1})
        with self.assertRaises(ValueError):
            self.host.lookup('../example')

    def test_builtin_layers_and_physics(self):
        host = Host(state=self.root/'checks')
        plugins,errors = host.discover()
        self.assertFalse([e for e in errors if e['folder'] in ('axis-projection','series-layers')])
        self.assertEqual({p['layer'] for p in plugins.values()},{'micro','meso','component','system'})
        self.assertEqual({p['id'] for p in plugins.values() if p['mode']=='check'},
                         {'comsol','flow','lbm','mass','convection'})
        self.assertEqual(host.execute('axis-projection',dict(axial=30,transverse=10,angle=90))['values']['k_dir'],10)
        self.assertEqual(host.execute('axis-projection',dict(axial=30,transverse=10,angle=0))['values']['k_dir'],30)
        self.assertAlmostEqual(host.execute('axis-projection',dict(axial=30,transverse=10,angle=45))['values']['k_dir'],20)
        pair = host.execute('series-layers',dict(a=1,ka=5,b=2,kb=10,area=20,contact=.1))
        self.assertAlmostEqual(pair['values']['ab'],.3)
        self.assertEqual(pair['values']['ab'],pair['values']['ba'])

    def test_unicode_and_positive_ports(self):
        from plugin_host import validate
        self.data['name'] = chr(0xd800)
        self.write()
        self.assertTrue(self.host.discover()[1])
        with self.assertRaises(ValueError):
            validate(Host().lookup('axis-projection')['inputs'], dict(axial=0, transverse=2, angle=0))

    def test_catalog_does_not_execute_code(self):
        self.entry.write_text("raise RuntimeError()",encoding='utf-8')
        self.assertFalse(self.host.lookup('example')['enabled'])
        self.host.enable('example')
        with self.assertRaises(RuntimeError):
            self.host.execute('example',dict(temp=2))

    def test_temporary_lock_does_not_discard_success_or_repeat_plugin(self):
        self.host.enable('example')
        cleanup=tempfile.TemporaryDirectory.cleanup
        attempts=[]
        def release(folder):
            attempts.append(folder.name)
            if len(attempts)==1:
                raise PermissionError('temporary lock')
            return cleanup(folder)
        with patch.object(tempfile.TemporaryDirectory,'cleanup',release):
            result=self.host.execute('example',dict(temp=2))
        self.assertEqual(result['values']['result'],2)
        self.assertEqual(len(attempts),2)
        self.assertEqual(len(set(attempts)),1)

    def test_design_reference_is_limited_to_supported_quantities_and_units(self):
        for ref,unit in [('cooling.flow','kPa'),('cooling.source','1'),('other.pump','kPa')]:
            self.data['inputs'][0].update(fromDesign=ref,unit=unit)
            self.write()
            self.assertTrue(self.host.discover()[1])
        self.data['inputs'][0].update(fromDesign='cooling.flow',unit='L/min')
        self.write()
        self.assertFalse(self.host.discover()[1])
        self.data['outputs'][0].update(fromDesign='cooling.flow',unit='L/min')
        self.write()
        self.assertTrue(self.host.discover()[1])
