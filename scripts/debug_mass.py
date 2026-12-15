"""Trace the first D3Q7 undershoot on a synthetic 8 x 12 x 1 grid.

No user input or material files are accepted. A pinned source is instrumented in
an isolated copy. Both builds differ only by the ionomer even relaxation rate.
"""
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import uuid

if __package__:
    from . import verify_mass as local
else:
    import verify_mass as local


ROOT = Path(__file__).resolve().parents[1] / ".runtime" / "mass-debug"
SOURCE = Path(r"E:\code\pemfc_mass_diffusion\Final\src\LBM_csr.cpp")
HASH = "a885708f04166dbf68029161dff0c546ddd1317183cd5863701df721a6db77a1"
ODD = 1 / (4 * 0.0005 + 0.5)
END = 10000


def coefficient(even):
    """Post-collision g(+y)/C for one incident +y population only."""
    return (1 - even) / 2 + even / 8 + (1 - ODD) / 2


def geometry():
    def label(i, j):
        if (i, j) == (4, 6):
            return 3
        if (i, j) == (5, 6):
            return 2
        return int(4 <= j <= 8)
    return [label((i - 1) % 8 + 1, (j - 1) % 12 + 1)
            for i in range(10) for j in range(14) for _ in range(3)]


PAIR = b"""
#if PM_PAIR
        if (LG[i][j][k] == 1) {
            const double even = 2.0 - sg[i][j][k][1];
            for (int mode=4; mode<=6; ++mode) sg[i][j][k][mode] = even;
        }
#endif
"""

OPEN = b"""
    ofstream trace("trace.csv");
    trace << setprecision(17)
          << "step,in3,in4,other_abs,upstream,post3,target,minimum,maximum,neg,neg_pore,neg_ion,"
             "first_i,first_j,influx,net_pt,negative_pt,mass_residual\\n";
"""

BEFORE = b"""
        const double before3 = g[1][4][1][3], before4 = g[1][4][1][4];
        double other_abs = 0;
        for (int d=0; d<7; ++d) if (d!=3 && d!=4) other_abs += abs(g[1][4][1][d]);
"""

AFTER = b"""
        if (n <= MAX_STEPS) {
            double minimum=1.e100, maximum=-1.e100, change=0, influx=0, net_pt=0;
            int neg_pore=0, neg_ion=0, first_i=0, first_j=0, negative_pt=0;
            for (int xx=1; xx<=TX; ++xx) {
                influx += (Cinlet+Coutlet)/4.0
                    -2.0*(gpost[xx][1][1][4]+gpost[xx][TY][1][3]);
                for (int yy=1; yy<=TY; ++yy) {
                    const int phase=LG[xx][yy][1];
                    if (phase<0) continue;
                    const double val = C[xx][yy][1];
                    if (!isfinite(val)) MPI_Abort(MPI_COMM_WORLD, 3);
                    minimum=min(minimum,val); maximum=max(maximum,val);
                    change+=val-C0[xx][yy][1];
                    if (val<0) {
                        if (first_i==0) {first_i=xx;first_j=yy;}
                        if (phase==0) ++neg_pore; else ++neg_ion;
                    }
                    for (int d=1; d<7; ++d) {
                        const double qpt = r[xx][yy][1][d];
                        net_pt+=qpt;
                        if (qpt<0) ++negative_pt;
                    }
                }
            }
            trace << n << ',' << before3 << ',' << before4 << ',' << other_abs
                  << ',' << C0[1][4][1] << ',' << gpost[1][4][1][3] << ',' << C[1][5][1]
                  << ',' << minimum << ',' << maximum << ',' << (neg_pore+neg_ion)
                  << ',' << neg_pore << ',' << neg_ion << ',' << first_i << ',' << first_j
                  << ',' << influx << ',' << net_pt << ',' << negative_pt
                  << ',' << change-influx+net_pt << '\\n';
        }
"""


