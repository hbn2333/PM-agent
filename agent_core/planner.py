"""Pure decisions. Only the orchestrator can resolve a capability or spend budget."""
from math import isfinite

from .reviewer import suggest_fraction
from .retiming import candidates

# Ordered by the value of resolving the next unknown, not by candidate performance.
# Costs count reviewed steps, including reading a prior run. No solver is implicit.
CAPABILITIES = {
    'baseline': ('复核已有板型', 'copper-pcm', 'component', '检查原初筛是否与本版目标、物性和热阻相符。'),
    'challenge': ('检查可用比例下限', 'copper-pcm', 'component', '只改变可用比例，检查容量结论是否反转。'),
    'adjust': ('调整 A 层占比', 'copper-pcm', 'component', '保持下限及其余输入，检验新的层厚能否同时满足两个目标。'),
    'replay': ('回到储热站复核', 'dispatch', 'system', '将容量和假设端口上限代回每个时段，核查缺热、库存和能量收支。'),
    'nominal': ('先核对原工况时序', 'dispatch', 'system', '核对原板型在名义输入下的供需时序，保留对下限的检查。'),
    'retime': ('检查能否重排充热窗口', 'dispatch', 'system', '原容量与功率目标相互依赖。用新板的端口上限重算时序，核查能否避免改变层厚。'),
    'pause': ('先补证据', 'researcher', 'review', '暂停计算，先核对数据来源、温区和假设。'),
}


def option(key):
    label,tool,layer,reason = CAPABILITIES[key]
    return dict(id=key,label=label,tool=tool,layer=layer,reason=reason,cost=int(key!='pause'))


def finish(s,status,summary,hint):
    s.update(status=status,summary=summary,hint=hint,options=[],advice=None)


def _plan(s,summary,*choices):
    ready=[option(k) for k in choices]
    status='approval' if choices[0]=='adjust' else 'ready'
    hint=ready[0]['reason']
    if s['used']>=s['budget']:
        status='budget'
        hint='本轮步数已用完。增加预算后从当前证据继续。'
    s.update(status=status,summary=summary,options=ready+[option('pause')],hint=hint)


def latest(s):
    return next((s['facts'][k] for k in ('adjust','challenge','baseline') if k in s['facts']),None)


def current_plate(s,action):
    m=latest(s)
    if action=='retime':
        return next(c for c in m['cases'].values() if c['name']==s['retime_name'])
    if action=='replay' and m['uniform']:
        return next(c for c in m['cases'].values() if c['name']==s['selected'])
    return m['cases']['layered']


def plan(s):
    """Recompute runnable and blocked actions from current evidence after every review."""
    s.update(advice=None,proposed=None)
    base=s['system']
    if base['status']=='feasible':
        return finish(s,'met',base['summary'],base['next']+' 无需新增孔尺度计算。')
    if base['status']=='infeasible':
        return finish(s,'blocked',base['summary'],base['next'])
    if s['kind']!='storage':
        return finish(s,'waiting',base['summary'],base['next'])
    if not s['seed']:
        return finish(s,'waiting','缺少可复核的部件记录。','优先查同工况整件数据。若需要板型初筛，请先登记材料参数与来源。')
    facts=s['facts']
    if 'baseline' not in facts:
        return _plan(s,'找到同版泡沫铜初筛记录，先检查能否复用。','baseline')
    if s.get('replay'):
        r=s['replay']
        if not r['feasible']:
            return finish(s,'blocked',f"代回原供需后仍缺热 {r['missing_kwh']:.5g} kWh。",
                          '核对缺热时段和允许的充放热窗口，先调整部件或供需。')
        prefix=f"{s['selected']}未通过独立指标初筛，但重排充热后可覆盖缺热。" if s.get('retime',{}).get('feasible') else ''
        return finish(s,'conditional',prefix+'按假设端口能力，各时段均无缺热。仍需整件验证。',
                      '先查同温区整件的充放热功率和出口温度时序。若缺少数据，再考虑瞬态模型。')
    m=latest(s)
    if s['lower'] is not None and 'challenge' not in facts:
        choices=['challenge']
        if m['candidate'] and not s.get('nominal'):
            choices.append('nominal')
        return _plan(s,f"原分层板的可用比例至少需 {m['min_utilization']:.3%}。"
                     f"在假设下限 {s['lower']:.3%} 处复核。",*choices)
    # Combinations rejected by the original charge peak may still work with earlier charging.
    tried={r['name'] for r in s.get('attempts',[])}
    for case in candidates(s['spec'],s['targets'],m['cases']):
        if case['name'] not in tried:
            s['retime_name']=case['name']
            return _plan(s,f"{case['name']}未过初筛，但调整充热窗口可能改变结论。先核对供需。",'retime')
    if m['uniform'] or m['candidate']:
        name=m['uniform'][0] if m['uniform'] else '分层板'
        if 'adjust' in facts and not m['candidate']:
            return finish(s,'review','调整后未达到预期。','请核对占比和有效区间。')
        s['selected']=name
        return _plan(s,f"{name}通过当前容量和稳态导热初筛。核对各时段能否供足热量。",'replay')
    if 'adjust' in facts:
        return finish(s,'review','调整后的结果与预测不符。','请复核计算条件和板型区间。')
    bounds=m['fraction_range']
    f=suggest_fraction(bounds,m['fraction']) if bounds is not None else None
    if f is None or not isfinite(f) or f==m['fraction']:
        return finish(s,'waiting','仅调整分层比例无法给出可复核的候选。',
                      '先核对有效潜热、面积和允许温差，再考虑调整总厚度或更换材料。')
    s['proposed']=f
    issue=('容量' if m['capacity_kwh']<s['targets']['capacity_kwh'] else '稳态导热量级')
    condition='在假设下限处' if 'challenge' in facts else '按名义参数'
    return _plan(s,f"{condition}，原分层板{issue}不足。建议试算 A 层占比 {f:.2%}。",'adjust')


def model_input(s):
    # Do not send source labels, paths, identifiers, notes or raw project text.
    values=dict(s['targets'],budget_left=s['budget']-s['used'],lower=s.get('lower'),
                proposed=s.get('proposed'))
    m=latest(s)
    if m:
        selected=current_plate(s,s['options'][0]['id'])
        values.update(fraction=selected['fraction'],utilization=m['utilization'],
                      capacity_estimate=selected['capacity_kwh'],power_estimate=selected['power_kw'],
                      min_utilization=m['min_utilization'] if selected['name']=='分层 A+B' else None)
    options=[{k:row[k] for k in ('id','label','reason','cost')} for row in s['options']]
    return options,{k:v for k,v in values.items() if v is not None}
