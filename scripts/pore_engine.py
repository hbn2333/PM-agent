"""Local, single-phase D3Q19 solver. See docs/pore-engine.md for units."""
import csv
import hashlib
import json
import math
import numbers
import os
from pathlib import Path
import shutil
import subprocess
from threading import Lock
import time
from uuid import uuid4

import numpy as np


SOURCE = Path(__file__).with_name("pore_flow.cpp")
FLAGS = ("-O3", "-march=native", "-std=c++17", "-fopenmp")


def _save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False),
                    encoding="utf-8")


def _execute(command, directory, log, timeout):
    with (directory / log).open("wb") as stream:
        try:
            proc = subprocess.run(command, cwd=directory, stdin=subprocess.DEVNULL,
                                  stdout=stream, stderr=subprocess.STDOUT, timeout=timeout,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"运行超过 {timeout} 秒，日志见 {directory / log}") from exc
    if proc.returncode:
        raise RuntimeError(f"进程退出码 {proc.returncode}，日志见 {directory / log}")


def _validate(mask, axis, force, steps, interval):
    if (not isinstance(mask, np.ndarray) or mask.ndim != 3 or mask.dtype != np.uint8
            or min(mask.shape) < 1 or (max(mask.shape) > 48 and mask.shape != (64, 64, 64))
            or mask.max() > 1 or mask.min() != 0):
        raise ValueError("须提供 ZYX 三维 uint8 二值掩膜，每边 1..48 或完整 64³ 立方体，且至少有一个流体格")
    if not isinstance(axis, str) or axis not in ("x", "y", "z"):
        raise ValueError("axis 须为 x、y 或 z")
    if not isinstance(force, numbers.Real) or not 1e-12 <= abs(force) <= 1e-4:
        raise ValueError("格子加速度绝对值须在 1e-12..1e-4 之间")
    if (type(steps) is not int or type(interval) is not int
            or not 1 <= interval <= steps <= 20000 or steps > 1000*interval):
        raise ValueError("须满足整数 1 ≤ interval ≤ steps ≤ 20000，且至多 1000 个监测窗")


def _read_history(path, steps, interval):
    history = []
    with path.open(encoding="ascii", newline="") as stream:
        for index, row in enumerate(csv.DictReader(stream), start=1):
            step = int(row.pop("step"))
            frame = {name: float(value) for name, value in row.items()}
            if step != min(steps, index*interval) or not all(map(math.isfinite, frame.values())):
                raise RuntimeError("监测记录步号或数值异常")
            mean = frame["mean_velocity"]
            spread = max(abs(frame[key] - mean) for key in ("flux_min", "flux_max"))
            frame["flux_spread"] = spread/abs(mean) if abs(mean) > 1e-14 else None
            history.append({"step": step, **frame})
    stable = len(history) >= 2 and all(
        r["step"] % interval == 0 and r["drift"] < 1e-6 and abs(r["mean_velocity"]) > 1e-14
        for r in history[-2:])
    if not history or (history[-1]["step"] != steps and not stable):
        raise RuntimeError("缺少预期的末帧监测记录")
    return history, stable


class PoreEngine:
    """One build per engine, a fresh isolated process and state for each mask."""

    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self._lock = Lock()
        self._build = None

    def _compile(self):
        with self._lock:
            if self._build is None:
                compiler = shutil.which("g++")
                if not compiler:
                    raise RuntimeError("未找到支持 OpenMP 的 g++")
                directory = self.root / ("build-" + uuid4().hex)
                directory.mkdir()
                source = SOURCE.read_bytes()
                (directory / SOURCE.name).write_bytes(source)
                exe = directory / ("pore_flow.exe" if os.name == "nt" else "pore_flow")
                command = [compiler, *FLAGS, SOURCE.name, "-o", exe.name]
                _save(directory / "command.json", command)
                _execute(command, directory, "build.log", 30)
                self._build = (exe, hashlib.sha256(source).hexdigest(),
                               hashlib.sha256(exe.read_bytes()).hexdigest())
            return self._build

    def run(self, mask, axis, force, steps, interval) -> dict:
        """Returns sampled peak errors and speed, final superficial velocity and drift."""
        _validate(mask, axis, force, steps, interval)
        force = float(force)
        case = self.root / ("case-" + uuid4().hex)
        case.mkdir(parents=True)
        binary = mask.tobytes(order="C")
        nz, ny, nx = mask.shape
        config = {
            "shape_zyx": list(mask.shape), "solid": 1, "fluid": 0, "axis": axis,
            "force": force, "steps_requested": steps, "interval": interval,
            "nu": 0.2, "lambda_trt": 3/16, "porosity": binary.count(0)/len(binary),
            "mask_sha256": hashlib.sha256(binary).hexdigest(), "case_dir": case.name,
        }
        _save(case / "config.json", config)
        (case / "mask.raw").write_bytes(binary)
        (case / "case.txt").write_text(
            f"{nx} {ny} {nz} {'xyz'.index(axis)} {force:.17g} {steps} {interval}\n",
            encoding="ascii")
        try:
            exe, src_hash, exe_hash = self._compile()
            config.update(source_sha256=src_hash, build_dir=exe.parent.name, exe_sha256=exe_hash)
            _save(case / "config.json", config)
            if hashlib.sha256(exe.read_bytes()).hexdigest() != exe_hash:
                raise RuntimeError("已编译的求解程序发生变化")
            start = time.perf_counter()
            _execute([str(exe)], case, "solver.log", 240 if mask.shape == (64, 64, 64) else 60)
            elapsed = time.perf_counter() - start
            history, stable = _read_history(case / "monitor.csv", steps, interval)
            raw = case / "velocity.raw"
            field = np.fromfile(raw, dtype=np.float64).reshape(nz, ny, nx, 3)
            if not np.all(np.isfinite(field)):
                raise RuntimeError("末帧速度场含非有限值")
            np.save(case / "velocity.npy", field, allow_pickle=False)
            raw.unlink()
            last = history[-1]
            result = dict(config, ok=True, converged=stable, steps=last["step"],
                          solver_seconds=elapsed, history=history)
            for name in ("mean_velocity", "drift", "flux_min", "flux_max", "flux_spread"):
                result[name] = last[name]
            for name in ("density_error", "mass_error", "max_speed"):
                result[name] = max(frame[name] for frame in history)
            _save(case / "summary.json", result)
            return result
        except Exception as exc:
            _save(case / "summary.json", dict(config, ok=False, error=str(exc)))
            raise
