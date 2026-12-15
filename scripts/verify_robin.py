"""Check the local D3Q7 ionomer-Pt law against a separate continuum slab solution."""
import csv
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import io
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


ROOT = Path(__file__).resolve().parents[1] / ".runtime" / "robin-slab"
TEMPLATE = Path(__file__).with_name("robin_slab.cpp")
TIMES = (0.125, 0.5, 6.0)
require = previous.local.require
CXX = previous.local.CXX
CASES = [
    # name, layers, lattice diffusivity, Da, paired even modes, link Robin
    ("original", 8, 0.0005, 1, False, False),
    ("wall_only", 8, 0.0005, 1, False, True),
    ("even_only", 8, 0.0005, 1, True, False),
    ("link", 8, 0.0005, 1, True, True),
    ("old16", 16, 0.0005, 1, True, False),
    ("link16", 16, 0.0005, 1, True, True),
    ("old32", 32, 0.0005, 1, True, False),
    ("link32", 32, 0.0005, 1, True, True),
    ("old_coarse", 8, 0.001, 1, True, False),
    ("link_coarse", 8, 0.001, 1, True, True),
    ("old_fine", 8, 0.00025, 1, True, False),
    ("link_fine", 8, 0.00025, 1, True, True),
    ("old_da4", 8, 0.0005, 4, True, False),
    ("link_da4", 8, 0.0005, 4, True, True),
    ("old16_da4", 16, 0.0005, 4, True, False),
    ("link16_da4", 16, 0.0005, 4, True, True),
    ("old32_da4", 32, 0.0005, 4, True, False),
    ("link32_da4", 32, 0.0005, 4, True, True),
]


def scale(n, d, da):
    steps = [round(t*n*n/d) for t in TIMES]
    require(all(math.isclose(step*d/n**2, t, rel_tol=1e-14) for step, t in zip(steps, TIMES)),
            "观察时刻不能由整数步长表示")
    return {"steps": steps, "k": da*d/n}


def steady(x, da):
    return 1 - x*da/(1+da)


@lru_cache(maxsize=4)
def roots(da):
    """Mixed Dirichlet-Robin eigenvalues. Bisect a continuous residual, avoiding tan poles."""
    eigenvalues = []
    for m in range(16):
        lo, hi = (m+0.5)*math.pi, (m+1)*math.pi
        for _ in range(60):
            mu = (lo+hi)/2
            if (-1)**m * (mu*math.cos(mu) + da*math.sin(mu)) > 0:
                lo = mu
            else:
                hi = mu
        eigenvalues.append((lo+hi)/2)
    return tuple(eigenvalues)


def transient(x, t, da):
    correction = math.fsum(
        math.sin(mu*x)*math.exp(-mu*mu*t) / (mu*(0.5-math.sin(2*mu)/(4*mu)))
        for mu in roots(da)
    )
    return steady(x, da)-correction


def steady_check(d):
    return (all(abs(d[k]) <= 1e-6 for k in ("profile_error", "wall_relative", "flux_relative",
                                           "final_gap", "rate"))
            and d["peak_residual"] <= 1e-11)


def nonnegative_check(d):
    return all(d[k] == 0 for k in ("negative_c", "negative_q", "negative_wall", "overshoot"))


def kernel(raw):
    """Extract only the reviewed algebra. Reduction is exact under transverse invariance."""
    require(hashlib.sha256(raw).hexdigest() == previous.HASH, "四相源码 SHA-256 不符")
    src = raw.decode("utf-8", errors="replace").replace("\r\n", "\n")

    def section(first, last):
        require(src.count(first) == 1, f"原程序缺少唯一的 {first}")
        start = src.index(first)
        return src[start:src.index(last, start)+len(last)]

    eq = section("double mgeq(int l,double C,double ux,double uy,double uz)\n{", "\n}")
    collision = section("mg[0]=g[i][j][k][0]+", "gpost[i][j][k][6]=")
    collision += section("gpost[i][j][k][6]=", ";").split("=", 1)[1]
    for array, local in (("gpost", "post"), ("sg", "s"), ("g", "pop"), ("C", "C"),
                         ("ux", "0.0"), ("uy", "0.0"), ("uz", "0.0")):
        collision = collision.replace(array+"[i][j][k]", local)
    inlet = section("g[i][j][k][3] = -gpost[i][j][k][4]", ";")
    inlet = inlet.replace("g[i][j][k]", "f[0]").replace("gpost[i][j][k]", "post[0]")
    wall = section("double Cf = max(C[i][j][k]", " + kelec);")
    wall = wall.replace("C[i][j][k]", "C").replace("double Cw =", "Cw =")
    reaction = section("r[i][j][k][l] = 2.0 * gpost", "+ Cw / 4.0;")
    reaction = (reaction.replace("gpost[i][j][k][op[l]]", "outgoing")
                .replace("r[i][j][k][l]", "q").replace("g[i][j][k][l]", "f[N-1][4]"))
    template = TEMPLATE.read_text(encoding="utf-8")
    for key, body in (("EQUILIBRIUM", eq), ("COLLISION", collision), ("INLET", inlet),
                      ("OLD_WALL", wall), ("REACTION", reaction)):
        mark = "/*EXTRACT_" + key + "*/"
        require(template.count(mark) == 1, "平板模板插入位置不唯一")
        template = template.replace(mark, body)
    require("[i][j][k]" not in template and "/*EXTRACT_" not in template, "平板缩减未完成")
    return template


