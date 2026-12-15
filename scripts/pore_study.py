"""Bounded periodic flow checks on a synthetic Kelvin skeleton, never a measured K."""
import base64
from hashlib import sha256
import json
from math import isclose, isfinite
from pathlib import Path
import re
from time import sleep
from uuid import uuid4

SOURCE = Path(__file__).with_name('pore_flow.cpp')
OUTPUT = SOURCE.parents[1]/'.runtime'/'copper-flow'
FORCES = (1e-6, -1e-6, 2e-6)
INTERVAL = 100
SIZES = (24,32,48)  # The standard mesh study remains three grids.
RATIOS = (.06,.08,.10)
STUDIES = {'mesh':'网格对照', 'single':'单组核查', 'ratios':'杆径对照'}
OPTIONS = dict(size=SIZES+(64,), ratio=RATIOS, pitch_mm=(1,2,3), axis=('x','y','z'),
               study=tuple(STUDIES), max_steps=(2000,6000,12000), reuse=(True,False))
DEFAULTS = dict(size=32, ratio=.08, pitch_mm=2, axis='x', study='mesh', max_steps=6000, reuse=True)
GEO_KEYS = ('size','ratio','pitch_mm','axis')


def kernel_hash():
    return sha256(SOURCE.read_bytes()).hexdigest()


def compatible_kernel(source_hash):
    """Read legacy results only across the reviewed change to the mask size guard."""
    current = kernel_hash()
    return source_hash == current or (
        source_hash == 'a4bfec5bc7a086840d23e8c4cb48ab155da4e3a373cc6769977ba03754c1ca6b'
        and current == 'f7fe0467dc2a6595ad6234fec8a67721954ccd3b807b8a2792423f7c6dfd1e35')


def validate(inputs):
    if not isinstance(inputs,dict) or inputs.keys()-OPTIONS.keys():
        raise ValueError('请核对周期单元设置，不支持外部文件。')
    for key, value in inputs.items():
        if type(value) is not type(DEFAULTS[key]) or value not in OPTIONS[key]:
            raise ValueError(f'{key} 超出预设的对照范围。')
    params = DEFAULTS | inputs
    if params['size']==64 and (params['study']!='single' or params['max_steps']!=12000):
        raise ValueError('64³ 加密仅限单组核查，每次驱动最多 12000 步。')
    return params


def _geometry(config):
    import numpy as np
    from scripts import kelvin
    geo = {k:config[k] for k in GEO_KEYS}
    mask = kelvin.mask(geo['size'],geo['ratio'])
    geo.update(kelvin.describe(mask,geo['axis']))
    reason = ''
    if not 0 < geo['porosity'] < 1 or not all(geo[k] for k in
            ('connected','periodic_connected','fully_periodic_connected')):
        reason = '孔隙未通过六邻接贯通检查。请先核对几何。'
    elif not geo['solid_connected'] or not geo['solid_winds_all_axes']:
        reason = f"铜骨架六邻接分量 {geo['solid_components']} 个，未在三轴连续。请加密网格。"
    geo.update(spacing_um=geo['pitch_mm']*1000/geo['size'],eligible=not reason,reason=reason,
               bits=base64.b64encode(np.packbits(mask.ravel(),bitorder='little')).decode('ascii'))
    return geo,mask


def preview(inputs):
    if not isinstance(inputs,dict) or inputs.keys()-set(GEO_KEYS):
        raise ValueError('预览只接受网格、杆径比、周期边长和流向。')
    return _geometry(validate(dict(inputs, study='single', max_steps=12000)))[0]


def _plan(p):
    if p['study']=='mesh':
        return [p|{'size':size} for size in SIZES]
    if p['study']=='ratios':
        return [p|{'ratio':ratio} for ratio in RATIOS]
    return [p]


def _finite(v):
    return type(v) in (int,float) and isfinite(v)


