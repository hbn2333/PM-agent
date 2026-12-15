"""Numeric plugin contracts. Only the host interprets applicability and check rules."""
from fractions import Fraction
import math
import operator
import re
import sys

import topics


KEY = re.compile(r'[a-z][a-z0-9_-]{0,47}')
TOPICS = {
    'component_pressure_drop': frozenset(('general-flow','foam-heat')),
    'body_pressure_drop': frozenset(('foam-flow',)),
    'hotspot_resistance': frozenset(('general-heat','foam-heat')),
}
UNITS = {'component_pressure_drop':'kPa','body_pressure_drop':'kPa','hotspot_resistance':'K/W'}
# A plugin gets only the operating inputs it declared. Target limits and
# measurements used to accept the component stay on the host side.
_INPUTS = {
    'general-flow': {'flow_l_min','area_cm2','length_mm','viscosity_mpa_s','density_kg_m3'},
    'general-heat': {'load_kw','inlet_c','flow_l_min','area_cm2','htc_w_m2k'},
    'foam-flow': {'flow_l_min','area_cm2','velocity_m_s','length_mm','k_m2','viscosity_mpa_s',
                  'pitch_mm','ratio'},
    'foam-heat': {'load_kw','inlet_c','flow_l_min'},
}


def text(value, limit=500):
    if not isinstance(value,str) or not value.strip() or len(value)>limit:
        raise ValueError('文本字段缺失、为空或超长')
    value.encode('utf-8')
    return value


def number(v):
    if type(v) not in (int,float) or abs(v)>sys.float_info.max or not math.isfinite(v):
        raise ValueError('参数必须是有限实数')
    return v


def validate(ports, values):
    if not isinstance(values,dict) or values.keys()!={p['key'] for p in ports}:
        raise ValueError('输入或输出的字段与清单不一致')
    for p in ports:
        val=number(values[p['key']])
        if val<=p.get('exclusiveMin',-math.inf) or not p.get('min',-math.inf)<=val<=p.get('max',math.inf):
            raise ValueError(f"{p['label']} 超出适用范围")


def _bounds(port):
    if 'exclusiveMin' in port and ('min' in port or number(port['exclusiveMin']) >= number(port.get('max',sys.float_info.max))):
        raise ValueError('严格下限不能与下限并用，且须低于上限')
    if number(port.get('min',-sys.float_info.max))>number(port.get('max',sys.float_info.max)):
        raise ValueError('字段最小值大于最大值')


def validate_ports(m):
    """The same v1 numeric schema applies at discovery and at evidence review."""
    required={'key','label','unit'}
    allowed=required|{'min','max','exclusiveMin','fromDesign'}
    for side in ('inputs','outputs'):
        ports=m.get(side)
        if not isinstance(ports,list) or not 1<=len(ports)<=20:
            raise ValueError('每类接口需要 1 至 20 个字段')
        seen=set()
        for p in ports:
            if not isinstance(p,dict) or not required<=p.keys()<=allowed:
                raise ValueError('字段必须声明标识、名称与单位')
            k=text(p['key'],48)
            if not KEY.fullmatch(k) or k in seen:
                raise ValueError('字段标识无效或重复')
            seen.add(k)
            text(p['label'],60)
            text(p['unit'],32)
            if 'fromDesign' in p:
                text(p['fromDesign'],48)
                if side!='inputs':
                    raise ValueError('仅输入可引用设计工况')
            _bounds(p)


def topic(m):
    """Return the one research topic providing all inputs of a validated manifest."""
    return m['inputs'][0]['fromDesign'].split('.')[1]


def _binding(m,quantity,when):
    refs=set()
    for p in m['inputs']:
        ref=p.get('fromDesign')
        if not isinstance(ref,str) or ref in refs:
            raise ValueError('每个研究输入都须引用不同的工况字段')
        refs.add(ref)
    first=m['inputs'][0]['fromDesign'].split('.')
    if len(first)!=3 or first[1] not in TOPICS[quantity]:
        raise ValueError('物理量与研究主题不匹配')
    key=topic(m)
    incoming={ref.split('.')[-1] for ref in refs}
    if quantity=='component_pressure_drop' and 'flow_l_min' not in incoming:
        raise ValueError('整件压降模型必须接收目标流量')
    if quantity=='body_pressure_drop' and not incoming & {'flow_l_min','velocity_m_s'}:
        raise ValueError('本体压降模型必须接收流量或表观流速')
    fields=next(t['fields'] for t in topics.catalog() if t['id']==key)
    options={f['key']:f['options'] for f in fields if f['type']=='select'
             and f['key'] not in ('measured_match','loop_reference','ideal_darcy')}
    if not isinstance(when,dict) or when.keys()-options.keys():
        raise ValueError('适用条件须对应本主题的枚举字段')
    for selector,allowed in when.items():
        if (not isinstance(allowed,list) or not allowed
                or any(not isinstance(v,str) or v not in options[selector] for v in allowed)
                or len(set(allowed))!=len(allowed)):
            raise ValueError('适用条件存在空值、重复或不支持的选项')
    permitted={'research.'+key+'.'+f['key']:f for f in fields
               if f['type']=='number' and f['key'] in _INPUTS[key]}
    for p in m['inputs']:
        field=permitted.get(p['fromDesign'])
        if not field or p['unit']!=field['unit']:
            raise ValueError('仅可读取同一研究主题下单位匹配的工况参数')
        # Inputs submitted by API or saved in an older version may still have
        # values even when their fields are now hidden in the workbench.
        gate=field.get('when')
        if gate and when.get(gate['key'])!=[gate['value']]:
            raise ValueError(f"须声明 {gate['key']} 为 {gate['value']} 才能引用 {field['key']}")
        if field['key']=='k_m2' and when.get('darcy')!=['yes']:
            raise ValueError('引用 K 须限定该工况通过达西适用性确认')


