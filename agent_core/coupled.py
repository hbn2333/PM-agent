"""Fit on uniform heating only. Keep plate, COMSOL and finite-volume evidence separate."""
from math import isfinite
from zipfile import BadZipFile
from scripts import conjugate
from .evidence import digest


def plan(thermal,comparison):
    t=thermal['trial']
    c=t['plan']['conditions']
    s=thermal['spec']
    h=comparison['hydraulics']
    arms=comparison['comparison']['arms']
    media=t['result']['media']
    axis=arms[0]['cell']['axis']
    if ([a['cell']['ratio'] for a in arms]!=[m['ratio'] for m in media] or axis not in ('x','y')
            or any(a['cell']['axis']!=axis for a in arms) or c['power']!=s['load']*1000):
        raise ValueError('当前模板只支持沿板面同向流动的同一对水冷骨架与一致的设计负荷。')
    low,high=sorted(r['max_c'] for r in t['result']['sensitivity'])
    priority='boundary' if low<=s['max_temp']<high else 'mechanism'
    p=conjugate.validate(dict(side=c['side'],face=c['face'],depth=c['thickness'],
        inlet=s['inlet'],power=c['power'],probe_power=min(200.,c['power']/10),flow=s['flow']/60000,
        mu=h['mu']/1000,k_cu=c['k_s'],cv_cu=c['cv_s'],cv_f=c['cv_f'],old_h=c['h'],
        ratios=[m['ratio'] for m in media],permeability=[a['grids'][-1]['k_m2'] for a in arms],
        k=[m['k_w_mk'] for m in media],cv=[m['cv'] for m in media],pulse=c['pulse'],fraction=c['fraction']))
    area=p['side']*p['depth']*1e4
    question=(f"上轮换热边界能改变 {s['max_temp']:g} ℃ 判定。由均布加热反演的等效换热系数，能否预测集中热点？"
              if priority=='boundary' else '引入流体升温与厚度方向传热后，早期与稳态排序是否仍然相反？')
    return dict(inputs=p,priority=priority,question=question,limit_c=s['max_temp'],
        controls=f"单板沿 {axis.upper()} 方向通入 {s['flow']:g} L/min，映射到模型纵轴。COMSOL 在 {p['probe_power']:g} W 做均布、集中稳态与集中脉冲。"
                 '两种杆径各自拟合。独立有限体积模型只替换面内导热、厚度方向导热或热容，并检查半流量。',
        criterion='用均布底面平均温升反演 h。集中热源不参与拟合，两板最高温升误差均须在 5% 内，且保留温差方向。'
                  '稳态和脉冲能量误差上限 0.5%。对照两档网格和独立解，不用微小温差定性。',
        scope=f"采用上轮热板的 {area:g} cm² 单板流通截面。此前水力筛查采用 {h['area']:g} cm²，流路不同，不沿用原压降判定。"
              '理想饱和介质、恒物性、局部热平衡。按功率比线性外推只供机理比较，不能据此校准实物或验收。')


def _temp(p,reading):
    return p['inlet']+(reading-p['inlet'])*p['power']/p['probe_power']


def _sample(rows,n,arm,f):
    match,=[r for r in rows if (r['n'],r['arm'],r['fraction'])==(n,arm,f)]
    return match


def _sheet(p,i,h):
    from scripts.thermal_plate import solve
    d,b=p['depth'],p['face']
    r=solve(k=(d*p['k'][i]+b*p['k_cu'])/(d+b),cv=(d*p['cv'][i]+b*p['cv_cu'])/(d+b),
            side=p['side'],thickness=d+b,h=h,inlet=p['inlet'],power=p['power'],
            fraction=p['fraction'],pulse=p['pulse'],n=256)
    if r['balance']>1e-8 or not isfinite(r['steady_c']):
        raise ValueError('薄板回算未通过能量检查。')
    return dict(spot=r['steady_c'],pulse=r['pulse_c'],
                uniform=p['inlet']+p['power']/p['side']**2/h)