def _check(trial,geo,force,limit,source):
    expected = dict(mask_sha256=geo['mask_sha256'],source_sha256=source,axis=geo['axis'],
                    interval=INTERVAL,steps_requested=limit,force=force,nu=.2,lambda_trt=3/16)
    if trial.get('ok') is not True or any(trial.get(k)!=v for k,v in expected.items()):
        return '求解标识、几何或运行条件不符，请核对文件。'
    steps = trial.get('steps')
    if type(steps) is not int or not 2*INTERVAL<=steps<=limit or steps%INTERVAL:
        return '监测步数异常，无法确认两个完整的采样窗。'
    for key,cap,message in (
        ('mass_error',1e-8,'质量守恒异常，请核查周期同步。'),
        ('density_error',1e-3,'密度偏差过大，请降低驱动。'),
        ('max_speed',.05,'局部速度过大，请降低驱动。'),
        ('drift',1e-6,'末窗仍在变化，建议增加步数。'),
        ('flux_spread',1e-3,'截面流量不一致，请核对守恒与边界。')):
        value = trial.get(key)
        if not _finite(value) or not 0<=value<=cap:
            return message
    if trial.get('converged') is not True or trial['drift']>=1e-6:
        return '速度场未连续两窗稳定，建议先增加步数。'
    velocity = trial.get('mean_velocity')
    if not _finite(velocity) or velocity*force<=0 or abs(velocity)>trial['max_speed']:
        return '表观流速方向或量级异常，请核查驱动。'
    low,high = trial.get('flux_min'),trial.get('flux_max')
    tol = abs(velocity)*1e-10
    if (not _finite(low) or not _finite(high) or low>high or not low-tol<=velocity<=high+tol
            or not isclose(max(abs(low-velocity),abs(high-velocity))/abs(velocity),
                           trial['flux_spread'],abs_tol=1e-12)):
        return '截面速度范围与全域平均值不符，请重新核查监测记录。'
    tail = trial.get('monitor_tail')
    if (not isinstance(tail,list) or len(tail)!=2 or
        any(not isinstance(t,dict) or t.get('step')!=steps-i*INTERVAL
            or not _finite(t.get('drift')) or not 0<=t['drift']<1e-6
            or not _finite(t.get('mean_velocity')) or abs(t['mean_velocity'])<=1e-14
            for i,t in enumerate(reversed(tail))) or
        tail[-1]['mean_velocity']!=velocity or tail[-1]['drift']!=trial['drift']):
        return '末两窗记录缺失或与摘要不符，请检查求解日志。'
    return ''


def _permeability(trial,geo):
    return .2*(trial['mean_velocity']/trial['force'])*(geo['spacing_um']*1e-6)**2


def _accept(group,trial,limit,source):
    geo = group['geo']
    i = len(group['trials'])
    if 'history' in trial:
        trial = dict(trial,monitor_tail=trial['history'][-2:])
    reason = _check(trial,geo,FORCES[i],limit,source)
    value = None if reason else _permeability(trial,geo)
    if value is not None and i:
        diff = abs(value/group['trials'][0]['k_m2']-1)
        group['reverse_error' if i==1 else 'double_error'] = diff
        if diff>.01:
            reason = ('反向不对称' if i==1 else '倍增偏离线性') + f'，相对偏差 {diff:.2%} 超过 1%。请复查几何和驱动。'
    # Histories remain with the per-case CSV on disk. Never store NaN in SQLite.
    measured = {k:(None if isinstance(v,float) and not isfinite(v) else v)
                for k,v in trial.items() if k!='history'}
    group['trials'].append(measured|dict(k_m2=value,reason=reason))
    group['reason'] = reason
    if not reason and i==2:
        group['k_m2'] = sum(t['k_m2'] for t in group['trials'][:2])/2


def _reuse(group,prior,limit,source):
    for result in prior:
        if result.get('status') not in ('pore_local','pore_review') or not result.get('ok'):
            continue
        for old in result.get('groups',[]):
            if (old.get('k_m2') is None or len(old.get('trials',[]))!=3 or
                any(old['geo'].get(k)!=group['geo'][k] for k in (*GEO_KEYS,'mask_sha256'))):
                continue
            # Recheck the measurements, not the saved pass flag or K.
            check = dict(group,trials=[])
            for trial in old['trials']:
                _accept(check,trial,limit,source)
                if check['reason']:
                    break
            if check['k_m2'] is not None:
                group.update(check,reused_from=old.get('reused_from') or result['run_id'],
                             mesh_warning=old.get('mesh_warning'))
                return True
    return False


def _display(x):
    return f'{x:.3g}' if _finite(x) else '—'


def _summarize(result,params):
    groups = result['groups']
    good = [g for g in groups if g['k_m2'] is not None]
    rows = result['table']['rows']
    for g in groups:
        for i,t in enumerate(g['trials']):
            rows.append([f"{g['geo']['size']}³ / {g['geo']['ratio']:.2f}", ('+1','−1','+2')[i],
                         t.get('steps','—'),_display(t['k_m2']),_display(t.get('drift')),
                         _display(t.get('flux_spread')),'异常' if t['reason'] else '通过'])
    if result['status']=='stopped':
        result.update(detail='按请求停止，保留已完成对照。',next='核对已完成的组，再决定是否继续。')
        return
    if not result['ok']:
        result.update(status='pore_failed',next='检查运行目录的编译和求解日志。')
        return
    flags = result['warnings']
    flags.extend(g['label']+'　'+g['reason'] for g in groups if g['reason'])
    if params['study']=='mesh' and len(good)>=2:
        first,last = good[-2:]
        delta = abs(first['k_m2']/last['k_m2']-1)
        result['mesh_delta'] = delta
        info = f"最细两档有效网格 {first['geo']['size']}³ 与 {last['geo']['size']}³ 相差 {delta:.2%}，以细网格为分母。"
        if delta>.05:
            warning = info+'超过本例 5% 筛查线，尚不能排除网格影响。'
            flags.append(warning)
            for group in good:
                group['mesh_warning'] = warning
        else:
            result['findings'].append(info+'两档接近仍需检查几何离散误差。')
    for group in good:
        if group.get('mesh_warning') and group['mesh_warning'] not in flags:
            flags.append(group['mesh_warning'])
    if params['study']=='ratios' and len(good)>=2:
        result['findings'].append('杆径比较只反映同一网格下的结构变化，每个杆径仍要独立检查网格敏感性。')
    result.update(status='pore_review' if flags else 'pore_local',
                  detail=f"{len(good)} / {len(groups)} 组通过正向、反向和双倍驱动核查。"
                         +f"实际求解 {result['executions']} 次，复用 {sum(bool(g['reused_from']) for g in groups)} 组。",
                  next='先复核未通过的对照与体素几何，再决定是否加密。' if flags else
                       '先核对网格敏感性，再用同工况实物测量校验结构。')


