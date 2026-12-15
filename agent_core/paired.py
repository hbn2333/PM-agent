"""Matched film conductance controls for two independently audited PCM trials."""
from math import isclose, isfinite

from scripts.pcm_transient import validate
from .hypothesis_variants import build


def match(c):
    """Select one equal-material, equal-hA pair containing the current choice."""
    chosen = c.get('selected')
    if not chosen:
        return None
    eligible = []
    for item in c.get('candidates', []):
        try:
            proposal = item['proposal']
            kind = proposal['factor']
            if kind not in ('aspect', 'htc'):
                continue
            p = validate(item['inputs'])
            key = 'area' if kind == 'aspect' else 'htc'
            expected, _, _ = build(c['base']['inputs'], kind, proposal.get('value', p[key]), True)
            if p == expected:
                eligible.append((item['factor'], kind, p['area'] * p['htc']))
        except (KeyError, TypeError, ValueError):
            continue
    pairs = [dict(aspect=a, htc=h, ua_w_k=ua)
             for a, fa, ua in eligible if fa == 'aspect'
             for h, fh, uh in eligible if fh == 'htc' and a != h and chosen in (a, h)
             and isclose(ua, uh, rel_tol=1e-12)]
    return pairs[0] if len(pairs) == 1 else None


def _reading(c, key):
    rows = [t for t in c['trials'] if t['factor'] == key]
    if len(rows) != 1:
        raise ValueError('缺少唯一的配对实验记录。')
    t = rows[0]
    audit = t.get('audit', {})
    if audit.get('ok') is not True:
        raise ValueError('配对实验尚未通过数值审查。')
    x = audit['metrics'][c['metric']]
    if (any(type(v) not in (float, int) or not isfinite(v)
            for v in (x, t['observed_kwh'], t['discrepancy_kwh'])) or x != t['observed_kwh']):
        raise ValueError('配对指标与审查数据不一致。')
    return t


def compare(c, pair):
    """Compare aspect minus htc without changing either single-trial verdict."""
    try:
        left, right = (_reading(c, pair[key]) for key in ('aspect', 'htc'))
        tol = c['tolerance_kwh']
        if type(tol) not in (float, int) or not isfinite(tol) or tol <= 0:
            raise ValueError('配对筛查线无效。')
    except (KeyError, TypeError, OverflowError) as exc:
        raise ValueError('配对记录不完整，请复核原始数据。') from exc
    gap = left['observed_kwh'] - right['observed_kwh']
    band = 2 * tol
    winner = None
    label = c.get('metric_label', '库存上限' if c['metric'] == 'upper_kwh' else '保守库存')
    if any(abs(t['discrepancy_kwh']) > tol for t in (left, right)):
        summary = '有一组预测偏差超出筛查线，暂缓配对判断。'
    elif abs(gap) <= band or isclose(abs(gap), band, rel_tol=1e-12):
        summary = f'两组{label}相差 {abs(gap):.3g} kWh，未超过配对筛查线。'
    else:
        winner = 'aspect' if gap > 0 else 'htc'
        name = '等体积改形组' if gap > 0 else '调整换热系数组'
        summary = f'相同 hA 下，{name}的{label}高出 {abs(gap):.3g} kWh。'
    hint = ('仅比较同材料用量、同热端换热能力 hA 下的一维充热结果。'
            '差值可用于追查板内传热，尚不能证明机理或整件性能。配对筛查线不代表统计置信度。')
    if left.get('borderline') or right.get('borderline'):
        hint += '单组临界结果仍保留未决。'
    return dict(gap_kwh=gap, band_kwh=band, winner=winner, summary=summary, hint=hint)
