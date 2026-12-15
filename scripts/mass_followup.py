"""Separate gas overshoot and negative Pt flux on a pinned synthetic D3Q7 case."""
import csv
from datetime import datetime, timezone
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
    from . import debug_mass as previous
else:
    import debug_mass as previous


local = previous.local
ROOT = Path(__file__).resolve().parents[1] / ".runtime" / "mass-followup"
# Name, substeps per original update, link Robin, pure gas, paired gas even modes.
CASES = (("base", 1, False, False, False), ("link", 1, True, False, False),
         ("refine", 20, False, False, False), ("both", 20, True, False, False),
         ("both40", 40, True, False, False), ("paired40", 40, True, False, True),
         ("pore", 1, False, True, False), ("pore20", 20, False, True, False))


def scaling(factor):
    dn = 0.0005 / factor
    return {"Dg": 2.5 / factor, "DN": dn, "kdis": 0.1 / factor,
            "kelec": dn / 8, "steps": (previous.END + 1) * factor}


def _population(factor, pair, sign):
    """Second gas collision at y=1 with g(+y)=C=1/4."""
    odd = 1 / (4 * scaling(factor)["Dg"] + 0.5)
    even = 2 - odd if pair else 1
    return 0.25 * ((1 - even)/2 + even/8 + sign*(1 - odd)/2)


def predict_outgoing(factor, pair=False):
    return _population(factor, pair, -1)


def predict_forward(factor, pair=False):
    return _population(factor, pair, 1)


def link_robin(outgoing, k):
    cw = 2 * outgoing / (k + 0.25)
    return cw, k * cw


def check_negative(data):
    q = 2 * data["first_gout"] - data["first_wall"] / 4
    local.require(q < 0 and math.isclose(q, data["first_q"], rel_tol=1e-10, abs_tol=1e-22),
                  "首个负反应通量未能从传出分布与壁面浓度重建")


def imbalance(source, sink):
    scale = max(abs(source), abs(sink))
    return abs(source - sink) / scale if scale else None


def slab_value(y, t):
    """Unit Dirichlet walls at 0,12, zero initial gas, D=2.5. Only used at t=4."""
    return 1 - sum(4/(m*math.pi) * math.sin(m*math.pi*y/12)
                   * math.exp(-2.5 * (m*math.pi/12)**2 * t) for m in range(1, 32, 2))


GLOBALS = br"""
int pm_factor=1, pm_n=0, pm_first=-1, pm_faces=0;
bool pm_wall=false, pm_gaspair=false;
double pm_defect=0, pm_first_gout=0, pm_first_wall=0, pm_first_q=0, pm_first_cell=0;
double pm_sample_gout=0, pm_sample_wall=0, pm_sample_q=0;
"""
OPTIONS = br"""
    if (argc != 4) return 2;
    pm_factor=atoi(argv[1]); pm_wall=atoi(argv[2])==1; pm_gaspair=atoi(argv[3])==1;
    if (pm_factor!=1 && pm_factor!=20 && pm_factor!=40) return 2;
"""
GAS_PAIR = br"""
        if (pm_gaspair && LG[i][j][k] == 0) {
            const double even = 2.0 - sg[i][j][k][1];
            for (int mode=4; mode<=6; ++mode) sg[i][j][k][mode] = even;
        }
"""
OPEN = br"""
    ofstream trace("trace.csv");
    trace << setprecision(17)
          << "step,substeps,link,Dg,DN,kdis,kelec,gas_peak,peak_step,gas_above,negative_c,"
             "negative_pt,negative_total,faces,peak_defect,first_step,first_gout,first_wall,first_q,"
             "first_cell,second_out,peak_residual,influx,net_pt,sample_gout,sample_wall,sample_q,"
             "gas_pair,forward,target,minimum\n";
    int gas_above=0, negative_c=0, negative_pt=0, negative_total=0, peak_step=0;
    double gas_peak=0, second_out=0, peak_residual=0;
    double pm_forward=0, pm_target=0, pm_minimum=1e100;
"""
WALL = br"""double Cw = pm_wall ? 2.0*gpost[i][j][k][op[l]]/(kelec+0.25)
                                      : (2.0 * DN * Cf) / (2.0 * DN + kelec);"""
