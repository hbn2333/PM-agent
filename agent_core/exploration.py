"""Preregister, screen and check single-factor contrasts on an audited transient."""
from fractions import Fraction
from math import isclose, isfinite

from scripts import pcm_transient as pcm
from . import planner, routing
from .contrast_guard import check_contrast
from .evidence import digest
from .heat_review import downstream
from .supply_limits import analyze
from .window_estimate import estimate

LEVELS = {'order':(None,), 'htc':(1.5,2), 'area':(1.10,1.25), 'thickness':(1.10,1.25)}
NAMES = {'order':'反转层序','htc':'增强热端换热','area':'增加迎热面积','thickness':'增加板厚'}
UNITS = {'htc':'W/(m²·K)','area':'m²','thickness':'mm'}
EXPLANATION = {
    'order':'材料用量不变，检验靠近热源的材料是否限制充热。',
    'htc':'板型不变，检验减小热端膜阻是否有效，实际换热条件仍待验证。',
    'area':'厚度不变，检验扩大迎热面积能否减轻单位面积热负荷。材料用量随面积增长。',
    'thickness':'迎热面积不变，检验增加储热体积能否抵消传热距离增长。材料用量随厚度增长。'
}


def _settings(settings):
    if not isinstance(settings,dict) or settings.keys()!={'objective','factors','recovery'}:
        raise ValueError('请填写研究目标、对照因素和缺口恢复比例。')
    factors=settings['factors']
    value=settings['recovery']
    if (settings['objective'] not in ('diagnose','conservative')
        or not isinstance(factors,list) or not factors or len(factors)>len(LEVELS)
        or any(not isinstance(k,str) or k not in LEVELS for k in factors)
        or len(set(factors))!=len(factors)
        or type(value) not in (int,float) or not 0<value<=1):
        raise ValueError('对照设置超出允许范围。')


def anchor(lab,s,parent,original):
    """Do not let a stale report, edited log or simulated control become the baseline."""
    if (parent.get('investigation')!='heat' or parent.get('readonly')
            or parent['status'] not in ('blocked','conditional') or not parent.get('audit',{}).get('ok')
            or parent['project']!=s['project'] or parent['revision']!=s['revision']
            or parent['spec']!=s['spec'] or not original or parent['parent']!=original['study']):
        raise ValueError('请选择同版已通过数值审查的首个充热窗口。')
    base=parent['route']
    expected=dict(s,thermal=parent['thermal'])
    expected.pop('route',None)
    routing.heating(lab,expected,original)
    if (expected.get('window')!=parent['window'] or not expected.get('route') or
            any(expected['route'][k]!=base[k] for k in ('fingerprint','inputs','tool'))):
        raise ValueError('原模型、时序或适用条件已发生变化，请重新复核。')
    event=next((e for e in reversed(parent['events']) if e['action']=='audit' and e.get('ok')),None)
    if event is None:
        raise ValueError('缺少可复核的基准实验。')
    record=lab.read(event['run'])
    try:
        audited=routing.audit(lab,parent,record)
    except OSError as exc:
        raise ValueError('缺少基准实验原始文件，暂停对照。') from exc
    if not audited['ok'] or digest(audited)!=digest(parent['audit']):
        raise ValueError('基准结果已发生变化，请核对原始文件。')
    return dict(run=record['run'],inputs=base['inputs'],fingerprint=base['fingerprint'],
                window=parent['window'],metrics=audited['metrics'])


def _variant(p,factor,level):
    if factor=='order':
        return dict(p,fraction=float(1-Fraction(str(p['fraction']))),eps_a=p['eps_b'],
                    eps_b=p['eps_a'],k_a=p['k_b'],k_b=p['k_a'])
    return p|{factor:float(format(p[factor]*level,'.15g'))}


