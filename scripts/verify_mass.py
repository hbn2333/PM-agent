"""Run three pinned, local mass-transfer kernels on synthetic geometries only."""
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid


ROOT = Path(__file__).resolve().parents[1] / ".runtime" / "mass"
CXX = Path(r"D:\mingw64\bin\g++.exe")
MPI = Path(r"C:\Program Files (x86)\MSMPI\Bin\mpiexec.exe")
SDK = Path(r"C:\Program Files (x86)\Microsoft SDKs\MPI")
SOURCES = {
    Path(r"E:\code\pemfc_mass_diffusion\Final\src\LBM_csr.cpp"):
        "a885708f04166dbf68029161dff0c546ddd1317183cd5863701df721a6db77a1",
    Path(r"E:\code\research2\deliverables\hsc7_dry_fullslice_lbm_20261112\src\oxygen_lbm.cpp"):
        "c16078b363e9889957bb7fece467da4b3dbe09ce53659265b19cbdf27fdd5907",
    Path(r"E:\code\research2\results\hsc7_saturation_sensitivity_20261110\strong_lbm\oxygen_lbm.cpp"):
        "838fdb002ef7280e32c5465bb1ea5e6e65f3a1377d4967d7e2273e81b1654362",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_trt(m, rate):
    """Reference and tolerances follow the original dry package's test_physics.py."""
    k0 = 40.2946193852 * 1e-13 / 4e-10
    reference = 3 / (2 / 2.5 + 3 / (0.0005 / 43) + 43 / (rate * k0))
    error = abs(m["pt_net"] / reference - 1)
    require(m["converged"] and m["physical_checks_passed"], "TRT 未通过收敛与物理检查")
    require(error < 3e-6, "TRT 解析通量偏差过大")
    require(m["mass_balance_relative"] < 1e-7 and m["work_balance_relative"] < 1e-7,
            "TRT 质量或功平衡不满足要求")
    require(m["negative_Pt_faces"] == m["negative_cells"] == 0, "TRT 末帧有负值")
    parts = ("K_gas_phase_s", "K_ionomer_phase_s", "K_external_reaction_s")
    total = m["K_total_s"]
    require(abs(total - sum(m[k] for k in parts)) < 1e-6 * total, "TRT 氧输运阻力加和不闭合")
    require(m["K_internal_transport_s"] is None and m["K_internal_reaction_s"] is None
            and m["J_internal_A_m3"] == 0, "TRT 内部支路应关闭")
    fields = (*parts, "step", "K_total_s", "pt_net", "mass_balance_relative",
              "work_balance_relative", "K_internal_transport_s", "K_internal_reaction_s",
              "J_internal_A_m3", "negative_Pt_faces", "negative_cells")
    return {"rate": rate, "reference_flux": reference, "relative_error": error,
            **{field: m[field] for field in fields}}


def validate_mpi(folder, labels):
    report = {}
    for step in (0, 10, 5000, 10000):
        frame = folder / f"LBM_{step}/Proc0.dat"
        rows = [line.split() for line in frame.read_text(encoding="ascii").splitlines()]
        require(len(rows) == 96 and all(len(row) == 2 for row in rows), "MPI 输出应含 96 个双列数据点")
        require([int(row[1]) for row in rows] == labels, "MPI 输入输出相标不一致")
        values = [float(row[0]) for row in rows]
        require(all(math.isfinite(v) for v in values), "MPI 浓度场含非有限值")
        report[step] = {"min": min(values), "max": max(values),
                        "negative_count": sum(v < 0 for v in values)}
    require(min(values) >= -1e-8 and max(values) <= 1.00001, "MPI 末帧浓度越界")
    if not any(labels):
        require(all(abs(v - 1) < 1e-6 for v in values), "等浓度边界下全孔末帧未恢复均匀场")
    return report


def validate_film(m, water_rows, rate):
    """Check fixed water layers, never infer water coverage from humidity."""
    transport = 2 / 2.5 + 3 * 43 / 0.0005 + water_rows / (0.02 * 0.00125)
    reference = 1 / (transport + 43 / (40.2946193852 * rate * 1e-13 / 4e-10))
    q = m["pt_net"]
    error = abs(q / reference - 1)
    require(m["converged"] and m["finite"] and m["negative_cells"] == 0,
            "水膜算例未收敛或含负值")
    require(error < 1e-6 and m["mass_balance_relative"] <= 1e-8
            and m["work_balance_relative"] <= 1e-8, "水膜通量或平衡误差超限")
    total = m["ny"] * 1e-13 / q
    parts = {f"K_{key}_s": m["ny"] * 1e-13 * m[f"work_{key}"] / q**2
             for key in ("gas", "ionomer", "water", "pt")}
    require(abs(sum(parts.values()) / total - 1) <= 2e-8, "水膜案例阻力加和不闭合")
    return {"water_rows": water_rows, "rate": rate, "pt_net": q, "reference_flux": reference,
            "relative_error": error, "K_total_s": total, "step": m["step"], **parts}


def execute(work, *args):
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join([str(CXX.parent), str(MPI.parent), env.get("PATH", "")])
    run = subprocess.run(args, cwd=work, env=env, capture_output=True, timeout=25,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if run.returncode:
        print(run.stderr.decode(errors="replace")[-900:])
        raise ValueError(f"{Path(args[0]).name} 退出码 {run.returncode}")


def verify_dry(work):
    exe = work / "dry.exe"
    execute(work, CXX, "-std=c++17", "-O2", "oxygen_lbm.cpp", "-o", exe)
    slab = work / "slab.dat"
    slab.write_text("3 6\n" + "0 0 0\n" * 2 + "1 1 1\n" * 3 + "3 3 3\n", encoding="ascii")
    results = []
    for rate in ("0.001", "1"):
        out = work / f"dry_{rate}"
        out.mkdir()
        execute(work, exe, slab, out, rate, "500000", "1000", "1e-7", "1", "0", "1000", "trt")
        metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
        results.append(validate_trt(metrics, float(rate)))
    return results


def verify_film(work):
    exe = work / "film.exe"
    execute(work, CXX, "-std=c++17", "-O2", "film.cpp", "-o", exe)
    results = []
    for water_rows in (0, 2):
        slab = work / f"film_{water_rows}.dat"
        slab.write_text(f"1 {6 + water_rows}\n0 0 " + "4 " * water_rows + "1 1 1 3\n",
                        encoding="ascii")
        for rate in ("0.01", "1"):
            out = work / f"film_{water_rows}_{rate}.json"
            execute(work, exe, slab, out, "400000", "1000", "-", "1e-8", rate)
            results.append(validate_film(json.loads(out.read_text(encoding="utf-8")),
                                         water_rows, float(rate)))
    return results


def verify_mpi(work):
    exe = work / "mass.exe"
    # Include one early frame and two late frames without a long production run.
    # The solver accepts a fixed output interval, so the short run uses its own build.
    flags = ["-O2", "LBM_csr.cpp", "-o", exe, "-I", SDK / "Include", "-L", SDK / "Lib/x64",
             "-lmsmpi", "-lmsmpifec", "-m64", "-DTX=8", "-DTY=12", "-DTZ=1",
             "-DPX=1", "-DPY=1", "-DPZ=1", "-DTEM_LENGTH_Y_LB=8.0",
             "-DDA_IONOMER_VALUE=1.0", '-DINPUT_DIR="./input"', "-DCASE_DIR_NAME=pm_mass_check"]
    cases = {}
    for name in ("pore", "four_phase"):
        folder = work / name
        (folder / "input").mkdir(parents=True)

        def label(i, j):
            if name == "pore":
                return 0
            if (i, j) == (4, 6):
                return 3
            if (i, j) == (5, 6):
                return 2
            return int(4 <= j <= 8)

        labels = [label(i, j) for j in range(1, 13) for i in range(1, 9)]
        halo = [str(label((i - 1) % 8 + 1, (j - 1) % 12 + 1))
                for i in range(10) for j in range(14) for _ in range(3)]
        (folder / "input/data0000.dat").write_text("\n".join(halo) + "\n", encoding="ascii")
        cases[name] = (folder, labels)
    for steps, interval in ((20, 10), (10000, 5000)):
        execute(work, CXX, *flags, f"-DMAX_STEPS={steps}", f"-DOUTPUT_INTERVAL={interval}")
        for folder, _ in cases.values():
            execute(folder, MPI, "-n", "1", exe)
    return {key: validate_mpi(folder / "output/pm_mass_check", labels)
            for key, (folder, labels) in cases.items()}


def main():
    run = ROOT / uuid.uuid4().hex
    run.mkdir(parents=True)
    result = {"ok": False, "run_id": run.name, "run_utc": datetime.now(timezone.utc).isoformat(),
              "source_sha256": {}, "warnings": []}
    with tempfile.TemporaryDirectory(dir=run, prefix="check-") as tmp:
        work = Path(tmp)
        try:
            for src, expected in SOURCES.items():
                local_name = "film.cpp" if src.parent.name == "strong_lbm" else src.name
                role = {"film.cpp": "film", "oxygen_lbm.cpp": "trt", "LBM_csr.cpp": "mpi"}[local_name]
                data = src.read_bytes()
                result["source_sha256"][role] = hashlib.sha256(data).hexdigest()
                require(result["source_sha256"][role] == expected,
                        f"{src.name} 与审阅版本不符，请先复核源代码")
                (work / local_name).write_bytes(data)
            result["trt"] = verify_dry(work)
            result["film"] = verify_film(work)
            result["mpi"] = verify_mpi(work)
            error = max(v["relative_error"] for v in result["trt"])
            film_error = max(v["relative_error"] for v in result["film"])
            negatives = result["mpi"]["four_phase"][10]["negative_count"]
            if negatives:
                result["warnings"].append(
                    f"MPI 四相第 10 步有 {negatives} 个负浓度格点。末帧检查通过，瞬态结果仍需复核。")
            result.update(ok=True, detail=(
                f"TRT 两组、干湿对照四组的解析通量最大相对误差分别为 {error:.2e}、{film_error:.2e}，阻力加和通过。"
                f"MPI 两组 8×12×1 末帧通过，四相第 10 步有 {negatives} 个负值。仅限微型检查。"))
        except (OSError, ValueError, KeyError, IndexError, TypeError, subprocess.SubprocessError) as exc:
            result["detail"] = f"传质检查未通过。{exc}"
        raw = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
        (run / "summary.json").write_text(raw, encoding="utf-8")
        pending = work / "latest.tmp"
        pending.write_text(raw, encoding="utf-8")
        pending.replace(ROOT / "summary.json")
    print(result["detail"])
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
