"""Plan one trusted numeric method for a missing quantity, then review its evidence.

The service owns authorization, units, study budgets, revisions and physical limits.
The manifest supplies only applicability, numerical checks and a typed model output.
"""
from fractions import Fraction
from math import isfinite

from plugin_host import bindings
from . import contracts, decisions, planner
from .evidence import digest


_LABELS = {'component_pressure_drop':'部件压降','body_pressure_drop':'泡沫本体压降',
           'hotspot_resistance':'热点热阻'}


def _requirement(spec, plan, m):
    """The question and available evidence determine the gap before comparing cost."""
    decision = plan.get('plan', {})
    if decision.get('state')!='waiting':
        return '当前判据已得出结论或存在工况冲突，无需调用扩展。'
    data = spec['inputs']
    quantity = m['research']['quantity']
    thermal = quantity=='hotspot_resistance'
    if spec['topic']=='foam-heat':
        if ('thermal' if thermal else 'hydraulic') not in decision.get('gaps',[]):
            return '当前待补项与扩展输出不同。'
    if thermal:
        if not {'load_kw','inlet_c','max_temp_c'} <= data.keys():
            return '请先给出热负荷、参考温度和温限。'
        if spec['topic']=='general-heat' and spec.get('origin') and data.get('loop_reference')!='yes':
            return '请先核对参考端与热点测点。'
    elif ('limit_kpa' not in data or not {'flow_l_min','velocity_m_s'} & data.keys()
          or (spec['topic']=='foam-flow' and not data.get('fluid'))):
        return '请先明确流动工况和允许压降。'
    if data.get('measured_match')=='yes' and ('resistance_k_w' if thermal else 'measured_kpa') in data:
        return '已有对应实测值，优先核对该证据。'
    if (quantity=='body_pressure_drop' and spec.get('origin') and 'area_cm2' not in data
            and any(p['fromDesign'].endswith('.velocity_m_s') for p in m['inputs'])):
        return '缺少总截面积，无法将模型表观流速与上游流量对应。'
    return ''


def _rules(m):
    fields={f['key']:f['label'] for f in m['outputs']}
    spec=m['research']
    rules=[fields[spec['output']]+'必须非负，输出须为有限值并满足端口范围。']
    for r in spec['checks']:
        name=fields[r['output']]
        if r['kind']=='range':
            limits=' 且 '.join(f'{op} {r[k]}' for k,op in (
                ('min','≥'),('exclusiveMin','>'),('max','≤')) if k in r)
            rules.append(f'{name} {limits}')
        else:
            rules.append(f"{name}与{fields[r['reference']]}的差值绝对值 ≤ "
                         f"{r['atol']} + {r['rtol']} × 参照值绝对值")
    return rules


def _record_hash(r):
    return digest({k:r[k] for k in ('run','project','revision','state','plugin','inputs','result')})


def _prior(lab,key,revision,m,inputs):
    """Reuse only reviewed records from this exact version and the same trusted bytes."""
    with lab.store.connect() as db:
        records=db.execute("""SELECT json_extract(state,'$.audit.run') run,
                             json_extract(state,'$.audit.record_hash') record_hash
                             FROM studies WHERE project=? AND revision=?
                             AND json_extract(state,'$.investigation')='extension'
                             AND json_extract(state,'$.audit.ok')=1
                             AND json_extract(state,'$.route.fingerprint')=?
                             AND json_extract(state,'$.route.tool')=?
                             ORDER BY rowid DESC""",(key,revision,m['fingerprint'],m['id'])).fetchall()
    for old in records:
        try:
            r=lab.read(old['run'])
            if (r['project']==key and r['revision']==revision and r['state']=='finished'
                    and r['plugin']==m and r['inputs']==inputs and _record_hash(r)==old['record_hash']):
                return r['run'],old['record_hash']
        except (KeyError,ValueError,TypeError,OverflowError):
            continue
    return None,None


def candidates(lab,key,revision,spec,plan):
    """Inspection never executes the plugin. An id is only a deterministic tie-breaker."""
    if spec.get('topic') not in set().union(*contracts.TOPICS.values()):
        return []
    options=[]
    for m in lab.host.discover()[0].values():
        if not m.get('research') or contracts.topic(m)!=spec['topic']:
            continue
        cfg=m['research']
        raw=bindings(spec,m['inputs'])
        quantity=cfg['quantity']
        reason=_requirement(spec,plan,m)
        if not m['enabled']:
            reason='插件未启用或指纹已改变。'
        if not reason and any(spec['inputs'].get(k) not in choices for k,choices in cfg['when'].items()):
            reason='本版未确认该模型的适用条件。'
        if not reason:
            missing=[p['label'] for p in m['inputs'] if p['key'] not in raw]
            if missing:
                reason='请补充'+'、'.join(missing)+'。'
            else:
                try:
                    contracts.validate(m['inputs'],raw)
                except ValueError as exc:
                    reason=str(exc)
        reuse,record_hash=(None,None) if reason else _prior(lab,key,revision,m,raw)
        options.append(dict(tool=m['id'],fingerprint=m['fingerprint'],label=m['name'],layer=m['layer'],
                            version=m['version'],quantity=quantity,quantity_label=_LABELS[quantity],
                            output=cfg['output'],unit=contracts.UNITS[quantity],
                            eligible=not reason,selected=False,reason=reason,assumptions=cfg['assumptions'],
                            cost=cfg['cost'],rules=_rules(m),inputs=raw,reuse=reuse,record_hash=record_hash,
                            bindings=[dict(name=p['label'],value=raw[p['key']],unit=p['unit'])
                                      for p in m['inputs'] if p['key'] in raw]))
    options.sort(key=lambda c:(not c['eligible'],not c['reuse'],c['cost'],c['tool']))
    for rank,c in enumerate(options):
        if not c['eligible']:
            continue
        c['selected']=rank==0
        if c['selected']:
            action='先复核同版记录，无需重复运行。' if c['reuse'] else '输入已齐，按相对开销优先选择。'
            c['reason']='缺少'+_LABELS[c['quantity']]+'。'+action
        else:
            c['reason']='条件匹配。优先复核已有记录，再按开销和插件编号排序。'
    return options


