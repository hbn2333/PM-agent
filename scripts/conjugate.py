"""Controlled 3D Darcy/LTE COMSOL experiment + independent transient cross-check."""
from hashlib import sha256
import json
from math import isclose, isfinite
import os
from pathlib import Path
import re
import subprocess
from time import monotonic
from uuid import uuid4
import zipfile

from .pcm_transient import COMPILER, JAVA, BASE, _execute

MODEL=Path(__file__).with_name('PmConjugate.java')
OUTPUT=MODEL.parents[1]/'.runtime'/'copper-cht'
GRIDS=(16,32)
REFERENCE=(48,96)
SOURCE='COMSOL · 单板多孔流热模型，恒物性与局部热平衡假设'
FIELDS={'side':(.1,.1),'face':(.001,.001),'depth':(.001,.03),'flow':(1e-6,.001),
        'power':(1,1e5),'probe_power':(.1,200.),'inlet':(0,100),'mu':(1e-5,.1),
        'k_cu':(390.,390.),'cv_cu':(3.45e6,3.45e6),'cv_f':(4.18e6,4.18e6),
        'old_h':(2e4,2e4),'pulse':(.25,2.),'fraction':(.5,.5)}
PAIRS={'ratios':(.06,.10),'permeability':(1e-12,1e-5),'k':(.6,390.),'cv':(3.45e6,4.18e6)}
HEADERS=['每边网格','杆径比','热源边长比','探测功率 W','热点 ℃','底面均温 ℃','出口 ℃','多孔段 Pa']


def validate(p):
    def bounded(x,b):
        return type(x) in (float,int) and b[0]<=x<=b[1]
    if (type(p) is not dict or p.keys()!=FIELDS.keys()|PAIRS.keys()
            or any(not bounded(p[k],b) for k,b in FIELDS.items())
            or any(type(p[k]) is not list or len(p[k])!=2
                   or not all(bounded(x,b) for x in p[k]) for k,b in PAIRS.items())
            or p['ratios'][0]>=p['ratios'][1] or any(r not in (.06,.08,.1) for r in p['ratios'])
            or p['pulse'] not in (.25,.5,1.,2.) or p['probe_power']>p['power']):
        raise ValueError('流热对照只接受已复核的两块冷板和登记的数值工况。')
    return p


def available():
    return all(f.is_file() for f in (COMPILER,JAVA,MODEL)) and (BASE/'plugins').is_dir()


def render(p):
    validate(p)
    values=[p[k] for k in ('side','face','depth','flow','inlet','probe_power','mu','k_cu','cv_f')]
    values+=p['permeability']+p['k']+[p['cv_cu']]+p['cv']+[p['pulse']]
    code=MODEL.read_text(encoding='utf-8')
    if code.count('/*PM_INPUTS_SI*/')!=1:
        raise ValueError('COMSOL 模板参数位无效。')
    return code.replace('/*PM_INPUTS_SI*/',','.join(repr(float(x)) for x in values)).encode('utf-8')


def parse(p,log):
    """Require both grid studies. A label, unit or conservation mismatch invalidates the batch."""
    validate(p)
    order=[(n,a,f) for n in GRIDS for a in (0,1) for f in (1.,.5)]
    lines=[x.strip() for x in log.splitlines() if x.strip().startswith('PMCHT')]
    if len(lines)!=len(order)+1 or lines[-1]!='PMCHT_END':
        raise ValueError('COMSOL 对照缺少网格、工况或完成标记。')
    results=[]
    for line,(n,a,f) in zip(lines,order):
        fields=line.split()
        if (len(fields)!=10 or fields[:3]!=['PMCHT',str(n),str(a)] or float(fields[3])!=f):
            raise ValueError('工况标签或求解顺序与登记方案不一致。')
        vals=list(map(float,fields[4:]))
        peak,mean,outlet,dp,flow,heat=vals
        expected_dp=p['mu']*p['flow']/p['depth']/p['permeability'][a]
        if not all(map(isfinite,vals)) or not (p['inlet']<mean<=peak+1e-7 and p['inlet']<outlet):
            raise ValueError('检查底面温度及出口温升。')
        if (not isclose(flow,p['flow'],rel_tol=1e-4) or not isclose(heat,p['probe_power'],rel_tol=1e-4)
                or not isclose(dp,expected_dp,rel_tol=1e-3)):
            raise ValueError('流量、热源积分或 Darcy 压降不符。')
        imbalance=abs(flow*p['cv_f']*(outlet-p['inlet'])/heat-1)
        if imbalance>.005:
            raise ValueError('出口焓升与铜底面输入功率的误差超过 0.5%。')
        results.append(dict(n=n,arm=a,fraction=f,peak_c=peak,mean_c=mean,outlet_c=outlet,dp_pa=dp,
                            flow=flow,input_w=heat,balance=imbalance))
    return results


