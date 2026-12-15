import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from lab import Lab
from workbench import Store
from plugin_host import catalog


class ComponentTests(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db=Store(Path(tmp.name)/'work.db')
        self.lab=Lab(self.db)
        self.templates=json.loads(Path('templates.json').read_text(encoding='utf-8'))

    def test_copper_is_bound_to_storage_and_cannot_override_design(self):
        own=self.db.save(self.templates[2])
        request=dict(plugin='copper-pcm',id=own['id'],revision=1,inputs={})
        r=self.lab.start(request)
        self.assertEqual(r['state'],'finished')
        self.assertEqual(r['result']['targets']['capacity_kwh'],80)
        self.assertEqual(r['result']['targets']['peak_kw'],50)
        self.assertEqual(self.db.get(own['id'])['result'],own['result'])
        other=self.db.save(self.templates[1])
        with self.assertRaises(ValueError):
            self.lab.start(request|{'id':other['id']})
        with self.assertRaises(ValueError):
            self.lab.start(request|{'inputs':{'capacity_kwh':10}})

    def test_new_plugins_are_versioned(self):
        for key in ('copper-pcm','copper-flow','robin-slab'):
            p=catalog()[key]
            self.assertTrue(p['enabled'])
            self.assertEqual(len(p['fingerprint']),64)