PROBE = br"""
                                const double qpt = r[i][j][k][l];
                                if (!isfinite(qpt) || !isfinite(Cw)) MPI_Abort(MPI_COMM_WORLD, 3);
                                ++pm_faces;
                                pm_defect=max(pm_defect,abs(qpt-kelec*Cw));
                                if (qpt<0 && pm_first<0) {
                                    pm_first=pm_n; pm_first_gout=gpost[i][j][k][op[l]];
                                    pm_first_wall=Cw; pm_first_q=qpt; pm_first_cell=C[i][j][k];
                                }
                                if (pm_faces==1) {
                                    pm_sample_gout=gpost[i][j][k][op[l]];
                                    pm_sample_wall=Cw; pm_sample_q=qpt;
                                }
"""
AFTER = br"""
        if (n <= MAX_STEPS) {
            double change=0, influx=0, net_pt=0;
            bool above=false, neg_c=false, neg_q=false;
            for (int xx=1; xx<=TX; ++xx) {
                influx += (Cinlet+Coutlet)/4.0
                    -2.0*(gpost[xx][1][1][4]+gpost[xx][TY][1][3]);
                for (int yy=1; yy<=TY; ++yy) {
                    const int phase=LG[xx][yy][1];
                    if (phase<0) continue;
                    const double val=C[xx][yy][1];
                    if (!isfinite(val)) MPI_Abort(MPI_COMM_WORLD, 3);
                    change+=val-C0[xx][yy][1];
                    pm_minimum=min(pm_minimum,val);
                    if (val<0) neg_c=true;
                    if (phase==0) {
                        if (val>1) above=true;
                        if (val>gas_peak) {gas_peak=val; peak_step=n;}
                    }
                    for (int d=1; d<7; ++d) {
                        const double qpt=r[xx][yy][1][d];
                        net_pt+=qpt;
                        if (qpt<0) neg_q=true;
                    }
                }
            }
            if (n==1) {
                second_out=gpost[1][1][1][4]; pm_forward=gpost[1][1][1][3]; pm_target=C[1][2][1];
            }
            if (n+1==4*pm_factor) {
                ofstream sample("profile.csv");
                for (int y=1; y<=TY; ++y)
                    sample << setprecision(17) << y-0.5 << ',' << C[1][y][1] << '\n';
            }
            gas_above+=above; negative_c+=neg_c; negative_pt+=neg_q; negative_total+=(net_pt<0);
            peak_residual=max(peak_residual,abs(change-influx+net_pt));
            if (n<16 || (n+1)%(100*pm_factor)==0 || n==MAX_STEPS) {
                trace << n << ',' << pm_factor << ',' << pm_wall << ',' << Dg << ',' << DN
                      << ',' << kdis << ',' << kelec << ',' << gas_peak << ',' << peak_step
                      << ',' << gas_above << ',' << negative_c << ',' << negative_pt
                      << ',' << negative_total << ',' << pm_faces << ',' << pm_defect
                      << ',' << pm_first << ',' << pm_first_gout << ',' << pm_first_wall
                      << ',' << pm_first_q << ',' << pm_first_cell << ',' << second_out
                      << ',' << peak_residual << ',' << influx << ',' << net_pt
                      << ',' << pm_sample_gout << ',' << pm_sample_wall << ',' << pm_sample_q
                      << ',' << pm_gaspair << ',' << pm_forward << ',' << pm_target << ',' << pm_minimum << '\n';
            }
        }
"""


def instrument(src):
    code = previous.instrument(src)  # Enforces the reviewed source hash.
    reaction = b"r[i][j][k][l] = 2.0 * gpost[i][j][k][op[l]] - Cw / 4.0;"
    main = b"int main(int argc,char**argv)"
    init = b"    MPI_Init(&argc, &argv);"
    for anchor, replacement in [
        (main, GLOBALS + main), (init, OPTIONS + init),
        (previous.PAIR, previous.PAIR + GAS_PAIR),
        (previous.OPEN, OPEN), (previous.BEFORE, b"        pm_n=n; pm_faces=0;\n"),
        (previous.AFTER, AFTER),
        (b"Dg=DG_VALUE;", b"Dg=DG_VALUE/pm_factor;"),
        (b"DN=DN_VALUE;", b"DN=DN_VALUE/pm_factor;"),
        (b"kdis=KDIS_VALUE;", b"kdis=KDIS_VALUE/pm_factor;"),
        (b"double Cw = (2.0 * DN * Cf) / (2.0 * DN + kelec);", WALL),
        (reaction, reaction + PROBE),
    ]:
        local.require(code.count(anchor) == 1, "预定四相对照插桩位置不唯一")
        code = code.replace(anchor, replacement)
    return code


