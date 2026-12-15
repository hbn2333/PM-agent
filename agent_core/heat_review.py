"""Falsify a charging-window claim independently of the solver's completion flag."""
from math import isclose, isfinite


def downstream(spec,index,stock):
    """Relax all future storage and power bounds, preserving the initial schedule.

    With constant efficiency, unlimited capacity and no holding loss, banking
    every surplus and serving every deficit as early as possible minimizes
    total unmet heat. Any remaining shortfall is a lower bound for that start.
    """
    rows=[dict(period=index,inventory=stock,missing=0)]
    first=None
    total=0.
    for i,p in enumerate(spec['periods'][index:],index+1):
        net=p['hours']*(p['supply']-p['demand'])
        stock+=max(net,0)*spec['efficiency']
        load=max(-net,0)
        gap=0. if isclose(stock,load,rel_tol=1e-12) else max(0,load-stock)
        stock=max(0,stock-load)
        total+=gap
        if gap and first is None:
            first=i
        rows.append(dict(period=i,inventory=stock,missing=gap))
    return dict(first_gap=first,missing_kwh=total,rows=rows)


def _check(condition,message):
    if not condition:
        raise ValueError(message)


def _num(x):
    _check(type(x) in (int,float) and isfinite(x) and x>=0,'充热时序有无效数值。')
    return x


def _near(x,y):
    return isclose(x,y,rel_tol=1e-7,abs_tol=1e-8)


def review_heat(inputs,window,result):
    try:
        return _audit(inputs,window,result)
    except (ArithmeticError,TypeError,ValueError,KeyError,IndexError,AttributeError) as e:
        message=str(e) if isinstance(e,ValueError) else '充热记录缺少必需数据。'
        return dict(ok=False,usable=False,reason=message,next='核对原始时序、单位和求解日志。',metrics={})


def _audit(p,w,r):
    _check(r['ok'] is True and r['inputs']==p and r['hours']==p['hours'],'求解条件或时间窗不符。')
    rows=r['rows']
    _check(isinstance(rows,list) and len(rows)==17,'充热时序样点不完整。')
    f=p['fraction']
    eps=p['eps_a']*f+p['eps_b']*(1-f)
    volume=p['area']*p['thickness']*1e-3
    latent_max=volume*eps*p['latent']*p['density']/3600
    sensible_max=volume*(eps*p['density']*p['pcm_cp']+(1-eps)*3450000)*p['delta']/3.6e6
    cap=min(p['charge_kw'],p['htc']*p['delta']*p['area']/1000)
    prev_time=prev_heat=0
    for i,row in enumerate(rows):
        t,power,heat,latent,sensible,usable=map(_num,row)
        _check(_near(t,p['hours']*(i/16)**2),'时序与预设网格不符。')
        _check(power<=cap*1.00001 and (i or _near(power,cap)),'输入功率超限或初值不符。')
        _check(-1e-8<=heat-prev_heat<=cap*(t-prev_time)*1.00001+1e-8,'累计输入与可用功率不符。')
        _check(latent<=latent_max*1.0001 and sensible<=sensible_max*1.0001,'储热量超过当前板型的热容量。')
        _check(_near(latent*p['utilization'],usable),'可用潜热折算不符。')
        _check(abs(heat-latent-sensible)<=max(1e-7,.005*heat),'累计输入与显热、潜热不平衡。')
        prev_time,prev_heat=t,heat
    for k,value in zip(('input_kwh','latent_kwh','sensible_kwh','usable_kwh'),row[2:]):
        _check(_near(_num(r[k]),value),'汇总热量与末时刻记录不符。')
    coarse=_num(r['coarse_usable_kwh'])
    _check(usable>0 and abs(coarse-usable)<=.005*usable and
           _num(r['balance_error'])<=.005 and _num(r['refinement_error'])<=.005,
           '网格或守恒检查超出 0.5% 审查线。')
    # Do not multiply system efficiency and the board's usable fraction twice.
    upper=min(heat*w['efficiency'],latent,latent_max*p['utilization'])
    conservative=min(upper,usable)
    need=w['required_kwh']
    gap=max(0,need-upper)
    possible=upper>=need or _near(upper,need)
    robust=conservative>=need or _near(conservative,need)
    metrics=dict(upper_kwh=upper,gap_kwh=gap,possible=possible,conservative_pass=robust,
                 conservative_kwh=conservative,input_kwh=heat,latent_kwh=latent,sensible_kwh=sensible,
                 balance_error=r['balance_error'],refinement_error=r['refinement_error'],rows=rows)
    if not possible:
        reason=f"第一个充热窗口最多计入 {upper:.4g} kWh，比目标少 {gap:.4g} kWh。"
        follow='先核对热源温差、换热边界与充热时长。该假设下不能沿用稳态方案。'
    elif not robust:
        reason='乐观上限未排除该方案，按已熔潜热折算仍不足。'
        follow='补测可释放热量和有效相变温区，核对可用比例的定义。'
    else:
        reason='在给定假设下，首个窗口的充热量达到目标。'
        follow='继续查找整件放热功率、出口温度和周期记录。'
    return dict(ok=True,usable=True,reason=reason,next=follow,metrics=metrics)
