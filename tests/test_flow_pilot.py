import tempfile
import unittest
from pathlib import Path

from scripts import flow_pilot as pilot
from scripts.debug_flow import config, predicted_loss


def sample(height, mode, windows):
    cfg=config(height)
    loss=predicted_loss(cfg) if mode=='original' else 0.
    return dict(height=height,mode=mode,windows=windows,interval=cfg['interval'],
                steps=cfg['interval']*windows,first_loss=loss,predicted_loss=loss,
                mass_loss=loss,density_error=max(loss,4e-6 if height==12 else 1e-8),
                error=.004 * (12/height)**2, drift=.001 if windows<6 else 1e-8,
                accepted=not loss and height>=24 and windows>=6)


class PilotTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)
        self.updates=[]

    def pilot(self, solve=sample, stop=None, **overrides):
        return pilot.run(dict(pilot.DEFAULTS, **overrides), output=self.path, solve=solve,
                         progress=self.updates.append, stopped=stop)

    def test_observe_then_change_only_one_control(self):
        r=self.pilot(height=12,mode='original',windows=4,budget=6,confirm=True)
        self.assertEqual(r['status'],'pilot_met')
        fields=lambda c:(c['height'],c['mode'],c['windows'])
        self.assertEqual(list(map(fields,r['cases'])),[
            (12,'original',4),(12,'sync',4),(12,'sync',6),(24,'sync',6),(48,'sync',6)])
        self.assertEqual(r['verified_heights'],[24,48])
        self.assertEqual(len(r['table']['rows']),5)
        self.assertTrue((self.path / r['run_id'] / 'summary.json').is_file())
        self.assertIn('首步',r['decisions'][0]['reason'])

    def test_sufficient_case_stops_immediately(self):
        r=self.pilot(height=24,mode='sync',windows=6,confirm=False)
        self.assertEqual(r['status'],'pilot_met')
        self.assertEqual(len(r['cases']),1)
        self.assertEqual(r['verified_heights'],[24])

    def test_bounded_and_restricted_interventions(self):
        for overrides in [dict(budget=1),dict(allow_sync=False),dict(max_height=12,windows=6)]:
            r=self.pilot(height=12,mode='original',**overrides)
            self.assertEqual(r['status'],'pilot_limited')
            self.assertLessEqual(len(r['cases']),2)
            self.assertTrue(r['proposed'])
        r=self.pilot(height=48,mode='sync',windows=6,max_height=48,confirm=True)
        self.assertEqual(r['status'],'pilot_limited')
        self.assertEqual(r['verified_heights'],[48])
        self.assertEqual(len(r['cases']),1)

    def test_no_inference_from_an_unexpected_loss(self):
        for key,value in [('first_loss',.002),('mass_loss',.001)]:
            def unknown(*args):
                return dict(sample(*args),**{key:value})
            r=self.pilot(unknown,height=24,mode='sync',windows=6)
            self.assertEqual(r['status'],'pilot_review')
            self.assertEqual(len(r['cases']),1)
            self.assertFalse(r['verified_heights'])

    def test_cannot_skip_failed_intermediate_grid(self):
        def mixed(*args):
            c=sample(*args)
            if c['height']==12:
                c.update(density_error=1e-8,accepted=True)
            if c['height']==24:
                c.update(density_error=.001,accepted=False)
            return c
        r=self.pilot(mixed,height=12,mode='sync',windows=6,confirm=True)
        self.assertEqual(r['status'],'pilot_review')
        self.assertEqual(r['verified_heights'],[12])
        self.assertEqual(len(r['cases']),2)

    def test_cancel_and_unreliable_cases_preserve_prior_evidence(self):
        calls=[]
        def one(*args):
            calls.append(args)
            return sample(*args)
        r=self.pilot(one,stop=lambda:bool(calls),height=12,mode='original')
        self.assertEqual(r['status'],'stopped')
        self.assertEqual(len(r['cases']),1)
        for bad in [dict(error=float('nan')),dict(interval=1),dict(height=48),dict(drift=-1)]:
            def broken(*args):
                if args[1]=='sync':
                    return dict(sample(*args),**bad)
                return sample(*args)
            r=self.pilot(broken,height=12,mode='original')
            self.assertEqual(r['status'],'pilot_failed')
            self.assertEqual(len(r['cases']),1)
            self.assertFalse(r['ok'])

    def test_rejects_unsupported_settings_before_execution(self):
        for changes in [dict(height=16),dict(mode='shell'),dict(windows=3),
                        dict(confirm=1),dict(budget=True),dict(budget=7),
                        dict(height=24,max_height=12),dict(command='noop')]:
            with self.subTest(changes),self.assertRaises(ValueError):
                self.pilot(**changes)
        self.assertFalse(list(self.path.iterdir()))
