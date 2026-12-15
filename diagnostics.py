"""Screen sampled solver histories, without guessing units or the solver's physics."""
import csv
import io
import math
import re


_REQUIRED = {"step", "residual"}
_FIELDS = _REQUIRED | {"quantity", "balance_error", "minimum", "maximum"}
_FLOW = {"flow_residual", "flow_quantity", "flow_balance_error"}
_PHYSICS = {
    "flow": "流动场按质量收支和流量或渗透率审查。请另查驱动线性与网格敏感性。",
    "heat": "热场按能量收支和热流或温升审查。温度的允许范围取决于边界和热源。",
    "mass": "传质场按组分收支和通量审查。minimum 应为全域最小浓度，需保持非负。",
    "phase": "相变过程按含潜热的焓收支审查。minimum 和 maximum 为全域液相率极值，须在 0 至 1 之间。",
    "convection": "主列用于热场能量与换热量，flow_ 列用于流场质量与流量，两组都需通过。",
}


def _number(value, label):
    try:
        if type(value) in (int, float):
            result = float(value)
        elif isinstance(value, str) and re.fullmatch(
                r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?", value):
            result = float(value)
            if result == 0 and re.search("[1-9]", value.lower().split("e")[0]):
                raise ValueError(f"{label} 超出浮点数可表示的范围。")
        else:
            result = math.nan
    except OverflowError:
        result = math.nan
    if not math.isfinite(result):
        raise ValueError(f"{label} 须为有限数值。")
    return result


def _read(text, coupled=False):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("缺少监测 CSV。")
    reader = csv.reader(io.StringIO(text.lstrip('\ufeff \r\n\t'), newline=""), strict=True)
    columns = [name.strip() for name in next(reader, [])]
    if len(set(columns)) != len(columns):
        raise ValueError("CSV 的列名重复。")
    if not _REQUIRED <= set(columns) <= (_FIELDS | _FLOW if coupled else _FIELDS):
        raise ValueError("CSV 必需列为 step 和 residual。可选列为 quantity、balance_error、minimum 和 maximum。")
    records = []
    for line in reader:
        if not line:
            continue
        label = f"第 {reader.line_num} 行"
        if len(line) != len(columns):
            raise ValueError(f"{label}的列数与表头不符。")
        row = dict(zip(columns, map(str.strip, line)))
        if not re.fullmatch(r"[0-9]+", row["step"]):
            raise ValueError(f"{label}的 step 须为非负整数。")
        step = int(row.pop("step"))
        if records and step <= records[-1]["step"]:
            reason = "重复" if step == records[-1]["step"] else "倒序"
            raise ValueError(f"{label}的步号 {step} {reason}，请按单次计算的原始顺序核对。")
        values = {key: _number(value, f"第 {step} 步 {key}")
                  for key, value in row.items() if value or (key == "residual" and not coupled)}
        if any(values[k] < 0 for k in ("residual", "flow_residual") if k in values):
            raise ValueError(f"第 {step} 步的残差为负，请核对残差定义。")
        if values.get("minimum", -math.inf) > values.get("maximum", math.inf):
            raise ValueError(f"第 {step} 步的 minimum 大于 maximum。")
        records.append({"step": step, **values})
    return records


def _spread(values):
    """Range divided by maximum magnitude, including opposite signs near overflow."""
    scale = max(map(abs, values))
    if not scale:
        return 0.0
    span = max(values) - min(values)
    return span / scale if math.isfinite(span) else max(values) / scale - min(values) / scale


def _exceeds(spread, limit):
    return spread > limit and not math.isclose(spread, limit, rel_tol=1e-14)


def _screen(records, mode, rtol, balance_tol, lower, upper, *, paired_prefix=None):
    count = len(records)
    steady = mode == "steady"
    findings, rows, missing = [], [], []
    table = {"headers": ["监测项", "检查范围", "观测值", "判据"], "rows": rows}

    def finish(status, title, detail, action):
        if paired_prefix is not None and missing:
            title += "（有缺测）"
        return dict(status=status, title=title, detail=detail, findings=findings,
                    next=action, table=table)

    rows.append(["采样点", "全程", str(count), "至少 6 个"])
    findings.append("仅检查所给采样点。局部梯度过陡或网格过粗等解释仍需独立对照。")
    # Convection needs both fields at every original step, even before the
    # steady window. Keep the window fixed when a signal has missing values.
    if paired_prefix is not None:
        for field in ("residual", "quantity", "balance_error"):
            steps = [r["step"] for r in records if field not in r]
            if steps:
                name = paired_prefix + field
                missing.append(name)
                where = "、".join(f"第 {step} 步" for step in steps[:6])
                if len(steps) > 6:
                    where += f"等 {len(steps)} 个采样点"
                findings.append(f"{where}缺少 {name}。")
    breaches = []
    for field, bound, name, sign in (("minimum", lower, "最小值", "≥"),
                                     ("maximum", upper, "最大值", "≤")):
        points = [r for r in records if field in r]
        limit = f"{sign} {bound:.8g}" if bound is not None else "未设物理界限"
        if points:
            extreme = (min if field == "minimum" else max)(points, key=lambda r: r[field])
            rows.append([name, f"第 {extreme['step']} 步", f"{extreme[field]:.8g}", limit])
        if bound is None:
            continue
        if len(points) < count:
            missing.append(f"全程 {field}")
        for record in points:
            value = record[field]
            if (field == "minimum" and value < bound) or (field == "maximum" and value > bound):
                breaches.append((record["step"], name, value, limit))
                break
    if breaches:
        step, name, value, limit = min(breaches)
        findings.append("末段恢复到界内也不能消除先前的越界记录。")
        return finish("invalid", "监测值越过物理界限",
                      f"第 {step} 步{name}为 {value:.8g}，要求 {limit}。",
                      "只加密越界步附近的采样，保留未截断的极值，复查越界能否重现。")
    if lower is None and upper is None:
        findings.append("未指定物理界限，未按正负号判断场值是否有效。")

    # A short series cannot establish a trend, but a single measured imbalance
    # must remain visible. Use the entire short series, including earlier samples.
    tail = records[-3:]
    window = tail if steady and count >= 6 else records
    scope = f"第 {window[0]['step']} 至 {window[-1]['step']} 步" if window else "无采样点"
    balances = [r for r in window if "balance_error" in r]
    worst = max(balances, key=lambda r: abs(r["balance_error"]), default=None)
    failed_balance = worst is not None and abs(worst["balance_error"]) > balance_tol
    review_balance = "保持求解设置不变，独立复算最大误差步的边界通量、体源与储量变化之和。"
    if worst:
        rows.append(["最大绝对守恒误差", scope, f"{abs(worst['balance_error']):.8g}", f"≤ {balance_tol:.8g}"])
    if failed_balance:
        findings.append(f"第 {worst['step']} 步的守恒误差为 {worst['balance_error']:.8g}，"
                        f"绝对值超过 {balance_tol:.8g}。")
    if count < 6:
        if failed_balance:
            return finish("insufficient", "采样点不足，已见守恒误差超限",
                          f"仅有 {count} 个采样点，暂不判定趋势。请先核实第 {worst['step']} 步的收支。",
                          review_balance) | {"balance_exceeded": True}
        return finish("insufficient", "采样点不足", f"仅有 {count} 个采样点，暂不判定趋势。",
                      "保持采样间隔不变，补齐同一次计算的至少 6 个采样点。")

    residuals = [r["residual"] for r in tail if "residual" in r]
    peak = max(residuals, default=None)
    observed = [r["residual"] for r in window if "residual" in r]
    if observed:
        rows.append(["残差最大值", scope, f"{max(observed):.8g}", f"≤ {rtol:.8g}" if steady else "仅记录"])
    if len(residuals) == 3:
        findings.append(f"末 3 点残差依次为 {'、'.join(f'{r:.6g}' for r in residuals)}。")
    if steady and tail[1]["step"] - tail[0]["step"] != tail[2]["step"] - tail[1]["step"]:
        findings.append("末 3 点的步号间隔不同，趋势只描述采样顺序，不能估计每步变化率。")

    drift = None
    values = [r["quantity"] for r in window if "quantity" in r]
    if len(values) != len(window):
        if paired_prefix is None:
            missing.append("目标量 quantity")
    elif steady:
        drift = _spread(values)
        rows.append(["目标量相对极差", scope, f"{drift:.8g}", f"≤ {rtol:.8g}"])
    else:
        rows.append(["目标量范围", scope, f"{min(values):.8g} 至 {max(values):.8g}", "仅记录"])

    if steady:
        early = next((r for r in records[:-3] if "balance_error" in r and
                      abs(r["balance_error"]) > balance_tol), None)
        if early:
            findings.append(f"早期第 {early['step']} 步守恒误差 {early['balance_error']:.8g} 超限。"
                            "稳态只对末 3 点做收支判定，请复核初期是否包含储量变化。")
    if paired_prefix is None and len(balances) != len(window):
        missing.append("守恒误差 balance_error")
    if missing:
        findings.append("缺少完整记录的项目有 " + "、".join(missing) + "。")
    failed_drift = drift is not None and _exceeds(drift, rtol)
    if failed_drift:
        findings.append(f"目标量末段相对极差 {drift:.8g}，超过 {rtol:.8g}。")

    if not steady:
        findings.append("瞬态收支应含储量变化。残差增长或目标量随时间变化不能单独证明求解发散。")
    elif (len(residuals) == 3 and residuals[0] < residuals[1] < residuals[2]
          and peak / 2 >= max(residuals[0], rtol)):
        return finish("diverging", "残差有增长风险",
                      "末 3 点残差连续上升，末值至少是首值和阈值的两倍。尚不能据此确定原因。",
                      "仅加密增长段的监测频率，检查上升是否持续。")
    if failed_balance:
        return finish("unsettled", "守恒误差超限", f"{scope}的收支检查未通过。", review_balance)
    if not steady:
        if missing:
            return finish("insufficient", "缺少瞬态复核依据",
                          "瞬态记录缺测，无法核对整个采样过程。",
                          f"保持求解参数不变，先补齐 {missing[0]}。")
        return finish("transient", "按瞬态过程复核", "不套用稳态的残差与目标量平台判据。",
                      "保持物理工况一致，仅缩小物理时间步，在相同物理时刻对比目标量。")
    if len(residuals) == 3 and min(residuals) > rtol and not _exceeds(_spread(residuals), 0.05):
        return finish("stalled", "残差疑似停滞", "末 3 点残差均高于阈值，相对极差不超过 5%。",
                      "只提高残差的输出有效位数，复查平台是否来自打印精度。")
    if peak is not None and peak > rtol:
        return finish("unsettled", "残差尚未稳定达标", "末 3 个采样点中仍有残差高于阈值。",
                      "仅延长计算步数，保持原有采样间隔，复查下一段残差。")
    if failed_drift:
        if len(residuals) < 3:
            return finish("unsettled", "目标量仍在变化", "目标量波动超限，末段残差记录不完整。",
                          "保持采样间隔不变，补齐末段残差并复查目标量变化。")
        return finish("unsettled", "残差已低，目标量仍在变化",
                      "末段残差均达标，但目标量的波动超出阈值。",
                      "仅延长计算步数，检查下一段相同长度的目标量记录。")
    if missing:
        return finish("insufficient", "缺少稳态复核依据",
                      "部分采样点缺测，无法确认稳态。",
                      f"保持求解参数不变，先补齐 {missing[0]}。")
    return finish("candidate", "可进入稳态结果复核",
                  "末 3 点的残差、目标量相对极差及守恒误差均达标。尚未验证网格独立性或物性。",
                  "保持物理工况一致，仅提高空间分辨率，对比目标量是否改变设计判断。")


def _coupled(thermal,records,mode,rtol,balance_tol):
    """Only complete paired samples can qualify as a coupled solution."""
    rows=[dict(step=r['step'],**{k[5:]:r[k] for k in _FLOW if k in r}) for r in records]
    flow=_screen(rows,mode,rtol,balance_tol,None,None,paired_prefix='flow_')
    rank=['candidate','transient','insufficient','unsettled','stalled','diverging','invalid']
    result=max([thermal,flow],key=lambda check:(rank.index(check['status']),check.get('balance_exceeded',False))).copy()
    result['findings']=[]
    result['table']=dict(headers=thermal['table']['headers'],rows=[])
    for label,check in (('热场',thermal),('流场',flow)):
        result['findings'].extend(f"{label} · {x}" for x in [check['detail'],*check['findings']])
        result['table']['rows'].extend([[label+' · '+r[0],*r[1:]] for r in check['table']['rows']])
    result['detail']='热场'+thermal['title']+'，流场'+flow['title']+'。'
    return result


def diagnose(payload: dict) -> dict:
    """Return a JSON-safe diagnostic. Invalid input never authorizes a solver run."""
    try:
        if not isinstance(payload, dict) or payload.get("mode") not in ("steady", "transient"):
            raise ValueError("mode 须为 steady 或 transient。")
        rtol = _number(payload.get("rtol"), "rtol")
        balance_tol = _number(payload.get("balance_tol"), "balance_tol")
        if rtol <= 0 or balance_tol < 0:
            raise ValueError("rtol 须大于零，balance_tol 须非负。")
        lower, upper = (None if payload.get(k) in (None, "") else _number(payload[k], k)
                        for k in ("lower_bound", "upper_bound"))
        field=payload.get("field","generic")
        if not isinstance(field,str) or field!="generic" and field not in _PHYSICS:
            raise ValueError("请指定支持的物理场。")
        if field in ("mass","phase"):
            lower=max(0,lower or 0)
        if field=="phase":
            if payload['mode']!='transient':
                raise ValueError("液相率随时间演化，请选择瞬态审查。")
            upper=min(1,upper if upper is not None else 1)
        if lower is not None and upper is not None and lower > upper:
            raise ValueError("物理下限不得大于上限。")
        records=_read(payload.get("csv"),field=="convection")
        result=_screen(records,payload["mode"],rtol,balance_tol,lower,upper,
                       paired_prefix='' if field=="convection" else None)
        if field=="convection":
            result=_coupled(result,records,payload['mode'],rtol,balance_tol)
        if field in _PHYSICS:
            result['findings'].insert(0,_PHYSICS[field])
        return result
    except (ValueError, csv.Error) as exc:
        return dict(status="invalid", title="监测输入无效", detail=str(exc),
                    findings=["输入校验失败，无法据此判断求解趋势。"],
                    next="只修正提示的字段后重试，保留原始监测记录。",
                    table={"headers": ["监测项", "检查范围", "观测值", "判据"], "rows": []})