def _model(p,capacity,eta):
    pred=estimate(p)
    keys=('input_kwh','latent_kwh','sensible_kwh','usable_kwh','refinement_error','balance_error')
    if not isinstance(pred,dict) or not all(type(pred.get(k)) in (float,int)
            and isfinite(pred[k]) and pred[k]>=0 for k in keys):
        raise ValueError('快速模型缺少有效的热量或误差记录。')
    incoming=pred['input_kwh']
    if (pred['refinement_error']>.005 or pred['balance_error']>.005 or incoming<=0
            or incoming>p['hours']*p['charge_kw']*(1+1e-7)
            or not isclose(incoming,pred['latent_kwh']+pred['sensible_kwh'],rel_tol=.005)
            or not isclose(pred['usable_kwh'],pred['latent_kwh']*p['utilization'],rel_tol=1e-7)
            or pred['usable_kwh']>capacity*(1+1e-7)):
        raise ValueError('快速模型守恒或网格检查未通过。')
    upper=min(incoming*eta,pred['latent_kwh'],capacity)
    return dict(upper_kwh=upper,conservative_kwh=min(upper,pred['usable_kwh']),
                input_kwh=incoming,refinement_error=pred['refinement_error'],balance_error=pred['balance_error'])


def _capacity(p):
    eps=p['eps_a']*p['fraction']+p['eps_b']*(1-p['fraction'])
    return p['area']*p['thickness']/1000*eps*p['density']*p['latent']*p['utilization']/3600


def _candidate(c,factor):
    p=c['base']['inputs']
    eta=c['base']['window']['efficiency']
    rows=[]
    for level in LEVELS[factor]:
        trial=_variant(p,factor,level)
        check=check_contrast(p,trial,factor)
        if not check['ok']:
            continue
        change=check['metrics']
        power=trial['area']*trial['delta']*trial['htc']/1000
        ceiling=min(eta*trial['hours']*min(trial['charge_kw'],power),_capacity(trial))
        if ceiling<c['baseline_kwh']-c['tolerance_kwh']:
            continue
        try:
            pred=_model(trial,_capacity(trial),eta)
        except (ValueError,ArithmeticError):
            continue
        val=pred[c['metric']]
        desc=('B 层朝热源，A 层用量不变' if factor=='order' else
              f"{p[factor]:.6g} → {trial[factor]:.6g} {UNITS[factor]}")
        rows.append(dict(factor=factor,label=NAMES[factor],condition=desc,level=level,inputs=trial,
                         changes=change,estimate=pred,predicted_kwh=val,gain_kwh=val-c['baseline_kwh'],
                         margin_kwh=val-c['target_kwh'],reason=EXPLANATION[factor]))
    if not rows:
        return None
    # Use the smallest tested intervention clearing the threshold with slack.
    good=[r for r in rows if r['margin_kwh']>=c['tolerance_kwh']]
    selected=(good[0] if good else max(rows,key=lambda r:r['predicted_kwh'])).copy()
    selected['screen']=[dict(condition=r['condition'],predicted_kwh=r['predicted_kwh']) for r in rows]
    selected['hypothesis']=(f"仅{NAMES[factor]}（{selected['condition']}），{c['metric_label']}能否达到 "
                            f"{c['target_kwh']:.4f} kWh？")
    return selected


def _rank(c,r):
    # Larger material changes must justify themselves with a change of verdict.
    clears=r['margin_kwh']>=c['tolerance_kwh']
    return (not clears,round(r['changes']['copper_change_pct'],6) if clears else 0,-r['predicted_kwh'])


def initialize(lab,s,parent,original):
    cfg=s['explore']
    _settings(cfg)
    base=anchor(lab,s,parent,original)
    metric='conservative_kwh' if cfg['objective']=='conservative' else 'upper_kwh'
    before=base['metrics'][metric]
    need=base['window']['required_kwh']
    target=need if metric=='conservative_kwh' else before+(need-before)*cfg['recovery']
    c=prepare(s,base,metric,target)
    if c is None:
        return
    for key in cfg['factors']:
        r=_candidate(c,key)
        if r is None:
            c['excluded'].append(dict(label=NAMES[key],reason='没有适用且通过数值检查的独立对照。'))
        else:
            c['candidates'].append(r)
    c['candidates'].sort(key=lambda r:_rank(c,r))
    plan(lab,s)