def instrument(src):
    if hashlib.sha256(src).hexdigest() != HASH:
        raise ValueError("SHA-256 不符，不能使用已登记的插桩位置")
    for anchor, before, after in [
        (b"sg[i][j][k][6]=1.0;", b"", PAIR),
        (b"    Initialg();", b"", OPEN),
        (b"        Collisiong();", BEFORE, b""),
        (b"        InfosendrecvC();", b"", AFTER),
    ]:
        local.require(src.count(anchor) == 1, "源代码插桩位置不唯一")
        src = src.replace(anchor, before + anchor + after)
    return src


def summarize(rows):
    neg = [row["step"] for row in rows if row["neg"]]
    source, sink = rows[-1]["influx"], rows[-1]["net_pt"]
    scale = max(abs(source), abs(sink))
    return {
        "first_negative": neg[0] if neg else None,
        "last_negative": neg[-1] if neg else None,
        "negative_frames": len(neg),
        "negative_ion_frames": sum(r["neg_ion"] > 0 for r in rows),
        "negative_pore_frames": sum(r["neg_pore"] > 0 for r in rows),
        "overshoot_frames": sum(r["maximum"] > 1 for r in rows),
        "neg10": rows[10]["neg"],
        "peak_negative": max(r["neg"] for r in rows),
        "min": min(r["minimum"] for r in rows),
        "max": max(r["maximum"] for r in rows),
        "final_neg": rows[-1]["neg"],
        "peak_mass_residual": max(abs(r["mass_residual"]) for r in rows),
        "negative_pt_frames": sum(r["negative_pt"] > 0 for r in rows),
        "negative_total_pt_frames": sum(r["net_pt"] < 0 for r in rows),
        "final_imbalance": abs(source - sink) / scale if scale else None,
        "final_pt_net": rows[-1]["net_pt"],
        "final_influx": rows[-1]["influx"],
    }