def pulses(p,log):
    order=[(n,a) for n in GRIDS for a in (0,1)]
    lines=[x.strip() for x in log.splitlines() if x.strip().startswith('PMPEAK')]
    if len(lines)!=len(order):
        raise ValueError('脉冲数据缺少网格或工况。')
    out=[]
    for line,(n,a) in zip(lines,order):
        fields=line.split()
        if len(fields)!=7 or fields[:3]!=['PMPEAK',str(n),str(a)]:
            raise ValueError('脉冲数据编号异常。')
        t,peak,stored,released=map(float,fields[3:])
        if (not all(map(isfinite,(t,peak,stored,released))) or t!=p['pulse'] or
                peak<=p['inlet'] or stored<=0 or released<0):
            raise ValueError('脉冲时刻、能量或温度无效。')
        gap=abs((stored+released)/(p['probe_power']*t)-1)
        if gap>.005:
            raise ValueError('脉冲蓄热与累计出口能量误差超过 0.5%。')
        out.append(dict(n=n,arm=a,pulse_c=peak,t_s=t,stored_j=stored,released_j=released,balance=gap))
    return out


def history(p,summary,log):
    lines=[x.split() for x in log.splitlines() if x.strip().startswith('PMTRACE')]
    if len(lines)!=65*len(summary):
        raise ValueError('COMSOL 脉冲曲线缺少采样点。')
    samples=[]
    for j,row in enumerate(summary):
        released=integrated=last_flux=0.
        dt=p['pulse']/64
        previous=p['inlet']
        for i,parts in enumerate(lines[j*65:j*65+65]):
            if len(parts)!=8 or parts[:4]!=['PMTRACE',str(row['n']),str(row['arm']),str(i)]:
                raise ValueError('COMSOL 脉冲时序编号异常。')
            t,peak,stored,watts=map(float,parts[4:])
            if i:
                integrated+=dt*(last_flux+watts)/2
            last_flux=watts
            if (not all(map(isfinite,(t,peak,stored,watts))) or abs(t-i*dt)>1e-9 or peak<previous-1e-5
                    or abs(stored+integrated-p['probe_power']*t)>p['probe_power']*p['pulse']*.005
                    or i==0 and (abs(peak-p['inlet'])>1e-6 or abs(stored)>1e-6)):
                raise ValueError('脉冲时间、初温、能量或最高温度不一致。')
            previous=peak
            released+=watts*(1 if i in (0,64) else 4 if i%2 else 2)
            samples.append(dict(n=row['n'],arm=row['arm'],t_s=t,peak_c=peak,stored_j=stored,out_w=watts))
        if (peak!=row['pulse_c'] or stored!=row['stored_j']
                or not isclose(released*dt/3,row['released_j'],abs_tol=1e-8)):
            raise ValueError('脉冲曲线复算与汇总值不符。')
    return samples


def _table(p,rows):
    return [[r['n'],p['ratios'][r['arm']],r['fraction'],r['input_w'],r['peak_c'],
             r['mean_c'],r['outlet_c'],r['dp_pa']] for r in rows]


def settings(p):
    fixed={k:p[k] for k in ('side','face','depth','inlet','flow','cv_cu','cv_f','k_cu','pulse')}
    a,b=p['k']
    ca,cb=p['cv']
    # In the one-factor cases the through-plane conductivity or heat capacity stays at A.
    for n in REFERENCE:
        for name,k,plane,c,f in (
            ('uniform_a',a,a,ca,1.),('uniform_b',b,b,cb,1.),
            ('spot_a',a,a,ca,.5),('spot_b',b,b,cb,.5),
            ('lateral',a,b,ca,.5),('through',b,a,ca,.5),
            ('capacity',a,a,cb,.5),('conductivity',b,b,ca,.5)):
            yield name,dict(fixed,power=p['probe_power'],fraction=f,n=n,k=k,k_plane=plane,cv=c)
    for i,name in enumerate(('split_a','split_b')):
        yield name,dict(fixed,power=p['probe_power'],fraction=.5,n=REFERENCE[-1],k=p['k'][i],
                        k_plane=p['k'][i],cv=p['cv'][i],flow=p['flow']/2)