def prepare(s,base,metric,target):
    """Check the heat budget and calibrate before spending a model or solver call."""
    w=base['window']
    p=base['inputs']
    bounds=analyze(s['spec'],w,p)
    strict=metric=='conservative_kwh'
    before=base['metrics'][metric]
    need=w['required_kwh']
    bounds['needed_input_kwh']=need*bounds['supply_kwh']/bounds['conservative_ceiling_kwh']
    label='保守库存' if strict else '库存上限'
    s['goal']=(f"固定原供需和其余输入，用单因素对照检验{label}能否从 {before:.4f} kWh 提高到 "
               f"{target:.4f} kWh。系统原目标 {need:.4f} kWh。")
    c=s['campaign']=dict(base=base,bounds=bounds,metric=metric,baseline_kwh=before,
        metric_label=label,target_kwh=target,required_kwh=need,candidates=[],excluded=[],trials=[],
        tolerance_kwh=max(1e-8,.005*need),selected=None)
    if before>=need-1e-8:
        return planner.finish(s,'waiting','基准已达到本次指标，无需新对照。','请核对实测放热曲线和整周期表现。')
    if bounds['possible_retiming'] and before>=bounds['required_floor_kwh']:
        return planner.finish(s,'waiting','后续余热可能补足期末库存差额。','先按实际功率和容量重排充热窗口，避免过早改板。')
    bound=bounds['conservative_ceiling_kwh'] if strict else bounds['ideal_ceiling_kwh']
    if bound<target-1e-8:
        return planner.finish(s,'blocked',f"给定热源下，{label}最多 {bound:.3f} kWh，达不到 {target:.3f} kWh。",
                   '先核对可用比例、热源供给和相变温区。改变所选板型因素无法越过供能上限，跳过求解。')
    try:
        screen=_model(p,_capacity(p),w['efficiency'])
    except (ValueError,ArithmeticError):
        return planner.finish(s,'review','快速模型未通过基准检查。','先查数值稳定性和热边界。')
    c['screen_baseline']=screen
    error=max(abs(screen[k]-base['metrics'][k]) for k in ('upper_kwh','conservative_kwh','input_kwh'))
    c['baseline_error_kwh']=error
    if error>c['tolerance_kwh']:
        return planner.finish(s,'review','快速模型与基准偏差超过筛查线，停止排序。','请核对单位、离散网格和热端边界。')
    return c


def available(c):
    tried={r['factor'] for r in c['trials']}
    return [r for r in c['candidates'] if r['factor'] not in tried and r['gain_kwh']>c['tolerance_kwh']]


def plan(lab,s,chosen=None):
    c=s['campaign']
    options=available(c)
    if c.get('pair'):
        options=[r for r in options if r['factor']==chosen]
    if chosen is not None and chosen not in [r['factor'] for r in options]:
        raise ValueError('该对照不可执行，可能已经复核或未通过预筛。')
    c['selected']=None
    s.pop('route',None)
    if not options or s['used']>=s['budget']:
        if c['trials']:
            best=max(c['trials'],key=lambda t:t['observed_kwh'])
            return planner.finish(s,'tested','本轮未找到达到预设判据的单项改动。',
                f"已审查 {len(c['trials'])} 组，最高{c['metric_label']} {best['observed_kwh']:.3f} kWh。优先核对供热边界和可用比例。")
        return planner.finish(s,'waiting','未发现有明显正向收益的对照。','先核实物性或改变可调因素范围，暂不启动 COMSOL。')
    r=next((r for r in options if r['factor']==chosen),options[0])
    # The previous observation stays with its own trial, never the next route.
    s.pop('audit',None)
    s.pop('impact',None)
    configure(lab,s,r)
    if s['status'] not in ('ready','solver'):
        return
    c['selected']=r['factor']
    s['summary']=r['hypothesis']
    s['hint']=(('复用同条件原始实验。' if s['route']['reuse'] else '等待确认本次对照。')+
               f"快速模型预测 {r['predicted_kwh']:.3f} kWh。"+r['reason'])
    s['options']=[dict(id=a['factor'],label=a['label'],reason=a['hypothesis']+
                     f" 预估 {a['predicted_kwh']:.4f} kWh，铜体积变化 {a['changes']['copper_change_pct']:.2f}%。",
                     tool='pcm-transient',cost=1,layer='component') for a in options]+[planner.option('pause')]


