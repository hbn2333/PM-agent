"""Paired fixed-grid tests of the local Poiseuille LBM boundary update."""

import json
import math
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

if __package__:
    from . import verify_flow as base
else:
    import verify_flow as base


OUTPUT = Path(__file__).resolve().parents[1] / ".runtime" / "flow-debug"
HEIGHTS = (12, 24, 48)
HEADERS = ["通道高度", "反弹后同步", "步数", "密度最大偏差", "速度相对误差", "末窗相对变化", "物理检查"]


def config(height):
    if height not in HEIGHTS:
        raise ValueError("仅支持预设的小通道网格")
    # Diffusive scaling at constant lattice viscosity and peak-velocity Re.
    return dict(height=height, nx=10 * height // 24, viscosity=0.2,
                force=2.5e-5 * (24 / height)**3,
                steps=6000 * height**2 // 24**2,
                interval=1000 * height**2 // 24**2)


def predicted_loss(cfg):
    """One z plane: both y walls miss two yz links per x and two xy end links."""
    nx = cfg["nx"]
    return (4 * nx + 4) / (36 * nx * cfg["height"])


def measure(lines, cfg):
    nx, height = cfg["nx"], cfg["height"]
    if len(lines) != nx * (height + 2):
        raise ValueError("流场节点数异常")
    velocity, reference, densities = [], [], []
    for index, line in enumerate(lines):
        u, rho, solid = map(float, line.split())
        if not all(map(math.isfinite, (u, rho, solid))) or rho <= 0:
            raise ValueError(f"节点 {index} 非有限或密度非正")
        j = index // nx
        wall = j in (0, height + 1)
        if solid != int(wall) or (wall and u != 0):
            raise ValueError(f"节点 {index} 固壁标记或速度异常")
        if not wall:
            y = j - 0.5
            velocity.append(u)
            reference.append(cfg["force"] * y * (height - y) / (2 * cfg["viscosity"]))
            densities.append(rho)
    return dict(error=math.dist(velocity, reference) / math.hypot(*reference),
                mass_loss=1 - math.fsum(densities) / len(densities),
                density_error=max(abs(v - 1) for v in densities),
                velocity=velocity)


def accept(sample, drift):
    return sample["density_error"] <= 1e-6 and sample["error"] < 0.01 and drift < 1e-5


def variant(template, cfg):
    """Keep each pair in one binary. The only mode switch is the second sync."""
    edits = [
        ("#define TX 12", f"#define TX {cfg['nx'] + 2}"),
        ("#define TY 28", f"#define TY {cfg['height'] + 4}"),
        ("gvx=0.000025;", f"gvx={cfg['force']:.17g};"),
        ("for(int n=1;n<=6000;n++)", f"for(int n=1;n<={cfg['steps']};n++)"),
        ("        Inletc(); Outletc(); Topc(); Bottomc();",
         '        if(argc==2 && string(argv[1])=="sync"){ Inletc(); Outletc(); Topc(); Bottomc(); }'),
        ("if(n%1000==0) Output(n);", f"if(n==1 || n%{cfg['interval']}==0) Output(n);"),
    ]
    for before, after in edits:
        if template.count(before) != 1:
            raise ValueError("小算例模板已改变，请复核副本的配置")
        template = template.replace(before, after)
    return template


def execute(folder, command, log, seconds):
    with (folder / log).open("wb") as stream:
        proc = subprocess.run(command, cwd=folder, stdin=subprocess.DEVNULL, stdout=stream,
                              stderr=subprocess.STDOUT, timeout=seconds,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if proc.returncode:
        raise ValueError(f"{folder.name} 运行失败，请查看 {log}")


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2),
                    encoding="utf-8")


def experiment(folder, cfg, mode):
    case = folder / mode
    case.mkdir()
    execute(case, [folder / "channel.exe", mode], "solver.log", 20)
    history = []
    previous = None
    for step in [1, *range(cfg["interval"], cfg["steps"] + 1, cfg["interval"])]:
        data = measure((case / f"step{step}.dat").read_text(encoding="ascii").splitlines(), cfg)
        velocity = data.pop("velocity")
        if previous is not None:
            norm = math.hypot(*velocity)
            if not norm:
                raise ValueError("零速场无法计算相对变化")
            data["drift"] = math.dist(velocity, previous) / norm
        history.append(dict(step=step, **data))
        if step != 1:  # First-step mass diagnostic uses a different time scale.
            previous = velocity
    final = history[-1]
    summary = dict(mode=mode, **cfg, first_loss=history[0]["mass_loss"],
                   predicted_loss=predicted_loss(cfg) if mode == "original" else 0,
                   mass_loss=final["mass_loss"], density_error=final["density_error"],
                   drift=final["drift"], error=final["error"], accepted=accept(final, final["drift"]))
    write_json(case / "metrics.json", dict(summary=summary, history=history))
    return summary


