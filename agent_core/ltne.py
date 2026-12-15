"""Decide whether resolving the two phases changes a steady thermal screening decision."""
from math import isclose
from scripts import ltne_study as batch


def plan(previous,media):
    src=previous['inputs']
    p={k:src[k] for k in batch.BOUNDS.keys()-{'limit'}}
    p.update(limit=previous['limit_c'],ratios=src['ratios'],k=src['k'],
             eps=[m['porosity'] for m in media],g_values=list(batch.G),
             challenge=dict(flow=4.5/60000,power=700.,pulse=1.))
    batch.validate(p)
    if ([m['ratio'] for m in media]!=p['ratios'] or any(
            not isclose((1-e)*p['cv_cu']+e*p['cv_f'],c,rel_tol=1e-8)
            for e,c in zip(p['eps'],src['cv']))):
        raise ValueError('两相热容与单温模型不匹配。')
    return dict(inputs=p,question=f"分开求铜与水的温度后，{p['power']:g} W 下的 {p['limit']:g} ℃ 判定和杆径排序会变吗？",
        controls='集中热源边长为板宽的一半。保持总导热系数、总热容和面板不变，水相导热取孔隙率乘 0.6 W/(m·K)，'
                 '铜相取余量。另在 4.5 L/min、700 W、1 s 做同模型迁移检查。',
        criterion=f'面内网格 {batch.GRIDS[0]} 和 {batch.GRIDS[1]}。能量误差 ≤0.5%，时间步及强耦合回归误差 ≤1%，'
                  '两网格热点温升差 ≤5%。按稳态温限决策，两种材料允许取不同 g。若判定随 g 或网格改变，先补数据。'
                  '若两板均无解，停止当前选型的微观细化。',
        scope='理想饱和泡沫、均匀达西速度、恒物性和完美接触。g 为假设的体积换热系数，不能由整板 h 直接换算。'
              '仅考察四个取值，线性推算的温限负载只用于热学筛查，未复核并联分流、泵压或实物安全性。')


def screen(power,envelopes):
    states=['通过' if power<=min(values) else '超限' if power>max(values) else '待定'
            for values in envelopes]
    if '待定' in states:
        action,decision,nxt='measure','需补证据','先区分网格误差和模型差异，再测定候选骨架的相间换热或实测热点。'
    elif states==['超限','超限']:
        action,decision,nxt='reject_both','两板均超限','停止为该负载细化孔尺度，回到部件或系统层调整散热面积、热源分布或分流。'
    elif states==['通过','通过']:
        action,decision,nxt='pass_both','两板均满足热筛查','停止热学细化，比较实际流路的压降和成本。'
    else:
        action,decision,nxt='keep_one','只保留 '+('AB'[states.index('通过')]),'先复核保留方案的实际压降和实验热边界。'
    return dict(power=power,action=action,decision=decision,next=nxt,
        reason='，'.join(f'{label} {state}（{min(xs):.1f}–{max(xs):.1f} W）'
                        for label,state,xs in zip('AB',states,envelopes))+'。范围覆盖单温基准和两档网格的双温试算。')


