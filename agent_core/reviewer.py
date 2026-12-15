"""Cross-check copper screens in SI units before exposing them to the planner."""
from fractions import Fraction
from math import isfinite


def _number(value):
    return type(value) in (int, float) and isfinite(value)


def _positive(data, key):
    value = data[key]
    if not _number(value) or value <= 0:
        raise ValueError(f"{key} 须是有限正数。")
    # Compare decimal inputs exactly even when two limits coincide.
    return Fraction(str(value))


def _rounded(value):
    result = float(value)
    if not isfinite(result) or (result == 0 and value != 0):
        raise ValueError("复核量超出可表示范围，请检查量纲。")
    return result


def _verify(actual, expected, label):
    """The plugin serializes unrounded numeric outputs as binary64."""
    for key, value in expected.items():
        if not _number(actual[key]) or actual[key] != _rounded(value):
            raise ValueError(f"{label}的 {key} 与独立复算不符，请检查输入和单位。")


def _interval(margins):
    """Linear constraints can change sign only at their roots."""
    points = {Fraction(0), Fraction(1)}
    for b, a in margins:
        if b != a:
            points.add(b / (b - a))
    valid = [f for f in points if 0 <= f <= 1
             and all(b * (1 - f) + a * f >= 0 for b, a in margins)]
    return [_rounded(min(valid)), _rounded(max(valid))] if valid else None


def _review(targets, inputs, result):
    demand = {k: _positive(targets, k) for k in ("capacity_kwh", "charge_kw", "discharge_kw")}
    demand["peak_kw"] = max(demand["charge_kw"], demand["discharge_kw"])
    if not _number(targets["missing_kwh"]) or targets["missing_kwh"] != 0:
        raise ValueError("系统调度仍有缺口，应先复核供需。")
    _verify(result["targets"], demand, "储热站")
    source = inputs["source"]
    if (not isinstance(source, str) or not source.strip() or len(source) > 200
            or source.strip() != result["source"] or result["missing"] != []):
        raise ValueError("材料参数不完整或来源不符。")

    area = _positive(inputs, "area")
    depth = _positive(inputs, "thickness") / 1000
    delta = _positive(inputs, "delta")
    fraction = _positive(inputs, "fraction")
    use = _positive(inputs, "utilization")
    eps_a, eps_b = _positive(inputs, "eps_a"), _positive(inputs, "eps_b")
    k_a, k_b = _positive(inputs, "k_a"), _positive(inputs, "k_b")
    if max(fraction, eps_a, eps_b) >= 1 or use > 1:
        raise ValueError("厚度占比、孔隙率或负荷侧可用比例越界。")

    # Compare available latent energy [J] and temperature drop at peak load [K].
    joules_per_m3 = _positive(inputs, "density") * _positive(inputs, "latent") * 1000
    required_j = demand["capacity_kwh"] * 3_600_000
    required_w = demand["peak_kw"] * 1000
    _verify(result, dict(minimum_porosity=required_j / (area * depth * joules_per_m3 * use),
                         minimum_conductivity=required_w * depth / (area * delta)), "筛选门槛")

    layouts = {"uniform_a": ("均匀 A", Fraction(1)), "uniform_b": ("均匀 B", Fraction(0)),
               "layered": ("分层 A+B", fraction)}
    if result["cases"].keys() != layouts.keys():
        raise ValueError("候选板型与初筛方案不符。")
    uniform, rows, margins = [], [], {}
    for key, (name, f) in layouts.items():
        da, db = depth * f, depth * (1 - f)
        pore_volume = area * (da * eps_a + db * eps_b)
        latent_j = pore_volume * joules_per_m3
        available_j = latent_j * use
        resistance = da / (area * k_a) + db / (area * k_b)
        drop = required_w * resistance
        margins[key] = (available_j - required_j, delta - drop)
        failed = [title for title, margin in zip(("容量", "导热"), margins[key]) if margin < 0]
        candidate = not failed
        case = result["cases"][key]
        if case["name"] != name or case["candidate"] is not candidate:
            raise ValueError(f"{name} 的板型或达标判断与容量、温差约束不符。")
        area_energy = area * required_j / available_j
        area_heat = area * drop / delta
        expected = dict(
            fraction=f, porosity=pore_volume / (area * depth), conductivity=depth / (area * resistance),
            capacity_kwh=available_j / 3_600_000, power_kw=delta / resistance / 1000,
            capacity_margin_kwh=margins[key][0] / 3_600_000,
            power_margin_kw=margins[key][1] / resistance / 1000,
            area_capacity=area_energy, area_power=area_heat, area_required=max(area_energy, area_heat))
        _verify(case, expected, name)
        row = [f"{float(expected[k]):.6g}" for k in ("capacity_kwh", "power_kw", "area_required")]
        rows.append([name, *row, "、".join(failed) + "不足" if failed else "候选"])
        if key == "layered":
            metrics = dict(fraction=float(f), utilization=float(use),
                           capacity_kwh=float(expected["capacity_kwh"]), power_kw=float(expected["power_kw"]),
                           min_utilization=_rounded(required_j / latent_j), candidate=candidate)
        elif candidate:
            uniform.append(name)

    bounds = _interval(list(zip(margins["uniform_b"], margins["uniform_a"])))
    reported = result["fraction_range"]
    if reported != bounds or (reported is not None and not all(map(_number, reported))):
        raise ValueError("A 层可选占比与容量、温差约束的交集不符。")
    status = "candidate" if uniform or metrics["candidate"] else "estimate"
    if result["status"] != status:
        raise ValueError("初筛结论与逐个板型的复算结果不符。")
    if (result["table"]["headers"] != ["板型", "可用 kWh", "导热 kW", "所需 m²", "初筛"]
            or result["table"]["rows"] != rows):
        raise ValueError("初筛表中的单位、数值或结论与复算不符。")
    return dict(metrics, uniform=uniform, fraction_range=bounds)


def review_plate(targets, inputs, result):
    """An internally consistent estimate may still fail one or both design targets."""
    try:
        metrics = _review(targets, inputs, result)
    except ValueError as exc:
        return dict(ok=False, reason=str(exc), metrics={})
    except KeyError as exc:
        return dict(ok=False, reason=f"独立复核缺少字段 {exc.args[0]}。", metrics={})
    except (TypeError, AttributeError, ArithmeticError):
        return dict(ok=False, reason="复核数据格式错误或数值超出范围。", metrics={})
    return dict(ok=True, metrics=metrics,
                reason="三种板型的潜热、峰值温降和占比范围复算一致。仅限稳态初筛，仍需整件周期验证。")


def suggest_fraction(bounds, current):
    """Choose a simple trial near the centre of the feasible range, never an optimum claim."""
    if not isinstance(bounds, (list, tuple)) or len(bounds) != 2:
        return None
    low, high = bounds
    if not all(type(x) in (int, float) and 0 <= x <= 1 for x in (low, high, current)):
        return None
    if low > high:
        return None
    if low == high:
        return float(low) if 0 < low < 1 and low != current else None
    centre = (low + high) / 2
    # Prefer short decimals in the middle half, keeping slack at both limits.
    for digits in range(1, 17):
        trial = round(centre, digits)
        if low < trial < high and trial != current and abs(trial - centre) <= (high - low) / 4:
            return trial
    return centre if low < centre < high and centre != current else None
