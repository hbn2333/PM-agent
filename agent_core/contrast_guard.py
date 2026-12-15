"""Check single-factor interventions on a transient PCM board."""
from fractions import Fraction
from math import isclose

from scripts.pcm_transient import validate


_LABELS = {'area': '迎热面积', 'thickness': '板厚', 'htc': '壁面换热系数', 'order': '层序'}


def _inventory(p):
    # Decimal inputs in m², mm, kg/m³ and kJ/kg. The pore volume is fully filled.
    x = {key: Fraction(str(value)) for key, value in p.items()}
    volume = x['area'] * x['thickness'] / 1000
    pore = volume * (x['fraction'] * x['eps_a'] + (1-x['fraction']) * x['eps_b'])
    return dict(copper_m3=volume-pore, pcm_m3=pore,
                capacity_kwh=pore*x['density']*x['latent']*x['utilization']/3600)


def _check(base, trial, factor):
    if not isinstance(factor, str) or factor not in _LABELS:
        raise ValueError('请选择层序、壁面换热系数、迎热面积或板厚之一。')
    base, trial = validate(base), validate(trial)
    for p in (base, trial):
        p.pop('source', None)
    expected = base.copy()
    if factor == 'order':
        if base['fraction'] in (0, 1) or (base['k_a'], base['eps_a']) == (base['k_b'], base['eps_b']):
            raise ValueError('均匀板或两层物性相同，换序无法形成有效对照。')
        if not isclose(trial['fraction'], 1-base['fraction'], rel_tol=0, abs_tol=1e-15):
            raise ValueError('换序必须保持每种材料的层厚不变。')
        expected.update(fraction=trial['fraction'], eps_a=base['eps_b'], eps_b=base['eps_a'],
                        k_a=base['k_b'], k_b=base['k_a'])
    else:
        if trial[factor] == base[factor]:
            raise ValueError(f'{_LABELS[factor]}没有改变。')
        expected[factor] = trial[factor]
    changed = [k for k in expected if trial[k] != expected[k]]
    if changed:
        raise ValueError(f'与单独改变{_LABELS[factor]}的预期条件不符，请检查 ' + '、'.join(changed) + '。')
    before, after = _inventory(base), _inventory(trial)
    if factor == 'order':
        # Only the computed complement may be rounded. Do not report it as a material change.
        if any(not isclose(before[k], after[k], rel_tol=2e-11) for k in before):
            raise ValueError('换序前后的铜和 PCM 用量或可用潜热不一致。')
        after = before
    metrics = {key+'_change_pct': float(100*(after[field]/before[field]-1))
               for key, field in [('copper','copper_m3'), ('pcm','pcm_m3'), ('capacity','capacity_kwh')]}
    metrics['base'] = {k: float(v) for k, v in before.items()}
    metrics['trial'] = {k: float(v) for k, v in after.items()}
    return metrics


def check_contrast(base, trial, factor):
    """Verify model inputs and report material consequences independently of the planner."""
    try:
        metrics = _check(base, trial, factor)
    except ValueError as exc:
        return dict(ok=False, reason=str(exc), metrics={})
    return dict(ok=True, reason=f'仅改变{_LABELS[factor]}，其余模型条件已核对。', metrics=metrics)