def reconstruct(s,r):
    """Rebuild from the stored control. A proposed condition never supplies solver input."""
    base=s['campaign']['base']
    if 'inquiry' in s:
        from .hypothesis_variants import build
        prop=r['proposal']
        arg,changes,condition=build(base['inputs'],prop['factor'],prop['value'],s['inquiry']['fixed_material'])
        if arg!=r['inputs'] or changes!=r['changes'] or condition!=r['condition']:
            raise ValueError('提案与预先核对的控制条件不一致。')
        return arg
    arg=_variant(base['inputs'],r['factor'],r['level'])
    check=check_contrast(base['inputs'],arg,r['factor'])
    if arg!=r['inputs'] or not check['ok'] or check['metrics']!=r['changes']:
        raise ValueError('单变量控制条件或材料用量发生变化。')
    return arg


def configure(lab,s,r):
    base=s['campaign']['base']
    arg=reconstruct(s,r)
    if 'inquiry' in s:
        from .inquiry import check_prior
        check_prior(lab,s,arg)
    if lab.host.lookup('pcm-transient')['fingerprint']!=base['fingerprint']:
        raise ValueError('求解器已更新，请重新复核基准。')
    # Each trial starts from the original empty plate, never from the preceding trial.
    w=base['window']
    s['window']=dict(w,fraction=arg['fraction'],upper_kwh=min(_capacity(arg),w['efficiency']*arg['hours']*
                      min(arg['charge_kw'],arg['area']*arg['delta']*arg['htc']/1000)))
    s['thermal']=dict(htc=arg['htc'],pcm_cp=arg['pcm_cp'])
    routing._route(lab,s,'pcm-transient',arg,r['hypothesis'])
    if s.get('route'):
        if 'inquiry' in s:
            from .inquiry import below_target
            r['cached']=bool(s['route']['reuse'])
            if not r['cached'] and below_target(s['campaign'],r['predicted_kwh']):
                s.pop('route')
                return planner.finish(s,'waiting','原有对照已不可复用，预估收益不足以申请新求解。',
                                      '核对来源记录和原始审查，或提出其他对照。')
        s['route']['label']='COMSOL · '+r['label']


def feedback(s,check,run,reused):
    c=s['campaign']
    r=next(x for x in c['candidates'] if x['factor']==c['selected'])
    m=check['metrics']
    value=m[c['metric']]
    diff=value-c['baseline_kwh']
    impact=downstream(s['spec'],s['window']['index'],m['upper_kwh'])
    margin=value-c['target_kwh']
    band=c['tolerance_kwh']
    discrepancy=value-r['predicted_kwh']
    borderline=abs(margin)<band
    supported=None if borderline or abs(discrepancy)>band else margin>=0
    trial=dict(factor=r['factor'],label=r['label'],run=run,reused=reused,condition=r['condition'],
               predicted_kwh=r['predicted_kwh'],hypothesis=r['hypothesis'],observed_kwh=value,
               discrepancy_kwh=discrepancy,upper_kwh=m['upper_kwh'],
               conservative_kwh=m['conservative_kwh'],gain_kwh=diff,impact=impact,
               missing_kwh=impact['missing_kwh'],supported=supported,
               borderline=borderline,changes=r['changes'],audit=check)
    if reused and s['route'].get('memory',{}).get('exact'):
        trial['origin']=s['route']['memory']['exact']
    c['trials'].append(trial)
    c['selected']=None
    s['advice']=None
    return trial


