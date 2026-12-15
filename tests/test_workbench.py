import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class LocalTests(unittest.TestCase):
    def setUp(self):
        from workbench import Store
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / 'work.db'
        self.store = Store(self.db)
        self.spec = dict(kind='storage', periods=[dict(hours=3, supply=120, demand=80),
                          dict(hours=2, supply=40, demand=80)], efficiency=.8, evidence='none')

    def create(self):
        return self.store.save(dict(name='系统方案', spec=self.spec, source='估计'))

    def test_durable_and_stale_review(self):
        from workbench import Store, Conflict
        item = self.create()
        key = item['id']
        self.assertEqual(Store(self.db).get(key)['result']['status'], 'insufficient')
        self.store.review(key, 1, '核对实际温区')
        with self.assertRaises(Conflict):
            self.store.save(dict(id=key, revision=0, name='测试', spec=self.spec))
        self.spec['periods'][1]['supply'] = 80
        revised = self.store.save(dict(id=key, revision=1, name='测试', spec=self.spec))
        self.assertEqual(revised['revision'], 2)
        self.assertEqual(revised['history'][0]['review'], '核对实际温区')
        self.assertFalse(revised['review'])
        with self.assertRaises(Conflict):
            self.store.review(key, 1, '已过期')

    def test_invalid_data_never_saved(self):
        self.spec['periods'][0]['hours'] = -2
        with self.assertRaises(ValueError):
            self.create()
        self.assertEqual(self.store.list(), [])

    def test_no_arbitrary_binary(self):
        from workbench import registry, run_check
        with self.assertRaises(ValueError):
            run_check('..\\cmd.exe')
        self.assertIn('COMSOL', {t['category'] for t in registry()})

    def test_require_explicit_revision_and_valid_id(self):
        item = self.create()
        with self.assertRaises(ValueError):
            self.store.save({**item, 'revision': None})
        with self.assertRaises(ValueError):
            self.store.review(' '+item['id'], 1, '审查')

    def test_unknown_fields_rejected(self):
        self.spec['periods'][0]['private_note'] = 'no'
        with self.assertRaises(ValueError):
            self.create()

    def test_require_data_source(self):
        with self.assertRaisesRegex(ValueError, '来源'):
            self.store.save(dict(name='未核验来源',spec=dict(kind='cooling',load=2,
                 inlet=25,max_temp=65,flow=10,pump=50,other=32,evidence='layers',
                 candidates=[dict(name='现有',resistance=.01,drop=10)])))

    def test_version_scoped_dialog(self):
        item = self.create()
        with patch('codex_bridge.ask', return_value={'thread_id':'t1','text':'建议'}) as ask:
            self.store.consult(item['id'],1,'问题')
            self.assertIsNone(ask.call_args.args[2])
            self.store.consult(item['id'],1,'第二次')
            self.assertEqual(ask.call_args.args[2],'t1')
            item['spec']['efficiency'] = .7
            item['thread_id'] = 'injected'
            self.store.save(item)
            self.store.consult(item['id'],2,'新版本')
            self.assertIsNone(ask.call_args.args[2])
            self.assertNotIn('thread_id',json.dumps(self.store.get(item['id'])))

    def test_slab_output_needs_completion(self):
        from scripts.verify_comsol import passed
        self.assertFalse(passed(self.db.parent, 0))
        (self.db.parent / 'result.mph').write_bytes(b'bad output')
        self.assertFalse(passed(self.db.parent, 0))
        (self.db.parent / 'result.mph.status').write_text('0\nDone')
        self.assertFalse(passed(self.db.parent, 1))

    def test_loopback_only(self):
        from server import trusted
        host = '127.0.0.1:8765'
        self.assertTrue(trusted(host, 'http://'+host, 8765))
        self.assertFalse(trusted(host, 'http://example.com', 8765))
        self.assertFalse(trusted('evil.example:8765', None, 8765))

    def test_aborted_browser_connection_does_not_retry_response(self):
        from server import Web
        handler=object.__new__(Web)
        with patch.object(handler,'handle_api',side_effect=ConnectionAbortedError), \
                patch.object(handler,'reply') as reply, patch('server.traceback.print_exc'):
            handler.do_POST()
            reply.assert_not_called()