def _evaluate(p,task,data,baseline):
    ti=p['inlet']
    def cell(i,v):
        keep={key:v[key] for key in ('steady_c','pulse_c','delta_steady_k','delta_pulse_k') if key in v}
        return dict(keep,ratio=p['ratios'][i],limit_w=(p['limit']-ti)*p['probe_power']/(v['steady_c']-ti))
    base=[cell(i,v) for i,v in enumerate(baseline)]
    def row(n,g):
        return dict(g=g,arms=[cell(i,data[task,i,n,g]) for i in range(2)])
    coarse,fine=([row(n,g) for g in batch.G] for n in batch.GRIDS)
    strong=row(48,batch.STRONG)
    def deviation(a,b):
        return max(abs(x[key]-y[key])/(y[key]-ti) for x,y in zip(a,b) for key in ('steady_c','pulse_c'))
    grid=max(deviation(a['arms'],b['arms']) for a,b in zip(coarse,fine))
    recovery=deviation(strong['arms'],base)
    if grid>.05 or recovery>.01:
        raise ValueError(f'热点温升网格差 {grid:.2%}，强耦合回归差 {recovery:.2%}，须复核网格或方程。')
    # Each material may have a different g. Compare envelopes, not only matched rows.
    all_rows=coarse+fine
    loads=[[r['arms'][i]['limit_w'] for r in all_rows] for i in (0,1)]
    envelopes=[xs+[b['limit_w']] for xs,b in zip(loads,base)]
    q=p if task=='main' else p[task]
    outcome=screen(q['power'],envelopes)
    outcome['decision']=f"{q['power']:g} W · {outcome['decision']}。"+outcome['reason']
    gap=max(a['delta_steady_k'] for r in fine for a in r['arms'])
    delta=max(a['delta_pulse_k'] for r in fine for a in r['arms'])
    ranking='B' if min(loads[1])>max(loads[0]) else 'A' if min(loads[0])>max(loads[1]) else 'conditional'
    same_g=all(r['arms'][1]['limit_w']>r['arms'][0]['limit_w'] for r in all_rows)
    changes=[max(abs(a[key]-b[key])/(b[key]-ti) for r in fine for a,b in zip(r['arms'],base))
             for key in ('steady_c','pulse_c')]
    outcome.update(rows=fine,baseline=base,grid=grid,recovery=recovery,ranking=ranking,
        revisions=[
            dict(label='用单温模型预测热点',verdict='对 g 敏感' if max(changes)>.05 else '本组偏差在 5% 内',
                 reason=f'双温与单温的稳态、关断热点温升最大相对差为 {changes[0]:.1%}、{changes[1]:.1%}。'
                        f'泡沫内同点铜水最大温差分别为 {gap:.2f} K、{delta:.2f} K。'),
            dict(label='杆径排序',verdict='取决于相间换热' if ranking=='conditional' else ranking+' 在试算中领先',
                 reason=('两板采用相同 g 时，B 的稳态温限负载在每档都更高。' if same_g else '同一 g 下 B 未始终领先。')
                        +('允许两板 g 不同时，负载范围重叠，无法据此选定杆径。' if ranking=='conditional'
                          else '允许两板 g 不同后，这些试算范围仍未重叠。'))],
        scenarios=[dict(screen(w,envelopes),label=label) for label,w in
                   [('直接求解',p['probe_power']),('中间负载',p['challenge']['power']),('设计负载',p['power'])]])
    return outcome


def review(plan,reference,record):
    p=plan['inputs']
    raw=record['result']
    samples=batch.verified(p,raw,record['run'])
    data={(r['task'],r['arm'],r['conditions']['n'],r['conditions'].get('g')):r['values'] for r in samples}
    base=[]
    for name in ('spot_a','spot_b'):
        original,=[r['values'] for r in reference if r['name']==name and r['conditions']['n']==48]
        base.append(original)
    result=_evaluate(p,'main',data,base)
    check=_evaluate(p,'challenge',data,[data['challenge',i,48,None] for i in (0,1)])
    inputs={k:p[k] for k in ('limit','ratios','probe_power','inlet')}
    check.update(label='改变流量、负载和脉冲时长',inputs=dict(inputs,**p['challenge']),
                 scope='复用同一组材料与求解器。新工况另算单温基准，未做独立实验验证。')
    grid=max(result['grid'],check['grid'])
    strong=max(result['recovery'],check['recovery'])
    energy=max(r['values']['balance'] for r in samples)
    detail=(f'{len(samples)} 组数值解。最大能量误差 {energy:.2g}，两档网格热点温升最大差 {grid:.2%}，'
            f'g = 10¹² W/(m³·K) 时与同网格单温解最大差 {strong:.3%}。显示较细网格，单温基准取 n = 48。')
    result.update(challenge=check,scope=plan['scope'],audit=dict(ok=True,detail=detail),
                  raw_digest=raw['raw_digest'],sample_eligible=False)
    return result