def calibrate(p,rows):
    n=conjugate.GRIDS[-1]
    entries=[]
    for i,r in enumerate(p['ratios']):
        train=_sample(rows,n,i,1.)
        h=p['probe_power']/(p['side']**2*(train['mean_c']-p['inlet']))
        response=_sheet(p,i,h)
        held=_sample(rows,n,i,p['fraction'])
        actual=_temp(p,held['peak_c'])
        pred=response['spot']
        entries.append(dict(ratio=r,h=h,uniform_mean_c=_temp(p,train['mean_c']),
            uniform_peak_c=_temp(p,train['peak_c']),spot_c=actual,predicted_c=pred,
            error_pct=100*(pred-actual)/(actual-p['inlet']),outlet_c=_temp(p,held['outlet_c']),
            dp_pa=held['dp_pa'],predicted_pulse_c=response['pulse']))
    return entries


def delta(p,rows,n,transient=None):
    scale=p['power']/p['probe_power']
    def contrast(f):
        a,b=(_sample(rows,n,i,f) for i in (0,1))
        return scale*(a['peak_c']-b['peak_c'])
    pulse=None
    if transient:
        a,b=sorted((r for r in transient if r['n']==n),key=lambda r:r['arm'])
        pulse=scale*(a['pulse_c']-b['pulse_c'])
    return dict(label=f'COMSOL · {n}',uniform=contrast(1.),spot=contrast(p['fraction']),pulse=pulse)


def _contrast(label,a,b):
    return dict(label=label,**{k:a[k]-b[k] for k in ('uniform','spot','pulse')})


def _finite_volume(p,ref):
    expected=list(conjugate.settings(p))
    if len(ref)!=len(expected):
        raise ValueError('独立流热对照缺少工况。')
    checked={}
    for (name,args),item in zip(expected,ref):
        r=item['values']
        if (item['name']!=name or digest(args)!=digest(item['conditions']) or r['n']!=args['n']
                or r['k_plane']!=args['k_plane'] or any(type(x) not in (float,int) or not isfinite(x)
                                                       for x in r.values())):
            raise ValueError('独立流热条件或数值无效。')
        q=args['power']
        energy=(r['stored_j']+r['exported_j'])/(q*p['pulse'])
        outlet=(r['outlet_c']-p['inlet'])*args['cv_f']*args['flow']/q
        if (max(abs(energy-1),abs(outlet-1),r['balance'])>.005
                or not p['inlet']<r['pulse_c']<=r['steady_c']
                or not p['inlet']<r['mean_c']<=r['steady_c']
                or r['time_error_c']>.01*(r['pulse_c']-p['inlet'])):
            raise ValueError('独立流热解的稳态或脉冲能量、温度或时间步不符。')
        checked[args['n'],name]=r
    return checked


def _direction(values,tol=.01):
    if min(values)>max(tol,max(values)-min(values)):
        return 1
    if max(values)<-max(tol,max(values)-min(values)):
        return -1
    return 0


