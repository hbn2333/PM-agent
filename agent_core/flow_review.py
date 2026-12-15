"""Audit a Kelvin-flow experiment using the saved masks, monitors and final fields.

Successful numerical screening never establishes a measured material property.
The plugin's convergence, permeability and grid verdicts are claims to check.
"""
import base64
import csv
import hashlib
import json
from math import isclose, isfinite, sqrt
from pathlib import Path
import re

from scripts import pore_study


_FORCES = (1e-6, -1e-6, 2e-6)
_LEGACY_KERNEL = 'a4bfec5bc7a086840d23e8c4cb48ab155da4e3a373cc6769977ba03754c1ca6b'
_INTERVAL = 100
_PEAKS = dict(mass_error=1e-8, density_error=1e-3, max_speed=.05)
_COLUMNS = ['step', 'mean_velocity', 'mass_error', 'density_error', 'drift', 'max_speed',
            'flux_min', 'flux_max']
_HEADERS = ['网格 / 杆径比', '驱动 ×10⁻⁶', '步数', 'Kᵢᵢ m²', '末窗变化', '截面偏差', '核查']
_RECHECK = '核对原始掩膜、监测 CSV 和速度场，必要时关闭复用后重新计算。'
_REFINE = '先核对体素孔隙率和铜骨架连续性，再加密网格。'


class _Rejected(ValueError):
    def __init__(self, reason, hint):
        super().__init__(reason)
        self.hint = hint


def _require(condition, message, hint=_RECHECK):
    if not condition:
        raise _Rejected(message, hint)


def _number(value):
    return type(value) in (int, float) and isfinite(value)


def _matches(data, expected, message):
    _require(isinstance(data, dict), message)
    for key, value in expected.items():
        actual = data.get(key)
        _require(type(actual) is type(value) and actual == value, message)


def _near(reported, calculated, label, absolute=0.):
    _require(_number(reported) and isclose(reported, calculated, rel_tol=1e-10, abs_tol=absolute),
             label + '与独立复算不符。')


def _file(root, folder, name, limit):
    path = (folder / name).resolve(strict=True)
    _require(path == folder/name and path.is_relative_to(root) and path.is_file()
             and 0 < path.stat().st_size <= limit,
             '原始文件位置或大小异常。')
    return path


def _plan(root, run_id, source):
    # The physical pitch and strut diameter cannot be inferred from the binary
    # mask. Different diameters can even produce the same voxels on coarse grids.
    path = _file(root, root / run_id, 'plan.json', 8192)
    saved = json.loads(path.read_text(encoding='utf8'))
    _matches(saved, dict(forces=list(_FORCES), interval=_INTERVAL, source_sha256=source),
             '原始驱动、采样间隔或源码不同。')
    items = saved['plan']
    _require(isinstance(items, list) and len(items) in (1, 3) and
             all(pore_study.validate(item) == item for item in items), '原始对照条件不完整。')
    _require(source != _LEGACY_KERNEL or all(item['size'] != 64 for item in items),
             '旧版求解器不支持 64³，无法确认原始网格。')
    return items