def run_case(folder, code, paired, deadline):
    folder.mkdir()
    (folder / "input").mkdir()
    (folder / "input/data0000.dat").write_text("\n".join(map(str, geometry())) + "\n", encoding="ascii")
    (folder / "kernel.cpp").write_bytes(code)
    exe = folder / "kernel.exe"
    flags = ["-O2", "kernel.cpp", "-o", exe, "-I", local.SDK / "Include", "-L", local.SDK / "Lib/x64",
             "-lmsmpi", "-lmsmpifec", "-m64", "-DTX=8", "-DTY=12", "-DTZ=1",
             "-DPX=1", "-DPY=1", "-DPZ=1", "-DTEM_LENGTH_Y_LB=8.0",
             "-DDA_IONOMER_VALUE=1.0", '-DINPUT_DIR="./input"', "-DCASE_DIR_NAME=pm_mass_debug",
             f"-DMAX_STEPS={END}", f"-DOUTPUT_INTERVAL={END}", f"-DPM_PAIR={int(paired)}"]
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join([str(local.CXX.parent), str(local.MPI.parent), env.get("PATH", "")])
    for command in ([local.CXX, *flags], [local.MPI, "-n", "1", exe]):
        remaining = deadline - time.monotonic()
        local.require(remaining > 0, "本地诊断超时")
        proc = subprocess.run(command, cwd=folder, env=env, capture_output=True, timeout=min(25, remaining),
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if proc.returncode:
            print(proc.stderr.decode(errors="replace")[-800:])
            raise ValueError(f"{command[0].name} 退出码 {proc.returncode}")
    with (folder / "trace.csv").open(encoding="ascii", newline="") as f:
        rows = [{k: float(v) if "." in v or "e" in v else int(v) for k, v in r.items()}
                for r in csv.DictReader(f)]
    local.require([r["step"] for r in rows] == list(range(END + 1)), "诊断帧不完整")
    local.require(all(math.isfinite(v) for row in rows for v in row.values()), "发现非有限值")
    return rows


def analyze(result, original, paired):
    a = summarize(original)
    b = summarize(paired)
    result.update(original=a, paired=b)
    for label, metrics in [("原偶矩率 1", a), ("离聚物偶矩率 2−sₒ", b)]:
        result["table"]["rows"].append([
            label, metrics["neg10"], metrics["negative_frames"],
            f'{metrics["min"]:.6g}', f'{metrics["max"]:.6g}', metrics["negative_pt_frames"],
            f'{metrics["peak_mass_residual"]:.2e}',
        ])
    local.require(a["neg10"] == 16 and a["first_negative"] is not None, "未复现第 10 步的 16 个负值")
    first = a["first_negative"]
    incident = original[first]
    local.require(incident["in3"] > 0 and incident["in4"] == incident["other_abs"] == 0,
                  "首个负值发生前的分布不符合单向入射")
    for rows, even in ((original, 1), (paired, 2 - ODD)):
        r = rows[first]
        local.require(r["in3"] == incident["in3"] and r["in4"] == r["other_abs"] == 0,
                      "两组首次入射条件不一致")
        predicted = coefficient(even) * incident["in3"]
        local.require(math.isclose(r["post3"], predicted, rel_tol=1e-9, abs_tol=1e-16)
                      and math.isclose(r["target"], predicted, rel_tol=1e-9, abs_tol=1e-16),
                      "首个传播步与碰撞公式不一致")
    result["first_link"] = {name: rows[first] for name, rows in (("original", original), ("paired", paired))}
    result["detail"] = (f"仅改变离聚物偶矩松弛率，第 10 步负浓度格点从 {a['neg10']} 变为 {b['neg10']}。"
                        f"全程有负值的帧数从 {a['negative_frames']} 变为 {b['negative_frames']}。仅为诊断。")
    result["findings"] = [
        f"首个负值出现在第 {first} 步。离聚物 (1,4,1) 仅有向 +y 的入射分布 "
        f"{incident['in3']:.6g}，碰撞后变为 {incident['post3']:.6g}，"
        f"迁移后 (1,5,1) 浓度为 {incident['target']:.6g}。",
        f"同一条内部链路调整后为 {paired[first]['target']:.6g}。扩散率、几何、边界、反应与初始条件均固定。",
        f"调整组峰值浓度 {b['max']:.6g}。有 {b['negative_pt_frames']} 帧至少一个铂面通量为负，"
        f"其中 {b['negative_total_pt_frames']} 帧总反应通量为负。",
        f"调整组末帧净输入 {b['final_influx']:.4g} 与总反应通量 {b['final_pt_net']:.4g} 仍有差异。"
        "瞬态收支计入储量变化，不能用这个收支残差判定稳态。",
    ]
    result["next"] = ("保留原验证中的瞬态告警。独立检查气相超调、铂界面通量、时间步与网格收敛，"
                      "通过解析对照后才考虑将偶矩修正引入正式求解器。")
    result["ok"] = True


def main():
    run_id = uuid.uuid4().hex
    out = ROOT / run_id
    out.mkdir(parents=True)
    result = {"ok": False, "run_id": run_id, "source_sha256": HASH,
              "utc": datetime.now(timezone.utc).isoformat(),
              "detail": "", "findings": [], "next": "核对源码版本、编译器和 MS-MPI。",
              "table": {"headers": ["单变量对照", "第 10 步负点", "含负值帧", "全程最低",
                                     "全程最高", "铂面负通量帧", "最大收支残差"], "rows": []}}
    try:
        deadline = time.monotonic() + 100
        code = instrument(SOURCE.read_bytes())
        traces = []
        with tempfile.TemporaryDirectory(dir=out, prefix="work-") as tmp:
            for name, paired in (("original", False), ("paired", True)):
                folder = Path(tmp) / name
                traces.append(run_case(folder, code, paired, deadline))
                (folder / "trace.csv").replace(out / f"{name}.csv")
        analyze(result, *traces)
    except (OSError, ValueError, IndexError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        result["detail"] = f"未完成传质对照。{exc}"
    raw = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
    (out / "summary.json").write_text(raw, encoding="utf-8")
    temp = out / "latest.json"
    temp.write_text(raw, encoding="utf-8")
    temp.replace(ROOT / "summary.json")
    print(result["detail"])
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