def assess(cases):
    original = [c for c in cases if c["mode"] == "original"]
    synced = [c for c in cases if c["mode"] == "sync"]
    match = all(abs(c["first_loss"] - c["predicted_loss"]) < 1e-12 for c in cases)
    orders = []
    for coarse, fine in zip(synced, synced[1:]):
        if coarse["error"] > 0 and fine["error"] > 0:
            orders.append(math.log2(coarse["error"] / fine["error"]))
    change = synced[1]["first_loss"]
    corrected = "舍入误差量级" if abs(change) < 1e-14 else f"{change:.5%}"
    findings = [
        f"保留原边界顺序，仅将网格高度 H 从 {HEIGHTS[0]} 加密到 {HEIGHTS[-1]}，"
        f"密度最大偏差从 {original[0]['density_error']:.3g} 变为 {original[-1]['density_error']:.3g}。"
        f"最细网格的物理检查{'通过' if original[-1]['accepted'] else '未通过'}。",
        f"H = 24 首步流体质量损失从 {original[1]['first_loss']:.5%} 变为{corrected}。"
        + ("三档结果均符合周期交界处缺失反弹分布的预测。" if match
           else "结果与缺失反弹分布的预测有差异，需回查边界和初态。"),
        "补同步后，速度误差的相邻网格表观收敛阶为 "
        + ("、".join(f"{p:.3f}" for p in orders) if len(orders) == 2 else "不可估计")
        + "。只有末窗速度变化、剖面误差、密度偏差同时达标才记为通过。",
    ]
    if synced[0]["density_error"] > 1e-6 and abs(synced[0]["mass_loss"]) < 1e-10:
        findings.append("H = 12 补同步后总质量已守恒到舍入量级，但局部密度最大偏差仍超过 1e-6。")
    accepted = [str(c["height"]) for c in synced if c["accepted"]]
    detail = "已完成三档网格、两种边界顺序的对照。"
    detail += f"补同步后 H = {'、'.join(accepted)} 通过物理检查。" if accepted else "补同步后三档均未通过物理检查。"
    if match and synced[-1]["accepted"]:
        follow = "仅在当前平行板算例保留反弹后的周期同步。迁移到多孔结构前，另查体素壁面、驱动力、流量守恒和网格敏感性。"
    else:
        follow = "先核查壁面与周期交界的分布、驱动力及采样时刻，再决定是否保留修正。"
    return detail, findings, follow


def run():
    root = OUTPUT / uuid4().hex
    root.mkdir(parents=True)
    rows, cases = [], []
    result = dict(ok=False, run_id=root.name, source_sha256=base.SHA256,
                  table=dict(headers=HEADERS, rows=rows), cases=cases, findings=[],
                  next="请检查本轮源码、编译与运行日志，完成全部对照后再判断。")
    try:
        template = base.prepare_source()
        for height in HEIGHTS:
            cfg = config(height)
            grid = root / f"h{height}"
            grid.mkdir()
            (grid / "channel.cpp").write_text(variant(template, cfg), encoding="utf-8")
            execute(grid, [base.COMPILER, "-std=c++17", "-O2", "channel.cpp", "-o", "channel.exe"],
                    "build.log", 30)
            for mode in ("original", "sync"):
                c = experiment(grid, cfg, mode)
                cases.append(c)
                rows.append([height, "是" if mode == "sync" else "否", cfg["steps"],
                             f"{c['density_error']:.3g}", f"{c['error']:.4%}", f"{c['drift']:.3g}",
                             "通过" if c["accepted"] else "未通过"])
        detail, findings, follow = assess(cases)
        result.update(ok=True, detail=detail, findings=findings, next=follow)
    except (OSError, ValueError, ArithmeticError, subprocess.TimeoutExpired) as exc:
        result["detail"] = str(exc)
    write_json(root / "summary.json", result)
    pending = root / "latest.tmp"
    write_json(pending, result)
    pending.replace(OUTPUT / "summary.json")
    return result


if __name__ == "__main__":
    report = run()
    sys.stdout.buffer.write((json.dumps(report, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8"))
    raise SystemExit(0 if report["ok"] else 1)
