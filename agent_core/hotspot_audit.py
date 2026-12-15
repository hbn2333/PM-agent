"""Check the numerical evidence of a paired plate run without calling either solver."""
from functools import lru_cache
from hashlib import sha256
from math import expm1, isclose, isfinite

from scripts import hotspot


_PRIORS = dict(side=.10, face=.001, h=20000., k_s=390., k_f=.60, cv_s=3.45e6, cv_f=4.18e6)
_CASES = ('uniform', 'spot', 'capacity', 'conductivity')


def _require(test, reason):
    if not test:
        raise ValueError(reason)


def _number(x):
    _require(type(x) in (float, int) and isfinite(x), '热对照存在非有限数或无效类型。')
    return x


def _same(actual, expected, field):
    _require(isclose(_number(actual), expected, rel_tol=1e-11, abs_tol=1e-10),
             f'{field} 与独立计算结果不符。')


@lru_cache(maxsize=6)
def _geometry(size, ratio):
    from scripts import kelvin
    mask = kelvin.mask(size, ratio)
    return sha256(mask.tobytes()).hexdigest(), 1-float(mask.mean())


def _materials(inputs, arms, media, size, index):
    _require(type(media) is list and len(media) == 2, '需要两组骨架导热数据。')
    for arm, ratio, result in zip(arms, inputs['ratios'], media):
        signature, eps = _geometry(size, ratio)
        _require(type(result['size']) is int and result['size'] == size
                 and result['ratio'] == arm['cell']['ratio'] == ratio and result['axis'] == inputs['axis']
                 and result['mask_hash'] == arm['mask_hashes'][index] == signature
                 and result['porosity'] == arm['grids'][index]['porosity'] == eps,
                 '骨架尺寸、方向、原始掩膜或孔隙率与配对依据不一致。')
        p = _PRIORS
        _same(result['cv'], (1-eps)*p['cv_s'] + eps*p['cv_f'], '骨架两相体积热容')
        low = 1/((1-eps)/p['k_s'] + eps/p['k_f'])
        high = (1-eps)*p['k_s'] + eps*p['k_f']
        _require(low <= _number(result['k_w_mk']) <= high, '等效导热系数超出两相串并联界限。')
        _require(type(result['iterations']) is int and 0 < result['iterations'] <= 4000
                 and 0 <= _number(result['residual']) <= 1e-10
                 and 0 <= _number(result['balance']) <= 1e-7,
                 '骨架导热方程残差或冷热端能量不平衡超限。')