def reference(p):
    from . import cht_reference
    return [dict(name=name,conditions=arg,values=cht_reference.solve(**arg)) for name,arg in settings(p)]


def _hash(path):
    with path.open('rb') as f:
        return sha256_stream(f)


def sha256_stream(file):
    h=sha256()
    for chunk in iter(lambda:file.read(1024*1024),b''):
        h.update(chunk)
    return h.hexdigest()


def _models(folder):
    artifacts={}
    for name in ('result.mph','a.mph','pulse-a.mph','pulse-b.mph'):
        path=folder/name
        with zipfile.ZipFile(path) as z:
            if 'model.xml' not in z.namelist() or not any(x.startswith('solution') and x.endswith('.mphbin')
                                                        for x in z.namelist()) or z.testzip():
                raise ValueError('COMSOL 模型存档缺少求解结果。')
        artifacts[name]=_hash(path)
    return artifacts


def _directory(run_id):
    if not isinstance(run_id,str) or not re.fullmatch('[0-9a-f]{32}',run_id):
        raise ValueError('实验编号无效。')
    return OUTPUT/run_id


def _dump(obj):
    return json.dumps(obj,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':'))


def verified(p,raw,run_id):
    folder=_directory(run_id)
    source=(folder/'PmConjugate.java').read_bytes()
    log=(folder/'console.log').read_text(encoding='utf-8',errors='replace')
    flow=parse(p,log)
    transient=pulses(p,log)
    ref=json.loads((folder/'reference.json').read_text(encoding='utf-8'))
    table=dict(headers=HEADERS,rows=_table(p,flow))
    if (raw['ok'] is not True or raw['run_id']!=run_id or source!=render(p)
            or raw['model_sha256']!=sha256(source).hexdigest() or raw['models']!=_models(folder)
            or _dump(raw['inputs'])!=_dump(p) or _dump(raw['reference'])!=_dump(ref)
            or _dump(raw['samples'])!=_dump(flow) or _dump(raw['pulses'])!=_dump(transient)
            or _dump(raw['history'])!=_dump(history(p,transient,log))
            or _dump(raw['table'])!=_dump(table)
            or raw['rows']!=table['rows'] or raw['headers']!=HEADERS):
        raise ValueError('原始热流记录、工况、模型或导出表发生了变化。')
    return flow,transient,ref


def run(inputs,run_id=None):
    p=validate(inputs)
    run_id=run_id or uuid4().hex
    folder=_directory(run_id)
    if not available():
        raise ValueError('未找到 COMSOL 编译器或流热模板。')
    folder.mkdir(exist_ok=False,parents=True)
    started=monotonic()
    raw=dict(ok=False,status='failed',run_id=run_id,source=SOURCE,inputs=p)
    try:
        java=render(p)
        (folder/'PmConjugate.java').write_bytes(java)
        raw['model_sha256']=sha256(java).hexdigest()
        _execute(folder,[COMPILER,'PmConjugate.java'],'compile.log',90)
        (folder/'tmp').mkdir()
        _execute(folder,[JAVA,'-XX:ActiveProcessorCount=4','-Xmx5g',f'-Djava.io.tmpdir={folder/"tmp"}',
                         '-cp','.'+os.pathsep+str(BASE/'plugins'/'*'),'PmConjugate'],'console.log',900)
        log=(folder/'console.log').read_text(encoding='utf-8',errors='replace')
        flow=parse(p,log)
        transient=pulses(p,log)
        trace=history(p,transient,log)
        raw['models']=_models(folder)
        ref=reference(p)
        (folder/'reference.json').write_text(_dump(ref),encoding='utf-8')
        raw.update(ok=True,status='comparison',samples=flow,pulses=transient,history=trace,reference=ref,
                   headers=HEADERS,rows=_table(p,flow),sample_eligible=False,
                   detail='两档网格、两种杆径、两种热源的 COMSOL 稳态对照及集中脉冲。下表为实际仿真功率下的稳态原始值。',
                   warnings=['恒物性单相示范。设计功率外推、脉冲与假设修订请查看研究计划。'])
    except (OSError,ValueError,ArithmeticError,zipfile.BadZipFile,subprocess.TimeoutExpired) as exc:
        raw.update(detail=f'流热对照未完成。{exc}')
    raw['seconds']=round(monotonic()-started,3)
    (folder/'summary.json').write_text(_dump(raw),encoding='utf-8')
    return raw
