"""Map a filled composite's principal conductivities to two mounting orientations."""
from math import isfinite


def _quantity(spec, key, name):
    raw = spec.get(key)
    if type(raw) not in (float, int):
        raise ValueError(f"{name}须为数值")
    try:
        value = float(raw)
    except OverflowError:
        raise ValueError(f"{name}超出数值范围") from None
    if not isfinite(value):
        raise ValueError(f"{name}须为有限数值")
    if key == "limit":
        if value <= -273.15:
            raise ValueError("温限须高于绝对零度")
    elif value <= 0:
        raise ValueError(f"{name}须大于零")
    return value


def plan(spec: dict) -> dict:
    """Prepare a component comparison. No thermal response is inferred from K alone."""
    if not isinstance(spec, dict) or spec.get("kind") != "carbon":
        raise ValueError("需要泡沫碳复合储热板工况")
    evidence = spec.get("evidence")
    if evidence not in ("filled", "bare", "micro"):
        raise ValueError("请选择泡沫碳导热证据")
    load = _quantity(spec, "load", "热负荷")
    area = _quantity(spec, "hot_area", "热源面积")
    limit = _quantity(spec, "limit", "热点温限")
    flux = load / area * 10000  # 1 cm² = 10⁻⁴ m²
    if not isfinite(flux) or flux <= 0:
        raise ValueError("热流密度超出数值范围，请检查功率和面积")

    # X, Y, Z are the material axes. In B rotate -90° about the device y
    # axis. Swapping X and Z without the sign change would be a reflection.
    kx = ky = kz = "待补"
    checks = [
        f"假设全部热负荷均匀作用于热源接触面，{load:.8g} W ÷ {area:.8g} cm² "
        f"= {flux:.8g} W/m²。局部热流峰值须另给空间分布。",
        "材料坐标 X、Y、Z 是导热主轴，器件坐标 x、y 在板面内，z 沿板厚。"
        "表中依次列出 X、Y、Z 在器件中的方向。A 使用单位旋转矩阵，B 绕 y 轴旋转 −90°。",
        "两组固定板壳、接触热阻、热源位置与功率时序、冷却条件、PCM 用量、初始温度与相态。",
        "须核对同一批次和填充率下的导热率、适用温区与相态。若跨越相变区，需另给体积焓曲线、"
        "导热率随相态的变化及适用假设。裸泡沫数据不能直接填入复合层。",
    ]
    if evidence == "filled":
        kx, ky, kz = (_quantity(spec, "k" + axis, f"{axis.upper()} 轴填充态导热率") for axis in "xyz")
        checks.append("以 K = diag(kX, kY, kZ) 为输入，器件张量为 R K Rᵀ。"
                      "B 的旋转矩阵按行写为 [[0,0,−1],[0,1,0],[1,0,0]]。"
                      "两组非对角元均为零，三个主值保持不变。")
        if kx == kz:
            reason = "给定导热张量各向同性" if kx == ky else "材料 X、Z 两个主值相等"
            summary = f"{reason}，两种摆放的器件导热张量相同。仅凭该张量无法区分优劣。"
            follow = "若整个工况内两组热物性与其他边界保持等价，只需一组部件计算，复核热点是否超过温限。"
        else:
            summary = (f"复用给定填充态张量。沿板厚的导热率从 A 的 {kz:.8g} 变为 B 的 {kx:.8g} "
                       "W/(m·K)，面内 x 方向随之互换。尚不能据此判断哪个方向更好。")
            follow = ("在同一运行窗口获取两组部件的热点温度时序与首次达温限时间，"
                      "未达限时标明观察时长。若差异落在误差范围内，保留无法区分的结论。")
        evidence_note = "沿用给定填充态张量，按实际温度和相态复核适用性。"
        lower = "无需重复提取当前状态的有效导热率。"
    elif evidence == "bare":
        summary = "只有裸泡沫数据，无法确定填充态复合层在板面和板厚方向的导热率。"
        follow = "优先查找或补测匹配样品、填充率、温区和相态的填充态有效导热张量，并记录主轴定义。"
        evidence_note = "缺填充态张量，表格暂不赋值。"
        lower = "先补复合层数据，暂缓孔尺度计算。"
    else:
        summary = "填充态张量仍缺少约束。先确认改变方案排序的原因，再安排方向性表征。"
        follow = ("仅在已确认韧带导热率影响方案排序、已排除装配误差且无法直接测量复合件时，"
                  "才做方向性表征或带独立验证的参数辨识。若前提不成立，优先复核装配或补测填充态张量。")
        evidence_note = "尚无可用填充态张量，不能用 CT 几何直接推定局部导热率。"
        lower = "先审核表征前提。获得新证据后只更新受影响的等效参数，再复核部件。"

    return {
        "title": "泡沫碳复合储热板朝向对比",
        "summary": summary, "status": "insufficient", "next": follow,
        "components": ["局部热源", "接触层与板壳", "泡沫碳与 PCM 复合层", "散热边界"],
        "strategy": "固定系统工况，仅改变复合层方向。先查已有部件数据，必要时再做瞬态求解。",
        "requirements": [
            {"name": "热负荷", "value": f"{load:.8g} W"},
            {"name": "热源面积", "value": f"{area:.8g} cm²"},
            {"name": "平均热流密度", "value": f"{flux:.8g} W/m²"},
            {"name": "热点温限", "value": f"{limit:.8g} °C"},
        ],
        "steps": [
            {"name": "热源边界", "detail": f"平均热流密度 {flux:.8g} W/m²。", "state": "ok"},
            {"name": "填充态证据", "detail": evidence_note, "state": "ok" if evidence == "filled" else "warn"},
            {"name": "孔尺度与微观", "detail": lower, "state": "warn" if evidence == "micro" else "skip"},
            {"name": "系统复核", "detail": "缺少部件温度时序，尚未判断温限或选定朝向。", "state": "warn"},
        ],
        "checks": checks,
        "table": {
            "headers": ["摆放", "Kxx W/(m·K)", "Kyy W/(m·K)", "Kzz W/(m·K)", "X、Y、Z 指向"],
            "rows": [["A · 主轴沿板面 x", kx, ky, kz, "+x, +y, +z"],
                     ["B · 主轴沿板厚 z", kz, ky, kx, "+z, +y, −x"]],
        },
    }