def _rule(rule,outputs):
    if not isinstance(rule,dict) or not isinstance(rule.get('output'),str) or rule['output'] not in outputs:
        raise ValueError('审查规则需指向已声明的输出')
    if rule.get('kind')=='range':
        keys=rule.keys()-{'kind','output'}
        if not keys or keys-{'min','max','exclusiveMin'}:
            raise ValueError('区间审查至少需要一项有效边界')
        _bounds(rule)
    elif rule.get('kind')=='agreement':
        if rule.keys()!={'kind','output','reference','rtol','atol'}:
            raise ValueError('一致性审查需声明参考量和两项容差')
        other=rule['reference']
        if (not isinstance(other,str) or other==rule['output']
                or outputs.get(other)!=outputs[rule['output']]):
            raise ValueError('参考量须与审查量不同且单位一致')
        if not 0<=number(rule['rtol'])<=.1 or number(rule['atol'])<0:
            raise ValueError('相对容差限于 0 至 0.1，绝对容差不能为负')
    else:
        raise ValueError('未支持的审查规则')


def _validate_manifest(m):
    validate_ports(m)
    r=m['research']
    if not isinstance(r,dict) or r.keys()!={'quantity','output','when','checks','assumptions','cost'}:
        raise ValueError('请核对研究声明的必填字段')
    quantity=r['quantity']
    if not isinstance(quantity,str) or quantity not in TOPICS:
        raise ValueError('不支持的研究物理量')
    if type(r['cost']) is not int or not 1<=r['cost']<=100:
        raise ValueError('研究开销须为 1 至 100 的整数')
    text(r['assumptions'])
    _binding(m,quantity,r['when'])
    outputs={p['key']:p['unit'] for p in m['outputs']}
    if outputs.get(r['output'])!=UNITS[quantity]:
        raise ValueError('研究输出及其单位必须与物理量匹配')
    rules=r['checks']
    if not isinstance(rules,list) or not 1<=len(rules)<=20:
        raise ValueError('须声明 1 至 20 项审查规则')
    for i,rule in enumerate(rules):
        _rule(rule,outputs)
        if rule in rules[:i]:
            raise ValueError('审查规则重复')


def validate_manifest(m):
    """Check the research section in addition to the standard v1 port schema."""
    try:
        _validate_manifest(m)
    except (AttributeError,TypeError,KeyError,IndexError,StopIteration):
        raise ValueError('请核对研究声明和数值接口') from None


def _reading(value,port,passed):
    unit=port['unit']
    # Keep the full value on rejection, even just beyond a printed limit.
    text=f'{value:.9g}' if passed else str(value)
    return text if unit=='1' else f'{text} {unit}'


def _check(rule,values,ports):
    key=rule['output']
    port=ports[key]
    v=values[key]
    if rule['kind']=='range':
        limits=[]
        ok=True
        for k,op,test in [('min','≥',operator.ge),('exclusiveMin','>',operator.gt),('max','≤',operator.le)]:
            if k not in rule:
                continue
            bound=rule[k]
            limits.append(f'{op} {bound}')
            ok &= test(v,bound)
        return dict(name=port['label']+'范围',value=_reading(v,port,ok)+'，要求 '+' 且 '.join(limits),passes=ok)
    ref=rule['reference']
    # Compare the original decimal values, avoiding rounding of display strings
    # and overflow in the difference of two finite floats.
    x,y,rtol,atol=(Fraction(str(z)) for z in (v,values[ref],rule['rtol'],rule['atol']))
    ok=abs(x-y)<=atol+rtol*abs(y)
    pair=_reading(v,port,ok)+' 与 '+_reading(values[ref],port,ok)
    return dict(name=f"{port['label']}与{ports[ref]['label']}一致性",passes=ok,
                value=f"{pair}，相对容差 {rule['rtol']}，绝对容差 {rule['atol']}")


def audit(m,values):
    """Recheck outputs at adoption time, without executing any extension code."""
    try:
        validate_manifest(m)
        validate(m['outputs'],values)
    except (ValueError,TypeError,KeyError,OverflowError) as exc:
        return dict(ok=False,checks=[dict(name='清单与输出',value=str(exc),passes=False)],
                    reason='清单或输出未通过校验。')
    r=m['research']
    key=r['output']
    ports={p['key']:p for p in m['outputs']}
    ok=values[key]>=0
    checks=[dict(name=ports[key]['label']+'非负',value=_reading(values[key],ports[key],ok),passes=ok)]
    checks.extend(_check(rule,values,ports) for rule in r['checks'])
    failed=[c['name'] for c in checks if not c['passes']]
    reason='未通过'+'、'.join(failed)+'。' if failed else '输出与声明的数值判据一致，仅限模型估算。'
    return dict(ok=not failed,checks=checks,reason=reason)