def _monitors(path, trial, force, limit):
    """Reconstruct the first possible stopping time, including pre-tail peaks."""
    history = []
    stable = 0
    with path.open('r', encoding='ascii', newline='') as stream:
        rows = csv.reader(stream)
        _require(next(rows, []) == _COLUMNS, '原始监测列或顺序不同。')
        for i, row in enumerate(rows, 1):
            step = i * _INTERVAL
            _require(stable < 2 and step <= limit and len(row) == len(_COLUMNS)
                     and int(row[0]) == step, '采样步号、监测窗或停止时刻异常。')
            frame = dict(zip(_COLUMNS[1:], map(float, row[1:])))
            _require(all(map(isfinite, frame.values())) and frame['drift'] >= 0,
                     '监测数据含非有限数或负残差。')
            _require(all(0 <= frame[k] <= cap for k, cap in _PEAKS.items()),
                     '质量误差、密度偏差或局部速度超限。', '核对质量守恒和周期边界，检查驱动强度。')
            u = frame['mean_velocity']
            stable = stable + 1 if frame['drift'] < 1e-6 and abs(u) > 1e-14 else 0
            low, high = frame['flux_min'], frame['flux_max']
            _require(low <= high and low - abs(u)*1e-10 <= u <= high + abs(u)*1e-10
                     and abs(u) <= frame['max_speed'], '截面流量和全域表观速度不相容。')
            spread = max(abs(low-u), abs(high-u))/abs(u) if abs(u) > 1e-14 else None
            history.append(dict(frame, step=step, flux_spread=spread))
    _require(stable == 2 and trial['converged'] is True, '尚无连续两个完整的稳定监测窗。',
             '先延长求解步数，复核收敛速度与质量守恒。')
    tail = history[-2:]
    _require(isinstance(trial.get('monitor_tail'), list) and len(trial['monitor_tail']) == 2,
             '末两窗记录缺失。')
    for frame, saved in zip(tail, trial['monitor_tail']):
        _require(frame['mean_velocity']*force > 0 and frame['flux_spread'] <= 1e-3,
                 '末两窗流向或截面流量偏差异常。', '核对驱动方向和周期截面守恒。')
        _matches(saved, frame, '末两窗摘要与原始监测不符。')
    summary = tail[-1] | {k:max(frame[k] for frame in history) for k in _PEAKS}
    summary['steps'] = summary.pop('step')
    _matches(trial, summary, '步数、峰值或末帧汇总与原始监测不符。')
    return tail


def _field(path, mask, axis, tail):
    """Integrate axial superficial velocity over *all* sites, including solids."""
    import numpy as np
    # Read only the fixed-size, non-object format written by PoreEngine.
    with path.open('rb') as stream:
        _require(np.lib.format.read_magic(stream) == (1, 0), '末帧速度文件格式有误。')
        shape, fortran, dtype = np.lib.format.read_array_header_1_0(stream)
        _require(shape == (*mask.shape, 3) and not fortran and dtype == np.dtype('float64'),
                 '速度场尺寸、存储顺序或类型不同。')
        field = np.frombuffer(stream.read(), dtype=dtype).reshape(shape)
    _require(np.isfinite(field).all() and not field[mask == 1].any() and np.abs(field).max() <= .05,
             '末帧速度非有限、局部速度超限或固体格非零。')
    u = field[..., 'xyz'.index(axis)]
    fluxes = u.mean(axis=tuple(k for k, a in enumerate('zyx') if a != axis))
    prev, last = tail
    _near(last['mean_velocity'], float(u.mean()), '表观速度')
    _near(last['flux_min'], float(fluxes.min()), '最小截面通量')
    _near(last['flux_max'], float(fluxes.max()), '最大截面通量')
    norm2 = np.square(field).sum(axis=-1)
    _near(last['max_speed'], sqrt(float(norm2.max())), '末帧最大速度')
    # Only the final field is archived. Cauchy-Schwarz bounds the change of
    # the recorded mean by the relative field drift and the final L2 norm.
    n = int((mask == 0).sum())
    bound = last['drift'] * sqrt(n * max(float(norm2.sum()), n*1e-28))/mask.size
    _require(abs(last['mean_velocity']-prev['mean_velocity']) <= bound + 1e-14,
             '末两窗平均速度变化与速度场残差不相容。')


def _geometry(geo, p):
    import numpy as np
    from scripts import kelvin
    mask = kelvin.mask(p['size'], p['ratio'])
    values = kelvin.describe(mask, p['axis'])
    bits = base64.b64encode(np.packbits(mask.ravel(), bitorder='little')).decode('ascii')
    _matches(geo, dict(values, bits=bits, size=p['size'], ratio=p['ratio'], pitch_mm=p['pitch_mm'],
                       spacing_um=p['pitch_mm']*1000/p['size']), '体素几何、流向或尺寸不符。')
    _require(geo['eligible'] is True and not geo['reason'] and all(values[k] for k in
             ('connected','periodic_connected','fully_periodic_connected',
              'solid_connected','solid_winds_all_axes')), '孔隙或铜骨架未贯通。', _REFINE)
    return mask