def analyze(plan,old,rows,transient,reference):
    p=plan['inputs']
    scale=p['power']/p['probe_power']
    fits=calibrate(p,rows)
    ref=_finite_volume(p,reference)
    coarse,fine=conjugate.GRIDS
    c0,c1=(delta(p,rows,n,transient) for n in (coarse,fine))
    def fv(n):
        def temps(tag):
            return dict(spot=_temp(p,ref[n,'spot_'+tag]['steady_c']),
                        pulse=_temp(p,ref[n,'spot_'+tag]['pulse_c']),
                        uniform=_temp(p,ref[n,'uniform_'+tag]['steady_c']))
        return _contrast(f'有限体积 · {n}',temps('a'),temps('b'))
    r0,r1=map(fv,conjugate.REFERENCE)
    fine_ref=conjugate.REFERENCE[-1]
    errors=[]
    mesh=[]
    for i,tag in enumerate(('a','b')):
        for f,name in ((1.,'uniform_'),(p['fraction'],'spot_')):
            x=_sample(rows,fine,i,f)
            y=_sample(rows,coarse,i,f)
            v=ref[fine_ref,name+tag]
            for k,key in (('peak_c','steady_c'),('mean_c','mean_c')):
                rise=x[k]-p['inlet']
                errors.append(abs(x[k]-v[key])/rise)
                mesh.append(abs(x[k]-y[k])/rise)
        pulse={(t['n'],t['arm']):t['pulse_c'] for t in transient}
        z=pulse[fine,i]
        errors.append(abs(z-ref[fine_ref,'spot_'+tag]['pulse_c'])/(z-p['inlet']))
        mesh.append(abs(z-pulse[coarse,i])/(z-p['inlet']))
    if max(errors+mesh)>.05:
        raise ValueError(f'网格或跨求解器温升差超过 5%（最大 {max(errors+mesh):.2%}），需先加密复核。')

    def before(arm):
        u,s=old['cases'][:2]
        return dict(uniform=u[arm]['steady_c'],spot=s[arm]['steady_c'],pulse=s[arm]['pulse_c'])
    previous=_contrast('上轮固定 h',before('a'),before('b'))
    recovered=_contrast('分组反演 h',*(dict(spot=r['predicted_c'],uniform=r['uniform_mean_c'],
                                          pulse=r['predicted_pulse_c']) for r in fits))
    same_h=2/sum(1/r['h'] for r in fits)
    shared=_contrast('共用等效 h',*(_sheet(p,i,same_h) for i in (0,1)))
    factors=[]
    for n in conjugate.REFERENCE:
        base=ref[n,'spot_a']
        shifts={key:dict(spot=scale*(base['steady_c']-ref[n,key]['steady_c']),
                         pulse=scale*(base['pulse_c']-ref[n,key]['pulse_c']))
                for key in ('lateral','through','capacity','conductivity')}
        factors.append(dict(n=n,**shifts))
    split=[ref[fine_ref,name] for name in ('split_a','split_b')]
    half=dict(spot=scale*(split[0]['steady_c']-split[1]['steady_c']),
              pulse=scale*(split[0]['pulse_c']-split[1]['pulse_c']))
    evidence=(c0,c1,r0,r1)
    steady=_direction([d['spot'] for d in evidence])
    early=_direction([d['pulse'] for d in evidence])
    widening=_direction([d['spot']-d['uniform'] for d in evidence])
    agreement=bool(steady and steady*recovered['spot']>.01)
    worst=max(abs(x['error_pct']) for x in fits)
    transferable=worst<=5 and agreement
    spread=factors[-1]
    plane=spread['lateral']['spot']
    through=spread['through']['spot']
    vertical=(abs(through)>abs(plane) and all(abs(x['through']['spot'])>abs(x['lateral']['spot'])
                                                for x in factors))
    pulse_reason=(f"集中关断时 A − B 为 {c1['pulse']:+.3f} ℃，上轮为 {previous['pulse']:+.3f} ℃。"
                  f"单改热容 {spread['capacity']['pulse']:+.3f} ℃，单改导热 {spread['conductivity']['pulse']:+.3f} ℃。")
    if early and early*previous['pulse']<0:
        pulse_reason+='短时排序翻转。'
    elif early:
        pulse_reason+='短时排序保持。'
    storage_rejected=(p['cv'][1]<=p['cv'][0] or steady!=0 or early<0)
    revisions=[
        dict(label='均布反演能否预测集中热点',verdict='通过本轮检验' if transferable else '暂不采用',
             reason=f"两组集中温升的最大回算偏差 {worst:.2f}%，限值 5%。"
                    +('稳态排序一致。' if agreement else '温差方向未稳定复现。')
                    +'即便通过，也只适用于已检验的稳态工况。'),
        dict(label='粗杆的持续加热优势',verdict={1:'模型内保留',-1:'方向反转',0:'未分辨'}[steady],
             reason=f"COMSOL 均布温差 {c1['uniform']:+.3f} ℃，集中温差 {c1['spot']:+.3f} ℃。"
                    +('集中热源放大差异。' if widening==1 else '未确认集中热源放大优势。')),
        dict(label='此前的横向导热归因',verdict='修订为厚度方向主导' if vertical else '仍需区分方向',
             reason=f"独立模型只改泡沫面内导热时，热点降低 {plane:.3f} ℃，只改厚度方向时为 {through:.3f} ℃。"
                    '两项均以 A 为对照，不能直接相加。'),
        dict(label='早期响应与纯蓄热解释',verdict='不支持纯蓄热' if storage_rejected else '未分辨',
             reason=pulse_reason+('短时优势与导热变化一致。' if early and
                       early*spread['conductivity']['pulse']>0 and
                       abs(spread['conductivity']['pulse'])>abs(spread['capacity']['pulse']) else ''))]
    if steady and early:
        revisions[-1]['reason']+=('原先早期与稳态反向的判断不再成立。' if steady==early else
                                   '早期与稳态仍为相反排序。')
    limit=plan['limit_c']
    budgets=[p['power']*(limit-p['inlet'])/(f['spot_c']-p['inlet']) for f in fits]
    next_action=(f"按恒物性线性模型估算，到 {limit:g} ℃ 时的负载约为 A {budgets[0]:.0f} W、B {budgets[1]:.0f} W。"
                 '先核实流道截面与分流，再用低功率实测底面温度和出口温升。')
    if not transferable:
        next_action+='保留空间流热模型，暂停用单一换热系数选型。'
    detail=(f"COMSOL 两档温升最大差 {max(mesh):.2%}，与独立有限体积解最大差 {max(errors):.2%}。"
            f"热收支最大误差 {max(t['balance'] for t in rows+transient):.3%}。"
            f"单板流量减半时，独立模型集中稳态及脉冲温差为 {half['spot']:+.2f}、{half['pulse']:+.2f} ℃。")
    return dict(audit=dict(ok=True,detail=detail,max_mesh=max(mesh),max_cross=max(errors)),
                calibration=fits,common_h=same_h,transferable=transferable,
                deltas=[previous,shared,recovered,c1,r1],resolution=[c0,c1,r0,r1],
                factors=factors,half_flow=half,revisions=revisions,next=next_action,
                limit_w=budgets,sample_eligible=False,
                scope=f"COMSOL 实算 {p['probe_power']:g} W，以下温升按 {scale:g} 倍外推至 {p['power']:g} W。"
                      '未处理相变、温变物性或局部热非平衡。高温值仅用于比较，不代表实际水温或允许负载。')


