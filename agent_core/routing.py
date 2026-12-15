"""Select an experiment for one evidenced gap. Never accept executable inputs from a model."""
import re
from math import isfinite
from scripts import pore_study
from . import extensions, planner, solver_memory
from .reviewer import review_plate
from .replay import replay

TITLES={'copper-flow':'LBM · 理想骨架网格对照','foam-pressure':'双层冷板压降复核',
        'pcm-transient':'COMSOL · 首个充热窗口'}
NUMERIC=('area','thickness','fraction','eps_a','eps_b','k_a','k_b','density','latent','utilization','delta')


def cooling_gap(spec,system):
    return (spec['kind']=='cooling' and system['status']=='insufficient'
            and spec['pump']>spec['other'] and spec['max_temp']>spec['inlet'])


def _route(lab,s,tool,args,reason,*,label=None):
    label=label or TITLES[tool]
    desc=lab.host.lookup(tool)
    if not desc['enabled']:
        return planner.finish(s,'waiting',label+'不可用。','先核对插件安装和本机可执行文件。')
    fp=desc['fingerprint']
    memory=(solver_memory.lookup(lab,s['project'],s['revision'],tool,fp,args)
            if tool!='foam-pressure' else None)
    origin=memory and memory['exact']
    old=origin and origin['run']
    if origin and origin['scope']!='local':
        reason+=' 复核来源实验后，按当前项目条件重新判断。'
    s['route']=dict(tool=tool,label=label,inputs=args,fingerprint=fp,reuse=old,reason=reason)
    if memory:
        s['route']['memory']=memory
    if not old and tool=='pcm-transient':
        from scripts import pcm_transient
        if not pcm_transient.available():
            return planner.finish(s,'waiting','未找到本机 COMSOL 编译器或运行环境。','请检查本机安装，或先核对整件充放热数据。')
    option=dict(id='inspect',tool=tool,label=('复核已有记录 · ' if old else '')+label,
                reason=reason,layer=desc['layer'],cost=1)
    status='ready' if old or tool=='foam-pressure' else 'solver'
    scope={'local':'同版','revision':'早期版本','project':'其他项目'}
    summary=(f"找到{scope[origin['scope']]}的同条件结果，先复核原始记录。" if old else
             '已匹配两层渗透率，可直接核对压降。' if tool=='foam-pressure' else
             '建议运行 '+label+'。')
    s.update(status=status,summary=summary,hint=reason,options=[option,planner.option('pause')])


def cooling(lab,s):
    from . import pressure
    spec=s['spec']
    target=s['hydraulics']
    cell=s.get('cell')
    if cell is not None:
        if not isinstance(cell,dict) or cell.keys()!={'axis','pitch_mm','ratio'}:
            raise ValueError('理想骨架只接受流向、胞元边长与杆径比。')
        inputs=pore_study.validate(cell)
    match=pressure.lookup(lab,spec,target)
    s['match']=match
    s.pop('route',None)
    s['goal']='核对分层冷板是否值得进入整件试验。只评估串联穿流的水力约束。'
    if match['status']=='ready':
        req=pressure.request(lab,s['project'],s['revision'],spec,target,match)
        return _route(lab,s,'foam-pressure',req['inputs'],
                      '两层已有适用参数，直接用 Darcy 模型核对回路压差余量。无需孔尺度计算。')
    if match['status']=='missing' and cell and not match.get('ambiguous'):
        if not any(target['layers'][k]['direction'].strip().lower()==cell['axis'] for k in match['missing']):
            raise ValueError('理想骨架的驱动轴须对应缺少渗透率的方向。')
        return _route(lab,s,'copper-flow',inputs,
                      '缺少同工况渗透率。仅检验指定理想结构的数值可信度，不能替代实际样品或用于冷板放行。')
    planner.finish(s,'blocked' if match['status']=='blocked' else 'waiting',match['reason'],match['next'])


