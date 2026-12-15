"""Necessary heat budgets for the original trace and a fixed first charge.

The one-based window begins with an empty board. Period powers are constant,
surplus may be spilled, and useful inventory incurs no holding loss. Later
charging and discharging have unlimited power and capacity and no terminal
reserve. Earlier surplus is reported separately, never banked implicitly.
"""
from fractions import Fraction
from math import isclose, isfinite

from scripts.pcm_transient import validate


def _quantity(value):
    if type(value) not in (int, float) or not isfinite(value) or value < 0:
        raise ValueError('供需和库存须为非负有限数。')
    return Fraction(str(value))


def _net(row):
    hours = _quantity(row['hours'])
    if hours <= 0:
        raise ValueError('时段长度须为正。')
    return hours * (_quantity(row['supply']) - _quantity(row['demand']))


def _sensible_ratio(p):
    # In PmPcm both enthalpy increments multiply the same local melt fraction u.
    # Their integral ratio is a latent-energy-weighted mean over present layers.
    layers = [(p['fraction'], p['eps_a']), (1-p['fraction'], p['eps_b'])]
    return min(p['delta'] * (eps*p['density']*p['pcm_cp'] + (1-eps)*3450000)
               / (eps*p['density']*p['latent']*1000) for share, eps in layers if share > 0)


def analyze(spec, window, inputs):
    """Bound the useful heat without solving transient conduction.

    possible_retiming means only that *some* reduction from the original
    inventory target is allowed by the relaxed suffix constraints. Compare a
    specific simulated inventory with required_floor_kwh to test that loss.
    The conservative ceiling assumes the same materials, usable fraction and
    linear phase interval as PmPcm. It holds across order, htc and size trials.
    board_ceiling_kwh additionally imposes this candidate's film and pore volume.
    """
    try:
        return _bounds(spec, window, validate(inputs))
    except (KeyError, TypeError, AttributeError, ArithmeticError) as exc:
        raise ValueError('供需、窗口或热物性数据不完整，或超出数值范围。') from exc


def _bounds(spec, w, p):
    index, periods = w['index'], spec['periods']
    if (spec.get('kind', 'storage') != 'storage' or not isinstance(periods, list)
            or type(index) is not int or not 1 <= index <= len(periods)):
        raise ValueError('充热时段编号与原储热站供需不符。')
    eta = _quantity(spec['efficiency'])
    target = float(_quantity(w['required_kwh']))
    duration = _quantity(periods[index-1]['hours'])
    net = [_net(row) for row in periods]
    if (not 0 < eta <= 1 or _quantity(w.get('efficiency', float(eta))) != eta
            or _quantity(w.get('hours', p['hours'])) != duration or _quantity(p['hours']) != duration
            or not isclose(p['charge_kw'], float(net[index-1]/duration), rel_tol=1e-12)):
        raise ValueError('窗口时长、净供热功率或效率与原调度不符。')

    # Every future prefix must balance by its own deadline. Heat arriving after
    # a deficit cannot cover it. Exact decimal sums avoid cancellation artifacts.
    deficit = floor = 0
    binding=None
    for period,q in enumerate(net[index:],index+1):
        deficit -= q * eta if q > 0 else q
        if deficit>floor:
            floor,binding=deficit,period
    required = float(floor)
    # Original replay rows are displayed to eight significant digits.
    slack = required < target and not isclose(required, target, rel_tol=1.1e-7)
    prior = float(sum(max(0, q) for q in net[:index-1]))
    supply = float(net[index-1])
    ratio = _sensible_ratio(p)
    # If Q_sen >= ratio * Q_lat then Q_lat <= Q_in/(1+ratio).
    # System efficiency and usable latent fraction constrain different totals.
    conversion = min(float(eta), p['utilization']/(1+ratio))
    ceiling = supply*conversion
    eps = p['fraction']*p['eps_a'] + (1-p['fraction'])*p['eps_b']
    capacity = p['area']*p['thickness']/1000*eps*p['density']*p['latent']/3600*p['utilization']
    film = p['area']*p['delta']*p['htc']/1000*p['hours']
    board = min(capacity, conversion*min(film, supply))
    reason = (f'后续不限制功率和容量且无保温损失，第 {index} 段末仍至少需 {required:.6g} kWh。'
              + ('后续调度可能降低原库存要求，须复核实际端口。' if slack else
                 '仅重排后续充热无法降低原库存要求。')
              + f'本段最多输入 {supply:.6g} kWh，按线性相变和保守折算最多可用 {ceiling:.6g} kWh。')
    if prior:
        reason += f'此前另有 {prior:.6g} kWh 净余热，能否预充须单独复核。'
    return dict(required_floor_kwh=required, binding_period=binding, supply_kwh=supply, prior_surplus_kwh=prior,
                possible_retiming=slack, sensible_per_latent_min=ratio,
                ideal_ceiling_kwh=supply*float(eta), conservative_ceiling_kwh=ceiling,
                board_ceiling_kwh=board, reason=reason)
