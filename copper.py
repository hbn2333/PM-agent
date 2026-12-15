"""Screen PCM-filled copper foam plates against existing station dispatch targets."""
from fractions import Fraction
from math import isfinite

import design


LABELS = {
    "area": "总有效传热面积（m²）",
    "thickness": "总厚度（mm）",
    "fraction": "A 层厚度占比",
    "eps_a": "A 层孔隙率",
    "eps_b": "B 层孔隙率",
    "k_a": "A 层填充态厚向导热系数（W/(m·K)）",
    "k_b": "B 层填充态厚向导热系数（W/(m·K)）",
    "density": "PCM 密度（kg/m³）",
    "latent": "PCM 潜热（kJ/kg）",
    "utilization": "负荷侧可用比例",
    "delta": "板内允许温差（K）",
    "source": "参数来源或假设说明",
}


def _value(x):
    v = float(x)
    if not isfinite(v) or (x != 0 and v == 0):
        raise ValueError("计算结果超出范围，请检查单位和数量级")
    return v


def _inputs(raw):
    if raw is None:
        raw = {}
    if not isinstance(raw, dict) or raw.keys() - LABELS.keys():
        raise ValueError("请核对储热板输入字段")
    values, missing = {}, []
    for key, label in LABELS.items():
        value = raw.get(key)
        if value is None or (isinstance(value, str) and not value.strip()):
            missing.append(key)
        elif key == "source":
            if not isinstance(value, str) or len(value) > 200:
                raise ValueError("请用 200 字以内说明参数来源或假设")
            values[key] = value.strip()
        else:
            if type(value) not in (int, float) or not isfinite(value) or value <= 0:
                raise ValueError(f"{label}须为有限正数")
            if key in ("fraction", "eps_a", "eps_b") and value >= 1:
                raise ValueError(f"{label}须大于 0 且小于 1")
            if key == "utilization" and value > 1:
                raise ValueError("负荷侧可用比例不能超过 1")
            # Decimal inputs such as 0.9 should not miss exact equality at a threshold.
            values[key] = Fraction(str(value))
    return values, missing


def _interval(a, b):
    """Intersect the two area constraints along the A-thickness fraction axis.

    Capacity density and thermal resistance per unit area are both affine in
    fraction, so the intersection is a single interval (or empty).
    """
    lower, upper = Fraction(0), Fraction(1)
    for margin_a, margin_b in zip(a, b):
        if margin_a < 0 and margin_b < 0:
            return None
        if margin_b < 0:
            lower = max(lower, -margin_b/(margin_a-margin_b))
        elif margin_a < 0:
            upper = min(upper, margin_b/(margin_b-margin_a))
    return [_value(lower), _value(upper)] if lower <= upper else None


def _compare(v, targets):
    area = v["area"]
    depth = v["thickness"]/1000
    # kWh per m² at unit porosity. The station has already applied charging losses.
    full = depth*v["density"]*v["latent"]*v["utilization"]/3600
    energy = Fraction(str(targets["capacity_kwh"]))
    peak = Fraction(str(targets["peak_kw"]))
    if min(energy, peak) <= 0:
        raise ValueError("对比储热板需要正的容量和端口功率目标")
    eps_min = energy/(area*full)
    k_min = 1000*peak*depth/(area*v["delta"])
    cases, rows = {}, []
    for key, name, f in (("uniform_a", "均匀 A", Fraction(1)),
                         ("uniform_b", "均匀 B", Fraction(0)),
                         ("layered", "分层 A+B", v["fraction"])):
        eps = f*v["eps_a"] + (1-f)*v["eps_b"]
        k = 1/(f/v["k_a"]+(1-f)/v["k_b"])
        capacity = area*full*eps
        power = area*k*v["delta"]/(depth*1000)
        ea = area*energy/capacity
        pa = area*peak/power
        short = []
        if capacity < energy:
            short.append("容量")
        if power < peak:
            short.append("导热")
        case = {"name": name, "fraction": _value(f), "porosity": _value(eps), "conductivity": _value(k),
                "capacity_kwh": _value(capacity), "power_kw": _value(power),
                "area_capacity": _value(ea), "area_power": _value(pa), "area_required": _value(max(ea, pa)),
                "capacity_margin_kwh": _value(capacity-energy), "power_margin_kw": _value(power-peak),
                "candidate": not short}
        cases[key] = case
        rows.append([name, f"{case['capacity_kwh']:.6g}", f"{case['power_kw']:.6g}",
                     f"{case['area_required']:.6g}", "、".join(short)+"不足" if short else "候选"])
    # The reciprocal conductivity constraint is linear in thickness fraction.
    bounds = _interval((v["eps_a"]-eps_min, 1/k_min-1/v["k_a"]),
                       (v["eps_b"]-eps_min, 1/k_min-1/v["k_b"]))
    table = {"headers": ["板型", "可用 kWh", "导热 kW", "所需 m²", "初筛"], "rows": rows}
    return cases, table, bounds, _value(eps_min), _value(k_min)


