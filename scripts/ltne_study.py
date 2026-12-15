"""Bounded, repeatable two-temperature batch. All solver inputs are SI, temperatures in °C."""
import json
from hashlib import sha256
from math import isfinite
from pathlib import Path
import re
from time import monotonic
from uuid import uuid4

OUTPUT=Path(__file__).resolve().parents[1]/'.runtime'/'copper-ltne'
GRIDS=(48,64)
G=(1e5,1e6,1e7,1e8)
STRONG=1e12
BOUNDS={'side':(.1,.1),'face':(.001,.001),'depth':(.001,.03),'flow':(1e-6,.001),
        'power':(1,1e5),'probe_power':(.1,200.),'inlet':(0,100),'limit':(0,200.),
        'k_cu':(390.,390.),'cv_cu':(3.45e6,3.45e6),'cv_f':(4.18e6,4.18e6),
        'pulse':(.25,2.),'fraction':(.5,.5)}
PAIRS={'ratios':(.06,.10),'k':(.6,390.),'eps':(.01,.9999)}
HEADERS=['流量 L/min','脉冲 s','网格 n','杆径比','g W/(m³·K)','探测 W','稳态 ℃','关断 ℃','稳态最大相差 K','关断最大相差 K']


def validate(p):
    def bounded(x,b):
        return type(x) in (float,int) and b[0]<=x<=b[1]
    if (type(p) is not dict or p.keys()!=BOUNDS.keys()|PAIRS.keys()|{'g_values','challenge'}
            or any(not bounded(p[k],b) for k,b in BOUNDS.items())
            or any(type(p[k]) is not list or len(p[k])!=2 or not all(bounded(x,b) for x in p[k])
                   for k,b in PAIRS.items())
            or p['ratios'][0]>=p['ratios'][1] or any(r not in (.06,.08,.10) for r in p['ratios'])
            or p['g_values']!=list(G) or p['limit']<=p['inlet'] or p['probe_power']>p['power']
            or type(p['challenge']) is not dict or p['challenge'].keys()!={'power','flow','pulse'}
            or any(not bounded(x,BOUNDS[k]) for k,x in p['challenge'].items())
            or p['challenge']['power']<p['probe_power']):
        raise ValueError('双温试验需要完整的两组骨架、热边界和预登记工况。')
    return p


def settings(p):
    fixed={k:p[k] for k in ('side','face','depth','inlet','k_cu','cv_cu','cv_f','fraction')}
    for task in ('main','challenge'):
        q=p if task=='main' else p[task]
        for arm,(k,eps) in enumerate(zip(p['k'],p['eps'])):
            common=dict(fixed,flow=q['flow'],pulse=q['pulse'],power=p['probe_power'],k=k)
            for n in GRIDS:
                for g in G:
                    yield task,arm,dict(common,eps=eps,n=n,g=g)
            yield task,arm,dict(common,eps=eps,n=48,g=STRONG)
            if task=='challenge':
                cv=eps*p['cv_f']+(1-eps)*p['cv_cu']
                yield task,arm,dict(common,cv=cv,n=48)


def _solve(**kw):
    if 'g' in kw:
        from .ltne_solver import solve
    else:
        from .cht_reference import solve
    return solve(**kw)


def _encode(x):
    return json.dumps(x,sort_keys=True,allow_nan=False,separators=(',',':')).encode()


def verify_samples(p,rows):
    expected=list(settings(validate(p)))
    if type(rows) is not list or len(rows)!=len(expected):
        raise ValueError('双温试验缺少工况或网格。')
    for row,(task,arm,c) in zip(rows,expected):
        if (row['task']!=task or row['arm']!=arm or _encode(row['conditions'])!=_encode(c)):
            raise ValueError('双温试验顺序或材料条件变化。')
        v=row['values']
        w=c['power']
        energy=w*c['pulse']
        if (not all(type(x) in (float,int) and isfinite(x) for x in v.values()) or v['n']!=c['n']
                or not c['inlet']<v['pulse_c']<=v['steady_c']+1e-7
                or not 0<=v['time_error_c']<=.01*(v['pulse_c']-c['inlet'])
                or not all(0<=v[key]<=.005 for key in ('balance','steady_balance','pulse_balance'))
                or abs((v['outlet_c']-c['inlet'])*c['flow']*c['cv_f']-w)>.005*w
                or min(v['stored_j'],v['exported_j'])< -1e-9*energy
                or abs(v['stored_j']+v['exported_j']-energy)>.005*energy
                or 'g' in c and min(v['delta_steady_k'],v['delta_pulse_k'])<0):
            raise ValueError('热点、两相温差、时间步或热量收支未通过审查。')


def _folder(run_id):
    if not isinstance(run_id,str) or not re.fullmatch('[0-9a-f]{32}',run_id):
        raise ValueError('双温试验编号无效。')
    return OUTPUT/run_id


def verified(p,raw,run_id):
    data=(_folder(run_id)/'samples.json').read_bytes()
    if (raw['ok'] is not True or raw['run_id']!=run_id or raw['status']!='comparison'
            or raw['sample_eligible'] is not False or _encode(raw['inputs'])!=_encode(p)
            or data!=_encode(raw['samples']) or sha256(data).hexdigest()!=raw['raw_digest']):
        raise ValueError('双温结果与原始文件或预登记条件不符。')
    verify_samples(p,raw['samples'])
    return raw['samples']


def run(inputs,run_id=None):
    p=validate(inputs)
    run_id=uuid4().hex if run_id is None else run_id
    folder=_folder(run_id)
    folder.mkdir(parents=True,exist_ok=False)
    started=monotonic()
    raw=dict(ok=False,status='failed',source='泡沫铜双温有限体积对照',run_id=run_id,inputs=p,sample_eligible=False)
    try:
        rows=[dict(task=t,arm=a,conditions=c,values=_solve(**c)) for t,a,c in settings(p)]
        verify_samples(p,rows)
        data=_encode(rows)
        (folder/'samples.json').write_bytes(data)
        table=[]
        for row in rows:
            c,v=row['conditions'],row['values']
            if c.get('g') in G:
                table.append([c['flow']*60000,c['pulse'],c['n'],p['ratios'][row['arm']],c['g'],c['power'],
                              v['steady_c'],v['pulse_c'],v['delta_steady_k'],v['delta_pulse_k']])
        raw.update(ok=True,status='comparison',samples=rows,raw_digest=sha256(data).hexdigest(),
                   headers=HEADERS,rows=table,detail='原工况和变流量工况共 32 组双温比较，另附强耦合与单温对照。',
                   warnings=['g 为假设值。不能把模型推算的热负荷写入实测样本。'])
    except (ValueError,RuntimeError,OSError,ArithmeticError,ImportError) as exc:
        raw['detail']=f'双温试验未完成。{exc}'
    raw['seconds']=round(monotonic()-started,3)
    (folder/'summary.json').write_bytes(_encode(raw))
    return raw
