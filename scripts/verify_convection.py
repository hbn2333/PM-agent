"""Check fixed local copies of the single-process cavity solver, with and without buoyancy."""
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import uuid

SOURCE = Path(r"D:\code\LBM\convection_fangqiang.cpp")
SHA256 = "abd9582a91a72f2bbb0cdf5634accdea55954da69cc74012d3cd51d7bcd9659a"
COMPILER = Path(r"D:\mingw64\bin\g++.exe")
ROOT = Path(__file__).resolve().parents[1] / ".runtime" / "convection"


def prepare(data: bytes) -> str:
    """Only adapt the inspected version, whose native output writes to the historical archive."""
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError("方腔源文件已变化，需重新检查输出路径与边界处理。")
    src = data.decode("utf-8-sig").replace("\r\n", "\n")
    start = src.index("    ostringstream command;", src.rindex("void Output(int m)"))
    end = src.index("    for (int k = 0;", start)
    src = src[:start] + '    ofstream out("Proc.dat");\n    out << setprecision(17);\n' + src[end:]
    if "LBM-case" in src or "system(" in src:
        raise ValueError("副本中仍有原始输出路径或外部命令。")
    # The legacy code resets NaN to 1. Stop immediately instead of masking a failure.
    start = src.index("if(isnan(T[i][j][k])==true)")
    end = src.index("\n            }", start)
    src = src[:start] + "if (!std::isfinite(T[i][j][k])) std::exit(4);" + src[end:]
    edits = {
        "#define NY 256": "#define NY 18",
        "#define NZ 256": "#define NZ 18",
        "    Parameter();": "    Parameter();\n    if (argc == 2) gvy = 0.0;",
        "if(n%10000==0) Output(n);": "if(n==1000) Output(n);",
        "if(n>50000) break;": "if(n>=1000) break;",
        # Outer layers are read during periodic copies and bounce-back.
        "bounce[i][j]=new double[NZ];": "bounce[i][j]=new double[NZ]();",
        # Boundary() copies periodic side planes before wall reflection. Sync
        # the reflected populations again before pulling diagonal velocities.
        "        Boundary(n);": "        Boundary(n);\n        Topc(); Bottomc();",
        "fA[i][j][k][l] = feq(l, rho[i][j][k], ux[i][j][k], uy[i][j][k], uz[i][j][k]);":
            "fA[i][j][k][l] = fApost[i][j][k][l] = feq(l, rho[i][j][k], ux[i][j][k], uy[i][j][k], uz[i][j][k]);",
        "hpost[i][j][k]=new double[QG];": "hpost[i][j][k]=new double[QG]();",
    }
    for before, after in edits.items():
        if src.count(before) != 1:
            raise ValueError(f"副本变更无法唯一定位 {before}")
        src = src.replace(before, after)
    return src


def check(lines: list[str], buoyancy: bool) -> dict:
    """Check 16 × 16 thermal nodes, including the perimeter around a 14 × 14 fluid."""
    if len(lines) != 3 * 18 * 18:
        raise ValueError("方腔输出应有 972 行，含外围节点。")
    rows = [list(map(float, row.split())) for row in lines]
    if any(len(row) != 6 or not all(map(math.isfinite, row)) for row in rows):
        raise ValueError("每个节点应包含六个有限值。")
    peak, error, mass = 0.0, 0.0, 0.0
    hot, cold = [], []
    for z in range(1, 17):
        for y in range(1, 17):
            ux, uy, uz, temp, rho, wall = rows[3 * (18 * z + y) + 1]
            if wall != int(y in (1, 16) or z in (1, 16)):
                raise ValueError("方腔壁面标记不符。")
            if not (0 <= temp <= 1 and 0.99 < rho < 1.01):
                raise ValueError("无量纲温度或密度超出小算例的检查范围。")
            error = max(error, abs(temp - (1 - (z - 0.5) / 16)))
            if wall:
                if math.hypot(ux, uy, uz) > 1e-12:
                    raise ValueError("静止方腔壁面速度异常。")
                continue
            peak = max(peak, math.hypot(ux, uy, uz))
            mass += rho
            (hot if z <= 8 else cold).append(uy)
    mass_error = abs(mass / 196 - 1)
    if mass_error >= 1e-7:
        raise ValueError(f"方腔流体总质量相对变化过大，达到 {mass_error:.4g}。")
    hot_mean, cold_mean = sum(hot) / len(hot), sum(cold) / len(cold)
    if buoyancy:
        if not (1e-9 < peak < 1e-2 and hot_mean > 1e-9 and cold_mean < -1e-9):
            raise ValueError("开启浮力后未观察到预期的冷热两侧反向循环。")
        if not 1e-9 < error < 1e-3:
            raise ValueError("弱浮力算例的温度偏离线性解的幅度异常。")
    elif peak > 1e-12 or error >= 1e-6:
        raise ValueError(f"无浮力基准未通过，最大速度 {peak:.4g}，最大温差 {error:.4g}。")
    return dict(peak_speed=peak, max_diff_linear=error, relative_mass_change=mass_error,
                hot_mean_uy=hot_mean, cold_mean_uy=cold_mean)


def run(folder: Path, cmd: list[str], log: str):
    env = os.environ.copy()
    env["PATH"] = str(COMPILER.parent) + os.pathsep + env.get("PATH", "")
    with (folder / log).open("wb") as output:
        subprocess.run(cmd, cwd=folder, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                       env=env, check=True, timeout=30)


def main() -> int:
    folder = ROOT / uuid.uuid4().hex
    folder.mkdir(parents=True)
    result = dict(ok=False, detail="", run_id=folder.name)
    try:
        if sys.argv[1:]:
            raise ValueError("此检查只运行固定方腔算例，不接受输出路径或其他参数。")
        source = prepare(SOURCE.read_bytes())
        (folder / "cavity.cpp").write_text(source, encoding="utf-8")
        result["source_sha256"] = SHA256
        run(folder, [str(COMPILER), "-O2", "-std=c++17", "cavity.cpp", "-o", "cavity.exe"], "build.log")
        for mode in ("off", "on"):
            work = folder / mode
            work.mkdir()
            command = [str(folder / "cavity.exe")]
            if mode == "off":
                command.append("off")
            run(work, command, "solver.log")
            result[mode] = check((work / "Proc.dat").read_text(encoding="ascii").splitlines(), mode == "on")
        result.update(ok=True, detail=(
            f"方腔 16×16，编号 1000。关闭浮力时线性温度最大误差 {result['off']['max_diff_linear']:.3g}，"
            f"开启后冷热两侧反向流动，峰值速度 {result['on']['peak_speed']:.3g}（格子单位）。"))
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        result["detail"] = f"对流检查失败，{exc}"
    summary = json.dumps(result, ensure_ascii=False, allow_nan=False)
    (folder / "summary.json").write_text(summary, encoding="utf-8")
    pending = folder / "latest.tmp"
    pending.write_text(summary, encoding="utf-8")
    pending.replace(ROOT / "summary.json")
    sys.stdout.buffer.write((summary + "\n").encode("utf-8"))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