def _screen(result, values):
    cases, table, bounds, eps_min, k_min = _compare(values, result["targets"])
    candidates = [c["name"] for c in cases.values() if c["candidate"]]
    uniform = [c["name"] for key, c in cases.items() if key != "layered" and c["candidate"]]
    mix = cases["layered"]
    if bounds is None:
        interval = "当前面积和厚度下，调整 A 层占比也无法同时满足两项筛选条件。"
    else:
        lo, hi = bounds
        interval = (f"当前面积和厚度下，A 层占比范围约为 {lo*100:.6g}% 至 {hi*100:.6g}%。"
                    "0% 和 100% 分别对应均匀 B 和均匀 A。")
    if candidates:
        detail = "、".join(candidates) + " 同时达到可用潜热和稳态导热初筛目标，仍需整件验证。"
    else:
        detail = "给定三款均未同时达到容量和导热初筛目标。"
    if uniform:
        action = "先复核" + "、".join(uniform) + "，暂不增加分层复杂度。"
    elif candidates:
        action = (f"分层板的容量余量为 {mix['capacity_margin_kwh']:.5g} kWh，"
                  f"导热余量为 {mix['power_margin_kw']:.5g} kW，先核查参数不确定性及接触热阻。")
    elif bounds is not None:
        action = "先按可行占比区间调整 A 层厚度并重新初筛。"
    else:
        action = "按表中所需面积增加并联板面积，或调整厚度后重新初筛。"
    result.update(status="candidate" if candidates else "estimate", detail=detail,
                  cases=cases, table=table, fraction_range=bounds,
                  minimum_porosity=eps_min, minimum_conductivity=k_min,
                  next=action+"优先查同工况整件数据，按供需时序复核充放热功率、可用热量和出口温度。")
    result["findings"].extend([
        f"面积按并联板单侧有效截面合计，双面不重复。当前几何下平均孔隙率至少约 {eps_min*100:.6g}%，"
        f"填充态厚向导热系数至少约 {k_min:.5g} W/(m·K)。",
        f"分层板的 A 层占比为 {mix['fraction']*100:.6g}%，平均孔隙率 {mix['porosity']*100:.6g}%，"
        f"厚向串联等效导热系数 {mix['conductivity']:.5g} W/(m·K)。交换层序后稳态热阻和潜热相同。",
        interval,
        "表中最小面积取容量要求与稳态导热要求中的较大值，固定总厚度及各层占比。"
        "不同板型的铜用量可不同。",
    ])
    result["warnings"] = [
        "按输入假设计算，仅计孔隙内 PCM 潜热。未核验材料来源或整件性能。",
        "板内一维稳态导热未计流体侧、外壳、层间接触热阻及相变过程，不能证明充放热时间或层序优劣。",
    ]
    return result


def evaluate(spec, inputs=None):
    """Stop at a resolved or infeasible station before reading any material input."""
    if not isinstance(spec, dict) or spec.get("kind") != "storage":
        raise ValueError("泡沫铜储热板初筛需要储热站供需时序")
    station = design.plan(spec)
    targets = station["storage_targets"]
    goal = {k: targets[k] for k in ("capacity_kwh", "charge_kw", "discharge_kw")}
    goal["peak_kw"] = max(goal["charge_kw"], goal["discharge_kw"])
    result = {
        "status": station["status"], "source": "当前储热站供需与模块参数",
        "detail": station["summary"], "findings": station["checks"][:2], "warnings": [],
        "next": station["next"], "table": {"headers": ["供需指标", "当前目标"],
                                          "rows": [[r["name"], r["value"]] for r in station["requirements"]]},
        "targets": goal, "cases": {}, "missing": [], "fraction_range": None,
    }
    if station["status"] in ("feasible", "infeasible"):
        if station["status"] == "infeasible":
            result["next"] += "先调整系统供需或提供足量模块，重新核算后再考虑材料。"
        return result
    result["findings"] = [
        f"所需负荷侧可用容量 {goal['capacity_kwh']:.8g} kWh，计划充热 {goal['charge_kw']:.8g} kW，"
        f"放热 {goal['discharge_kw']:.8g} kW，按较大端口峰值 {goal['peak_kw']:.8g} kW 初筛。",
        "可用比例按能向负荷释放的潜热份额计。系统效率已在充入时扣损，不重复折减。",
    ]
    try:
        values, missing = _inputs(inputs)
        result["source"] = values.get("source", "当前储热站供需，待说明材料参数来源")
        if missing:
            result.update(status="insufficient", missing=missing,
                          detail="系统已有容量和功率目标，储热板初筛输入尚不完整。",
                          next="优先查同工况整件数据。若需比较板型，请补充" +
                               "、".join(LABELS[key] for key in missing)+"。")
            return result
        return _screen(result, values)
    except OverflowError as exc:
        raise ValueError("储热板参数超出范围，请检查单位和数量级") from exc