@lru_cache(maxsize=64)
def _reference(kd, cd, h, n, fraction, power, inlet, pulse, full):
    """Project the rectangular source analytically on full-plate Neumann modes.

    The production solve projects actual cell loads on one quadrant. Here the
    odd modes vanish by symmetry. The sum over heater cells for mode 2j,
    evaluated at the central cell, is 2 sin(pi*j*f) cot(pi*j/n) / n.
    """
    import numpy as np
    from scripts.thermal_plate import _times

    j = np.arange(1, n//2)
    j = j[(j*fraction) % 1 != 0]  # exact zeros, including uniform heating
    angle = np.pi*j/n
    weights = np.r_[fraction, 2*np.sin(np.pi*j*fraction)/(n*np.tan(angle))]
    side = _PRIORS['side']
    one_dim = np.r_[0., 4*kd*(n/side)**2*np.sin(angle)**2] + h/2
    load = power/(side*fraction)**2
    steady = load*np.outer(weights, weights)/np.add.outer(one_dim, one_dim)
    rates = one_dim/cd
    peak = steady * -np.expm1(-pulse*np.add.outer(rates, rates))
    rise, pulse_rise = float(steady.sum()), float(peak.sum())
    mean = power/(h*side**2)
    tau = cd/h
    out = dict(tau_s=tau, steady_mean_c=inlet+mean,
               pulse_mean_c=inlet-mean*expm1(-pulse/tau), steady_c=inlet+rise, pulse_c=inlet+pulse_rise)

    def remaining(matrix, ts):
        # The x and y decays separate. Only the centre needs to be evaluated.
        decay = np.exp(-np.outer(ts, rates))
        return ((decay @ matrix)*decay).sum(axis=1)

    times = _times(pulse)
    t = np.array(times if full else times[-1:])
    deficit = remaining(steady, t)
    cooling = remaining(peak, np.maximum(0., t-pulse))
    out['tail_error'] = max(abs(float(deficit[-1]))/rise, abs(float(cooling[-1]))/pulse_rise)
    if full:
        step = inlet+rise-deficit
        switched = np.where(t <= pulse, step, inlet+cooling)
        out['series'] = tuple(zip(times, step.tolist(), switched.tolist()))
    return out


def _plate(row, inputs, material_k, material_cv, fraction, h, n, full):
    p, d = _PRIORS, inputs['thickness']
    kd = d*material_k['k_w_mk'] + p['face']*p['k_s']
    cd = d*material_cv['cv'] + p['face']*p['cv_s']
    _require(type(row['n']) is int and row['n'] == n and _number(row['fraction']) == fraction,
             '板网格或热源边长与登记条件不符。')
    _same(row['k'], kd/(d+p['face']), '板内横向导热系数')
    _same(row['cv'], cd/(d+p['face']), '板材体积热容')
    _require(0 <= _number(row['balance']) <= 1e-8 and _number(row['tail_error']) >= 0,
             '薄板能量不平衡或末时刻误差异常。')
    full = full or 'series' in row
    ref = _reference(kd, cd, h, n, fraction, inputs['power'], inputs['inlet'], inputs['pulse'], full)
    for key in ('steady_mean_c','pulse_mean_c','tau_s','steady_c','pulse_c','tail_error'):
        _same(row[key], ref[key], key)
    if full:
        _require(type(row['series']) is list and len(row['series']) == len(ref['series']),
                 '阶跃、脉冲曲线缺少完整采样。')
        for observed, (t, step, pulse) in zip(row['series'], ref['series']):
            _require(_number(observed['t_s']) == t, '采样时刻或关断时间有变。')
            _same(observed['step_c'], step, '阶跃响应')
            _same(observed['pulse_c'], pulse, '脉冲响应')


def _cases(inputs, media, cases, h, n, full=False):
    _require(type(cases) is list and len(cases) == 4, '缺少完整的四组热对照。')
    a, b = media
    # A is fixed. In the last two counterfactuals only one property of B changes.
    for name, case, (conductivity, capacity) in zip(_CASES, cases, ((b,b),(b,b),(a,b),(b,a))):
        _require(case['id'] == name and case['label'] == hotspot.LABELS[name], '热对照顺序或名称错误。')
        fraction = 1 if name == 'uniform' else inputs['fraction']
        _plate(case['a'], inputs, a, a, fraction, h, n, full)
        _plate(case['b'], inputs, conductivity, capacity, fraction, h, n, full)


def check(inputs, arms, raw):
    """Raise ValueError on inconsistent data. No material or design verdict is issued."""
    try:
        hotspot.validate(inputs)
        _require(len(arms) == 2 and raw['ok'] is True and raw['status'] == 'comparison'
                 and raw['sample_eligible'] is False and raw['conditions'] == _PRIORS,
                 '原始对照或固定换热条件不一致。')
        _materials(inputs, arms, raw['media'], 64, -1)
        _materials(inputs, arms, raw['coarse'], 48, -2)
        h = _PRIORS['h']
        _cases(inputs, raw['media'], raw['cases'], h, 256, True)
        variants = ((64,128,h), (48,256,h), (64,256,h/2), (64,256,2*h))
        _require(type(raw['checks']) is list and len(raw['checks']) == len(variants),
                 '热敏感性试算缺项。')
        for test, (size, n, boundary) in zip(raw['checks'], variants):
            _require(type(test['size']) is int and test['size'] == size and type(test['n']) is int
                     and test['n'] == n and _number(test['h']) == boundary, '敏感性试算的边界或网格已变。')
            media = raw['media'] if size == 64 else raw['coarse']
            _cases(inputs, media, test['cases'], boundary, n)
        rows = [[i, c['a']['pulse_c'], c['b']['pulse_c'], c['a']['steady_c'], c['b']['steady_c']]
                for i, c in enumerate(raw['cases'], 1)]
        # Lab stores a second, independently serialized table for display.
        for table in ([raw, raw['table']] if 'table' in raw else [raw]):
            _require(table['rows'] == rows and all(type(v) in (int,float) for row in table['rows'] for v in row)
                     and table['headers'] == ['工况序号','A 脉冲峰温 °C','B 脉冲峰温 °C','A 稳态 °C','B 稳态 °C'],
                     '汇总表数值、顺序或单位不一致。')
    except (TypeError, KeyError, AttributeError, IndexError, ArithmeticError) as exc:
        raise ValueError('热对照缺项或数值格式异常。') from exc
