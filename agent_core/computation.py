"""Delegate a single bounded solver run and feed version-specific evidence back to Codex."""
import json
import re

import codex_bridge
import topics
from . import mesoscale
from .mesoscale import NUMBERS
from scripts import comsol_macro


COMSOL = 'comsol-macro'
BUILDER = 'comsol-model'
_CONTROLS = {'general-heat':'heat','general-flow':'flow'}


def bind(spec,result):
    topic=spec.get('topic')
    if topic==BUILDER and spec.get('kind')=='research':
        defaults={'rounds':2,'cores':0}|spec['inputs']
        return dict(result,compute=dict(plugin=BUILDER,model='COMSOL 自主建模',reference=False,
                                        scope=result['strategy'],defaults=defaults))
    if topic not in ('comsol',*_CONTROLS) or spec.get('kind')!='research':
        return mesoscale.bind(spec,result)
    params=spec['inputs'] if topic=='comsol' else {}
    goal=_CONTROLS.get(topic,params.get('goal','heat'))
    values=dict(comsol_macro.DEFAULTS,model=goal)
    if goal=='channel':
        values['k_w_mk']=.6
    values.update({k:v for k,v in params.items() if k!='goal'})
    reference=topic!='comsol' or bool(re.search(
        r'三维|3d|瞬态|非稳态|相变|湍流|多孔|泡沫|圆管|圆柱|自然对流|浮力|双向耦合|辐射|两相',
        spec['question'],re.I))
    scope=topics.COMSOL_GOALS[goal]['scope']+'结果按单位出平面宽度计算。未指定的输入采用试算值。'
    if reference:
        scope='独立对照，仅验证简化模型，无法用于判定实际部件性能。'+scope
    cap=dict(plugin=COMSOL,model=topics.COMSOL_NAMES[goal],scope=scope,defaults=values,reference=reference)
    return dict(result,compute=cap)


def _object(properties):
    return dict(type='object',properties=properties,required=list(properties),additionalProperties=False)


def schema(defaults):
    fields={}
    for k in defaults:
        if k=='model':
            fields[k]=dict(type='string',enum=[defaults[k]])
        elif k=='mode':
            modes=[defaults[k]] if defaults[k] in ('forced','mixed') else ['conduction','convection']
            fields[k]=dict(type='string',enum=modes)
        elif k in NUMBERS or k in comsol_macro.RANGES:
            fields[k]=dict(type='number')
        else:
            fields[k]=dict(type='integer')
    return _object(dict(action=dict(type='string',enum=['run','answer']),text=dict(type='string'),
                        inputs=_object(fields)))


def evidence(record):
    """Do not send local paths, raw fields, build logs or unrelated project information."""
    v=record['result']
    rows=v.get('history') or []
    args=record['inputs']
    keys=('ok','verified','step','solve_seconds','max_mass_error','peak_mach','heat_gap',
          'linear_error','nu_window_span','ra','pr','alpha','nu','g_beta','force','re','processes',
          'porosity','converged','axis','pitch_mm','ratio','spacing_um','assumed','target_speed')
    report={k:v[k] for k in keys if k in v}
    report.update(run=record['run'],state=record['state'],plugin=record['plugin']['id'],
                  inputs={k:n for k,n in args.items() if k!='plan'},
                  reference=args.get('plan',{}).get('reference',False),
                  last=rows[-1] if rows else {},samples=rows[:1]+rows[-5:] if len(rows)>6 else rows)
    if record['state']=='finished':
        report['detail']=v.get('detail','')[:700]
        if report['plugin']==COMSOL:
            report.update(metrics=v.get('metrics',{}),cores=v.get('cores'),warnings=v.get('warnings',[]))
    return report


def latest(lab, key, revision, plugin):
    with lab.store.connect() as db:
        previous=db.execute("""SELECT run FROM experiments WHERE project=? AND revision=?
                            AND json_extract(plugin,'$.id')=?
                            ORDER BY rowid DESC LIMIT 1""",(key,revision,plugin)).fetchone()
    return evidence(lab.read(previous['run'])) if previous else None


