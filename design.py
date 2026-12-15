"""Preliminary energy and pressure balances for PM-Agent.

Storage inventory is heat deliverable to the load. The single cycle efficiency
is applied on charging. All cooling evidence refers to one operating point.
"""

from math import fsum, isclose, isfinite


def _number(obj, key, label, *, positive=False, signed=False):
    value = obj.get(key)
    if type(value) not in (int, float) or not isfinite(value):
        raise ValueError(f"{label}须为有限数值")
    if positive and value <= 0:
        raise ValueError(f"{label}须大于零")
    if not signed and value < 0:
        raise ValueError(f"{label}不能为负")
    return float(value)


def _records(spec, key, label, *, allow_empty=False):
    rows = spec.get(key)
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise ValueError(f"{label}须为记录列表")
    if not rows and not allow_empty:
        raise ValueError(f"{label}须为非空记录列表")
    return rows


def _fmt(value):
    if not isfinite(value):
        raise ValueError("计算结果超出数值范围，请检查输入和单位")
    return f"{value:.8g}"


def _cell(value):
    return float(_fmt(value))


def _require(name, value):
    return {"name": name, "value": value}


def _step(name, detail, state="ok"):
    return {"name": name, "detail": detail, "state": state}


def _remaining(total, used):
    """Ignore rounding noise when a period is exactly balanced."""
    return 0 if isclose(total, used, rel_tol=1e-12) else max(0, total - used)


def _dispatch(periods, efficiency, limit, capacity):
    # Backwards: the minimum stock required after each period, assuming any
    # available later surplus is taken first. Keep the unconstrained sizing
    # requirement separate from the dispatch of the actual, limited module.
    targets = []
    target = need = required_capacity = 0.0
    for hours, net in reversed(periods):
        targets.append(target)
        charge = min(limit, max(net, 0)) * hours * efficiency
        load = max(-net, 0) * hours
        need = _remaining(need + load, charge)
        required_capacity = max(required_capacity, need)
        target = min(capacity, _remaining(target + min(load, limit * hours), charge))

    # Forwards: never charge beyond a target or discharge future inventory.
    stock = 0.0
    rows, windows = [], []
    for i, ((hours, net), target) in enumerate(zip(periods, reversed(targets)), 1):
        surplus = max(net, 0) * hours
        load = max(-net, 0) * hours
        rate = min(limit, max(net, 0))
        charge = min(rate * hours, _remaining(target, stock) / efficiency)
        if charge:
            windows.append((i, rate, charge / rate))
        draw = min(load, stock, limit * hours)
        stock = min(capacity, _remaining(stock + charge * efficiency, draw))
        rows.append((i, hours, net, charge, draw, stock,
                     _remaining(surplus, charge), _remaining(load, draw)))
    return rows, windows, required_capacity, need