def probe(p,raw,pin):
    """Expose direct low-power results only when the archived payload is unchanged."""
    if digest(raw)!=pin:
        return None
    n=conjugate.GRIDS[-1]
    table=[]
    for i,r in enumerate(p['ratios']):
        rows=[a for a in raw['history'] if (a['n'],a['arm'])==(n,i)]
        table.append(dict(ratio=r,steady=_sample(raw['samples'],n,i,p['fraction'])['peak_c'],
                          uniform=_sample(raw['samples'],n,i,1.)['peak_c'],
                          pulse=next(a['pulse_c'] for a in raw['pulses'] if (a['n'],a['arm'])==(n,i)),
                          curve=[[a['t_s'],a['peak_c']] for a in rows],
                          stored_pct=100*rows[-1]['stored_j']/(p['probe_power']*p['pulse'])))
    return table


def pulse_check(p,measured,fits):
    """Secondary check, never used to fit h or change the registered steady criterion."""
    predicted=[p['inlet']+(f['predicted_pulse_c']-p['inlet'])*p['probe_power']/p['power']
               for f in fits]
    errors=[100*(value-m['pulse'])/(m['pulse']-p['inlet'])
            for m,value in zip(measured,predicted,strict=True)]
    return dict(errors=errors,predicted=predicted,within=max(map(abs,errors))<=5)


def review(plan,old,record):
    raw=record['result']
    try:
        rows,transient,reference=conjugate.verified(plan['inputs'],raw,record['run'])
    except BadZipFile as exc:
        raise ValueError('COMSOL 模型存档损坏。') from exc
    result=analyze(plan,old,rows,transient,reference)
    result.update(raw_digest=digest(raw),models=raw['models'])
    return result
