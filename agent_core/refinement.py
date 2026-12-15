"""One bounded refinement after a verified, mesh-sensitive Kelvin flow experiment."""
import json

from scripts import pore_study
from . import flow_review, planner, pressure, routing, flow_cost
from .evidence import digest


def fine_inputs(cell):
    return pore_study.validate(dict(cell,study='single',size=64,max_steps=12000,reuse=False))


def trend(metrics):
    """A reversal across successive grids precludes assuming monotone convergence."""
    values=[g['k_m2'] for g in metrics.get('grids',[])]
    if len(values)<3:
        return 'unknown'
    changes=[b/a-1 for a,b in zip(values,values[1:])]
    if min(changes)<-1e-10 and max(changes)>1e-10:
        return 'reversal'
    return 'no_reversal'


def diagnose(s,check,record):
    m=check['metrics']
    rows=m.get('grids',[])
    info=dict(grids=rows,mesh_delta=m.get('mesh_delta'),max_drift=m.get('max_drift'),trend=trend(m))
    if not check['ok'] or len(rows)<2:
        return dict(info,action='review',reason='原始记录未完成独立核验，无法把误差归因于网格。',next=check['next'])
    coarse,fine=rows[-2:]
    info['solid_delta']=(1-fine['porosity'])/(1-coarse['porosity'])-1
    if check['usable']:
        if s.get('kind')=='research':
            return dict(info,action='finish',reason='时间收敛、流量与相邻网格差均已通过筛查。',
                        next='理想骨架的方向渗透率对照已完成，可停止加密。若用于实际样品，另需核对结构、流向和流速范围。')
        return dict(info,action='finish',reason='时间检查和相邻网格筛查均通过，仍需区分理想骨架与样品。',
                    next='停止加密。核实实物样品的方向、速度范围和整件压降。')
    if s.get('refinement'):
        return dict(info,action='stop',reason='已达到本轮 64³ 上限。仍不能排除空间离散误差。',
                    next='保留负结果，不再自动求解。检查骨架体素化和边界处理，优先对照整件实测。')
    if not flow_review.can_refine(record['inputs'],record['result'],check):
        return dict(info,action='review',reason='尚有网格差以外的疑点。',next=check['next'])
    info['cost']=flow_cost.estimate(record['result']['groups'][-1]['trials'])
    return dict(info,action='refine',reason='末两窗已稳定，渗透率仍对网格敏感。继续延长旧算例无法检验空间误差。',
                next='固定流向、周期和杆径比，只补 64³ 正向、反向和双倍驱动。复核全部 12 次驱动后比较 48³ 与 64³。')


def _base(lab,parent):
    if (parent.get('investigation')!='flow' or parent.get('refinement')
            or parent.get('status')!='review' or parent.get('readonly')
            or parent.get('route',{}).get('tool')!='copper-flow'
            or not parent.get('audit',{}).get('ok') or parent['audit'].get('usable') is not False):
        raise ValueError('只能从未通过网格筛查的本版三档对照发起一次加密。')
    event=next((e for e in reversed(parent['events']) if e['action']=='audit'),None)
    if (not event or event.get('tool')!='copper-flow' or not event.get('ok')
            or parent['route']['inputs']!=pore_study.validate(parent['cell'])):
        raise ValueError('未找到有效的原始网格对照。')
    r=lab.read(event['run'])
    routing.verify(lab,parent,r)
    return r


def _baseline(parent,record):
    fields=['study','project','revision','cell','spec','route','audit']
    if parent['kind']=='cooling':
        fields.extend(['hydraulics','match'])
    return dict(run=record['run'],digest=digest([{k:parent[k] for k in fields},parent.get('chain',False),record]))


def _check(parent,record):
    check=flow_review.review_flow(record['inputs'],record['result'])
    m=check['metrics'].copy()
    if 'grids' not in parent['audit']['metrics']:
        m.pop('grids',None)
    if (not flow_review.can_refine(record['inputs'],record['result'],check)
            or digest(m)!=digest(parent['audit']['metrics'])):
        raise ValueError('上游审查或原始文件已变化，须先重新核对三档网格。')
    return check


