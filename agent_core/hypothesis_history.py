"""Scoped, de-identified leads for proposing tests. They never authorize reuse."""
import json
from math import isfinite

from scripts.pcm_transient import validate
from . import paired


_MATERIAL = ('eps_a','eps_b','k_a','k_b','density','latent','utilization','pcm_cp')
_METRICS = ('upper_kwh','conservative_kwh')
_LIMITS = ('supply_kwh','required_floor_kwh','ideal_ceiling_kwh','conservative_ceiling_kwh')
_GEOMETRY = ('area','thickness','fraction')
_NOTE = ('同版同材料，change 列出相对当前板的变化后绝对值。audited 为历史数值审查记录，'
         'steady 为稳态初筛，screened 为快速预估，增益相对当时基准。渗透率不作热物性。')


def _number(x):
    return type(x) in (float,int) and abs(x)<1e100 and isfinite(x)


def _objects(rows):
    if isinstance(rows,list):
        yield from (r for r in rows if isinstance(r,dict))


def _change(base, p, *, htc_trial=False):
    """Hold source, phase interval and materials fixed. Account for reversed order."""
    try:
        p=validate(p)
    except ValueError:
        return None
    if any(p[k]!=base[k] for k in ('density','latent','utilization','pcm_cp','hours','charge_kw','delta')):
        return None
    changes={k:p[k] for k in _GEOMETRY if p[k]!=base[k]}
    if p['htc']!=base['htc']:
        if not htc_trial:
            return None
        changes['htc']=p['htc']
    layers=tuple(p[k] for k in _MATERIAL[:4])
    if layers!=tuple(base[k] for k in _MATERIAL[:4]):
        if layers!=tuple(base[k] for k in ('eps_b','eps_a','k_b','k_a')):
            return None
        changes['order']='reversed'
    return changes


def _add(rows, row, limit=5):
    if len(rows)<limit and row not in rows:
        rows.append(row)


def _records(db, keys, base, fps, out):
    runs={}
    for r in db.execute("""SELECT run,inputs,state,result,json_extract(plugin,'$.id') tool
            FROM experiments WHERE project=? AND revision=? AND state!='running'
            AND ((json_extract(plugin,'$.id')='pcm-transient' AND json_extract(plugin,'$.fingerprint')=?)
             OR (json_extract(plugin,'$.id')='copper-pcm' AND json_extract(plugin,'$.fingerprint')=?))
            ORDER BY rowid DESC LIMIT 128""", (*keys, *fps)):
        p=json.loads(r['inputs'])
        if not isinstance(p,dict):
            continue
        if r['tool']=='copper-pcm':
            p.update({k:base[k] for k in ('htc','charge_kw','pcm_cp','hours')})
        # Keep possible film controls in the local index. Only a registered,
        # audited intervention may promote one to the returned history.
        change=_change(base,p,htc_trial=True)
        if change is None:
            continue
        result=json.loads(r['result'])
        if not isinstance(result,dict):
            continue
        if r['tool']=='copper-pcm':
            if not isinstance(result.get('cases'),dict):
                continue
            layer=result.get('cases',{}).get('layered',{})
            if r['state']=='finished' and isinstance(layer,dict) and all(
                    _number(layer.get(k)) for k in ('capacity_kwh','power_kw')):
                _add(out['steady'],dict(change=change,capacity_kwh=layer['capacity_kwh'],
                                        power_kw=layer['power_kw']),2)
        elif r['state'] in ('failed','interrupted') and 'htc' not in change:
            reason='solver_failed' if r['state']=='failed' else 'interrupted'
            _add(out['failures'],dict(change=change,reason=reason),4)
        elif (r['state']=='finished' and result.get('ok') is True and
              result.get('inputs')==p and result.get('run_id')==r['run']):
            runs[r['run']]=(p,change)
    return runs


def _film_control(anchor,item):
    p=item.get('inputs')
    proposal=item.get('proposal')
    if not isinstance(p,dict) or p.get('htc')==anchor['htc']:
        return False
    if proposal is None:
        if item.get('factor')!='htc':
            return False
    elif (not isinstance(proposal,dict) or proposal.get('factor')!='htc'
          or proposal.get('value')!=p.get('htc')):
        return False
    return p==dict(anchor,htc=p.get('htc'))


def _screens(c, base, runs, fp, out):
    anchor=c.get('base',{})
    if (not isinstance(anchor,dict) or anchor.get('fingerprint')!=fp
            or not isinstance(anchor.get('run'),str) or anchor['run'] not in runs
            or runs[anchor['run']][0]!=anchor.get('inputs')
            or 'htc' in runs[anchor['run']][1]):
        return {}
    bounds=c.get('bounds',{})
    if isinstance(bounds,dict):
        for k in _LIMITS:
            if _number(bounds.get(k)):
                out['limits'].setdefault(k,bounds[k])
    metric=c.get('metric')
    if metric not in _METRICS:
        return {}
    film={}
    for item in _objects(c.get('candidates')):
        controlled=_film_control(anchor['inputs'],item)
        if controlled and isinstance(item.get('factor'),str):
            film[item['factor']]=item['inputs']
        if not all(_number(item.get(k)) for k in ('predicted_kwh','gain_kwh')):
            continue
        change=_change(base,item.get('inputs'),htc_trial=controlled)
        if change is not None:
            _add(out['screened'],dict(change=change,metric=metric,predicted_kwh=item['predicted_kwh'],
                                      gain_kwh=item['gain_kwh']),6)
    return film


