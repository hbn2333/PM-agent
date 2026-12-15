"""Local execution times affect estimates only, never solver settings or physics."""
import json
from math import ceil, isfinite
import re


def _timing(trials,limit):
    if not isinstance(trials,list) or len(trials)!=3 or not all(isinstance(t,dict) for t in trials):
        return None
    seconds=[t.get('solver_seconds') for t in trials]
    steps=[t.get('steps') for t in trials]
    if (not all(type(t) in (int,float) and isfinite(t) and 0<t<=limit for t in seconds)
            or not all(type(n) is int and 200<=n<=12000 and n%100==0 for n in steps)):
        return None
    return dict(steps=steps,seconds=sum(seconds))


def estimate(trials):
    """With fixed lattice viscosity, scale diffusion time to whole monitor windows."""
    ratio=64/48
    steps=min(12000,100*ceil(max(t['steps'] for t in trials)*ratio**2/100))
    base=_timing(trials,60)
    seconds=round(base['seconds']*ratio**3*3*steps/sum(base['steps']),1) if base else None
    return dict(size=64,drives=3,max_steps=12000,estimated_steps=steps,
                estimated_seconds=seconds,timeout_seconds=720,cell_updates=64**3*steps*3)


def calibrate(cost,run,trials):
    observed=_timing(trials,240)
    if not observed or not re.fullmatch('[0-9a-f]{32}',run):
        return cost
    per_step=observed['seconds']/sum(observed['steps'])
    return dict(cost,basis_run=run,estimated_seconds=round(per_step*cost['estimated_steps']*3,1))


def forecast(lab,s,cost):
    """Reuse a measured time per step at the actual resolution in this project."""
    fp=lab.host.lookup('copper-flow')['fingerprint']
    with lab.store.connect() as db:
        row=db.execute("""SELECT e.run,e.result FROM experiments e
             WHERE e.project=? AND e.revision=? AND e.state='finished'
               AND json_extract(e.plugin,'$.id')='copper-flow'
               AND json_extract(e.plugin,'$.fingerprint')=?
               AND json_extract(e.inputs,'$.axis')=? AND json_extract(e.inputs,'$.size')=64
               AND json_valid(e.result)
               AND EXISTS (SELECT 1 FROM studies st, json_each(st.state,'$.events') ev
                WHERE st.project=e.project AND st.revision=e.revision
                  AND json_extract(st.state,'$.refinement')=1
                  AND json_extract(ev.value,'$.action')='audit' AND json_extract(ev.value,'$.ok')=1
                  AND json_extract(ev.value,'$.run')=e.run AND json_extract(ev.value,'$.reused')=0)
             ORDER BY e.rowid DESC LIMIT 1""",(s['project'],s['revision'],fp,s['cell']['axis'])).fetchone()
    if row:
        try:
            result=json.loads(row['result'])
            if result['run_id']==row['run'] and result['executions']==3:
                return calibrate(cost,row['run'],result['groups'][0]['trials'])
        except (TypeError,KeyError,IndexError,ValueError,OverflowError):
            pass
    return cost


def feedback(lab,s):
    """Also report observed duration on older studies. Do not backfill forecasts."""
    if (not s.get('refinement') or s.get('timing') or not s.get('audit',{}).get('ok')
            or s['route'].get('reuse')):
        return
    launch=next((e for e in s['events'] if e['action']=='launch'),None)
    if not launch:
        return
    try:
        r=lab.read(launch['run'])
        if r['state']=='finished' and r['project']==s['project'] and r['revision']==s['revision']:
            t=_timing(r['result']['groups'][0]['trials'],240)
            if t:
                s['timing']=dict(t,seconds=round(t['seconds'],1))
    except (KeyError,IndexError,ValueError,TypeError,OverflowError):
        pass
