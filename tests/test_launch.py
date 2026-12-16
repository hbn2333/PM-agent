import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import launch
import server


class LaunchTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.db = self.root / 'workbench.sqlite'
        self.current = server.runtime_info(self.db)
        self.old = dict(self.current, backend='previous', ticket='a' * 32)

    def test_backend_snapshot_tracks_python_and_workspace_not_static_assets(self):
        file = self.root / 'server.py'
        file.write_text('v1')
        first = server.backend_id(self.root)
        (self.root / 'app.js').write_text('new')
        self.assertEqual(first, server.backend_id(self.root))
        file.write_text('v2')
        self.assertNotEqual(first, server.backend_id(self.root))
        self.assertNotEqual(self.current['workspace'], server.runtime_info(self.root/'other.db')['workspace'])

    def test_only_identical_workspace_and_build_open_directly(self):
        with patch.object(launch, 'probe', return_value=self.current), \
                patch.object(launch.webbrowser, 'open') as opened, patch.object(launch, 'serve') as serve:
            launch.start(self.db)
            opened.assert_called_once_with(launch.URL)
            serve.assert_not_called()
        for peer in [dict(self.current, workspace='other'), dict(self.old, ticket='../unsafe'),
                     dict(self.old, busy='正在咨询'), {'app': 'PM-Agent'}]:
            with self.subTest(peer=peer), patch.object(launch, 'probe', return_value=peer), \
                    patch.object(launch.webbrowser, 'open') as opened, patch.object(launch, 'serve') as serve:
                with self.assertRaises(RuntimeError):
                    launch.start(self.db)
                opened.assert_not_called()
                serve.assert_not_called()

    def test_existing_legacy_page_never_counts_as_ready(self):
        with patch.object(launch, '_get', side_effect=[(404,b'{}'),(200,b'<title>PM-Agent 3.1')]):
            with self.assertRaisesRegex(RuntimeError, '8765'):
                launch.probe()
        with patch.object(launch, '_get', side_effect=TimeoutError):
            with self.assertRaises(RuntimeError):
                launch.probe()

    def test_update_waits_for_port_release_and_cleans_request(self):
        def probe():
            yield self.old
            self.assertTrue(launch.signal_path(self.db, self.old).is_file())
            yield None
        with patch.object(launch, 'probe', side_effect=probe()), patch.object(launch,'serve') as serve, \
                patch.object(launch.webbrowser,'open') as opened:
            launch.start(self.db)
            serve.assert_called_once()
            opened.assert_not_called()
        self.assertFalse(launch.signal_path(self.db, self.old).exists())

    def test_busy_update_keeps_owning_server(self):
        with patch.object(launch, 'probe', side_effect=[self.old,dict(self.old,busy='实验正在运行')]), \
                patch.object(launch,'serve') as serve, patch.object(launch.webbrowser,'open') as opened:
            with self.assertRaisesRegex(RuntimeError, '实验正在运行'):
                launch.start(self.db)
            serve.assert_not_called()
            opened.assert_not_called()
        self.assertFalse(launch.signal_path(self.db, self.old).exists())

    def test_real_port_handover_preserves_records_and_only_opens_updated_service(self):
        ready = threading.Event()
        result = {}
        def old_server(host):
            result['host'] = host
            host.runtime['backend'] = 'older'
            result['before'] = host.store.list()
            launch.run_workbench(host)

        def replacement(**kwargs):
            def verify(host):
                result['after'] = host.store.list()
                result['updated'] = host.runtime['backend']
            server.serve(**dict(kwargs, run=verify))

        with patch.object(launch.webbrowser, 'open', side_effect=lambda url: ready.set()) as opened:
            owner = threading.Thread(target=server.serve, args=(0, self.db), kwargs={'run':old_server}, daemon=True)
            owner.start()
            self.assertTrue(ready.wait(5))
            host = result['host']
            try:
                with patch.object(launch, 'PORT', host.server_port), patch.object(launch,'serve',side_effect=replacement):
                    self.assertEqual(launch.probe()['backend'], 'older')
                    with host.lab.gate:
                        with self.assertRaisesRegex(RuntimeError, '实验正在运行'):
                            launch.start(self.db)
                        self.assertFalse(host.release_if_idle())
                    self.assertTrue(owner.is_alive())
                    launch.start(self.db)
                    self.assertEqual(result['before'],result['after'])
                    self.assertEqual(result['updated'],self.current['backend'])
                    opened.assert_called_once()
            finally:
                if owner.is_alive():
                    launch.signal_path(self.db, host.runtime).touch()
                owner.join(5)
            self.assertFalse(owner.is_alive())
