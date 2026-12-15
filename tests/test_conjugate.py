"""A held-out source pattern is never used to fit the inlet-referenced thermal boundary."""
import copy
import json
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from scripts import conjugate
from agent_core import coupled
from lab import Lab
from workbench import Store


def data():
    return dict(side=.1,face=.001,depth=.01,flow=.0001,power=2000.,probe_power=200.,
                inlet=25.,k_cu=390.,cv_cu=3450000.,cv_f=4180000.,old_h=20000.,
                mu=.002,pulse=.5,fraction=.5,ratios=[.08,.1],permeability=[7e-8,5.8e-8],
                k=[4.68,8.13],cv=[4154600.,4139900.])


def sample(p,n,arm,f):
    dp=p['mu']*p['flow']/p['depth']/p['permeability'][arm]
    outlet=p['inlet']+p['probe_power']/p['flow']/p['cv_f']
    mean=p['inlet']+4-arm*.5
    peak=mean+(1 if f==1 else 10-2*arm)
    return [n,arm,f,peak,mean,outlet,dp,p['flow'],p['probe_power']]


def lines(p):
    seq=[sample(p,n,a,f) for n in conjugate.GRIDS for a in (0,1) for f in (1.,.5)]
    return ['PMCHT '+' '.join(map(str,row)) for row in seq]+['PMCHT_END']


def parent():
    p=data()
    thermal=dict(spec=dict(flow=6,load=2,inlet=25,max_temp=65),trial=dict(
        plan=dict(conditions=dict(p,thickness=p['depth'])),
        result=dict(media=[dict(ratio=r,k_w_mk=p['k'][i],cv=p['cv'][i]) for i,r in enumerate(p['ratios'])],
                    sensitivity=[dict(max_c=t) for t in (101,45)])))
    comparison=dict(hydraulics=dict(mu=2,area=20),comparison=dict(arms=[
        dict(cell=dict(ratio=r,axis='y'),grids=[dict(k_m2=p['permeability'][i])])
        for i,r in enumerate(p['ratios'])]))
    return thermal,comparison


