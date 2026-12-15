"""Append-only, sample-specific permeability records. Matching is not approval."""
from datetime import datetime
import math
import re
import sys
import uuid


_IDENTIFIERS = {"sample": "样品编号", "material": "材料", "direction": "方向", "fluid": "流体"}
_QUANTITIES = {"temperature": "温度", "speed_min": "速度下限",
               "speed_max": "速度上限", "permeability": "渗透率"}
_REQUIRED = set(_IDENTIFIERS) | set(_QUANTITIES) | {"source", "origin"}
_ORIGINS = ("experiment", "literature", "simulation", "demo")


def _finite(value):
    return (type(value) in (int, float) and abs(value) <= sys.float_info.max
            and math.isfinite(value) and float(value) == value)


def _text(value, label, limit, *, required=True):
    if (not isinstance(value, str) or len(value) > limit or "\0" in value
            or (required and not value.strip())):
        raise ValueError(f"{label}须为有效文本，长度不超过 {limit} 字。")
    value.encode("utf-8")
    return value.strip()


def _validate(data):
    if not isinstance(data, dict) or not _REQUIRED <= data.keys() <= _REQUIRED | {"note"}:
        raise ValueError("渗透率记录有缺失或未知字段，编号与时间由系统生成。")
    row = {k: _text(data[k], label, 120) for k, label in _IDENTIFIERS.items()}
    row["source"] = _text(data["source"], "数据出处", 2000)
    row["note"] = _text(data.get("note", ""), "备注", 2000, required=False)
    if data["origin"] not in _ORIGINS:
        raise ValueError("来源类型须为 experiment、literature、simulation 或 demo。")
    row["origin"] = data["origin"]
    for key, label in _QUANTITIES.items():
        if not _finite(data[key]):
            raise ValueError(f"{label}须为可表示的有限实数。")
        row[key] = float(data[key])
    if row["temperature"] <= -273.15:
        raise ValueError("温度须高于绝对零度（−273.15 °C）。")
    if row["permeability"] <= 0:
        raise ValueError("渗透率须大于零，单位为 m²。")
    if not (0 <= row["speed_min"] <= row["speed_max"] and row["speed_max"] > 0):
        raise ValueError("表观速度下限须非负，上限须为正且不小于下限。")
    return row


class Evidence:
    """Use the workbench database without writing to its design or review tables."""

    def __init__(self, store):
        self.store = store
        with self.store.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS permeability_evidence (
                id TEXT PRIMARY KEY, created TEXT NOT NULL,
                sample TEXT NOT NULL, material TEXT NOT NULL,
                direction TEXT NOT NULL, fluid TEXT NOT NULL, temperature REAL NOT NULL,
                speed_min REAL NOT NULL, speed_max REAL NOT NULL, permeability REAL NOT NULL,
                origin TEXT NOT NULL, source TEXT NOT NULL, note TEXT NOT NULL)""")

    def add(self, data: dict) -> dict:
        row = _validate(data)
        row["id"] = uuid.uuid4().hex
        row["created"] = datetime.now().isoformat(timespec="seconds")
        with self.store.connect() as db:
            db.execute("""INSERT INTO permeability_evidence
                (id, created, sample, material, direction, fluid, temperature,
                 speed_min, speed_max, permeability, origin, source, note)
                VALUES (:id, :created, :sample, :material, :direction, :fluid, :temperature,
                        :speed_min, :speed_max, :permeability, :origin, :source, :note)""", row)
        return row

    def list(self) -> list[dict]:
        with self.store.connect() as db:
            return [dict(r) for r in db.execute("SELECT * FROM permeability_evidence ORDER BY rowid DESC")]

    def read(self, id: str) -> dict:
        if not isinstance(id, str) or not re.fullmatch("[0-9a-f]{32}", id):
            raise ValueError("渗透率记录编号无效。")
        with self.store.connect() as db:
            row = db.execute("SELECT * FROM permeability_evidence WHERE id=?", (id,)).fetchone()
        if row is None:
            raise ValueError("未找到该渗透率记录。")
        return dict(row)


def applicability(row: dict, *, sample, direction, fluid, temperature, speed) -> list[str]:
    """Check a stored record against one operating point. Never extrapolate."""
    reasons = []
    if row["origin"] == "demo":
        reasons.append("此记录仅为示例，不能作为实际设计依据。")
    for key, value in (("sample", sample), ("direction", direction), ("fluid", fluid)):
        if value != row[key]:
            reasons.append(f"{_IDENTIFIERS[key]}不匹配，记录为「{row[key]}」。")
    if not _finite(temperature) or temperature != row["temperature"]:
        reasons.append(f"温度不匹配，记录为 {row['temperature']} °C。")
    if not _finite(speed) or not row["speed_min"] <= speed <= row["speed_max"]:
        reasons.append(f"表观速度不在记录的闭区间 [{row['speed_min']}, {row['speed_max']}] m/s 内。")
    return reasons
