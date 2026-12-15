"""Ideal Kelvin substitutions for a two-layer Darcy sensitivity study."""
from plugin_host import SHIPPED, number
from scripts import pore_study
from . import pressure
from .pressure import _hydraulics, _q, _same, _value


_PLUGIN = "foam-pressure"
_INVALID = (ValueError, KeyError, TypeError, AttributeError, ArithmeticError, OSError)


def _request(lab, s, audit):
    p, spec, target = s["cell"], s["spec"], s["hydraulics"]
    route = s["route"]
    if p.keys() != {"pitch_mm", "axis", "ratio"} or route["tool"] != "copper-flow":
        return None
    expected = pore_study.validate(p)
    m = audit["metrics"]
    if s.get("refinement"):
        from .refinement import fine_inputs
        expected = fine_inputs(p)
        if (m["study"] != "refinement" or m["groups"] != 4 or m["trials"] != 12
                or number(m["prior_mesh_delta"]) <= .05 or not s.get("baseline")
                or [g["size"] for g in m["grids"]] != [24,32,48,64]
                or m["grids"][-1]["k_m2"] != m["permeability_m2"]):
            return None
    elif m["study"] != "mesh" or m["groups"] != 3 or m["trials"] != 9:
        return None
    if (audit["ok"] is not True or audit["usable"] is not True or m["sample_eligible"] is not False
            or m["axis"] != p["axis"]
            or not 0 <= number(m["mesh_delta"]) <= .05 or number(m["permeability_m2"]) <= 0
            or not _same(route["inputs"], expected)):
        return None

    current = lab.store.get(s["project"])
    if (type(s["revision"]) is not int or current["revision"] != s["revision"]
            or not _same(current["spec"], spec) or current["result"]["status"] != "insufficient"
            or spec["max_temp"] <= spec["inlet"]):
        return None
    fresh = pressure.lookup(lab, spec, target)
    missing = fresh["missing"]
    if (fresh["status"] != "missing" or fresh["ambiguous"] or not missing or not _same(fresh, s["match"])
            or any(target["layers"][k]["direction"].lower() != p["axis"] for k in missing)):
        return None
    plugin = lab.host.lookup(_PLUGIN)
    if (not plugin["enabled"] or not plugin["references"] or plugin["fingerprint"] != SHIPPED[_PLUGIN]
            or lab.host.lookup(route["tool"])["fingerprint"] != route["fingerprint"]):
        return None

    values = {k: spec[k] for k in pressure._SYSTEM}
    values.update({k: target[k] for k in pressure._FIELDS})
    values.update({k: m["permeability_m2"] for k in missing})
    layers = "、".join(k[-1] for k in missing)
    source = (f"理想假设 · 第 {layers} 层采用 Kelvin 骨架 LBM · {p['axis'].upper()} 向 · "
              f"周期 {p['pitch_mm']} mm · 杆径比 {p['ratio']} · 仅作压降敏感性分析，不能放行实物")
    req = dict(id=s["project"], revision=s["revision"], plugin=_PLUGIN, source=source,
               fingerprint=plugin["fingerprint"], inputs=values)
    # Only existing sample records become Lab references. The ideal K is a numeric input.
    if fresh["records"]:
        layers = {}
        for key, row in fresh["records"].items():
            values[key] = row["permeability"]
            layers[key] = dict(target["layers"][key], id=row["id"])
        req["references"] = dict(fluid=target["fluid"], temperature=target["temperature"], layers=layers)
    return req


def build(lab, s, audit):
    """The caller re-audits the LBM result. Recheck all current consumer-side conditions."""
    try:
        return _request(lab, s, audit)
    except _INVALID:
        return None


def _audit(lab, s, audit, record):
    req = build(lab, s, audit)
    if not req:
        raise ValueError("证据、工况或骨架审查条件已变化，暂停理想压降估算。")
    plugin = lab.host.lookup(_PLUGIN)
    if (record["state"] != "finished" or record["project"] != req["id"]
            or record["revision"] != req["revision"] or not _same(record["plugin"], plugin)
            or not _same(record["inputs"], req["inputs"]) or not _same(record, lab.read(record["run"]))):
        raise ValueError("压降记录、插件或输入条件与本轮不一致。")
    result = record["result"]
    match, spec = s["match"], s["spec"]
    if (result["status"] != "estimate" or result["source"] != req["source"]
            or not _same(result["design_values"], match["boundary"])):
        raise ValueError("压降记录的设计边界或假设来源有变。")
    if "references" in req:
        evidence = dict(records=match["records"], references=req["references"], speed=match["speed"])
        if not _same(evidence, result["evidence"]):
            raise ValueError("已有层的实物证据与当前记录不符。")
    elif "evidence" in result:
        raise ValueError("全理想替代板不应引用实物证据。")

    # Costs are Pa·m². Compute in SI from the original conditions, then convert to kPa.
    speed, available, costs = _hydraulics(spec, s["hydraulics"])
    p1, p2 = (costs[k] / _q(req["inputs"][k]) for k in ("k1", "k2"))
    margin = available - p1 - p2
    values = dict(speed=_value(speed), dp1=_value(p1/1000), dp2=_value(p2/1000),
                  plate=_value((p1+p2)/1000 + _q(s["hydraulics"]["extra"])), margin=_value(margin/1000),
                  keq=_value((costs["k1"]+costs["k2"])/(p1+p2)))
    table = dict(headers=["输出", "数值", "单位"],
                 rows=[[o["label"], values[o["key"]], o["unit"]] for o in plugin["outputs"]])
    if not _same(values, result["values"]) or not _same(table, result["table"]):
        raise ValueError("理想压降结果或单位与独立复算不符。")

    # For two substitutions the required K applies to the shared skeleton in both layers.
    remaining = available - sum(costs[k] / _q(row["permeability"]) for k, row in match["records"].items())
    floor = sum(costs[k] for k in match["missing"]) / remaining
    return dict(values, passes=margin >= 0, sample_eligible=False, axis=s["cell"]["axis"],
                assumed_layers=list(match["missing"]), ideal_k_m2=audit["metrics"]["permeability_m2"],
                min_k_m2=_value(floor))


def review(lab, s, audit, record):
    """A usable comparison only describes the ideal replacement, even for positive margins."""
    try:
        metrics = _audit(lab, s, audit, record)
    except _INVALID as exc:
        reason = str(exc) if isinstance(exc, ValueError) else "理想压降记录缺项或数值无效。"
        return dict(ok=False, usable=False, sample_eligible=False, reason=reason,
                    next="核对孔尺度审查、方向、证据与压降记录。", metrics={})
    which = "两层均取同一理想 K" if len(metrics["assumed_layers"]) == 2 else (
        f"第 {metrics['assumed_layers'][0][-1]} 层取理想 K")
    reason = (f"{which} 时，串联 Darcy 压降为 {metrics['plate']:.6g} kPa，"
              f"回路压差余量 {metrics['margin']:.6g} kPa。")
    hint = (f"该替代条件下渗透率至少需 {metrics['min_k_m2']:.6g} m²。"
            "待补同向样品证据，核实线性区、整件压降和热点。理想假设不能用于放行实物。")
    return dict(ok=True, usable=True, sample_eligible=False, reason=reason, next=hint, metrics=metrics)