def _storage(spec):
    efficiency = _number(spec, "efficiency", "总效率", positive=True)
    if efficiency > 1:
        raise ValueError("总效率应大于 0 且不超过 1")
    evidence = spec.get("evidence")
    if evidence not in ("tested", "nameplate", "none"):
        raise ValueError("请选择储热模块的证据类型")
    periods = []
    for i, p in enumerate(_records(spec, "periods", "供需时段"), 1):
        hours = _number(p, "hours", f"第 {i} 段时长", positive=True)
        net = (_number(p, "supply", f"第 {i} 段供热功率")
               - _number(p, "demand", f"第 {i} 段需热功率"))
        periods.append((hours, net))

    deficit = fsum(h * max(-net, 0) for h, net in periods)
    discharge = max(max(-net, 0) for _, net in periods)
    infer_limit = evidence == "none" and "limit" not in spec
    infer_capacity = evidence == "none" and "capacity" not in spec
    limit = (max(abs(net) for _, net in periods) if infer_limit
             else _number(spec, "limit", "模块充放热功率上限"))
    capacity = deficit if infer_capacity else _number(spec, "capacity", "可用容量")
    rows, windows, required, initial = _dispatch(periods, efficiency, limit, capacity)
    if infer_capacity:
        capacity = required
    if infer_limit:
        # Spread the planned charge over each available interval before
        # selecting a common port rating. Confirm that rating by redispatch.
        limit = max(discharge, max(r[3] / r[1] for r in rows))
        rows, windows, required, initial = _dispatch(periods, efficiency, limit, capacity)
    peak = max((rate for _, rate, _ in windows), default=0)
    absorbed = fsum(r[3] for r in rows)
    delivered = fsum(r[4] for r in rows)
    waste = fsum(r[6] for r in rows)
    missing = fsum(r[7] for r in rows)

    components = ["热源", "直供支路", "热负荷"]
    strategy = "热源优先直供，允许弃用余热。"
    if deficit:
        components += ["储热模块", "充放热换热支路与切换阀"]
        strategy += "从缺热时段倒推所需储量，尽量在富余时段末尾充入，缺热时按需释放。"
    checks = [
        f"各段功率恒定，初始为空。充放热功率均限 {_fmt(limit)} kW。"
        f"可用容量 {_fmt(capacity)} kWh 按负荷侧计，总效率 {_fmt(efficiency * 100)}% 只在充入时扣损。",
        f"吸收 {_fmt(absorbed)} kWh，损失 {_fmt(absorbed * (1 - efficiency))} kWh，"
        f"放出 {_fmt(delivered)} kWh，期末可用 {_fmt(rows[-1][5])} kWh，弃热 {_fmt(waste)} kWh。",
    ]
    for i, rate, duration in windows:
        checks.append(f"第 {i} 段末尾以 {_fmt(rate)} kW 连续充入 {_fmt(duration)} h。")

    if not deficit:
        status = "feasible"
        summary = "所有时段均可直供，无需新增储热模块。"
        next_step = "核对供回水温度，保留直供方案。"
    elif missing:
        status = "infeasible"
        summary = f"按给定参数运行仍缺热 {_fmt(missing)} kWh。"
        actions = []
        if initial:
            actions.append(f"初始为空，尚需提前补足 {_fmt(initial)} kWh 可用热量，或增加前段充热能力")
        if discharge > limit:
            actions.append(f"放热功率需达到 {_fmt(discharge)} kW")
        if required > capacity:
            actions.append(f"按当前充热条件，可用容量需达到 {_fmt(required)} kWh")
        next_step = "。".join(actions) + "。调整供需或模块后重新核算。"
    elif evidence == "tested":
        status = "feasible"
        summary = f"按给定整件工况，可复用现有模块，向负荷补热 {_fmt(delivered)} kWh。"
        next_step = "核对整周期记录的供回水温度、安装条件和允许余量，确认后结束选型。"
    elif infer_capacity or infer_limit:
        status = "insufficient"
        summary = (f"建议可用容量 {_fmt(required)} kWh，充热 {_fmt(peak)} kW，放热 {_fmt(discharge)} kW。"
                   "该初选方案尚缺整件证据。")
        next_step = "按建议指标查找现有模块，核对同温区的功率、出口温度和可用热量，再复核整周期。"
    else:
        status = "insufficient"
        summary = "按给定参数可补足热量，" + ("铭牌数据" if evidence == "nameplate" else "假设参数") + "尚不能确认整件性能。"
        next_step = "优先获取同温区的整件充放热功率和出口温度时序，核对可用热量与周期末状态。"

    steps = [
        _step("供需平衡", f"直供后各段共需补热 {_fmt(deficit)} kWh。"),
        _step("时序复核", f"按时段核算，未满足热量 {_fmt(missing)} kWh。", "warn" if missing else "ok"),
        _step("整件选型", summary, "skip" if not deficit else ("ok" if status == "feasible" else "warn")),
        _step("材料与孔尺度", "当前先处理系统供需或整件证据。" if status != "feasible"
              else "当前选型无需细化内部结构。", "skip"),
    ]
    return {
        "title": "储热站供需与模块选型", "summary": summary,
        "storage_targets": {"capacity_kwh": required, "charge_kw": peak,
                            "discharge_kw": discharge, "missing_kwh": missing},
        "status": status, "next": next_step, "strategy": strategy, "components": components,
        "requirements": [
            _require("所需可用容量", f"{_fmt(required)} kWh"),
            _require("计划充热峰值", f"{_fmt(peak)} kW"),
            _require("所需放热峰值", f"{_fmt(discharge)} kW"),
            _require("未满足热量", f"{_fmt(missing)} kWh"),
        ],
        "steps": steps, "checks": checks,
        "table": {
            "headers": ["时段", "时长 h", "净供热 kW", "充入 kWh", "放出 kWh", "期末可用 kWh", "弃热 kWh", "缺口 kWh"],
            "rows": [[r[0], *map(_cell, r[1:])] for r in rows],
        },
    }