def decide(lab,s,t):
    c=s['campaign']
    if abs(t['discrepancy_kwh'])>c['tolerance_kwh']:
        return planner.finish(s,'review','快速预测与 COMSOL 的差异超过预设筛查线。',
                  '保留本次求解，停止沿用该排序。先核对边界、时间步和网格。')
    if c.get('pair'):
        from . import paired
        pair=c['pair']
        if len(c['trials'])==1:
            other=pair['htc'] if t['factor']==pair['aspect'] else pair['aspect']
            plan(lab,s,other)
            if s['status'] in ('solver','ready'):
                s['hint']='已完成第一组，仍需第二组才能比较。'+s['hint']
            return
        result=c['comparison']=paired.compare(c,pair)
        return planner.finish(s,'tested' if result['winner'] else 'review',result['summary'],result['hint'])
    if t['borderline']:
        return planner.finish(s,'review','结果贴近预设判据，暂不判断假设是否成立。',
                              '先加密时间与空间离散，核对可用比例的误差范围。')
    if t['supported']:
        result=(f"{t['label']}达到本轮判据，{c['metric_label']}提高 {t['gain_kwh']:.2f} kWh。")
        if t['missing_kwh']>1e-8:
            message=f"按原供需仍至少缺 {t['missing_kwh']:.2f} kWh。先核对充热窗口和可用比例，暂缓其他对照。"
        elif t['conservative_kwh']<c['required_kwh']:
            message='库存上限未排除方案，保守估计仍不足。先核查可释放潜热，暂缓其他对照。'
        else:
            message='已覆盖本次充热目标，仍需同工况整件放热及周期验证。'
        return planner.finish(s,'tested',result,message)
    plan(lab,s)


def supply_probe(p,eta,need,band,observed):
    """Screen hypothetical source windows. Never substitute them into the original dispatch."""
    capacity=_capacity(p)
    forecast=_model(p,capacity,eta)
    if any(abs(forecast[k]-observed[k])>band for k in ('upper_kwh','conservative_kwh','input_kwh')):
        raise ValueError('快速模型与本次对照偏差过大，请先复核充热边界。')
    result=dict(recommended=None,threshold_kwh=need+band)
    hits=[]
    for key in ('hours','charge_kw'):
        rows=result[key]=[]
        for step in range(11,21):
            trial=_variant(p,key,step/10)
            estimate=_model(trial,capacity,eta)
            supply=trial['hours']*trial['charge_kw']
            value=estimate['conservative_kwh']
            rows.append(dict(value=trial[key],supply_kwh=supply,conservative_kwh=value,
                             input_kwh=estimate['input_kwh']))
            if value>=need+band:
                hits.append((supply,key))
                break
    if hits:
        # Compare offered heat only. No prices or time availability are assumed.
        result['recommended']=min(hits,key=lambda hit:hit[0])[1]
    return result


def probe(lab,s):
    c=s['campaign']
    if 'supply_probe' in c or not c['trials']:
        raise ValueError('请先选择尚未推演热源条件的有效对照。')
    if c.get('pair'):
        from . import paired, inquiry
        winner=paired.compare(c,c['pair'])['winner']
        if not winner or winner!=c['comparison']['winner']:
            raise ValueError('配对结果未确定，请复核。')
        t=next(r for r in c['trials'] if r['factor']==c['pair'][winner])
        if t['conservative_kwh']>=c['required_kwh']:
            raise ValueError('保守库存已覆盖充热目标，无需继续推演。')
        verified=inquiry.audit_trial(lab,s,t)
        p,metrics=verified['inputs'],verified['metrics']
    else:
        t=c['trials'][-1]
        if not t['supported'] or t['missing_kwh']<=1e-8:
            raise ValueError('仅对通过判据但原供需仍缺热的对照推演热源条件。')
        try:
            checked=routing.audit(lab,s,lab.read(t['run']))
        except OSError as exc:
            raise ValueError('对照原始文件无法读取，暂停热源推演。') from exc
        if not checked['ok'] or digest(checked)!=digest(s['audit']):
            raise ValueError('对照依据有变，请复核原始实验。')
        p,metrics=s['route']['inputs'],checked['metrics']
    result=supply_probe(p,s['window']['efficiency'],c['required_kwh'],c['tolerance_kwh'],metrics)
    result['based_on']=t['run']
    c['supply_probe']=result
    key=result['recommended']
    if not key:
        return '所试热源条件均未让保守库存超过筛查线，请核对可用比例和换热边界。'
    row=result[key][-1]
    change=(f"充热时长延长至 {row['value']:.6g} h" if key=='hours' else f"净供热功率提高至 {row['value']:.6g} kW")
    return f"优先查证能否将{change}。保守库存预估 {row['conservative_kwh']:.2f} kWh，原供需未变。"
