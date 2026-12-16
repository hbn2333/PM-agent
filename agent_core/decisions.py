"""Version-bound decisions. Calculations alone cannot certify a physical component."""
import json
from math import isclose, isfinite
from fractions import Fraction

import topics
from . import storage_replay, computation

_STORAGE = ('general-storage', 'foam-storage')
_COOLING = ('general-flow', 'foam-flow', 'general-heat', 'foam-heat')


def _ref(p):
    return dict(id=p['id'], revision=p['revision'])


def _parent(db, spec):
    ref = spec.get('origin')
    if not ref:
        return None
    row = db.execute('SELECT id,revision,spec,result,name,source FROM designs WHERE id=? AND revision=?',
                     (ref['id'],ref['revision'])).fetchone()
    if row is None:
        raise ValueError('上游版本不存在，无法核对工况。')
    p = dict(row)
    for key in ('spec','result'):
        p[key] = json.loads(p[key])
    return p


def _same(a,b):
    if type(a) in (float,int) and type(b) in (float,int):
        return isclose(a,b,rel_tol=1e-11)
    return a == b


def _path(db,spec):
    """Only follow supported transitions. An origin is not an evidence grant."""
    parent = _parent(db,spec)
    if not parent:
        return [], None
    path = [parent]
    topic = spec['topic']
    allowed = {'foam-flow':('general-flow','foam-heat'), 'foam-heat':('general-heat',),
               'foam-storage':('general-storage',)}
    if topic=='general-heat':
        allowed['general-heat']=('foam-heat',)
    while parent['spec'].get('topic') in allowed.pop(topic, ()):
        topic = parent['spec']['topic']
        parent = _parent(db,parent['spec'])
        if not parent:
            break
        path.append(parent)
    return path, path[-1]


def _hold(path,reason):
    return dict(status='insufficient', origin=_ref(path[-1]), links=list(map(_ref,path)),
                summary=reason, skipped=True, sample_eligible=False,
                next='核对研究版本、工况与证据的适用范围后再回代。')


def _decision(spec, r):
    """Choose one immediate action from the goal, evidence grade and unmet conditions."""
    key, outcome = r['decision'], r['status']
    a = r.get('assessment') or {}
    gaps = r.get('gaps', [])
    evidence = 'missing'
    feedback = r.get('replay') or {}
    if feedback.get('skipped'):
        return dict(state='review',action='review',evidence='unmatched',gaps=['conditions'],
                    verified=False,reason=feedback['summary'],next=feedback['next'])
    if r.get('benchmark'):
        return dict(state='proposed',action='benchmark',evidence='proposal',gaps=[],
                    verified=False,reason=r['summary'],next=r['next'])
    if key in ('measured','replayed'):
        evidence = 'measured' if key=='measured' else 'replay'
    elif a.get('evidence')=='estimate' or key in ('darcy','projection','estimate'):
        evidence = 'estimate'
    elif spec['inputs'].get('measured_match')=='yes' and any(
            k in spec['inputs'] for k in ('measured_kpa','resistance_k_w','available_kwh',
                                         'available_charge_kw','available_discharge_kw')):
        evidence = 'partial'
    elif key=='permeability':
        evidence = 'geometry'

    verified = False
    if feedback.get('status')=='infeasible' and outcome!='infeasible':
        return dict(state='blocked',action='revise',evidence=evidence,gaps=['system'],
                    verified=False,reason=feedback['summary'],next=feedback['next'])
    if outcome=='infeasible' or a.get('meets') is False:
        state, action = 'blocked','revise'
    elif evidence=='estimate':
        state, action = ('screened','validate') if a.get('meets') is True else ('estimated','define')
    elif outcome=='feasible' and evidence in ('measured','replay'):
        state, action, verified = 'met','stop',True
    elif (spec['topic']=='flow' and key=='permeability'
          and any(m['id']=='copper-flow' for m in r['methods'])):
        state, action = 'waiting','mesh'
    elif key=='structure':
        state, action = 'waiting','compare'
    elif key in ('custom','benchmark'):
        state, action = 'waiting','define'
    else:
        state, action = 'waiting','collect'
    return dict(state=state,action=action,evidence=evidence,gaps=gaps,
                verified=verified,reason=r['summary'],next=r['next'])