def _save(path,value):
    tmp = path.with_suffix('.'+uuid4().hex+'.tmp')
    tmp.write_text(json.dumps(value,ensure_ascii=False,allow_nan=False,indent=2),encoding='utf-8')
    # A Windows reader may briefly hold the new file without FILE_SHARE_DELETE.
    # Publish the same serialized result again, never restart the solver.
    for delay in (0,.05,.15,.4,.8,1.6):
        if delay:
            sleep(delay)
        try:
            tmp.replace(path)
            return
        except OSError as exc:
            if getattr(exc,'winerror',None) not in (5,32,33) or delay==1.6:
                raise


def run(inputs, *, progress=None, stopped=None, run_id=None, output=OUTPUT, prior=(), solve=None):
    params = validate(inputs)
    run_id = run_id or uuid4().hex
    if not re.fullmatch(r'[a-f0-9]{32}',run_id):
        raise ValueError('无效的运行编号。')
    root = Path(output)/run_id
    root.mkdir(parents=True,exist_ok=False)
    source = kernel_hash()
    plan = _plan(params)
    _save(root/'plan.json',dict(plan=plan,forces=FORCES,interval=INTERVAL,source_sha256=source))
    if solve is None:
        from scripts.pore_engine import PoreEngine
        solve = PoreEngine(root).run
    result = dict(ok=True,run_id=run_id,source_sha256=source,groups=[],status='running',
        source=f"理想泡沫铜 · {STUDIES[params['study']]} · {params['pitch_mm']} mm · {params['axis'].upper()} 向",
        table=dict(headers=['网格 / 杆径比','驱动 ×10⁻⁶','步数','Kᵢᵢ m²','末窗变化','截面偏差','核查'],rows=[]),
        executions=0, warnings=[], findings=[
            '单相周期流动，表观渗透率取正反驱动均值。倍增检验的偏差上限为 1%。',
            '模型未使用铜的热物性，不能据此推断复合板导热、熔化时间或实物渗透率。'])
    def update(label,stage):
        result['current']=dict(label=label,stage=stage)
        if progress:
            progress(result)
    seen = {}
    limit = params['max_steps']
    try:
        for i,p in enumerate(plan,1):
            if stopped and stopped():
                result['status']='stopped'
                break
            label = f"{p['size']}³ · 杆径比 {p['ratio']:.2f}"
            update(f'{i}/{len(plan)}　'+label,'检查孔隙与骨架')
            geo,mask = _geometry(p)
            group = dict(geo=geo,label=label+f" · 孔隙率 {geo['porosity']:.2%}",
                         k_m2=None,trials=[],reused_from=None,reason=geo['reason'])
            result['groups'].append(group)
            if not geo['eligible']:
                continue
            if geo['mask_sha256'] in seen:
                group['reason']='与'+seen[geo['mask_sha256']]+' 的体素相同，跳过重复计算。请用更细网格区分。'
                continue
            seen[geo['mask_sha256']] = label
            if params['reuse'] and _reuse(group,prior,limit,source):
                continue
            for g,action in zip(FORCES,('正向','反向','双倍驱动')):
                if stopped and stopped():
                    result['status']='stopped'
                    break
                update(f'{i}/{len(plan)}　'+label,action+' · 最多 '+str(limit)+' 步')
                result['executions']+=1
                trial = solve(mask,p['axis'],g,limit,INTERVAL)
                _accept(group,trial,limit,source)
                if group['reason']:
                    break
            if result['status']=='stopped':
                group['reason']='已停止，缺少完整对照。'
                break
        if stopped and stopped() and result['status']!='stopped':
            result['findings'].append('收到停止请求时，所有计划中的组均已结束。')
    except Exception as exc:
        result.update(ok=False,detail=str(exc)[:1000] or '运行中断。')
    result.pop('current',None)
    _summarize(result,params)
    try:
        _save(root/'summary.json',result)
        _save(root.parent/'summary.json',result)
    except OSError as exc:
        result['warnings'].append(f'未能全部写出本地摘要，请以本版实验记录为准。{exc}')
        if result['status']=='pore_local':
            result['status']='pore_review'
    return result
