"""Cheap necessary bounds for checking a different charging schedule."""
from math import isclose


def _short(value, required):
    # Leave borderline cases to the audited replay, including decimal roundoff.
    return value < required and not isclose(value, required, rel_tol=1e-10)


def _possible(periods, eta, targets, case):
    power, capacity = case['power_kw'], case['capacity_kwh']
    if _short(power, targets['discharge_kw']):
        return False
    # A smaller store needs additional usable charging power in some window.
    if (_short(capacity, targets['capacity_kwh'])
            and max(min(net, power) for _, net in periods) <= targets['charge_kw']):
        return False

    # Start empty. Even with no storage ceiling, a deficit by any deadline
    # cannot be repaired with a later surplus. For a run of consecutive
    # deficit periods the usable energy must already fit in the store.
    available = load = uninterrupted = 0.
    for hours, net in periods:
        if net > 0:
            available += min(power, net) * hours * eta
            uninterrupted = 0.
        else:
            load += -net * hours
            uninterrupted += -net * hours
            if _short(available, load) or _short(capacity, uninterrupted):
                return False
    return True


def candidates(spec, targets, cases):
    """Prioritize uniform alternatives from a reviewed copper-pcm screen.

    Passing these bounds only warrants a replay. Dispatch must still check
    inventory, charging losses, per-period demand and the terminal balance.
    """
    uniform = [cases['uniform_a'], cases['uniform_b']]
    if any(c['candidate'] for c in uniform):
        return []
    choices = uniform if cases['layered']['candidate'] else uniform + [cases['layered']]
    periods = [(p['hours'], p['supply'] - p['demand']) for p in spec['periods']]
    return [c for c in choices if _possible(periods, spec['efficiency'], targets, c)]