def _parse(text,defaults):
    try:
        obj=json.loads(text)
    except ValueError:
        return None
    if (not isinstance(obj,dict) or set(obj)!={'action','text','inputs'}
            or obj['action'] not in ('run','answer') or not isinstance(obj['text'],str)
            or not isinstance(obj['inputs'],dict) or obj['inputs'].keys()!=defaults.keys()):
        return None
    return obj


def _prose(text):
    # A resumed CLI thread can retain the planner's answer envelope. Never execute it.
    try:
        packet=json.loads(text)
    except ValueError:
        return text
    if isinstance(packet,dict) and packet.get('action')=='answer' and isinstance(packet.get('text'),str):
        return packet['text']
    if isinstance(packet,dict) and packet.get('action')=='run':
        return '本轮只分析已有记录，未发起新的计算。'
    return text


def consult(lab,key,revision,question,context,thread,chat,execute,launch):
    """One user submission authorizes at most one project-bound numerical run."""
    capability=context['result']['compute']
    plugin=capability['plugin']
    macro=plugin==COMSOL
    defaults=capability['defaults']
    local=dict(capability,phase='plan' if execute else 'advice',latest=latest(lab,key,revision,plugin))
    if macro:
        local.update(ranges=comsol_macro.RANGES,limits='nx、ny 至少 2，cores 为本机共享内存求解的核数，0 表示自动。')
    else:
        local.update(ranges={k:NUMBERS[k] for k in defaults if k in NUMBERS},
                     limits='宽高至少 4，100 至 500000 步。MPI 进程数 0 为自动。')
    context=dict(context,local_compute=local)
    options={'output_schema':schema(defaults)} if execute else {}
    plan=codex_bridge.ask(question,context,thread,cancel=chat.cancel,on_status=chat.on_status,**options)
    if not execute or chat.cancel.is_set():
        return dict(plan,text=_prose(plan['text']))
    action=_parse(plan['text'],defaults)
    if not action:
        return dict(thread_id=plan['thread_id'],text='计算请求格式无效，未启动求解。可从本机计算直接设置参数。')
    if action['action']=='answer':
        return dict(thread_id=plan['thread_id'],text=action['text'] or '本轮没有发起计算。')
    args=action['inputs']
    if capability['reference']:
        args=dict(args,reference=True)
    try:
        rec=launch(dict(id=key,revision=revision,plugin=plugin,inputs=args,
                        fingerprint=lab.host.lookup(plugin)['fingerprint']))
    except ValueError as exc:
        return dict(thread_id=plan['thread_id'],text='本机计算未启动。'+str(exc))
    run=rec['run']
    args=rec['inputs']
    while rec['state']=='running':
        v=rec['result']
        phase=v.get('stage','正在准备 COMSOL') if macro else f"{v.get('step',0)} / {args['max_steps']} 步"
        detail=f"{capability['model']} · {phase}"
        chat.compute_status('solving',run,detail)
        if chat.cancel.wait(.45):
            raise codex_bridge.ConsultationCancelled()
        rec=lab.read(run)
    v=rec['result']
    title=('独立对照 · ' if capability['reference'] else '')+capability['model']
    if macro:
        short=f"**COMSOL · {title}**　{args['nx']} × {args['ny']} 单元 · {args['plan']['cores']} 核"
    else:
        grid=f"{args['size']}³" if 'size' in args else f"{args['width']} × {args['height']}"
        short=f"**{title}**　{grid} · {args['plan']['processes']} 个 MPI 进程"
    fallback=short+'\n\n'+v.get('detail','请查看实验记录。')
    if rec['state']!='finished' or not v.get('ok'):
        return dict(thread_id=plan['thread_id'],text=fallback,run=run)
    local.update(phase='review',latest=evidence(rec))
    def reviewing(_=None):
        chat.compute_status('reviewing',run,'计算完成，正在分析仿真结果')
    reviewing()
    try:
        response=codex_bridge.ask(question,context,plan['thread_id'],cancel=chat.cancel,on_status=reviewing)
        return dict(thread_id=response['thread_id'],text=short+'\n\n'+_prose(response['text']),run=run)
    except (RuntimeError,ValueError):
        # Never replay a completed numerical task because the final advice turn failed.
        return dict(thread_id=plan['thread_id'],run=run,
                    text=fallback+'\n\n本次计算已经保存。Codex 复核未完成，可直接提问分析最近结果。')