def _cooling(spec, result, path, *, ideal=None):
    """Evaluate a fixed operating point, preserving unverified thermal and hydraulic gaps."""
    loop = path[-1]['spec']
    inputs = spec['inputs']
    topic = spec['topic']
    allowed = loop['pump']-loop['other']
    constraints = dict(flow_l_min=loop['flow'], limit_kpa=allowed)
    thermal = dict(load_kw=loop['load'],inlet_c=loop['inlet'],max_temp_c=loop['max_temp'])
    for ref in path[:-1]:
        inherited = ref['spec']['inputs']
        # Check every intermediate version against the loop. Do not transfer
        # its measurements, since the candidate may be a different assembly.
        required = dict(constraints, **thermal)
        required.update({k:inputs.get(k) for k in ('fluid','area_cm2','material')})
        if any(k in inherited and not _same(inherited[k],v) for k,v in required.items()):
            return _hold(path,'下游工况与上游部件研究不一致，未回代。')
    if topic=='general-heat':
        del constraints['limit_kpa']
    if topic in ('general-heat','foam-heat'):
        constraints.update(thermal)
    if any(not _same(inputs.get(k),v) for k,v in constraints.items()):
        return _hold(path,'流量、温度、负荷或压降预算与原回路不一致，未代入该工况。')
    extension = result.get('decision')=='extension'
    measured = inputs.get('measured_match')=='yes' and not extension
    drop = result.get('pressure_kpa')
    if topic=='general-flow' and measured:
        drop = inputs.get('measured_kpa')
    hot = result.get('hot_c') if extension or (measured and topic=='foam-heat') else None
    if extension and topic=='general-heat' and inputs.get('loop_reference')!='yes':
        return _hold(path,'尚未确认测点和参考端对应回路热点与入口。')
    if topic=='general-heat' and measured and result['decision']=='measured':
        if inputs.get('loop_reference')!='yes':
            return _hold(path,'尚未确认测点对应回路热点、参考端对应入口，未回代温度。')
        hot = float(Fraction(str(inputs['inlet_c']))+1000*Fraction(str(inputs['load_kw']))*
                    Fraction(str(inputs['resistance_k_w'])))
    if drop is None and hot is None:
        return None
    model = extension or ideal is not None or result.get('decision')=='darcy'
    if topic=='foam-flow' and not measured and not model:
        return None
    out = dict(origin=_ref(path[-1]),links=list(map(_ref,path)),kind='cooling',
               status='insufficient',sample_eligible=False,
               evidence='ideal' if ideal is not None else 'estimate' if model else 'measured',
               flow_l_min=loop['flow'], pump_kpa=loop['pump'],other_kpa=loop['other'],
               max_temp_c=loop['max_temp'], checks=[],gaps=[])
    if ideal is not None:
        out.update(ideal)
    checks, gaps = out['checks'],out['gaps']
    if loop['inlet']>loop['max_temp'] or allowed<0:
        reason = '入口温度已高于热点温限' if loop['inlet']>loop['max_temp'] else '管路压降已超过可用泵压'
        return dict(out,status='infeasible',summary=reason+'，当前回路边界不可行。',
                    next='先调整入口温度或温限。' if loop['inlet']>loop['max_temp'] else '先复核管路压降和泵压。')
    # Only the complete component can supply both boundaries. Foam body loss
    # is a lower bound on total loss even if the body has been measured.
    partial = topic=='foam-flow'
    if drop is not None:
        total = Fraction(str(loop['other']))+Fraction(str(drop))
        margin = float(Fraction(str(loop['pump']))-total)
        total = float(total)
        out.update(drop_kpa=drop,total_kpa=total,margin_kpa=margin)
        checks.append(dict(name='已计入压降' if partial else '回路压降',value=f'{total:.6g} / {loop["pump"]:.6g} kPa',
                           passes=margin>=0))
        if partial:
            gaps.append('whole')
    else:
        gaps.append('hydraulic')
    if hot is not None:
        out['hot_c'] = hot
        checks.append(dict(name='热点温度',value=f'{hot:.6g} / {loop["max_temp"]:.6g} °C',
                           passes=hot<=loop['max_temp']))
    else:
        gaps.append('thermal')
    failed = any(not c['passes'] for c in checks) or result.get('status')=='infeasible'
    if failed:
        out['status']='infeasible'
    elif not gaps and not model:
        out.update(status='feasible',sample_eligible=True)
    lead = ('扩展模型估算' if extension else '理想骨架假设' if ideal is not None else '达西估算' if model else
            '泡沫本体实测' if partial else '整件工况')
    verdict = ('该假设超限' if model else '候选超限') if failed else (
               '已核对的条件在限值内' if gaps else '温度和压降均满足')
    out['summary'] = lead+' · '+verdict+'。'+(
        f'泵压余量 {out["margin_kpa"]:.6g} kPa。' if drop is not None else '')
    if failed:
        out['next']='优先调整超限项。模型结果仅作为方案筛查，保留原回路参数。' if model else '更换部件或调整超限项后重新核对。'
    elif extension:
        quantity='热点热阻' if hot is not None else '压降'
        other='整件压降' if hot is not None else '热点至入口热阻'
        out['next']=f'用同工况整件实测核验{quantity}，并核对{other}。'
    elif gaps:
        needed={'whole':'包含进出口与通道损失的整件压降','thermal':'同工况热点至入口热阻','hydraulic':'整件压降'}
        out['next']='仍需核对'+'、'.join(needed[g] for g in gaps)+'。'
    else:
        out['next']='当前工况可停止下钻。保留整件实测记录及其适用范围。'
    return out


