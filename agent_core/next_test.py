"""Translate a system deficit into an observable test, without using a fitted property."""
from math import isclose

from .pressure import _hydraulics, _q, _value
from .supply_limits import analyze


def heat(spec,window,inputs,upper,conservative):
    bounds=analyze(spec,window,inputs)
    floor=bounds['required_floor_kwh']
    ceiling=bounds['conservative_ceiling_kwh']
    def shortfall(value):
        return 0 if isclose(value,floor,rel_tol=1e-10,abs_tol=1e-10) else max(0,floor-value)
    optimistic,low=shortfall(upper),shortfall(conservative)
    if optimistic:
        action='change_charge'
        reason='即使按库存上限，后续仍会缺热。优先调整充热时间或供热边界，再核对整周期。'
    elif low:
        action='measure_release'
        reason='两种估计会改变缺热判断。按原充热窗口做整件放热试验，测量目标温区内能实际释放的热量。'
    else:
        action='verify_power'
        reason='两种估计都达到能量下限。优先核对整件放热功率、出口温度和周期损失。'
    return dict(action=action,minimum_kwh=floor,binding_period=bounds['binding_period'],
                supply_limited=shortfall(ceiling)>0,conservative_ceiling_kwh=ceiling,
                minimum_input_kwh=floor*bounds['supply_kwh']/ceiling,
                conservative_gap_kwh=low,upper_gap_kwh=optimistic,reason=reason)


def _plate(spec,target):
    # This boundary depends on the circuit alone. Never infer a sample K from
    # an ideal strut calculation, or require equal K for two different layers.
    speed,available,costs=_hydraulics(spec,target)
    if available<=0:
        return None
    return dict(action='measure_plate',max_plate_kpa=_value(_q(spec['pump'])-_q(spec['other'])),
                porous_budget_kpa=_value(available/1000),min_keq_m2=_value(sum(costs.values())/available),
                speed_m_s=_value(speed),flow_l_min=spec['flow'],inlet_c=spec['inlet'],
                reason='先查同流量整件压降和热点。缺少整件数据时，测两层在指定流向的压降曲线，核实工作点处的线性范围。')


def pressure_priority(audit):
    """Bound the effect of eliminating both porous losses at the same flow rate."""
    m=audit.get('metrics',{})
    if not (audit.get('ok') and audit.get('usable') and audit.get('sample_eligible') is False
            and m.get('sample_eligible') is False and m.get('plate',0)>0):
        return {}
    porous=m['dp1']+m['dp2']
    extra=m['plate']-porous
    if extra>porous:
        priority='extra'
        reason='假设压降主要来自板内附加损失。先核实该项和整件热点，再决定是否继续改骨架。'
    else:
        priority='porous'
        reason='优先测量两层在实际流向和工作流速下的压降曲线，确认线性范围，再核对整件压降和热点。'
    return dict(priority=priority,porous_loss_pa=porous*1000,porous_share=porous/m['plate'],reason=reason)


def annotate(s):
    """Provide the same decision aid on new and archived reports, without altering evidence."""
    s.pop('next_test',None)
    kind=s.get('investigation')
    if kind=='heat' and s['status'] in ('blocked','conditional') and s.get('audit',{}).get('ok'):
        m=s['audit']['metrics']
        s['next_test']=heat(s['spec'],s['window'],s['route']['inputs'],m['upper_kwh'],m['conservative_kwh'])
    elif kind=='flow' and s.get('match',{}).get('status')=='missing' and s['status'] in ('review','waiting'):
        plan=_plate(s['spec'],s['hydraulics'])
        if plan:
            plan.update(pressure_priority(s.get('component',{}).get('audit',{})))
            s['next_test']=plan
    return s
