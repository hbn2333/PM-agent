import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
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

    def test_lifecycle_is_project_wide_and_independent_of_result_and_version(self):
        from workbench import Store
        item = self.create()
        key = item['id']
        self.assertEqual(item['lifecycle'], 'active')
        with patch('codex_bridge.ask',return_value={'text':'建议','thread_id':'t1'}):
            self.store.consult(key,1,'分析')
        self.store.review(key,1,'已复核')
        previous = self.store.get(key)
        self.store.lifecycle(key,1,'complete','active')
        self.assertEqual(self.store.get(key),dict(previous,lifecycle='completed'))
        self.assertEqual(self.store.list()[0]['status'], 'insufficient')
        latest = self.store.save(dict(item, name='调整后的方案'))
        self.assertEqual(latest['lifecycle'],'completed')
        self.store.lifecycle(key,2,'delete','completed')
        reopened = Store(self.db)
        self.assertEqual(reopened.list(),[])
        trash = reopened.list(trash=True)
        self.assertEqual([(p['id'],p['revision'],p['lifecycle']) for p in trash],[(key,2,'deleted')])
        self.assertIsInstance(datetime.fromisoformat(trash[0]['deleted_at']),datetime)
        history = reopened.get(key,1)
        self.assertEqual(history['lifecycle'],'deleted')
        self.assertEqual(history['review'],'已复核')
        self.assertEqual(history['messages'],previous['messages'])
        self.assertEqual(reopened.lifecycle(key,2,'restore','deleted')['lifecycle'],'completed')
        self.assertEqual(reopened.get(key),latest)
        reopened.lifecycle(key,2,'reopen','completed')
        self.assertEqual(reopened.get(key),dict(latest,lifecycle='active'))
        self.assertEqual(reopened.list(trash=True),[])

    def test_lifecycle_checks_stale_and_incompatible_transitions_and_rejects_deleted_writes(self):
        from workbench import Conflict
        old = self.create()
        item = self.store.save(old)
        key = old['id']
        for rev, action, expected in [(1,'delete','active'), (True,'complete','active'),
                                      (2,'delete','completed'), (2,'restore','active'),
                                      (2,'reopen','active'), (2,'erase','active'), (2,None,'active')]:
            with self.subTest(action=action,expected=expected), self.assertRaises(ValueError):
                self.store.lifecycle(key,rev,action,expected)
        self.assertEqual(self.store.get(key),item)
        self.store.lifecycle(key,2,'delete','active')
        with self.assertRaises(Conflict):
            self.store.lifecycle(key,2,'complete','active')
        with self.assertRaises(Conflict):
            self.store.save(item)
        with self.assertRaises(Conflict):
            self.store.review(key,2,'不应保存')
        with patch('codex_bridge.ask') as ask, self.assertRaises(Conflict):
            self.store.consult(key,2,'不应发送')
        ask.assert_not_called()
        self.assertEqual(self.store.lifecycle(key,2,'restore','deleted')['lifecycle'],'active')
        self.assertEqual(self.store.get(key),item)

    def test_only_successful_delete_cancels_the_target_and_preserves_existing_answers(self):
        from workbench import Conflict, Store
        key, other = self.create()['id'], self.create()['id']
        with patch('codex_bridge.ask',return_value={'text':'保留这条','thread_id':'saved'}):
            history = self.store.consult(key,1,'第一轮')['messages']

        def answer(*args, cancel, on_status):
            self.store.lifecycle(other,1,'delete','active')
            self.store.lifecycle(key,1,'complete','active')
            with self.assertRaises(Conflict):
                self.store.lifecycle(key,1,'delete','active')
            self.assertFalse(cancel.is_set())
            Store(self.db).lifecycle(key,1,'delete','completed')
            self.assertTrue(cancel.is_set())
            raise RuntimeError('已停止的连接')

        with patch('codex_bridge.ask',side_effect=answer):
            self.assertEqual(self.store.consult(key,1,'第二轮'), {'cancelled': True})
        self.assertEqual(self.store.list(), [])
        self.store.lifecycle(key,1,'restore','deleted')
        self.assertEqual(self.store.get(key)['messages'],history)
        self.assertEqual(self.store.get(key)['lifecycle'],'completed')

    def test_delete_frees_session_immediately_and_late_answer_cannot_replace_new_request(self):
        from workbench import Conflict, CONSULTING
        key, other = self.create()['id'], self.create()['id']
        started, release = threading.Event(), threading.Event()

        def answer(question, context, thread, *, cancel, on_status):
            if question == '正在生成':
                on_status(dict(phase='reconnecting',attempt=2,max_attempts=3,detail='连接超时'))
                started.set()
                self.assertTrue(release.wait(5))
                self.assertTrue(cancel.is_set())
                on_status(dict(phase='answering',attempt=3,max_attempts=3,detail='迟到的状态'))
                return {'text':'不可写入','thread_id':'late'}
            if question == '新问题':
                current = dict(phase='connecting',attempt=1,max_attempts=3,detail='正在连接')
                on_status(current)
                release.set()
                self.assertEqual(old.result(timeout=3), {'cancelled':True})
                self.assertTrue(CONSULTING.locked())
                self.assertEqual(self.store.ask_status(key,1),current)
                with self.assertRaises(Conflict):
                    self.store.consult(other,1,'并发问题')
            return {'text':'新答案','thread_id':'fresh'}

        with patch('codex_bridge.ask',side_effect=answer), ThreadPoolExecutor(1) as pool:
            old = pool.submit(self.store.consult,key,1,'正在生成')
            try:
                self.assertTrue(started.wait(3))
                self.assertEqual(self.store.ask_status(key,1)['phase'],'reconnecting')
                self.store.lifecycle(key,1,'delete','active')
                self.assertEqual(self.store.ask_status(key,1),{'phase':'idle'})
                self.assertFalse(CONSULTING.locked())
                self.store.consult(other,1,'另一个项目')
                self.store.lifecycle(key,1,'restore','deleted')
                self.store.consult(key,1,'新问题')
            finally:
                release.set()
        self.assertFalse(CONSULTING.locked())
        self.assertEqual(self.store.get(key)['messages'],[dict(question='新问题',answer='新答案')])
        self.assertEqual(self.store.get(other)['messages'],[dict(question='另一个项目',answer='新答案')])

    def test_running_experiment_prevents_deletion_without_cancelling_the_consultation(self):
        from workbench import Conflict
        from lab import Lab
        from agent_core.orchestrator import Research
        Research(Lab(self.store))
        key,other = self.create()['id'],self.create()['id']
        with self.store.connect() as db:
            db.execute("INSERT INTO experiments VALUES('test',?,1,'',NULL,'running','{}','{}','{}')",(key,))
        def answer(*args, cancel, on_status):
            with self.assertRaisesRegex(Conflict,'实验正在运行'):
                self.store.lifecycle(key,1,'delete','active')
            self.store.lifecycle(other,1,'delete','active')
            self.assertFalse(cancel.is_set())
            return {'text':'答复','thread_id':'t'}
        with patch('codex_bridge.ask',side_effect=answer):
            self.assertEqual(self.store.consult(key,1,'问题')['messages'][0]['answer'],'答复')
        with self.store.connect() as db:
            db.execute("UPDATE experiments SET state='finished' WHERE project=?",(key,))
            db.execute("INSERT INTO studies VALUES('s',?,1,1,'',?)",(key,json.dumps({'status':'running'})))
        with self.assertRaises(Conflict):
            self.store.lifecycle(key,1,'delete','active')
        with self.store.connect() as db:
            db.execute("UPDATE studies SET state=? WHERE project=?",(json.dumps({'status':'tested'}),key))
        self.store.lifecycle(key,1,'delete','active')
        self.assertEqual(len(self.store.list(trash=True)),2)

    def request(self, path, data=None):
        from email.message import Message
        from io import BytesIO
        from types import SimpleNamespace
        from server import Web
        h = object.__new__(Web)
        h.server = SimpleNamespace(server_port=8765,store=self.store)
        h.path = '/api/'+path
        h.command = 'GET' if data is None else 'POST'
        h.headers = Message()
        h.headers['Host'] = '127.0.0.1:8765'
        body = json.dumps(data).encode()
        h.headers['Content-Type'] = 'application/json'
        h.headers['Content-Length'] = str(len(body))
        h.rfile = BytesIO(body)
        with patch.object(h,'reply') as reply:
            h.do_GET()
            return reply.call_args.args

    def test_http_ask_status_is_private_transient_and_scoped_to_current_revision(self):
        key, other = self.create()['id'], self.create()['id']
        url = f'ask-status?id={key}&revision=1'
        idle = (200, {'phase':'idle'})

        def answer(*args, cancel, on_status):
            for phase in ('connecting','reconnecting','answering'):
                status = dict(phase=phase, attempt=2, max_attempts=3, detail='检查连接')
                on_status(dict(status, thread_id='private', error='raw error'))
                self.assertEqual(self.request(url), (200, status))
                self.assertEqual(self.request(f'ask-status?id={other}&revision=1'), idle)
                self.assertEqual(self.request(f'ask-status?id={key}&revision=2'), idle)
            return {'text':'完成','thread_id':'t'}

        with patch('codex_bridge.ask', side_effect=answer) as ask:
            self.assertEqual(self.request(url),idle)
            self.assertEqual(self.request('ask',dict(id=key,revision=1,question='咨询'))[0],200)
            ask.assert_called_once()
        self.assertEqual(self.request(url),idle)
        self.assertEqual(self.request('ask-status?id='+key)[0],400)

    def test_http_ask_status_clears_on_error_and_only_connection_failure_signals_offline(self):
        from codex_bridge import ConnectionFailure
        key = self.create()['id']
        for kind, expected in [(ConnectionFailure, {'error':'连接超时','connection':True}),
                               (RuntimeError, {'error':'额外操作已拒绝'})]:
            with self.subTest(kind=kind), patch('codex_bridge.ask', side_effect=kind(expected['error'])):
                answer = self.request('ask',dict(id=key,revision=1,question='咨询'))
                self.assertEqual(answer,(502,expected))
                self.assertEqual(self.request(f'ask-status?id={key}&revision=1'), (200,{'phase':'idle'}))
                self.assertEqual(self.store.get(key)['messages'],[])

    def test_http_lifecycle_and_empty_workspace_restart(self):
        from server import serve
        key = self.create()['id']
        request = self.request
        payload = dict(id=key,revision=1,action='delete',expected='active')
        self.assertEqual(request('lifecycle',payload),(200,dict(id=key,lifecycle='deleted')))
        self.assertEqual(request('lifecycle',payload)[0],409)
        self.assertEqual(request('list'),(200,[]))
        self.assertEqual(request('trash')[1][0]['id'],key)
        self.assertEqual(request('project?id='+key)[1]['lifecycle'],'deleted')
        with patch('server.WorkbenchServer'),patch('builtins.print'):
            serve(path=self.db)
        self.assertEqual(self.store.list(),[])
        self.assertEqual(request('lifecycle',dict(payload,action='restore',expected='deleted'))[0],200)
        self.assertEqual([p['id'] for p in self.store.list()],[key])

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

    def test_offline_markdown_assets_are_served_but_vendor_directory_is_not_public(self):
        from types import SimpleNamespace
        from server import Web
        handler = object.__new__(Web)
        handler.headers = {'Host':'127.0.0.1:8765'}
        handler.server = SimpleNamespace(server_port=8765, store=self.store)
        handler.command = 'GET'
        handler.reply = lambda *args: args
        for path in ('/markdown.js','/markdown.css','/vendor/katex.min.js','/vendor/markdown-it.min.js'):
            handler.path = path
            status, body, mime = handler.handle_api()
            self.assertEqual(status,200)
            self.assertTrue(body)
            self.assertEqual(mime,'text/css' if path.endswith('css') else 'text/javascript')
        for path in ('/vendor/', '/vendor/../server.py', '/vendor/private.js'):
            handler.path = path
            with patch.object(handler,'reply') as reply:
                handler.handle_api()
                self.assertEqual(reply.call_args.args[0],404)

    def test_aborted_browser_connection_does_not_retry_response(self):
        from server import Web
        handler=object.__new__(Web)
        with patch.object(handler,'handle_api',side_effect=ConnectionAbortedError), \
                patch.object(handler,'reply') as reply, patch('server.traceback.print_exc'):
            handler.do_POST()
            reply.assert_not_called()