def model_feedback(store,spec,**observation):
    """Route a single reviewed model estimate through the existing version checks."""
    with store.connect() as db:
        path,system=_path(db,spec)
    if system and system['spec']['kind']=='cooling':
        return _cooling(spec,dict(decision='extension',**observation),path)
    return None


def evaluate(db,spec,source):
    """Identical evaluation for saving and authorizing a new study."""
    r = topics.evaluate(spec,source)
    topic = spec['topic']
    if topic in _STORAGE+_COOLING:
        path, system = _path(db,spec)
        kind = system and system['spec']['kind']
        if topic in _STORAGE:
            if spec['inputs'].get('charge_basis')=='plan':
                if kind!='storage':
                    raise ValueError('计划峰值须来自有版本记录的储热站。独立开题请选指定功率下限。')
                if len(path)>1:
                    previous=path[0]['spec']['inputs']
                    if (previous.get('charge_basis')!='plan' or
                            not _same(previous.get('charge_kw'),spec['inputs'].get('charge_kw'))):
                        raise ValueError('上游未采用该计划峰值，请核对充热功率依据。')
            if kind=='storage':
                # A general component can insert extra constraints. Never
                # silently weaken them when moving to the foam alternative.
                inherited=path[0]['spec'].get('inputs',{})
                keys=('capacity_kwh','charge_kw','discharge_kw','charge_h','discharge_h')
                if len(path)>1 and any(k in inherited and not _same(inherited[k],spec['inputs'].get(k)) for k in keys):
                    r['replay']=_hold(path,'部件目标或时限与上游条件不同，须复核后才能回代。')
                else:
                    r=storage_replay.evaluate(system,dict(spec,origin=_ref(system)),r)
                if r.get('replay'):
                    r['replay'].update(kind='storage',links=list(map(_ref,path)))
        elif kind=='cooling':
            feedback = _cooling(spec,r,path)
            if feedback:
                r['replay']=feedback
    r['plan'] = _decision(spec,r)
    return computation.bind(spec,r)


def current_result(db, spec, source, saved):
    """Expose new solver capabilities without rewriting stored proposals or revisions."""
    return computation.bind(spec,_prior_result(db,spec,source,saved))


def _prior_result(db,spec,source,saved):
    if (spec.get('topic')=='convection' and saved.get('decision')=='benchmark'
            and saved.get('benchmark',{}).get('case') in ('natural','rayleigh-benard')
            and 'local_solver' not in saved['benchmark']):
        proposal = topics.evaluate(spec,source)
        if proposal.get('benchmark',{}).get('local_solver'):
            return evaluate(db,spec,source)
    if (spec.get('topic')!='convection' or spec['inputs'].keys()-{'fluid','velocity_m_s'}
            or saved.get('decision')!='benchmark' or 'benchmark' in saved):
        return saved
    original = topics.evaluate(spec, source, legacy_convection=True)
    if 'plan' in saved:
        original['plan'] = _decision(spec, original)
    return evaluate(db,spec,source) if saved == original else saved


