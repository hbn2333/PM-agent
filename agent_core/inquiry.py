"""Open questions over a verified thermal experiment. Text never becomes an executable."""
import json
from math import isfinite
from unicodedata import category

from scripts import pcm_transient as pcm
from . import exploration, hypothesis_advisor, hypothesis_history, hypothesis_variants, planner, routing, solver_memory
from .evidence import digest

LABELS = {'aspect':'等体积改变板型', 'area':'改变迎热面积', 'thickness':'改变板厚',
          'htc':'改变壁面换热系数', 'fraction':'改变分层比例', 'order':'反转层序',
          'evidence':'待补实验'}


def audit_trial(lab,study,t):
    c=study['campaign']
    base=c['base']
    selected=next((r for r in c['candidates'] if r['factor']==t['factor']),None)
    if selected is None:
        raise ValueError('找不到登记的对照条件。')
    p=exploration.reconstruct(study,selected)
    route=dict(tool='pcm-transient',inputs=p,fingerprint=base['fingerprint'])
    if t.get('origin'):
        route.update(reuse=t['run'],memory=dict(exact=t['origin']))
    w=base['window']
    limit=min(exploration._capacity(p),w['efficiency']*p['hours']*
              min(p['charge_kw'],p['area']*p['delta']*p['htc']/1000))
    window=dict(w,fraction=p['fraction'],upper_kwh=limit)
    try:
        checked=routing.audit(lab,dict(study,route=route,window=window),lab.read(t['run']))
    except OSError as exc:
        raise ValueError('对照原始文件无法读取，暂停派生研究。') from exc
    stored=t.get('audit',study.get('audit'))
    if (not checked['ok'] or digest(checked)!=digest(stored)
            or checked['metrics'][c['metric']]!=t['observed_kwh']):
        raise ValueError('上游对照未通过重新审查。')
    return dict(run=t['run'],inputs=p,fingerprint=base['fingerprint'],window=window,metrics=checked['metrics'])


def anchor(lab,read,s):
    """Trace a derived control back to the original heat study, re-auditing the raw results."""
    parent=read(s['parent'])
    chain=[]
    seen=set()
    while parent.get('investigation')=='contrast':
        if (parent['study'] in seen or parent['project']!=s['project'] or parent['readonly']
                or parent['revision']!=s['revision'] or parent['spec']!=s['spec']
                or parent['status']!='tested' or not parent.get('audit',{}).get('ok')
                or not parent.get('campaign',{}).get('trials')):
            raise ValueError('请选择同版已完成审查的对照。')
        chain.append(parent)
        seen.add(parent['study'])
        parent=read(parent['parent'])
    if parent.get('investigation')!='heat':
        raise ValueError('请从已复核的充热窗口或对照发起新研究。')
    base=exploration.anchor(lab,s,parent,read(parent['parent']))
    for study in reversed(chain):
        c=study['campaign']
        if digest(c['base'])!=digest(base):
            raise ValueError('上游对照条件或判定有变。')
        if c.get('pair'):
            from .paired import compare
            verified={t['factor']:audit_trial(lab,study,t) for t in c['trials']}
            winner=compare(c,c['pair'])['winner']
            if not winner or c['comparison']['winner']!=winner:
                raise ValueError('配对判据有变，请重新复核。')
            base=verified[c['pair'][winner]]
        else:
            t=c['trials'][-1]
            if t.get('supported') is None:
                raise ValueError('原试算结果仍待判断。')
            base=audit_trial(lab,study,t)
    return base