def plan_extension(lab,s):
    s['investigation']='independent'
    options=candidates(lab,s['project'],s['revision'],s['spec'],s['topic_plan'])
    if not options or not options[0]['selected']:
        return False
    route=options[0]
    # A partial measurement remains in the opening plan. Never present it as
    # evidence returned by this new trial, especially after a failed review.
    s.pop('feedback',None)
    s.update(investigation='extension',route=route,status='ready' if route['reuse'] else 'solver',
             summary=('复核已有记录 · ' if route['reuse'] else '建议运行 · ')+route['label'],
             hint=route['reason'],options=[dict(id='inspect',tool=route['tool'],layer=route['layer'],
             label=route['label'],reason=route['reason'],cost=1),planner.option('pause')])
    return True


def audit(lab,s,r):
    """Called after the standard run, version, inputs and fingerprint verification."""
    route=s['route']
    m=lab.host.lookup(route['tool'])
    if (not m.get('research') or not m['enabled'] or r['plugin']!=m
            or contracts.topic(m)!=s['spec']['topic'] or r['result'].get('status')!='estimate'
            or digest(r['inputs'])!=digest(bindings(s['spec'],m['inputs']))
            or r['result'].get('design_values')!=r['inputs']
            or (route['reuse'] and (r['run']!=route['reuse'] or _record_hash(r)!=route['record_hash']))):
        raise ValueError('扩展证据或输入已变化，请重新核对。')
    values=r['result'].get('values')
    review=contracts.audit(m,values)
    review.update(run=r['run'],record_hash=_record_hash(r),usable=review['ok'],sample_eligible=False,
                  metrics={},next='核对扩展的适用条件与未通过的判据。')
    if review['ok']:
        review.update(metrics=dict(value=values[m['research']['output']],unit=route['unit'],
                                   quantity=route['quantity'],sample_eligible=False),
                      next='回代目标工况，保留模型适用范围。')
    return review


def conclude(store,s):
    """Only an audited model estimate can reach this fixed physical boundary."""
    a=s['audit']
    s.pop('feedback',None)
    if not a['ok']:
        return planner.finish(s,'review','扩展结果未通过审查，未回代。',a['reason'])
    data=s['spec']['inputs']
    m=a['metrics']
    x=Fraction(str(m['value']))
    if m['quantity']=='hotspot_resistance':
        temp=Fraction(str(data['inlet_c']))+1000*Fraction(str(data['load_kw']))*x
        limit=data['max_temp_c']
        try:
            hot=float(temp)
            if not isfinite(hot):
                raise OverflowError
        except OverflowError:
            a.update(ok=False,usable=False,reason='温度换算超出有限数值范围。')
            return planner.finish(s,'review',a['reason'],'请检查热阻和热负荷单位。')
        satisfied=temp<=Fraction(str(limit))
        reported=f'估算温度 {hot:.7g} °C，温限 {limit} °C'
        physical=dict(hot_c=hot)
    else:
        limit=data['limit_kpa']
        satisfied=x<=Fraction(str(limit))
        reported=f"{_LABELS[m['quantity']]}估算 {m['value']:.7g} kPa，上限 {limit} kPa"
        physical=dict(pressure_kpa=m['value'])
    status='screened' if satisfied else 'blocked'
    summary=reported+('。模型初筛通过。' if satisfied else '。该模型下超限。')
    hint='请用同工况整件实测核验模型假设。' if satisfied else '先复核假设与超限项，再调整方案。'
    feedback=decisions.model_feedback(store,s['spec'],status='feasible' if satisfied else 'infeasible',**physical)
    if feedback:
        feedback.update(run=a['run'],quantity=m['quantity'],assumptions=s['route']['assumptions'])
        previous=s['topic_plan'].get('replay') or {}
        if (previous.get('evidence')=='measured' and previous.get('origin')==feedback['origin']
                and feedback['status']=='insufficient' and not feedback.get('skipped')):
            # The sibling measurement guides what to request next, but is
            # never combined with an estimate to certify the assembly.
            for gap,key,quantity,unit in [('hydraulic','drop_kpa','整件压降','kPa'),
                                          ('thermal','hot_c','实测热阻折算温度','°C')]:
                if gap in feedback['gaps'] and key in previous:
                    feedback['gaps'].remove(gap)
                    feedback['next']=(f"本版已有{quantity} {previous[key]:.7g} {unit}。"
                                      f"请用同工况整件实测核验{_LABELS[m['quantity']]}。")
        s['feedback']=feedback
        hint=feedback['next']
        if feedback.get('skipped'):
            status='review'
            summary=feedback['summary']
        elif feedback['status']=='infeasible' and satisfied:
            status='blocked'
            summary=feedback['summary']
    planner.finish(s,status,summary,hint)
