"""Evidence routing and independent two-layer Darcy checks for cooling studies."""
from copy import deepcopy
from fractions import Fraction
import json
from math import isfinite
import re

from evidence import _validate as _validate_row, applicability
from plugin_host import SHIPPED, number


_KEYS = ("k1", "k2")
_FIELDS = ("area", "mu", "extra", "l1", "l2")
_SYSTEM = ("flow", "pump", "other")
_PLUGIN = "foam-pressure"


def _same(left, right):
    # Python considers True == 1. Preserve types when comparing JSON snapshots.
    return json.dumps(left, sort_keys=True, allow_nan=False) == json.dumps(
        right, sort_keys=True, allow_nan=False)


def _q(value):
    return Fraction(str(number(value)))


def _value(q):
    try:
        result = float(q)
    except OverflowError as exc:
        raise ValueError("压降或渗透率量级超出计算范围。") from exc
    if not isfinite(result) or (q and result == 0):
        raise ValueError("压降或渗透率量级超出计算范围。")
    return result


def _identity(value):
    if (not isinstance(value, str) or not value or value != value.strip()
            or len(value) > 120 or "\0" in value):
        raise ValueError("请填写有效的样品编号、方向和流体名称。")


def _hydraulics(spec, target):
    if not isinstance(spec, dict) or spec.get("kind") != "cooling":
        raise ValueError("双层冷板只适用于冷却回路。")
    if (not isinstance(target, dict)
            or target.keys() != {*_FIELDS, "fluid", "temperature", "layers"}
            or not isinstance(target["layers"], dict) or target["layers"].keys() != set(_KEYS)):
        raise ValueError("请填写两层的引用条件、黏度、迎流面积、厚度和板内附加损失。")
    _identity(target["fluid"])
    temp = number(target["temperature"])
    if temp <= -273.15 or temp != number(spec.get("inlet")):
        raise ValueError("本轮限按入口温度核对渗透率，请检查单位和工况。")
    for layer in target["layers"].values():
        if not isinstance(layer, dict) or layer.keys() - {"sample", "direction", "id"}:
            raise ValueError("每层仅可填写目标样品、方向和可选记录号。")
        _identity(layer.get("sample"))
        _identity(layer.get("direction"))
        key = layer.get("id")
        if key not in (None, "") and (not isinstance(key, str) or not re.fullmatch("[0-9a-f]{32}", key)):
            raise ValueError("无效的渗透率记录号。")
    for key in _FIELDS + _SYSTEM:
        x = number((spec if key in _SYSTEM else target).get(key))
        if x < 0 or (x == 0 and key not in ("extra", "pump", "other")):
            raise ValueError("面积、厚度、流量和黏度须为正，压差或损失不能为负。")

    # Convert to SI before computing the superficial speed, pressure budget
    # and the product (pressure loss in Pa) * (permeability in m²).
    speed = (_q(spec["flow"]) / 60000) / (_q(target["area"]) / 10000)
    available = (_q(spec["pump"]) - _q(spec["other"]) - _q(target["extra"])) * 1000
    gradient = _q(target["mu"]) / 1000 * speed
    costs = {k: gradient * _q(target["l" + k[-1]]) / 1000 for k in _KEYS}
    return speed, available, costs


def lookup(lab, spec, target):
    """Match an exact operating point, with no extrapolation or solver fallback."""
    speed, available, costs = _hydraulics(spec, target)
    records, choices, missing, ambiguous, min_k = {}, {k: [] for k in _KEYS}, [], [], {}
    data = dict(speed=_value(speed), records=records, choices=choices, missing=missing,
                ambiguous=ambiguous, min_k=min_k, target=deepcopy(target),
                boundary={k: spec[k] for k in _SYSTEM})
    rows = lab.evidence.list()
    conflicts = []
    for key in _KEYS:
        layer = target["layers"][key]
        sample = layer["sample"]
        candidates = [r for r in rows if r["sample"] == sample]
        # Invalid evidence must not trigger an expensive "missing K" fallback.
        try:
            for row in candidates:
                _validate_row({k: v for k, v in row.items() if k not in ("id", "created")})
        except ValueError:
            conflicts.append(f"第 {key[-1]} 层的证据记录损坏，请检查证据库。")
            continue
        if len({r["material"] for r in candidates if r["origin"] != "demo"}) > 1:
            conflicts.append(f"第 {key[-1]} 层样品编号对应多种材料。")
        eligible = [r for r in candidates if not applicability(
            r, sample=sample, direction=layer["direction"], fluid=target["fluid"],
            temperature=target["temperature"], speed=data["speed"])]
        choices[key] = eligible
        if layer.get("id"):
            eligible = [r for r in eligible if r["id"] == layer["id"]]
            if not eligible:
                conflicts.append(f"第 {key[-1]} 层指定记录不存在、为演示数据或不适用。")
                continue
        if not eligible:
            missing.append(key)
        elif len(eligible) > 1:
            ambiguous.append(key)
        else:
            records[key] = eligible[0]

    if len(records) == 2:
        a, b = records["k1"], records["k2"]
        if (a["sample"], a["direction"]) == (b["sample"], b["direction"]) and a["id"] != b["id"]:
            conflicts.append("同一样品在同一工况和方向选用了不同记录。")
    if conflicts:
        return dict(data, status="blocked", reason="".join(conflicts), next="核对样品标识、工况和引用编号。")

    remaining = available - sum(costs[k] / _q(r["permeability"]) for k, r in records.items())
    if available <= 0 or (len(records) < 2 and remaining <= 0):
        return dict(data, status="blocked", reason="其余管路、附加损失或已知层已用尽压差预算。",
                    next="先复核泵压、管路和已知阻力。仅补算缺失层的渗透率无法达标。")
    if len(records) == 1:
        unknown = next(k for k in _KEYS if k not in records)
        min_k[unknown] = _value(costs[unknown] / remaining)
    if ambiguous:
        return dict(data, status="ambiguous", reason="同一目标工况有多条适用记录。",
                    next="核对来源和样品状态，明确各层要采用的记录编号。")
    if missing:
        names = "、".join(k[-1] for k in missing)
        limit = f"固定其他条件，渗透率至少需 {min_k[missing[0]]:.6g} m²。" if min_k else ""
        return dict(data, status="missing", reason=f"第 {names} 层缺少同条件方向渗透率。{limit}",
                    next="先查同样品、方向、流体、温度及表观速度范围内的实验或文献。")
    return dict(data, status="ready", reason="两层均有同条件方向渗透率，可复用。",
                next="在等截面串联、单相线性 Darcy 假设下复核压差，无需新增孔尺度计算。")