def command(args, folder, deadline):
    env = dict(os.environ)
    env["PATH"] = str(CXX.parent) + os.pathsep + env.get("PATH", "")
    remaining = deadline - time.monotonic()
    require(remaining > 0, "平板验证超时")
    proc = subprocess.run(args, cwd=folder, env=env, timeout=min(30, remaining),
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), capture_output=True)
    if proc.returncode:
        print(proc.stderr.decode(errors="replace")[-800:])
        raise ValueError(f"{args[0].name} 退出码 {proc.returncode}")
    return proc.stdout


def profile_metrics(row, n, d, da, final):
    # Concentration is stored after streaming; the link flux belongs to the update interval.
    t = row["step"]*d/n**2
    mid = (row["step"]-0.5)*d/n**2
    xs = [(j+0.5)/n for j in range(n)]
    exact = [steady(x, da) if final else transient(x, t, da) for x in xs]
    wall_target = steady(1, da) if final else transient(1, mid, da)
    flux_target = da*wall_target
    profile = [row[f"c{j}"] for j in range(n)]
    flux = row["q"]*n/d
    return {"time": t, "flux_time": mid, "step": row["step"], "profile": profile, "reference": exact,
            "profile_error": max(abs(c-e) for c, e in zip(profile, exact)),
            "wall": row["wall"], "wall_reference": wall_target, "flux": flux,
            "flux_reference": flux_target, "wall_relative": abs(row["wall"]/wall_target-1),
            "flux_relative": abs(flux/flux_target-1), "inlet": row["inlet"]*n/d,
            "robin_error": abs(flux-da*row["wall"])}


def summarize(raw, n, d, da, paired, link):
    rows = [{k: float(v) if "." in v or "e" in v else int(v) for k, v in row.items()}
            for row in csv.DictReader(io.StringIO(raw.decode("ascii")))]
    spec = scale(n, d, da)
    require([row["step"] for row in rows] == [1, 2, *spec["steps"]], "平板观察时刻有缺失")
    require(all(math.isfinite(v) for row in rows for v in row.values()), "平板出现非有限值")
    end = rows[-1]
    odd = 1/(4*d+0.5)
    even = 2-odd if paired else 1.0
    require(end["k"] == spec["k"] and end["odd"] == odd and end["even"] == even, "格子参数不一致")
    expected = 0.25*((1-even)/2 + even/8 + (1-odd)/2)
    require(rows[0]["c0"] == 0.25 and math.isclose(rows[1]["c1"], expected, abs_tol=1e-14),
            "第二次碰撞和迁移与单向入射解析值不一致")
    points = [profile_metrics(row, n, d, da, row is end) for row in rows[2:]]
    metrics = {k: end[k] for k in ("k", "odd", "even", "peak_residual", "rate", "minimum", "maximum",
                                   "negative_c", "negative_q", "negative_wall", "overshoot",
                                   "first_negative_c", "first_negative_q")}
    metrics.update(points[-1])
    metrics.update(N=n, D=d, Da=da, paired=paired, link=link, first_target=rows[1]["c1"],
                   early=points[0], middle=points[1], min_flux=end["min_q"]*n/d,
                   peak_robin_error=end["peak_defect"]*n/d)
    metrics["final_gap"] = abs(metrics["inlet"]-metrics["flux"])/metrics["flux_reference"]
    metrics["steady_ok"] = steady_check(metrics)
    metrics["range_ok"] = nonnegative_check(metrics)
    return metrics


def execute(out, result, deadline):
    code = kernel(previous.SOURCE.read_bytes()).encode("utf-8")
    result["kernel_sha256"] = hashlib.sha256(code).hexdigest()
    with tempfile.TemporaryDirectory(dir=out, prefix="work-") as tmp:
        folder = Path(tmp)
        cpp = folder / "slab.cpp"
        exe = folder / "slab.exe"
        cpp.write_bytes(code)
        command([CXX, "-std=c++17", "-O3", "-fno-fast-math", "-ffp-contract=off", cpp, "-o", exe],
                folder, deadline)
        for name, n, d, da, paired, link in CASES:
            params = [n, d, da, int(paired), int(link), *scale(n, d, da)["steps"]]
            raw = command([exe, *map(str, params)], folder, deadline)
            (out / f"{name}.csv").write_bytes(raw)
            result["cases"][name] = summarize(raw, n, d, da, paired, link)