def archived(lab,s):
    """Enrich legacy reports on read without modifying their stored evidence."""
    if 'diagnosis' in s:
        s['diagnosis'].setdefault('trend',trend(s['diagnosis']))
        return
    if (s.get('refinement') or s.get('investigation')!='flow'
            or s.get('route',{}).get('tool')!='copper-flow' or s['status']!='review'
            or not s.get('audit',{}).get('ok') or s.get('readonly')):
        return
    try:
        record=_base(lab,s)
        s['diagnosis']=diagnose(s,_check(s,record),record)
    except (KeyError,TypeError,ValueError,OSError,ArithmeticError):
        s['diagnosis']=dict(action='review',reason='历史依据无法完整复核，未安排加密。',next='核对插件版本和原始文件。')


def _context(s,parent):
    standalone=s['kind']=='research' and s['spec'].get('topic')=='flow'
    if (not standalone and (s['kind']!='cooling' or s['system']['status']!='insufficient')
            or any(parent[k]!=s[k] for k in ('project','revision','spec'))
            or s['parent']!=parent['study']):
        raise ValueError('加密须沿用同一项目和设计版本。')


def select(lab,s,parent):
    _context(s,parent)
    record=_base(lab,parent)
    mark=_baseline(parent,record)
    if s.get('baseline',mark)!=mark:
        raise ValueError('原方案或实验已变化，请重新核对。')
    check=_check(parent,record)
    s.update(cell=parent['cell'],chain=parent.get('chain',False),
             baseline=mark,goal='只改变网格分辨率，检验理想结构的方向渗透率是否仍受空间离散影响。')
    s.pop('route',None)
    if s['kind']=='cooling':
        s['hydraulics']=parent['hydraulics']
        s['match']=pressure.lookup(lab,s['spec'],s['hydraulics'])
        if s['match']['status']!='missing' or digest(s['match'])!=digest(parent['match']):
            s.pop('diagnosis',None)
            return planner.finish(s,'waiting','样品证据或压差条件有变，暂停加密。','先重新核对冷板条件和实物证据。')
    d=s['diagnosis']=diagnose(parent,check,record)
    if 'forecast' not in s:
        s['forecast']=flow_cost.forecast(lab,s,d['cost'])
    d['cost']=s['forecast']
    args=fine_inputs(s['cell'])
    preview=pore_study.preview(dict(s['cell'],size=64))
    if not preview['eligible']:
        d.update(action='review',reason=preview['reason'],next='核对骨架连通性，暂停求解。')
        return planner.finish(s,'review',d['reason'],d['next'])
    d['preview']={k:preview[k] for k in ('porosity','mask_sha256','spacing_um','solid_components')}
    reason=f"64³ 掩膜的孔隙率为 {preview['porosity']:.3%}，骨架连续。仅当 48³ 与 64³ 的相对差不超过 5% 且其余检查通过时，才采用理想 K。"
    routing._route(lab,s,'copper-flow',args,reason,label='LBM · 64³ 网格加密')


def review(lab,s,fine):
    # When a background run returns, bind both halves to the approved snapshot
    # again. Reading the saved parent directly avoids changes to its display data.
    with lab.store.connect() as db:
        row=db.execute('SELECT state FROM studies WHERE study=?',(s['parent'],)).fetchone()
    if not row:
        raise ValueError('上游研究记录不可用。')
    parent=json.loads(row['state'])
    _context(s,parent)
    old=_base(lab,parent)
    if (_baseline(parent,old)!=s['baseline'] or fine['inputs']!=fine_inputs(parent['cell'])
            or any(s.get(k)!=parent.get(k) for k in ('cell','match','hydraulics')) or s['chain']!=parent.get('chain',False)):
        raise ValueError('加密条件与原始方案不一致。')
    return flow_review.review_refinement(old['inputs'],old['result'],fine['inputs'],fine['result'])