def _trial(root, origin, trial, mask, p, force, source):
    name = trial['case_dir']
    _require(re.fullmatch('case-[a-f0-9]{32}', name), '驱动算例编号无效。')
    folder = root / origin / name
    def artifact(name, limit):
        return _file(root, folder, name, limit)
    expected = dict(axis=p['axis'], shape_zyx=list(mask.shape), solid=1, fluid=0, case_dir=name,
                    mask_sha256=hashlib.sha256(mask).hexdigest(), source_sha256=source,
                    porosity=float((mask == 0).mean()), nu=.2, lambda_trt=3/16, force=force,
                    steps_requested=p['max_steps'], interval=_INTERVAL)
    config = json.loads(artifact('config.json', 8192).read_text(encoding='utf8'))
    for data in (config, trial):
        _matches(data, expected, '驱动条件、掩膜、源码或单位参数不同。')
    _require(artifact('mask.raw', mask.size).read_bytes() == mask.tobytes(), '原始掩膜与几何不符。')
    _require(trial['ok'] is True, '求解未成功。')
    tail = _monitors(artifact('monitor.csv', 65536), trial, force, p['max_steps'])
    _field(artifact('velocity.npy', mask.size*24 + 1024), mask, p['axis'], tail)
    spacing_m = p['pitch_mm'] / (1000 * p['size'])
    value = .2 * tail[-1]['mean_velocity']/force * spacing_m**2
    _near(trial['k_m2'], value, '渗透率换算')
    return value