def analyze(result):
    cases = result["cases"]
    original, old, link = cases["original"], cases["even_only"], cases["link"]
    for name, label in (("original", "原算法"), ("wall_only", "只改壁面"), ("even_only", "只改偶矩"),
                        ("link", "两项调整"), ("link16", "两项调整"), ("link32", "两项调整")):
        m = cases[name]
        result["table"]["rows"].append([label, m["N"], m["negative_c"], m["negative_q"],
                                         f'{m["early"]["flux_relative"]:.2%}', f'{m["flux_relative"]:.1e}'])
    steady_count = sum(m["steady_ok"] for m in cases.values())
    out_of_range = sum(not m["range_ok"] for m in cases.values())
    strong_old = cases["old_da4"]
    strong_link = cases["link_da4"]
    grid_results = {}
    for da, suffix in ((1, ""), (4, "_da4")):
        seq = [cases[name+suffix] for name in ("link", "link16", "link32")]
        errors = [item["early"]["flux_relative"] for item in seq]
        grid_results[str(da)] = {
            "N": [item["N"] for item in seq], "flux_errors": errors,
            "observed_order": [math.log2(x/y) if x and y else None for x, y in zip(errors, errors[1:])],
        }
    result["refinement"] = grid_results
    result["detail"] = (f"一维平板 {steady_count}/{len(cases)} 组满足稳态判据，{out_of_range} 组曾越界。"
                        f"8 层原算法有 {original['negative_c']} 帧负浓度、{original['negative_q']} 帧负通量。"
                        f"两项调整后分别为 {link['negative_c']} 和 {link['negative_q']} 帧。")
    result["findings"] = [
        f"8 层、Da = 1 时，解析壁浓度和无量纲总通量均为 0.5。"
        f"配对偶矩与链路 Robin 联用，末帧分别为 {link['wall']:.9g} 和 {link['flux']:.9g}，"
        f"剖面最大偏差 {link['profile_error']:.2e}，输入与反应之差占解析通量 {link['final_gap']:.2e}。",
        f"固定配对偶矩，原壁面与链路 Robin 在傅里叶数 0.125 的通量相对误差为 "
        f"{old['early']['flux_relative']:.3%} 与 {link['early']['flux_relative']:.3%}。"
        f"最大无量纲反应条件残差为 {old['peak_robin_error']:.3g} 与 {link['peak_robin_error']:.3g}。",
        "两项调整后，8、16、32 层的早期剖面最大偏差依次为 "
        + "、".join(f"{cases[k]['early']['profile_error']:.4g}" for k in ("link", "link16", "link32")) + "。",
        "固定 8 层，两项调整后把时间步依次减半，早期通量相对误差为 "
        + "、".join(f"{cases[k]['early']['flux_relative']:.4%}" for k in ("link_coarse", "link", "link_fine"))
        + "。单独缩短时间步，误差变化很小。",
        "Da = 4 时，两项调整后 8、16、32 层的早期通量相对误差依次为 "
        + "、".join(f"{v:.3%}" for v in grid_results["4"]["flux_errors"]) + "。",
    ]
    result["warnings"] = [
        "本次是单相平板对照，仅验证降维后的一维传质公式。原四相算例的未稳态告警继续保留。",
        f"{out_of_range} 组出现过负浓度、负通量、负壁浓度或浓度超调。",
    ]
    if strong_old["early"]["flux_relative"] < strong_link["early"]["flux_relative"]:
        result["warnings"].append(
            f"Da = 4 的 8 层平板中，配对偶矩下原壁面早期通量误差为 "
            f"{strong_old['early']['flux_relative']:.3%}，改用链路 Robin 后为 "
            f"{strong_link['early']['flux_relative']:.3%}。应同时检查负通量与网格敏感性。")
    if steady_count < len(cases):
        result["warnings"].append("未满足稳态判据的组为 " + "、".join(k for k, v in cases.items() if not v["steady_ok"]) + "。")
    result["next"] = "在恒定溶解阻力和亨利系数下独立验证气相与离聚物的界面跳跃，再复查四相稳态与网格收敛。"
    result["ok"] = True


def main():
    run_id = uuid.uuid4().hex
    out = ROOT / run_id
    out.mkdir(parents=True)
    result = {"ok": False, "run_id": run_id, "utc": datetime.now(timezone.utc).isoformat(),
              "source_sha256": previous.HASH, "cases": {}, "warnings": [], "findings": [],
              "detail": "", "next": "核对源文件指纹、MinGW 和平板输出。",
              "table": {"headers": ["平板", "层数", "负浓度帧", "负通量帧", "早期通量误差", "末帧通量误差"], "rows": []}}
    start = time.monotonic()
    try:
        execute(out, result, start+85)
        analyze(result)
    except (OSError, ValueError, TypeError, KeyError, IndexError, subprocess.SubprocessError) as exc:
        result["detail"] = f"一维平板验证未完成。{exc}"
    result["seconds"] = round(time.monotonic()-start, 2)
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