def flow_feedback(store,study,check):
    """Pure audit calculation for a matched Kelvin cell. Never write K into a sample."""
    spec=study['spec']
    if (study.get('kind')!='research' or spec.get('topic')!='flow' or not spec.get('origin')
            or not check.get('ok') or not check.get('usable') or study['route']['tool']!='copper-flow'):
        return None
    with store.connect() as db:
        foam = _parent(db,spec)
        if foam['spec'].get('topic')!='foam-flow':
            return None
        path,system=_path(db,foam['spec'])
    path=[foam]+path
    data=foam['spec']['inputs']
    inputs=spec['inputs']
    if data.get('ideal_darcy')!='yes':
        return _hold([foam],'尚未确认理想结构与线性达西假设，仅保留方向渗透率。')
    if (data.get('darcy')=='no' or foam['result']['decision']!='structure'
            or any(k not in data for k in ('length_mm','viscosity_mpa_s','limit_kpa','axis','pitch_mm','ratio'))
            or inputs.get('goal')!='permeability' or inputs.get('structure')!='kelvin'
            or data.get('structure')!='kelvin'):
        return _hold([foam],'回代所需的厚度、黏度、结构、流向或证据条件不齐全。')
    if any(inputs.get(k)!=data.get(k) or study['route']['inputs'].get(k)!=data[k]
           for k in ('axis','pitch_mm','ratio')):
        return _hold([foam],'本次求解的方向或几何与泡沫部件不同，保留独立结果。')
    m=check['metrics']
    k=m.get('permeability_m2')
    if (m.get('sample_eligible') is not False or m.get('axis')!=data['axis']
            or type(k) not in (float,int) or not isfinite(k) or k<=0):
        return _hold([foam],'渗透率的适用范围或单位未通过核对。')
    speed = (topics._speed(data) if {'flow_l_min','area_cm2'}<=data.keys()
             else data.get('velocity_m_s'))
    if speed is None:
        return _hold([foam],'尚无轴向表观流速，不能估算压降。')
    # The consent is only for this hypothetical calculation. Do not set the
    # physical sample's darcy flag or issue a material reference.
    drop=Fraction(str(data['viscosity_mpa_s']))*Fraction(str(data['length_mm']))*Fraction(str(speed))/Fraction(str(k))/10**9
    estimate = dict(permeability_m2=k,axis=m['axis'],velocity_m_s=float(speed),
                    component_passes=drop<=Fraction(str(data['limit_kpa'])))
    if system and system['spec']['kind']=='cooling':
        out=_cooling(foam['spec'],dict(pressure_kpa=float(drop)),path,ideal=estimate)
        if not out.get('skipped'):
            return out
        reason=out['summary']
    else:
        reason='尚未关联可复核的冷却回路。'
    passed=estimate['component_passes']
    verdict='未超出本体预算' if passed else '本体压降超限'
    return dict(estimate,kind='foam-flow',status='insufficient' if passed else 'infeasible',
                links=[_ref(foam)],origin=_ref(foam),
                evidence='ideal',drop_kpa=float(drop),sample_eligible=False,
                summary=f'理想骨架假设下，本体压降 {float(drop):.6g} kPa，{verdict}。'+reason,
                next='保留模型条件，核对整件压降和适用工况。' if passed else '核对达西假设、流速与结构，再用实测验证。')


def feedback_index(db,key,revision):
    rows = db.execute("""SELECT s.study, s.project, s.revision, s.updated, d.name,
                         json_extract(s.state,'$.feedback') AS feedback
                         FROM studies s JOIN designs d ON d.id=s.project AND d.revision=s.revision
                         WHERE NOT EXISTS (SELECT 1 FROM project_flags
                                           WHERE id=s.project AND deleted_at IS NOT NULL)
                           AND EXISTS (SELECT 1 FROM json_each(s.state,'$.feedback.links') p
                             WHERE json_extract(p.value,'$.id')=? AND json_extract(p.value,'$.revision')=?)
                         ORDER BY s.updated DESC, s.rowid DESC LIMIT 16""",(key,revision))
    entries=[]
    for row in rows:
        record=dict(row)
        detail=json.loads(record.pop('feedback'))
        entries.append(dict(record,summary=detail['summary'],status=detail['status']))
    return entries