def _review(p, result, root):
    # Compatibility applies to the run as a whole. All constituent artifacts
    # must still match this run's own source hash, including reused groups.
    source = result['source_sha256']
    _require(result['ok'] is True and result['status'] in ('pore_review', 'pore_local')
             and re.fullmatch('[a-f0-9]{32}', result['run_id'])
             and pore_study.compatible_kernel(source), '未完成有效对照，或求解源码已变化。')
    if p['study'] == 'mesh':
        plan = [dict(p, size=n) for n in (24, 32, 48)]
    elif p['study'] == 'ratios':
        plan = [dict(p, ratio=r) for r in (.06, .08, .10)]
    else:
        plan = [p]
    _require(_plan(root, result['run_id'], source) == plan, '原始对照计划与申请条件不一致。')
    label = pore_study.STUDIES[p['study']]
    _require(result['source'] == f"理想泡沫铜 · {label} · {p['pitch_mm']} mm · {p['axis'].upper()} 向",
             '对照来源必须标明理想泡沫铜与计算条件。')
    groups = result['groups']
    _require(isinstance(groups, list) and len(groups)==len(plan), '计划与已完成的对照组数量不符。')
    values, trials, rows, grids, seen = [], [], [], [], set()
    executions = 0
    for group, params in zip(groups, plan):
        geo = group['geo']
        mask = _geometry(geo, params)
        _require(geo['mask_sha256'] not in seen, '不同杆径生成相同的体素结构。', _REFINE)
        seen.add(geo['mask_sha256'])
        origin = group['reused_from']
        if origin is None:
            origin = result['run_id']
            executions += 3
        else:
            _require(p['reuse'] and re.fullmatch('[0-9a-f]{32}', origin) and origin != result['run_id'],
                     '复用来源或授权不符。')
            keys = ('size', 'ratio', 'pitch_mm', 'axis', 'max_steps')
            _require(any(all(item[k] == params[k] for k in keys) for item in _plan(root, origin, source)),
                     '复用记录的原始几何、流向或步数上限与申请不符。')
        runs = group['trials']
        _require(isinstance(runs, list) and 1 <= len(runs) <= 3, '缺少有效驱动。')
        ks = []
        for i, t in enumerate(runs):
            k = _trial(root, origin, t, mask, params, _FORCES[i], source)
            if i:
                error = abs(k/ks[0]-1)
                _require(error <= .01, '反向或双倍驱动渗透率偏差超过 1%。', '复核结构对称性和弱驱动线性区。')
                _near(group['reverse_error' if i == 1 else 'double_error'], error, '驱动偏差', 1e-12)
            _require(not t['reason'], '该驱动仍有未解决的异常。')
            ks.append(k)
            trials.append(t)
            rows.append([f"{geo['size']}³ / {geo['ratio']:.2f}", ('+1','−1','+2')[i], t['steps'],
                         f"{t['k_m2']:.3g}", f"{t['drift']:.3g}", f"{t['flux_spread']:.3g}", '通过'])
        _require(len(ks)==3 and not group['reason'], '缺少正向、反向或双倍驱动的有效对照。')
        values.append((ks[0]+ks[1])/2)
        _near(group['k_m2'], values[-1], '正反驱动均值')
        grids.append(dict(size=params['size'],porosity=geo['porosity'],k_m2=values[-1],
                          steps=max(t['steps'] for t in runs)))

    _matches(result, {'executions':executions}, '实际求解和复用组数不符。')
    _matches(result['table'], dict(headers=_HEADERS, rows=rows), '对照表的单位、数值或结论不符。')
    warnings = result['warnings']
    _require(isinstance(warnings, list) and (result['status']=='pore_review') == bool(warnings)
             and all(not g.get('mesh_warning') or g['mesh_warning'] in warnings for g in groups),
             '未保留完整复核告警。')
    metrics = dict(axis=p['axis'], study=p['study'], groups=len(groups), trials=len(trials), grids=grids,
                   sample_eligible=False, mesh_delta=None, max_drift=max(t['drift'] for t in trials),
                   max_mass_error=max(t['mass_error'] for t in trials),
                   max_flux_spread=max(t['flux_spread'] for t in trials))
    if p['study'] != 'mesh':
        return metrics, '已核对各驱动和速度场，当前对照未检验网格敏感性。', '同一杆径和流向下做网格对照。'
    delta = abs(values[-2]/values[-1]-1)
    _near(result['mesh_delta'], delta, '网格差异', 1e-12)
    metrics['mesh_delta'] = delta
    reason = f'9 次驱动均通过时间收敛与流量核对，32³ 与 48³ 的渗透率相差 {delta:.2%}。'
    if delta > .05:
        return metrics, reason+'超过 5% 筛查线，暂不采用渗透率。', _REFINE
    if warnings:
        return metrics, reason+'原记录仍有告警。', _RECHECK
    metrics['permeability_m2'] = values[-1]
    return metrics, reason+'仅支持理想 Kelvin 结构的轴向估算。', '按目标流向补实物样品的渗透率证据。'


def review_flow(inputs, result, *, output=pore_study.OUTPUT):
    """Return technical coherence and numerical usability separately. No DB writes."""
    try:
        params = pore_study.validate(inputs)
        metrics, reason, hint = _review(params, result, Path(output).resolve())
    except _Rejected as exc:
        reason, hint = str(exc), exc.hint
    except (ImportError, OSError):
        reason, hint = '缺少可读的原始算例、求解源码或 NumPy 环境。', _RECHECK
    except (ValueError, TypeError, KeyError, ArithmeticError, IndexError, AttributeError,
            RecursionError, EOFError, SyntaxError, csv.Error):
        reason, hint = '对照条件、运行记录或数值格式异常。', _RECHECK
    else:
        return dict(ok=True, usable='permeability_m2' in metrics, reason=reason, next=hint,
                    metrics=metrics)
    return dict(ok=False, usable=False, reason=reason, next=hint, metrics={})