def initialize(lab,read,s):
    cfg=s['inquiry']
    if not isinstance(cfg,dict) or cfg.keys()!={'question','metric','gain_kwh','fixed_material'}:
        raise ValueError('请核对研究问题、指标、最小增量和材料限制。')
    q=cfg['question']
    if (not isinstance(q,str) or not q.strip() or len(q)>400
            or any(category(ch) in ('Cc','Cf','Cs','Zl','Zp') for ch in q)):
        raise ValueError('请用 1 至 400 字的单行文本描述研究问题。')
    metric=cfg['metric']
    gain=cfg['gain_kwh']
    fixed=cfg['fixed_material']
    if (metric not in ('upper_kwh','conservative_kwh') or type(fixed) is not bool
            or type(gain) not in (int,float) or not 0<gain<=1e12 or not isfinite(gain)):
        raise ValueError('请选择库存指标，并填写正的目标增量。')
    base=anchor(lab,read,s)
    before=base['metrics'][metric]
    c=exploration.prepare(s,base,metric,before+gain)
    if not c:
        return
    if gain<=c['tolerance_kwh']:
        return planner.finish(s,'waiting','目标增量没有超过模型筛查线。',
                              f"请先核对误差，或选择大于 {c['tolerance_kwh']:.5g} kWh 的增量。")
    p=base['inputs']
    if fixed and exploration._capacity(p)<c['target_kwh']:
        return planner.finish(s,'blocked','固定材料用量时，名义可用潜热不足。','先核对可用比例或放宽材料限制。')
    history=hypothesis_history.gather(lab,s['project'],s['revision'],p)
    c['context']=dict(question=q,metric=metric,baseline_kwh=before,target_kwh=c['target_kwh'],
        required_kwh=c['required_kwh'],tolerance_kwh=c['tolerance_kwh'],fixed_material=fixed,
        inputs={k:p[k] for k in pcm.FIELDS},efficiency=base['window']['efficiency'],
        ranges=hypothesis_variants.ranges(p,fixed),history=history,
        bounds={k:v for k,v in c['bounds'].items() if type(v) in (float,int,bool)},
        capabilities=dict(screen='一维有限体积预估',review='COMSOL 一维充热双网格，须单独确认',
            available=pcm.available(),
            factors=[*hypothesis_variants.ranges(p,fixed),'order','evidence'],
            limits='空板、线性相变、背面绝热。导热率已经给定。没有放热与整件实测，渗透率不能替代导热率。'))
    planner.finish(s,'draft',f"新假设 · {c['metric_label']}至少提高 {gain:.5g} kWh",
                   '先核对下方研究问题和摘要。可请 Codex 提出实验，也可在本机填写假设。')


def _prior(lab,s,params):
    with lab.store.connect() as db:
        rows=db.execute("""SELECT inputs,state FROM experiments WHERE project=? AND revision=?
            AND json_extract(plugin,'$.id')='pcm-transient'
            AND json_extract(plugin,'$.fingerprint')=? ORDER BY rowid DESC""",
            (s['project'],s['revision'],s['campaign']['base']['fingerprint']))
        return next((r['state'] for r in rows if json.loads(r['inputs'])==params),None)


def check_prior(lab,s,p):
    state=_prior(lab,s,p)
    if state=='running':
        raise ValueError('相同条件正在求解，请等待已有实验。')
    if state and state!='finished':
        raise ValueError('同版同条件上次运行未完成，请先排查求解记录。')
    return state=='finished' or bool(solver_memory.lookup(
        lab,s['project'],s['revision'],'pcm-transient',s['campaign']['base']['fingerprint'],p)['exact'])


def below_target(c,value):
    return value<c['target_kwh']-c['tolerance_kwh']


def screen(lab,s,proposals,author):
    """Check material conservation, numerical reliability and prior experiments locally."""
    c=s['campaign']
    c['author']=author
    p=c['base']['inputs']
    fixed=s['inquiry']['fixed_material']
    seen=[]
    for n,prop in enumerate(proposals,1):
        factor=prop['factor']
        label=f"{n} · {LABELS[factor]}"
        rejected=dict(label=label,proposal=prop)
        if factor=='evidence':
            c['excluded'].append(dict(rejected,reason='需要另行取得证据，未安排计算。'))
            continue
        try:
            trial,changes,condition=hypothesis_variants.build(p,factor,prop['value'],fixed)
            if trial in seen:
                raise ValueError('与本轮其他提案的物理条件相同。')
            seen.append(trial)
            cached=check_prior(lab,s,trial)
            est=exploration._model(trial,exploration._capacity(trial),c['base']['window']['efficiency'])
            value=est[c['metric']]
            rejected.update(condition=condition,predicted_kwh=value)
            if value<=c['baseline_kwh']+c['tolerance_kwh']:
                raise ValueError('预估增益未超过筛查线。')
            if below_target(c,value) and not cached:
                raise ValueError('预估低于检验线，偏差超过筛查余量。')
        except (ValueError,ArithmeticError) as exc:
            c['excluded'].append(dict(rejected,reason=str(exc)))
            continue
        # The machine-checkable hypothesis is always bound to the registered metric.
        # Neither a free-text mechanism nor its truth is inferred from a scalar gain.
        test=f"{condition}，{c['metric_label']}能否达到 {c['target_kwh']:.4f} kWh？"
        c['candidates'].append(dict(factor=f'idea_{n}',label=label,proposal=prop,condition=condition,
            inputs=trial,changes=changes,estimate=est,predicted_kwh=value,cached=cached,
            gain_kwh=value-c['baseline_kwh'],margin_kwh=value-c['target_kwh'],screen=[],
            hypothesis=test,reason='仅检验该数值判据，机理解释仍需独立证据。'))
    c['candidates'].sort(key=lambda r:(not r['cached'],exploration._rank(c,r)))
    if not c['candidates']:
        return planner.finish(s,'waiting','暂无可执行的新对照。','逐项查看筛查原因和待补证据。未启动求解。')
    exploration.plan(lab,s)
