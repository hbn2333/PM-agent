"""Rebuild a pinned local Poiseuille solver in isolation and test its profile."""

import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
from uuid import uuid4


SOURCE = Path(r"D:\code\LBM\Poiseuille_flow.cpp")
SHA256 = "109eda27e440e8d72c4de66d756f138f11e467b50798f36dcb837a4097c6293e"
COMPILER = Path(r"D:\mingw64\bin\g++.exe")
OUTPUT = Path(__file__).resolve().parents[1] / ".runtime" / "flow"
NX, HEIGHT = 10, 24


def check_profile(lines):
    """Check all nodes, including wall flags. Return fluid speeds and relative L2."""
    if len(lines) != NX * (HEIGHT + 2):
        raise ValueError("流场节点数异常")
    actual, expected = [], []
    for index, line in enumerate(lines):
        u, rho, solid = map(float, line.split())
        if not all(map(math.isfinite, (u, rho, solid))) or abs(rho - 1) > 1e-6:
            raise ValueError(f"节点 {index} 存在非有限值或密度偏差")
        j = index // NX
        wall = j in (0, HEIGHT + 1)
        if solid != int(wall) or (wall and u != 0):
            raise ValueError(f"节点 {index} 固壁标记或速度异常")
        if not wall:
            # Halfway bounce-back, nu=0.2, forcing=2.5e-5 (lattice units).
            y = j - 0.5
            expected.append(2.5e-5 * y * (HEIGHT - y) / (2 * 0.2))
            actual.append(u)
    relative = math.dist(actual, expected) / math.hypot(*expected)
    if relative >= 0.01:
        raise ValueError(f"速度剖面相对 L2 误差 {relative:.4%} 未低于 1%")
    return actual, relative


def prepare_source():
    raw = SOURCE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("本地流动求解器版本已改变，请先复核源码与输出路径")
    code = raw.decode("utf-8").replace("\r\n", "\n")
    # Boundary() updates the periodic halos before reflecting wall populations.
    # Sync them again after reflection so diagonal pulls at the periodic seam
    # see this step's reflected populations. Initialize all halo values.
    code = (code.replace("#define TX 200", f"#define TX {NX + 2}")
                .replace("#define TY 100", f"#define TY {HEIGHT + 4}")
                .replace("for(int n=0;;n++)", "for(int n=1;n<=6000;n++)")
                .replace("if(n>50000) break;", "")
                .replace("        Boundary(n);",
                         "        Boundary(n);\n        Inletc(); Outletc(); Topc(); Bottomc();")
                .replace("new double[TZ];", "new double[TZ]();")
                .replace("new double[Q];", "new double[Q]();"))
    start = code.index("    ostringstream command;", code.index("void Output(int m)\n"))
    end = code.index("    for (int k = 1;", start)
    code = (code[:start] + '    ofstream out("step" + to_string(m) + ".dat");\n'
            '    out << setprecision(17);\n' + code[end:])
    if "system(" in code or "D:" in code:
        raise ValueError("未能完全隔离原程序输出路径")
    return code


def verify(folder):
    (folder / "channel.cpp").write_text(prepare_source(), encoding="utf-8")
    commands = [
        ([COMPILER, "-std=c++17", "-O2", "channel.cpp", "-o", "channel.exe"], "build.log", 30),
        ([folder / "channel.exe"], "solver.log", 15),
    ]
    for command, logfile, timeout in commands:
        with (folder / logfile).open("wb") as log:
            run = subprocess.run(command, cwd=folder, stdout=log, stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL, timeout=timeout)
        if run.returncode:
            raise ValueError(f"运行失败，请检查 {folder.name}/{logfile}")
    previous, _ = check_profile((folder / "step5000.dat").read_text().splitlines())
    final, error = check_profile((folder / "step6000.dat").read_text().splitlines())
    drift = math.dist(final, previous) / math.hypot(*final)
    if drift >= 1e-5:
        raise ValueError(f"最后 1000 步相对变化 {drift:.3g} 未低于 1e-5")
    return {
        "ok": True, "source_sha256": SHA256, "relative_l2": error, "drift": drift,
        "detail": f"平行板单相流副本补做周期同步，10×24×1 个流体节点，6000 步。速度剖面相对 L2 误差 {error:.4%}，"
                  f"最后 1000 步相对变化 {drift:.3g}。仅验证通道流。",
    }


def main():
    folder = OUTPUT / uuid4().hex
    folder.mkdir(parents=True)
    try:
        result = verify(folder)
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        result = {"ok": False, "detail": str(exc)}
    result["run_id"] = folder.name
    message = json.dumps(result, ensure_ascii=False, allow_nan=False)
    (folder / "summary.json").write_text(message, encoding="utf-8")
    pending = folder / "latest.tmp"
    pending.write_text(message, encoding="utf-8")
    pending.replace(OUTPUT / "summary.json")
    sys.stdout.buffer.write((message + "\n").encode("utf-8"))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