class ConjugateTests(TestCase):
    def test_plan_preserves_geometry_and_names_mismatch(self):
        trial,comparison=parent()
        c=trial['trial']['plan']['conditions']
        c['h']=c.pop('old_h')
        c['k_s']=c.pop('k_cu')
        c['cv_s']=c.pop('cv_cu')
        plan=coupled.plan(trial,comparison)
        self.assertEqual(plan['inputs'],data())
        self.assertIn('20',plan['scope'])
        self.assertIn('10',plan['scope'])
        self.assertIn('集中',plan['criterion'])
        self.assertEqual(plan['priority'],'boundary')
        trial['trial']['result']['sensitivity']=[dict(max_c=t) for t in (42,45)]
        self.assertNotEqual(coupled.plan(trial,comparison)['priority'],'boundary')

    def test_bad_inputs_and_direct_lab_launch_are_blocked(self):
        p=data()
        self.assertEqual(conjugate.validate(p),p)
        for ch in [dict(inlet=True),dict(permeability=[0.,1.]),dict(flow=-.0001),
                   dict(k=[float('nan'),.3]),dict(cv=[{},1]),dict(fraction=.25),
                   dict(java='x'),dict(probe_power=3000),dict(ratios=[.1,.08])]:
            with self.assertRaises(ValueError):
                conjugate.validate(dict(p,**ch))
        with tempfile.TemporaryDirectory() as tmp:
            lab=Lab(Store(Path(tmp)/'local.db'))
            with self.assertRaisesRegex(ValueError,'研究'):
                lab.start(dict(id='a'*32,revision=1,plugin='copper-cht',inputs=p))

    def test_energy_mass_pressure_and_output_order(self):
        p=data()
        seq=lines(p)
        self.assertEqual(len(conjugate.parse(p,'\n'.join(seq))),8)
        for changes in [seq[:-1],seq[1:],seq[:1]+seq,seq[::-1]]:
            with self.assertRaises(ValueError):
                conjugate.parse(p,'\n'.join(changes))
        for index in (1,2,3,4,5,6,7,8,9):
            tokens=seq[0].split()
            tokens[index]='0' if index!=2 else '1'
            with self.assertRaises(ValueError,msg=index):
                conjugate.parse(p,'\n'.join([' '.join(tokens)]+seq[1:]))

    def test_fit_isolated_from_validation_and_not_confused_with_old_h(self):
        p=data()
        rows=conjugate.parse(p,'\n'.join(lines(p)))
        fit=coupled.calibrate(p,rows)
        self.assertAlmostEqual(fit[0]['h'],5000)
        self.assertAlmostEqual(fit[0]['spot_c'],165)
        updated=copy.deepcopy(rows)
        updated[-3]['peak_c']+=3
        other=coupled.calibrate(p,updated)
        self.assertEqual(other[0]['h'],fit[0]['h'])
        self.assertEqual(other[0]['predicted_c'],fit[0]['predicted_c'])
        self.assertNotEqual(other[0]['error_pct'],fit[0]['error_pct'])
        self.assertAlmostEqual(other[0]['error_pct'],100*(other[0]['predicted_c']-195)/170)

    def test_stationary_comsol_data_do_not_create_pulse_claim(self):
        p=data()
        rows=conjugate.parse(p,'\n'.join(lines(p)))
        diff=coupled.delta(p,rows,conjugate.GRIDS[-1])
        self.assertIsNone(diff['pulse'])
        self.assertAlmostEqual(diff['uniform'],5)
        self.assertAlmostEqual(diff['spot'],25)

    def test_probe_snapshot_uses_unscaled_values_and_requires_original_digest(self):
        from agent_core.evidence import digest
        p=data()
        raw=dict(samples=conjugate.parse(p,'\n'.join(lines(p))),
                 history=[dict(n=n,arm=a,peak_c=t+25,t_s=t,stored_j=90)
                          for n in conjugate.GRIDS for a in (0,1) for t in (0,.5)],
                 pulses=[dict(n=n,arm=a,pulse_c=31-a) for n in conjugate.GRIDS for a in (0,1)])
        pin=digest(raw)
        table=coupled.probe(p,raw,pin)
        self.assertEqual((table[0]['steady'],table[1]['pulse']),(39,30))
        self.assertEqual(table[0]['curve'],[[0,25],[.5,25.5]])
        self.assertEqual(table[0]['stored_pct'],90.)
        raw['pulses'][2]['pulse_c']+=1
        self.assertIsNone(coupled.probe(p,raw,pin))

    def test_pulse_backcheck_uses_temperature_rise_and_actual_probe_power(self):
        probe=[dict(pulse=30),dict(pulse=29)]
        fits=[dict(predicted_pulse_c=35),dict(predicted_pulse_c=33)]
        check=coupled.pulse_check(data(),probe,fits)
        self.assertAlmostEqual(check['errors'][0],-80)
        self.assertAlmostEqual(check['errors'][1],-80)
        self.assertEqual(check['predicted'],[26.,25.8])
        self.assertFalse(check['within'])
        self.assertTrue(coupled.pulse_check(data(),probe,[dict(predicted_pulse_c=75),
                                                            dict(predicted_pulse_c=65)])['within'])

    def test_transient_needs_both_grids_and_energy_closure(self):
        p=data()
        seq=[f'PMPEAK {n} {a} 0.5 {31-a} 90 10' for n in conjugate.GRIDS for a in (0,1)]
        valid='\n'.join(seq)
        self.assertEqual(len(conjugate.pulses(p,valid)),4)
        for corrupt in [valid.replace('90 10','90 9'),valid.replace('0.5','1.0'),
                        valid.replace('90 10','101 -1'),'\n'.join(seq[1:])]:
            with self.assertRaises(ValueError):
                conjugate.pulses(p,corrupt)

    def test_history_checks_samples_and_reintegrates_outlet_enthalpy(self):
        p=data()
        summary=[]
        lines=[]
        for n in conjugate.GRIDS:
            for arm in (0,1):
                summary.append(dict(n=n,arm=arm,pulse_c=31.,stored_j=90.,released_j=10.))
                for i in range(65):
                    x=i/64
                    lines.append(f'PMTRACE {n} {arm} {i} {x/2} {25+6*x} {100*x-10*x*x} {40*x}')
        self.assertEqual(len(conjugate.history(p,summary,'\n'.join(lines))),260)
        for bad in [lines[1:],lines[:-1]+[lines[-1].replace('31.0','31.2')],
                    lines[:-1]+[lines[-1].replace('40.0','70.0')]]:
            with self.assertRaises(ValueError):
                conjugate.history(p,summary,'\n'.join(bad))