def command(args, folder, deadline):
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join([str(local.CXX.parent), str(local.MPI.parent), env.get("PATH", "")])
    remaining = deadline - time.monotonic()
    local.require(remaining > 0, "对照超时")
    proc = subprocess.run(args, cwd=folder, env=env, timeout=min(35, remaining), capture_output=True,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if proc.returncode:
        print(proc.stderr.decode(errors="replace")[-800:])
        raise ValueError(f"{args[0].name} 退出码 {proc.returncode}")


def build(folder, deadline):
    (folder / "kernel.cpp").write_bytes(instrument(previous.SOURCE.read_bytes()))
    exe = folder / "kernel.exe"
    flags = ["-O2", "kernel.cpp", "-o", exe, "-I", local.SDK / "Include", "-L", local.SDK / "Lib/x64",
             "-lmsmpi", "-lmsmpifec", "-m64", "-DTX=8", "-DTY=12", "-DTZ=1",
             "-DPX=1", "-DPY=1", "-DPZ=1", "-DTEM_LENGTH_Y_LB=8.0",
             "-DDA_IONOMER_VALUE=1.0", '-DINPUT_DIR="./input"', "-DCASE_DIR_NAME=pm_mass_followup",
             f"-DMAX_STEPS=({previous.END+1}*pm_factor-1)", "-DOUTPUT_INTERVAL=MAX_STEPS", "-DPM_PAIR=1"]
    command([local.CXX, *flags], folder, deadline)
    return exe


def read_trace(path, factor, link, pore, pair):
    with path.open(encoding="ascii", newline="") as f:
        rows = [{k: float(v) if "." in v or "e" in v else int(v) for k, v in r.items()}
                for r in csv.DictReader(f)]
    spec = scaling(factor)
    steps = spec.pop("steps")
    expected = [*range(16), *range(100*factor-1, steps, 100*factor), steps-1]
    local.require([r["step"] for r in rows] == expected, "对照帧缺失")
    local.require(all(math.isfinite(v) for row in rows for v in row.values()), "对照出现非有限值")
    d = rows[-1]
    local.require(d["substeps"] == factor and d["link"] == link and d["gas_pair"] == pair
                  and all(d[k] == v for k, v in spec.items()), "时间换算或边界选项不符")
    local.require(all(r["faces"] == (0 if pore else 3) for r in rows), "反应面数不符")
    local.require(math.isclose(d["second_out"], predict_outgoing(factor, pair), abs_tol=1e-14)
                  and math.isclose(d["forward"], predict_forward(factor, pair), abs_tol=1e-14)
                  and math.isclose(d["target"], d["forward"], abs_tol=1e-14),
                  "气相第二次碰撞或迁移与解析值不一致")
    if d["negative_pt"]:
        check_negative(d)
    if link:
        cw, q = link_robin(d["sample_gout"], d["kelec"])
        local.require(math.isclose(cw, d["sample_wall"], abs_tol=1e-15)
                      and math.isclose(q, d["sample_q"], abs_tol=1e-15), "末帧 Robin 链路不一致")
    d["steps"] = steps
    d["final_imbalance"] = imbalance(d["influx"], d["net_pt"]) if not pore else None
    d["pt_per_nominal_step"] = d["net_pt"] * factor
    d["influx_per_nominal_step"] = d["influx"] * factor
    return d


def execute(out, result, deadline):
    with tempfile.TemporaryDirectory(dir=out, prefix="work-") as tmp:
        exe = build(Path(tmp), deadline)
        for name, factor, link, pore, pair in CASES:
            folder = Path(tmp) / name
            (folder / "input").mkdir(parents=True)
            geometry = previous.geometry()
            labels = [0] * len(geometry) if pore else geometry
            (folder / "input/data0000.dat").write_text("\n".join(map(str, labels)) + "\n", encoding="ascii")
            command([local.MPI, "-n", "1", exe, str(factor), str(int(link)), str(int(pair))], folder, deadline)
            trace = out / f"{name}.csv"
            trace.write_bytes((folder / "trace.csv").read_bytes())
            d = read_trace(trace, factor, link, pore, pair)
            if pore:
                profile = out / f"{name}-profile.csv"
                profile.write_bytes((folder / "profile.csv").read_bytes())
                with profile.open(encoding="ascii", newline="") as handle:
                    pairs = [(float(y), float(c)) for y, c in csv.reader(handle)]
                local.require([y for y, _ in pairs] == [j+0.5 for j in range(12)]
                              and all(math.isfinite(c) for _, c in pairs), "纯气相剖面有误")
                d["slab_max_error_t4"] = max(abs(c-slab_value(y, 4)) for y, c in pairs)
            result["cases"][name] = d
            label = "纯气相" if pore else ("链路 Robin" if link else "原壁面")
            if pair:
                label += " + 气相偶矩"
            gap = d["final_imbalance"]
            result["table"]["rows"].append([
                label, factor, d["steps"], f'{d["gas_peak"]:.8g}', d["gas_above"], d["negative_c"],
                "—" if pore else d["negative_pt"], "—" if gap is None else f"{gap:.2%}",
                f'{d["peak_residual"]:.2e}',
            ])


def analyze(result):
    a, b, c, d, finer, paired, gas, gas20 = (result["cases"][name] for name, *_ in CASES)
    local.require(a["gas_above"] == 90 and a["negative_pt"] == 2712 and a["negative_total"] == 2108,
                  "与上次离聚物偶矩调整组不一致")
    result["detail"] = (f"只改铂面重构，负通量帧由 {a['negative_pt']} 变为 {b['negative_pt']}，"
                        f"两组气相峰值均约 {a['gas_peak']:.6g}。"
                        f"固定原壁面，步长缩至 1/20 后，气相超调 {c['gas_above']} 帧，"
                        f"铂面负通量仍有 {c['negative_pt']} 帧。尚未稳态。")
    result["findings"] = [
        f"第 {a['first_step']} 步首次出现铂面负通量，传出分布 {a['first_gout']:.5g}，"
        f"壁面浓度 {a['first_wall']:.5g}。该面反应通量为 {a['first_q']:.5g}，"
        f"而 kCw 为 {a['kelec']*a['first_wall']:.5g}。"
        f"原步长下改用链路 Robin 后，最大 |q − kCw| 从 {a['peak_defect']:.3g} 降至 {b['peak_defect']:.3g}。",
        f"纯气相第 2 次碰撞的外向分布由 {gas['second_out']:.6g} 变为 {gas20['second_out']:.6g}，"
        f"气相峰值从 {gas['gas_peak']:.8g} 变为 {gas20['gas_peak']:.8g}。"
        f"名义时刻 4 与平板解析解的最大偏差为 {gas['slab_max_error_t4']:.4g} 和 {gas20['slab_max_error_t4']:.4g}。",
        f"时间步缩至 1/20 后，原壁面与链路 Robin 分别出现 {c['negative_pt']} 和 "
        f"{d['negative_pt']} 帧负反应通量。每个子步都检查浓度和通量，跨步长请结合总帧数比较。",
        f"1/40 步长下气相第 2 次碰撞向内传播 {finer['forward']:.6g}，"
        f"相邻点浓度 {finer['target']:.6g}。只改气相偶矩松弛率后，相邻点为 {paired['target']:.6g}，"
        f"负浓度帧 {finer['negative_c']} → {paired['negative_c']}，"
        f"铂面负通量帧 {finer['negative_pt']} → {paired['negative_pt']}。",
        f"链路 Robin 在 1/20 与 1/40 步长下的末帧总反应通量折回原时间单位后依次为 "
        f"{d['pt_per_nominal_step']:.5g} 与 {finer['pt_per_nominal_step']:.5g}。"
        f"末帧输入与反应相差 {d['final_imbalance']:.2%} 与 {finer['final_imbalance']:.2%}。",
    ]
    result["warnings"] = ["仅完成局部诊断。瞬态收支包含储量变化，不能据此认定稳态、时间收敛或材料性能。"]
    for name, *_ in CASES:
        metrics = result["cases"][name]
        if metrics["negative_c"]:
            result["warnings"].append(f"每步分 {metrics['substeps']} 个子步的 {name} 组出现 "
                                      f"{metrics['negative_c']} 帧负浓度，最低 {metrics['minimum']:.6g}。")
    result["next"] = ("保留原验证告警。用一维反应扩散解析解单独检查铂面位置及通量误差，"
                      "再对两相界面、时间步、网格和稳态收支分别复核。仅对照副本使用候选修正。")
    result["ok"] = True


def main():
    run_id = uuid.uuid4().hex
    out = ROOT / run_id
    out.mkdir(parents=True)
    result = {"ok": False, "run_id": run_id, "source_sha256": previous.HASH,
              "utc": datetime.now(timezone.utc).isoformat(), "cases": {},
              "detail": "", "findings": [], "next": "核对四相源码、MS-MPI、编译环境与诊断帧。",
              "table": {"headers": ["算例", "子步数", "总帧数", "气相峰值", "气相超调帧", "负浓度帧",
                                    "铂面负通量帧", "末帧输入差额", "最大收支残差"], "rows": []}}
    try:
        execute(out, result, time.monotonic() + 125)
        analyze(result)
    except (OSError, ValueError, TypeError, KeyError, IndexError, subprocess.SubprocessError) as exc:
        result["detail"] = f"未完成传质分离对照。{exc}"
    raw = json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2)
    (out / "summary.json").write_text(raw, encoding="utf-8")
    pending = out / "latest.json"
    pending.write_text(raw, encoding="utf-8")
    pending.replace(ROOT / "summary.json")
    print(result["detail"])
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
