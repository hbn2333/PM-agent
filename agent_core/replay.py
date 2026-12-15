"""Replay a screened PCM plate under the original station load, then audit the dispatch."""
from copy import deepcopy
from math import fsum, isclose, isfinite

import design


_HEADERS = ["时段", "时长 h", "净供热 kW", "充入 kWh", "放出 kWh",
            "期末可用 kWh", "弃热 kWh", "缺口 kWh"]
_CAUTION = ("本次采用乐观假设，以板内稳态导热功率作为充放热两端的恒定功率上限。"
            "时序核算不能证明真实瞬态能力，仍须复核相变过程、温区与整件充放热曲线。")


def _number(value, signed=False):
    if type(value) not in (float, int) or not isfinite(value) or (not signed and value < 0):
        raise ValueError("数据含无效数值或负的能量、时长、容量或功率。")
    return float(value)


def _close(left, right):
    # Each displayed cell has eight significant digits. Check the two
    # nonnegative sides of a balance without subtracting rounded inventories.
    return isclose(left, right, rel_tol=1.1e-7)


def _within(value, limit):
    return value <= limit or _close(value, limit)


def _audit(spec, plan):
    rows = plan['table']['rows']
    periods = spec['periods']
    if (plan['table']['headers'] != _HEADERS or not isinstance(rows, list)
            or len(rows) != len(periods) or not rows):
        raise ValueError("计量列、单位或时段数量与原供需表不符。")

    power, capacity, eta = spec['limit'], spec['capacity'], spec['efficiency']
    stock = available = max_charge = peak_load = 0.0
    deficits, loads = [], []
    for i, (period, row) in enumerate(zip(periods, rows), 1):
        if (not isinstance(row, list) or len(row) != len(_HEADERS)
                or type(row[0]) is not int or row[0] != i):
            raise ValueError(f"第 {i} 段编号或计量列有误。")
        hours = float(period['hours'])
        net = float(period['supply']) - float(period['demand'])
        if not _close(_number(row[1]), hours) or not _close(_number(row[2], signed=True), net):
            raise ValueError(f"第 {i} 段时长或净供热功率与原工况不符。")
        charge, draw, end, spill, gap = map(_number, row[3:])
        surplus = max(net, 0) * hours
        load = max(-net, 0) * hours
        if not _close(charge + spill, surplus) or not _close(draw + gap, load):
            raise ValueError(f"第 {i} 段供需两侧能量不守恒。")
        if not _within(max(charge, draw), power * hours) or not _within(end, capacity):
            raise ValueError(f"第 {i} 段超出候选的端口功率或可用容量。")
        if not _within(draw, stock) or not _close(stock + eta * charge, end + draw):
            raise ValueError(f"第 {i} 段库存、效率或放热量不符。")
        stock = end
        if charge:
            max_charge = max(max_charge, min(net, power))
        peak_load = max(peak_load, -net)

        # Independent of plan's backwards target schedule. With fixed eta,
        # no holding loss and no terminal reserve, filling whenever possible
        # and serving the earliest load maximizes deliverable heat.
        available = min(capacity, available + min(surplus, power * hours) * eta)
        delivered = min(available, power * hours, load)
        available -= delivered
        deficits.append(load - delivered)
        loads.append(load)

    targets = plan['storage_targets']
    missing = _number(targets['missing_kwh'])
    if (not _close(missing, fsum(row[-1] for row in rows))
            or not isclose(missing, fsum(deficits), abs_tol=fsum(loads)*1e-12, rel_tol=1e-12)):
        raise ValueError("缺热汇总与逐段记录或独立正向复算不符。")
    if (_number(targets['charge_kw']) != max_charge
            or _number(targets['discharge_kw']) != peak_load):
        raise ValueError("报告峰值与充热窗口或供需功率不符。")
    # Untested plates retain the station's 'insufficient' evidence status.
    status = 'infeasible' if missing else ('insufficient' if peak_load else 'feasible')
    if plan['status'] != status:
        raise ValueError("时序缺口或证据状态与系统结论不符。")
    return missing, stock


def replay(spec, targets, metrics):
    """Keep arithmetic validity separate from heat availability and evidence quality."""
    try:
        if not isinstance(spec, dict) or spec.get('kind') != 'storage':
            raise ValueError("仅支持储热站供需复核。")
        original = design.plan(deepcopy(spec))['storage_targets']
        for key in ('capacity_kwh', 'charge_kw', 'discharge_kw', 'missing_kwh'):
            if _number(targets[key]) != _number(original[key]):
                raise ValueError("原系统指标与设计表不一致，请重新核算本版供需。")
        candidate = deepcopy(spec)
        candidate.update(evidence='none', capacity=_number(metrics['capacity_kwh']),
                         limit=_number(metrics['power_kw']))
        plan = design.plan(deepcopy(candidate))
        missing, end = _audit(candidate, plan)
        reason = (f"逐段收支核对通过，按候选端口上限仍缺热 {missing:.8g} kWh。" if missing
                  else "逐段收支核对通过，按假定端口能力可覆盖本周期全部缺热。")
        return dict(ok=True, feasible=not missing, reason=reason, missing_kwh=missing,
                    end_kwh=end, caution=_CAUTION, headers=plan['table']['headers'],
                    rows=plan['table']['rows'])
    except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
        reason = str(exc) if isinstance(exc, ValueError) else "缺少必要数据，或数值超出范围。"
        return dict(ok=False, feasible=None, reason="时序复核失败。" + reason,
                    missing_kwh=None, end_kwh=None, rows=[], headers=[], caution=_CAUTION)