def _comparison(c,observed,out):
    """Keep the most recent complete pair, with no raw model or archive text."""
    pair=c.get('pair')
    saved=c.get('comparison')
    if ('comparison' in out or not isinstance(pair,dict) or not isinstance(saved,dict)
            or c.get('metric') not in _METRICS or not _number(pair.get('ua_w_k'))
            or not all(_number(saved.get(k)) for k in ('gap_kwh','band_kwh'))):
        return
    try:
        if paired.match(dict(c,selected=pair['aspect']))!=pair:
            return
        checked=paired.compare(c,pair)
        if any(k not in saved or saved[k]!=checked[k] for k in ('gap_kwh','band_kwh','winner')):
            return
        result=dict(metric=c['metric'],gap_kwh=checked['gap_kwh'],
                    band_kwh=checked['band_kwh'],winner=checked['winner'])
        rows=[]
        for name in ('aspect','htc'):
            key=pair[name]
            p,entry=observed[key]
            if not any(r.get('factor')==key and r.get('inputs')==p for r in _objects(c['candidates'])):
                return
            result[name]=dict(ua_w_k=p['area']*p['htc'],observed_kwh=entry[c['metric']])
            rows.append(entry)
    except (KeyError,TypeError,ValueError,OverflowError):
        return
    out['comparison']=result
    out['audited']=(rows+[r for r in out['audited'] if r not in rows])[:5]


def _studies(db, keys, runs, base, fp, out):
    rejected=set()
    for row in db.execute("""SELECT state FROM studies WHERE project=? AND revision=?
            AND json_extract(state,'$.investigation') IN ('heat','contrast','hypothesis')
            ORDER BY updated DESC,rowid DESC LIMIT 64""",keys):
        s=json.loads(row[0])
        c=s.get('campaign',{})
        if not isinstance(c,dict):
            continue
        film=_screens(c,base,runs,fp,out)
        observed={}
        trials={t['run']:t for t in _objects(c.get('trials')) if isinstance(t.get('run'),str)}
        events=[e for e in _objects(s.get('events')) if e.get('action')=='audit' and e.get('tool')=='pcm-transient']
        for index,e in enumerate(reversed(events)):
            run=e.get('run')
            if not isinstance(run,str) or run not in runs or run in rejected:
                continue
            p,change=runs[run]
            trial=trials.get(run)
            if 'htc' in change and (not trial or not isinstance(trial.get('factor'),str)
                                    or film.get(trial['factor'])!=p):
                continue
            if e.get('ok') is not True:
                rejected.add(run)
                _add(out['failures'],dict(change=change,reason='audit_failed'),4)
                continue
            if trial:
                audit=trial.get('audit',{})
                required=c.get('required_kwh')
            else:
                route=s.get('route',{})
                if (index or not isinstance(route,dict) or not isinstance(s.get('window'),dict)
                        or route.get('inputs')!=p or route.get('fingerprint')!=fp):
                    continue
                audit=s.get('audit',{})
                required=s.get('window',{}).get('required_kwh')
            if not isinstance(audit,dict) or audit.get('ok',bool(trial)) is not True:
                continue
            m=audit.get('metrics',trial)
            if (not isinstance(m,dict) or not _number(required)
                    or not all(_number(m.get(k)) for k in _METRICS)
                    or not 0<=m['conservative_kwh']<=m['upper_kwh']):
                continue
            entry=dict(change=change,required_kwh=required,**{k:m[k] for k in _METRICS})
            if trial and c.get('metric') in _METRICS and _number(c.get('target_kwh')):
                met=trial.get('supported')
                discrepancy=trial.get('discrepancy_kwh')
                band=c.get('tolerance_kwh')
                if trial.get('borderline') or (_number(discrepancy) and _number(band) and abs(discrepancy)>band):
                    met=None
                entry.update(metric=c['metric'],target_kwh=c['target_kwh'],
                             trial_met=met if type(met) is bool else None)
            _add(out['audited'],entry)
            if trial and isinstance(trial.get('factor'),str):
                observed[trial['factor']]=(p,entry)
        if film:
            _comparison(c,observed,out)


def gather(lab, project, revision, inputs):
    """Summarize recent local records using only fixed tags and whitelisted scalars."""
    base=validate(inputs)
    fps=[lab.host.lookup(key)['fingerprint'] for key in ('pcm-transient','copper-pcm')]
    out=dict(note=_NOTE,material={k:base[k] for k in _MATERIAL},audited=[],failures=[],
             screened=[],steady=[],limits={})
    keys=(project,revision)
    with lab.store.connect() as db:
        runs=_records(db,keys,base,fps,out)
        _studies(db,keys,runs,base,fps[0],out)
    pair=out.get('comparison',{})
    paired_changes=[a['change'] for a in out['audited'][:2]] if pair else []
    out['screened'].sort(key=lambda r:(
        r['metric']!=pair.get('metric') or r['change'] not in paired_changes,
        r['gain_kwh']>=0))
    # Keep both observations and their forecasts ahead of unrelated older rows.
    floors={'steady':0,'failures':1,'screened':len(paired_changes),'audited':len(paired_changes)}
    while len(json.dumps(out,ensure_ascii=False))>2048:
        nonempty=[k for k in floors if out[k]]
        if not nonempty:
            break
        out[max(nonempty,key=lambda k:len(out[k])-floors[k])].pop()
    return out
