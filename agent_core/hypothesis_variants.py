"""Translate a single hypothesis into a bounded PCM model intervention."""
from fractions import Fraction
from math import isclose

from scripts.pcm_transient import FIELDS, validate
from .contrast_guard import _inventory, check_contrast


_LABEL = {'htc': ('壁面换热系数', 'W/(m²·K)'), 'area': ('迎热面积', 'm²'),
          'thickness': ('板厚', 'mm')}


def _volume(p):
    # m² × mm. Keep decimal products exact when clamping inverse thickness.
    return Fraction(str(p['area'])) * Fraction(str(p['thickness']))


def ranges(p, fixed_material):
    """Absolute input bounds. Layer reversal has no numeric argument."""
    p = validate(p)
    if type(fixed_material) is not bool:
        raise ValueError('请明确是否固定材料用量。')

    def limits(key):
        lo, hi = FIELDS[key]
        return [max(lo, p[key]/2), min(hi, p[key]*2)]

    result = {'htc': limits('htc')}
    area, thickness = limits('area'), limits('thickness')
    volume = _volume(p)
    low = max(area[0], float(volume / Fraction(str(thickness[1]))))
    high = min(area[1], float(volume / Fraction(str(thickness[0]))))
    if low < high:
        result['aspect'] = [low, high]
    if not fixed_material:
        result.update(area=area, thickness=thickness)
        if p['fraction'] not in (0, 1) and (p['k_a'], p['eps_a']) != (p['k_b'], p['eps_b']):
            result['fraction'] = [.01, .99]
    return result


def _changes(base, trial, factor):
    if factor not in ('aspect', 'fraction'):
        checked = check_contrast(base, trial, factor)
        if not checked['ok']:
            raise ValueError(checked['reason'])
        return checked['metrics']
    before, after = (_inventory({k: p[k] for k in FIELDS}) for p in (base, trial))
    if factor == 'aspect':
        if any(not isclose(before[k], after[k], rel_tol=1e-14) for k in before):
            raise ValueError('等体积变形未保持铜与 PCM 用量。')
        after = before  # Eliminate the rounding error of the derived thickness.
    return dict(base={k: float(v) for k, v in before.items()},
                trial={k: float(v) for k, v in after.items()},
                copper_change_pct=float(100 * (after['copper_m3']/before['copper_m3'] - 1)),
                pcm_change_pct=float(100 * (after['pcm_m3']/before['pcm_m3'] - 1)),
                capacity_change_pct=float(100 * (after['capacity_kwh']/before['capacity_kwh'] - 1)))


def build(p, factor, value, fixed_material):
    """Return a validated new input, the material change and the condition shown for review."""
    domain = ranges(p, fixed_material)
    if not isinstance(factor, str):
        raise ValueError('对照因素无效。')
    if factor == 'order':
        if value is not None:
            raise ValueError('换序不接受其他参数。')
        share = float(1 - Fraction(str(p['fraction'])))
        trial = dict(p, fraction=share, eps_a=p['eps_b'], eps_b=p['eps_a'],
                     k_a=p['k_b'], k_b=p['k_a'])
        condition = f'换序后原 B 层朝热源，厚度占比 {100*share:.9g}%'
    else:
        if factor not in domain:
            raise ValueError('该因素不适用于当前板型或材料用量约束。')
        low, high = domain[factor]
        if type(value) not in (int, float) or not low <= value <= high:
            raise ValueError(f'请给出范围 [{low:.9g}, {high:.9g}] 内的绝对值。')
        key = 'area' if factor == 'aspect' else factor
        if value == p[key]:
            raise ValueError('提案与原条件相同，无法形成对照。')
        trial = p | {key: value}
        if factor == 'aspect':
            # A rounded endpoint from ranges() can invert to one ulp outside the model.
            # Check volume preservation independently after the correction.
            lo, hi = FIELDS['thickness']
            thickness = float(_volume(p) / Fraction(str(value)))
            trial['thickness'] = min(hi, max(lo, thickness))
            condition = (f"等体积调整迎热面积 {p['area']:.9g} → {value:.9g} m²，"
                         f"板厚 {p['thickness']:.9g} → {trial['thickness']:.9g} mm")
        elif factor == 'fraction':
            condition = f"A 层厚度占比 {100*p[key]:.9g}% → {100*value:.9g}%"
        else:
            label, unit = _LABEL[factor]
            condition = f"{label} {p[key]:.9g} → {value:.9g} {unit}"
    trial = validate(trial)
    return trial, _changes(p, trial, factor), condition