def _cooling(spec):
    load = _number(spec, "load", "热负荷", positive=True) * 1000
    inlet = _number(spec, "inlet", "入口温度", signed=True)
    maximum = _number(spec, "max_temp", "热点温度上限", signed=True)
    flow = _number(spec, "flow", "目标流量", positive=True)
    pump = _number(spec, "pump", "可用泵压差")
    other = _number(spec, "other", "其余管路压降")
    evidence = spec.get("evidence")
    if evidence not in ("tested", "layers", "missing"):
        raise ValueError("请选择冷板证据类型")
    candidates = []
    for p in _records(spec, "candidates", "冷板候选", allow_empty=evidence == "missing"):
        name = p.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("请填写冷板名称")
        candidates.append((name.strip(), _number(p, "resistance", "冷板热阻"),
                           _number(p, "drop", "冷板压降")))

    budget = pump - other
    r_max = (maximum - inlet) / load
    checks = [
        f"假定各整件数据对应 {_fmt(flow)} L/min、入口 {_fmt(inlet)} °C、相同流体及安装条件。"
        "仅复核该流量点，未求实际工作流量。",
        f"热点按入口温度加 {_fmt(load)} W × 热阻计算。整条回路压降为冷板压降加 {_fmt(other)} kPa。",
    ]
    rows = []
    selected = None
    for name, resistance, drop in (candidates if evidence == "tested" else candidates[:1]):
        hot = inlet + load * resistance
        pressure = other + drop
        violations = []
        if hot > maximum and not isclose(hot, maximum, rel_tol=1e-12):
            violations.append(f"温度超 {_fmt(hot - maximum)} °C")
        if pressure > pump and not isclose(pressure, pump, rel_tol=1e-12):
            violations.append(f"压降超 {_fmt(pressure - pump)} kPa")
        rows.append([name, _cell(resistance), _cell(hot), _cell(drop), _cell(pressure),
                     "，".join(violations) or "通过"])
        if not violations:
            selected = name
            break

    strategy = "按候选顺序同时检查热点和总压降，首个满足条件的整件即可入选。"
    if selected:
        status = "feasible"
        summary = f"可选用{selected}。目标流量下热点 {_fmt(hot)} °C，回路压降 {_fmt(pressure)} kPa。"
        next_step = "确认实际安装条件及测量误差允许的温度和压降余量。"
        checks.append(f"温度余量 {_fmt(max(0, maximum - hot))} °C，泵压差余量 {_fmt(max(0, pump - pressure))} kPa。")
    elif budget < 0 or maximum < inlet:
        status = "infeasible"
        summary = "系统边界已超限，单独更换冷板无法满足要求。"
        next_step = "检查入口温度和温限，核对目标流量下的泵压差与管路损失。"
    elif not candidates:
        status = "insufficient"
        summary = (f"冷板热阻须不超过 {_fmt(r_max)} K/W，压降须不超过 {_fmt(budget)} kPa。"
                   "待匹配整件数据。")
        next_step = "先查现有冷板在目标流量和安装条件下的热阻与压降。整件均不合适时，再比较均匀与分层泡沫铜。"
    elif evidence == "tested":
        status = "infeasible"
        summary = "给定候选中没有冷板能同时满足温度与回路压降。"
        next_step = "按表中超限量更换候选或调整回路。改变流量时需更新泵和各部件的性能数据。"
    else:
        status = "insufficient"
        summary = "现有冷板未通过，分层方案还缺少同工况整件性能。"
        strategy += "按相同外形、铜用量和边界比较均匀泡沫铜及两种相反层序，先筛压降，再比热点。"
        if evidence == "layers":
            next_step = "复用各层等效参数，补充层厚、布置方向和界面阻力，估算整件热阻与压降后回代。"
        else:
            next_step = "先查同工况冷板曲线。仍缺证据时，按候选孔隙率与孔径查各层导热和阻力范围，仅补测或计算影响选型的量。"
        checks.append("后续候选的整件数值尚未核实，未参与筛选。")

    steps = [
        _step("回路预算", f"冷板可用压降 {_fmt(budget)} kPa，热点上限 {_fmt(maximum)} °C。",
              "warn" if budget < 0 or maximum < inlet else "ok"),
        _step("整件复核" if candidates else "冷板初选", summary, "ok" if selected else "warn"),
        _step("分层设计", next_step if candidates and status == "insufficient" else "本轮无需细化材料与孔结构。",
              "warn" if candidates and status == "insufficient" else "skip"),
    ]
    return {
        "title": "冷却回路与冷板选型", "summary": summary, "strategy": strategy,
        "components": ["循环泵", "供回液管路", selected or "待选冷板", "散热端"],
        "requirements": [
            _require("目标流量", f"{_fmt(flow)} L/min"),
            _require("热阻上限", f"{r_max:.3f} K/W" if round(r_max, 3) == r_max else f"{_fmt(r_max)} K/W"),
            _require("冷板压降预算", f"{_fmt(budget)} kPa"),
            _require("热点上限", f"{_fmt(maximum)} °C"),
        ],
        "steps": steps, "status": status, "next": next_step, "checks": checks,
        "table": {"headers": ["冷板", "热阻 K/W", "热点 °C", "板压降 kPa", "总压降 kPa", "判定"],
                  "rows": rows},
    }


def plan(spec: dict) -> dict:
    """Return a JSON-ready design assessment without running external solvers."""
    try:
        if isinstance(spec, dict):
            if spec.get("kind") == "storage":
                return _storage(spec)
            if spec.get("kind") == "cooling":
                return _cooling(spec)
    except OverflowError as exc:
        raise ValueError("数值过大，请检查输入和单位") from exc
    raise ValueError("请选择储热站或冷却回路")