def _parent_plate(lab,s,source):
    if (s['kind']!='storage' or source['project']!=s['project'] or source['revision']!=s['revision']
            or source['status']!='conditional' or source.get('investigation') or source.get('readonly')
            or source['spec']!=s['spec'] or not source.get('replay',{}).get('feasible')):
        raise ValueError('需要本版已完成时序复核、待整件验证的研究记录。')
    event=next((e for e in reversed(source['events']) if e['action'] in ('baseline','challenge','adjust')),None)
    if not event or not event.get('ok'):
        raise ValueError('缺少已复核的板型实验。')
    r=lab.read(event['run'])
    plugin=lab.host.lookup('copper-pcm')
    if (r['state']!='finished' or r['project']!=s['project'] or r['revision']!=s['revision']
            or r['plugin']['id']!='copper-pcm' or not plugin['enabled']
            or r['plugin']['fingerprint']!=plugin['fingerprint']
            or plugin['fingerprint']!=source['fingerprint']):
        raise ValueError('板型依据已经改变，请重新复核。')
    checked=review_plate(s['targets'],r['inputs'],r['result'])
    if not checked['ok'] or r['result']['cases']!=source['facts'][event['action']]['cases']:
        raise ValueError('原板型未通过独立复核。')
    case=next((c for c in r['result']['cases'].values() if c['name']==source['replay']['name']),None)
    if not case:
        raise ValueError('原计划候选板型不存在。')
    timing=replay(s['spec'],s['targets'],case)
    if not timing['feasible'] or timing['rows']!=source['replay']['rows']:
        raise ValueError('原计划时序不一致。')
    return r,case,timing


def heating(lab,s,source):
    parms=s['thermal']
    if (not isinstance(parms,dict) or parms.keys()!={'htc','pcm_cp'} or
            any(type(v) not in (int,float) or not isfinite(v) or v<=0 for v in parms.values())):
        raise ValueError('请填写正的壁面换热系数和 PCM 比热。')
    r,case,timing=_parent_plate(lab,s,source)
    idx=next((i for i,row in enumerate(timing['rows']) if row[3]>0),None)
    if idx is None:
        raise ValueError('未找到需要复核的充热窗口。')
    period=s['spec']['periods'][idx]
    power=period['supply']-period['demand']
    args={k:r['inputs'][k] for k in NUMERIC}
    args.update(parms,fraction=case['fraction'],hours=period['hours'],charge_kw=power,
                source='研究计划 · 充热假设 · '+r['run'])
    eta=s['spec']['efficiency']
    upper=min(case['capacity_kwh'],eta*period['hours']*min(power,args['area']*args['delta']*args['htc']/1000))
    need=timing['rows'][idx][5]
    s['goal']='从初始空板出发，检查首个充热时段末能否达到原调度的库存目标。'
    s['window']=dict(index=idx+1,hours=period['hours'],efficiency=eta,required_kwh=need,upper_kwh=upper,
                     name=case['name'],fraction=case['fraction'],utilization=args['utilization'],run=r['run'])
    if upper<need*(1-1e-7):
        return planner.finish(s,'blocked',f'理想输入上限仅能计入 {upper:.5g} kWh，低于计划 {need:.5g} kWh。',
                              '无需运行 COMSOL。先核对换热面积、热源温差和充热窗口。')
    from scripts import pcm_transient
    validated=pcm_transient.validate(args)
    _route(lab,s,'pcm-transient',validated,
           '稳态导热无法确定充热速度。先查同工况整件记录，缺少时才运行一维瞬态对照。已有等效导热系数，无需 LBM。')


def independent(lab,s):
    """Resolve trusted, gap-specific numerical methods before offering a solver."""
    plan=s['topic_plan']
    s.pop('route',None)
    if extensions.plan_extension(lab,s):
        return
    decision=plan.get('plan')
    if (decision and decision['action']=='mesh' and s['spec']['topic']=='flow'
            and any(m['id']=='copper-flow' for m in plan['methods'])):
        data=s['spec']['inputs']
        if all(data.get(k) is not None for k in ('pitch_mm','axis','ratio')):
            cell=dict(pitch_mm=int(data['pitch_mm']),axis=data['axis'],ratio=float(data['ratio']))
            params=pore_study.validate(cell)
            s.update(investigation='flow',cell=cell,chain=False)
            return _route(lab,s,'copper-flow',params,
                '固定结构与方向，复核 24³、32³、48³ 网格。对照正向、反向与双倍驱动，检查质量、流量和渗透率变化。')
    if not decision or decision['action']=='mesh':
        return planner.finish(s,'review','本版研究计划需重新核对。','保存当前条件后重新开题。')
    return planner.finish(s,decision['state'],decision['reason'],decision['next'])