def can_refine(inputs, result, check):
    """Only a previously audited 24/32/48 series with one grid warning qualifies."""
    try:
        p = pore_study.validate(inputs)
        m = check['metrics']
        if (p['study'] != 'mesh' or p['max_steps'] != 6000 or result['ok'] is not True
                or check['ok'] is not True or check['usable'] is not False
                or m['sample_eligible'] is not False or 'permeability_m2' in m
                or m['study'] != 'mesh' or m['axis'] != p['axis']
                or m['groups'] != 3 or m['trials'] != 9 or len(result['groups']) != 3
                or result['status'] != 'pore_review' or not _number(m['mesh_delta'])
                or m['mesh_delta'] <= .05):
            return False
        _near(result['mesh_delta'],m['mesh_delta'],'网格差异',1e-12)
        flag = (f"最细两档有效网格 32³ 与 48³ 相差 {result['mesh_delta']:.2%}，以细网格为分母。"
                "超过本例 5% 筛查线，尚不能排除网格影响。")
        if result['warnings'] != [flag]:
            return False
        for group,size in zip(result['groups'],(24,32,48)):
            _matches(group['geo'], dict(size=size,axis=p['axis'],pitch_mm=p['pitch_mm'],ratio=p['ratio']),
                     '原始网格条件已变化。')
            if (group['mesh_warning'] != flag or group['reason'] or len(group['trials']) != 3
                    or any(t['reason'] or t['steps_requested'] != 6000 for t in group['trials'])):
                return False
        return True
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,ArithmeticError):
        return False


def review_refinement(base_inputs, base_result, fine_inputs, fine_result, *, output=pore_study.OUTPUT):
    """Re-audit both raw archives before comparing their two finest grid estimates."""
    try:
        p = pore_study.validate(base_inputs)
        fine = pore_study.validate(fine_inputs)
        expected = dict(p,study='single',size=64,max_steps=12000,reuse=False)
        _require(fine == expected and base_result['run_id'] != fine_result['run_id'],
                 '加密须独立计算同流向、同周期和同杆径比的 64³ 单组，每次最多 12000 步。')
        old = review_flow(p,base_result,output=output)
        _require(old['ok'],old['reason'],old['next'])
        _require(can_refine(p,base_result,old),
                 '基准须为三档完整对照，且只有 32³ 与 48³ 网格差超限这一项告警。')
        extra = review_flow(fine,fine_result,output=output)
        _require(extra['ok'],extra['reason'],extra['next'])
        a,b = old['metrics'],extra['metrics']
        _require(fine_result['warnings']==[] and fine_result['executions']==3
                 and b['groups']==1 and b['trials']==3,
                 '64³ 加密须通过三次独立驱动审查且无其他告警。')
        grids = a['grids']+b['grids']
        k64 = grids[-1]['k_m2']
        delta = abs(grids[-2]['k_m2']/k64-1)
        # Keep the inclusive threshold when subtraction changes the last bit.
        if isclose(delta,.05,rel_tol=0.,abs_tol=1e-15):
            delta = .05
        metrics = dict(study='refinement',axis=p['axis'],groups=4,trials=12,grids=grids,
                       mesh_delta=delta,prior_mesh_delta=a['mesh_delta'],sample_eligible=False)
        for key in ('max_drift','max_mass_error','max_flux_spread'):
            metrics[key] = max(a[key],b[key])
        reason = (f"原 32³ 与 48³ 网格差 {a['mesh_delta']:.2%}，超过 5% 筛查线。"
                  f"复核 12 次驱动后，48³ 与 64³ 网格差 {delta:.2%}，以 64³ 为分母。")
        if delta <= .05:
            metrics['permeability_m2'] = k64
            reason += '仅支持理想 Kelvin 骨架的轴向估算。'
            hint = '按目标流向补实物渗透率证据，核实几何离散和线性区。'
        else:
            reason += '仍超过 5% 筛查线，暂停采用渗透率。'
            hint = '对比各档的体素孔隙率和铜骨架连通性，核实几何离散误差。'
        return dict(ok=True,usable=delta<=.05,reason=reason,next=hint,metrics=metrics)
    except _Rejected as exc:
        reason,hint = str(exc),exc.hint
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,ArithmeticError):
        reason,hint = '加密对照条件或原始记录不完整。',_RECHECK
    return dict(ok=False,usable=False,reason=reason,next=hint,metrics={})