def request(lab, project, revision, spec, target, match):
    """Build a Lab.start request only after checking the live design and evidence."""
    current = lab.store.get(project)
    if (type(revision) is not int or current["revision"] != revision
            or not _same(spec, current["spec"]) or current["result"]["status"] != "insufficient"):
        raise ValueError("请核对当前冷却设计版本和整件结论。")
    fresh = lookup(lab, spec, target)
    if fresh["status"] != "ready" or not _same(fresh, match):
        raise ValueError("证据不完整、已变更或有多个候选，请重新核对。")
    plugin = lab.host.lookup(_PLUGIN)
    if not plugin["enabled"] or plugin["fingerprint"] != SHIPPED[_PLUGIN] or not plugin["references"]:
        raise ValueError("随附的压降插件不可用或内容已改变。")
    inputs = {k: spec[k] for k in _SYSTEM}
    inputs.update({k: target[k] for k in _FIELDS})
    layers = {}
    for k, row in fresh["records"].items():
        inputs[k] = row["permeability"]
        layers[k] = dict(target["layers"][k], id=row["id"])
    refs = dict(fluid=target["fluid"], temperature=target["temperature"], layers=layers)
    return dict(id=project, revision=revision, plugin=_PLUGIN, fingerprint=plugin["fingerprint"],
                inputs=inputs, references=refs, source="研究计划 · 同工况方向渗透率")


def _audit(lab, spec, target, match, record):
    req = request(lab, record["project"], record["revision"], spec, target, match)
    plugin = lab.host.lookup(_PLUGIN)
    if (record["state"] != "finished" or not _same(record["plugin"], plugin)
            or not _same(record["inputs"], req["inputs"])):
        raise ValueError("压降实验未完成，或插件版本、输入与本轮不一致。")
    result = record["result"]
    evidence = dict(speed=match["speed"], records=match["records"], references=req["references"])
    if (result["status"] != "estimate" or result["source"] != req["source"]
            or not _same(result["design_values"], {k: spec[k] for k in _SYSTEM})
            or not _same(result["evidence"], evidence)):
        raise ValueError("压降估算的设计边界、来源或渗透率依据与本轮不一致。")
    speed, available, costs = _hydraulics(spec, target)
    p1, p2 = (costs[k] / _q(match["records"][k]["permeability"]) for k in _KEYS)
    margin = available - p1 - p2
    expected = dict(speed=speed, dp1=p1/1000, dp2=p2/1000,
                    plate=(p1 + p2)/1000 + _q(target["extra"]), margin=margin/1000,
                    keq=(costs["k1"] + costs["k2"])/(p1 + p2))
    values = {k: _value(v) for k, v in expected.items()}
    if result["values"].keys() != values.keys():
        raise ValueError("压降输出项不完整。")
    for key, value in values.items():
        if number(result["values"][key]) != value:
            raise ValueError(f"压降输出 {key} 与独立复核不符。")
    table = dict(headers=["输出", "数值", "单位"],
                 rows=[[o["label"], values[o["key"]], o["unit"]] for o in plugin["outputs"]])
    if not _same(result["table"], table):
        raise ValueError("压降结果表的数值或单位不符。")
    if not _same(record, lab.read(record["run"])):
        raise ValueError("压降记录与实验库不一致。")
    limit = _value(costs["k2"] / (available - p1)) if available > p1 else None
    return dict(values, min_k2=limit, passes=margin >= 0)


def review(lab, spec, target, match, record):
    """A sound negative pressure margin is still actionable, never a thermal approval."""
    try:
        metrics = _audit(lab, spec, target, match, record)
    except (ValueError, KeyError, TypeError, AttributeError, ArithmeticError) as exc:
        msg = str(exc) if isinstance(exc, ValueError) else "压降记录缺项或数值无效。"
        return dict(ok=False, usable=False, reason=msg, next="核实证据与输入，暂停采用结果。", metrics={})
    reason = (f"串联 Darcy 压降复算一致。冷板 {metrics['plate']:.6g} kPa，"
              f"回路压差余量 {metrics['margin']:.6g} kPa。")
    if metrics["min_k2"] is None:
        step = "仅提高第二层渗透率无法达标，先检查管路、附加损失及第一层。"
    elif not metrics["passes"]:
        step = f"固定其余条件，第二层渗透率至少需 {metrics['min_k2']:.6g} m²。先查已有替代材料。"
    elif metrics["margin"] == 0:
        step = "没有压差余量。先复核线性区和附加损失，再核对同工况整件压降和热点。"
    else:
        step = "先核实线性区，再查同工况整件压降与热点温度。压差初筛不能证明换热达标。"
    return dict(ok=True, usable=True, reason=reason, next=step, metrics=metrics)