def select(lab,s,source=None):
    if s.get('refinement'):
        from . import refinement
        refinement.select(lab,s,source)
    elif s['kind']=='research':
        independent(lab,s)
    elif s['investigation']=='heat':
        heating(lab,s,source)
    else:
        cooling(lab,s)


def request(lab,s):
    route=s['route']
    if route['tool']=='foam-pressure' and s.get('investigation')!='extension':
        from . import pressure
        return pressure.request(lab,s['project'],s['revision'],s['spec'],s['hydraulics'],s['match'])
    return dict(id=s['project'],revision=s['revision'],plugin=route['tool'],
                inputs=route['inputs'],fingerprint=route['fingerprint'])


def verify(lab,s,r):
    route=s['route']
    tool=route['tool']
    desc=lab.host.lookup(tool)
    if (not re.fullmatch('[0-9a-f]{32}',r['run']) or not desc['enabled']
            or not isinstance(r['result'],dict)
            or r['plugin']['id']!=tool
            or not solver_memory.compatible(tool,r['plugin']['fingerprint'],route['fingerprint'],route['inputs'])
            or not solver_memory.compatible(tool,route['fingerprint'],desc['fingerprint'],route['inputs'])):
        raise ValueError('实验与预定的版本、工具或输入不符。')
    if route.get('memory',{}).get('exact'):
        solver_memory.verify(lab,s,route,r)
    elif (r['project']!=s['project'] or r['revision']!=s['revision'] or r['inputs']!=route['inputs']):
        raise ValueError('实验与预定的版本、工具或输入不符。')
    if r['state']!='finished':
        raise ValueError(r['result'].get('detail','实验未完成。'))
    if tool=='copper-flow':
        if r['result'].get('run_id')!=r['run']:
            raise ValueError('流动计算编号不符。')
        kernel=solver_memory.KERNEL_V1 if r['plugin']['fingerprint']==solver_memory.FLOW_V1 else pore_study.kernel_hash()
        if r['result'].get('source_sha256')!=kernel:
            raise ValueError('流动计算的插件与求解源码版本不一致。')


def audit(lab,s,r):
    verify(lab,s,r)
    if s.get('investigation')=='extension':
        return extensions.audit(lab,s,r)
    tool=s['route']['tool']
    if tool=='foam-pressure':
        from . import pressure
        return pressure.review(lab,s['spec'],s['hydraulics'],s['match'],r)
    if tool=='pcm-transient':
        from hashlib import sha256
        from scripts import pcm_transient as pcm
        from .heat_review import review_heat
        if r['result'].get('run_id')!=r['run']:
            raise ValueError('求解编号与实验记录不符。')
        folder=pcm.OUTPUT/r['run']
        code=pcm._render(r['inputs']).encode('utf-8')
        if (folder/'PmPcm.java').read_bytes()!=code or sha256(code).hexdigest()!=r['result'].get('model_sha256'):
            raise ValueError('原始模型与板型输入不一致。')
        original=pcm._audit(r['inputs'],(folder/'console.log').read_text(encoding='utf-8',errors='replace'))
        if any(r['result'].get(k)!=v for k,v in original.items()):
            raise ValueError('双网格原始输出与实验记录不一致。')
        return review_heat(r['inputs'],s['window'],r['result'])
    if tool=='copper-flow':
        from .flow_review import review_flow
        if s.get('refinement'):
            from . import refinement
            return refinement.review(lab,s,r)
        return review_flow(r['inputs'],r['result'])
    raise ValueError('未登记的审查器。')


def outcome(tool,check,*,standalone=False):
    if not check['ok']:
        return 'review'
    if tool=='copper-flow':
        if not check['usable']:
            return 'review'
        return 'tested' if standalone else 'waiting'
    if not check['usable']:
        return 'review'
    key='possible' if tool=='pcm-transient' else 'passes'
    return 'conditional' if check['metrics'][key] else 'blocked'
