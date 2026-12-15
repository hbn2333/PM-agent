"""Run one pinned, dimensionally matched Poiseuille case in a caller-owned root."""
import csv
import hashlib
import math
from pathlib import Path
import subprocess
import threading
import time
from uuid import uuid4

if __package__:
    from . import debug_flow as flow
else:
    import debug_flow as flow


MODES = ("original", "sync")
WINDOWS = (2, 4, 6, 12)
COLUMNS = {
    "step": "累计格子时间步",
    "residual": "相邻等时窗轴向速度场变化的 L2 范数除以当前场范数，无量纲",
    "quantity": "全部流体节点的有符号轴向速度均值，格距/格子时间步",
    "balance_error": "1 减去当前流体总质量与初始总质量之比，无量纲",
    "minimum": "流体密度最小值，格子单位",
    "maximum": "流体密度最大值，格子单位",
}


def settings(height, mode, windows):
    if type(height) is not int or height not in flow.HEIGHTS:
        raise ValueError("通道高度仅允许整数 12、24 或 48")
    if type(mode) is not str or mode not in MODES:
        raise ValueError("模式仅允许 original 或 sync")
    if type(windows) is not int or windows not in WINDOWS:
        raise ValueError("采样窗数仅允许整数 2、4、6 或 12")
    cfg = flow.config(height)
    cfg.update(mode=mode, windows=windows, steps=windows * cfg["interval"],
               nz=1, target_re=1.08, columns=COLUMNS, source_sha256=flow.base.SHA256,
               units="格子单位。初始密度 1，初始速度 0，y 向半格反弹，x、z 周期。",
               limits={"density_error_max": 1e-6, "error_lt": 0.01, "drift_lt": 1e-5})
    return cfg


def solver_source(height):
    """Use the audited small-grid copy. Both runtime arguments are checked again in C++."""
    grid = flow.config(height)
    code = flow.variant(flow.base.prepare_source(), grid)
    loop = f"for(int n=1;n<={grid['steps']};n++)"
    flag = 'if(argc==2 && string(argv[1])=="sync")'
    if code.count(loop) != 1 or code.count(flag) != 1:
        raise ValueError("平行板副本接口已改变，请核对循环与同步开关")
    replacement = f"""if(argc != 3) return 64;
    const string mode(argv[1]), windows(argv[2]);
    if(mode != "original" && mode != "sync") return 64;
    if(windows != "2" && windows != "4" && windows != "6" && windows != "12") return 64;
    const int steps = stoi(windows) * {grid['interval']};
    for(int n=1;n<=steps;n++)"""
    return code.replace(loop, replacement).replace(flag, 'if(mode=="sync")')


def collect(folder, cfg):
    """Extract first-step loss separately from uniformly sampled physical observables."""
    history, monitor = [], []
    previous = None
    for step in [1, *range(cfg["interval"], cfg["steps"] + 1, cfg["interval"])]:
        lines = (folder / f"step{step}.dat").read_text(encoding="ascii").splitlines()
        sample = flow.measure(lines, cfg)
        velocity = sample.pop("velocity")
        sample["step"] = step
        history.append(sample)
        if step == 1:
            continue
        norm = math.hypot(*velocity)
        if not norm:
            raise ValueError(f"第 {step} 步为零速场，无法计算相对变化")
        # The first full interval starts with the prescribed quiescent field.
        drift = math.dist(velocity, previous) / norm if previous is not None else 1.0
        previous = velocity
        densities = [float(line.split()[1]) for line in lines[cfg["nx"]:-cfg["nx"]]]
        speed = math.fsum(velocity) / len(velocity)
        sample.update(drift=drift, mean_ux=speed)
        monitor.append((step, drift, speed, sample["mass_loss"], min(densities), max(densities)))
    with (folder / "monitor.csv").open("w", encoding="utf-8", newline="") as fp:
        writer = csv.writer(fp)
        writer.writerow(COLUMNS)
        writer.writerows(monitor)
    final = history[-1]
    limits = cfg["limits"]
    findings = []
    if final["density_error"] > limits["density_error_max"]:
        findings.append("局部密度偏差超过 1e-6，请检查首步质量变化、壁面和周期交界。")
    if final["error"] >= limits["error_lt"]:
        findings.append("轴向速度剖面相对解析解的 L2 误差未低于 1%。")
    if final["drift"] >= limits["drift_lt"]:
        findings.append("相邻末窗速度场相对变化未低于 1e-5，仍需核对时间收敛。")
    predicted = flow.predicted_loss(cfg) if cfg["mode"] == "original" else 0.0
    if abs(history[0]["mass_loss"] - predicted) > 1e-12:
        findings.append("首步质量变化与交界缺失分布的预测不符，请单独核对初值与边界。")
    return dict(first_loss=history[0]["mass_loss"], predicted_loss=predicted,
                **{k: final[k] for k in ("density_error", "error", "drift", "mass_loss")},
                accepted=flow.accept(final, final["drift"]), findings=findings, history=history)


class ChannelRunner:
    """Cache only binaries compiled by this instance, never reuse an old result."""

    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        if self.root.is_relative_to(flow.base.SOURCE.resolve().parent):
            raise ValueError("请使用原始求解器目录以外的实验目录")
        self._builds = {}
        self._lock = threading.Lock()

    def _build(self, height, code):
        fingerprint = hashlib.sha256(code.encode("utf-8")).hexdigest()
        with self._lock:
            if height not in self._builds:
                folder = self.root / f"build-h{height}-{uuid4().hex}"
                folder.mkdir()
                (folder / "channel.cpp").write_bytes(code.encode("utf-8"))
                flow.execute(folder, [flow.base.COMPILER, "-std=c++17", "-O2",
                                      "channel.cpp", "-o", "channel.exe"], "build.log", 30)
                binary = folder / "channel.exe"
                digest = hashlib.sha256(binary.read_bytes()).hexdigest()
                self._builds[height] = (binary, digest, fingerprint)
            binary, digest, original = self._builds[height]
            if original != fingerprint or hashlib.sha256(binary.read_bytes()).hexdigest() != digest:
                raise ValueError("编译副本已改变，请用新实例重新编译")
            return binary, digest, fingerprint

    def run(self, height: int, mode: str, windows: int) -> dict:
        cfg = settings(height, mode, windows)
        folder = self.root / f"h{height}-{mode}-w{windows}-{uuid4().hex}"
        folder.mkdir(parents=True)
        result = dict(ok=False, case_dir=folder.name, mode=mode, windows=windows,
                      source_sha256=cfg["source_sha256"],
                      **{k: cfg[k] for k in ("height", "nx", "force", "viscosity", "interval", "steps")})
        stage = "源码检查"
        try:
            flow.write_json(folder / "config.json", cfg)
            code = solver_source(height)
            stage = "编译核对"
            binary, digest, adapted = self._build(height, code)
            cfg.update(build_dir=binary.parent.name, binary_sha256=digest, adapted_sha256=adapted)
            flow.write_json(folder / "config.json", cfg)
            stage = "求解"
            started = time.perf_counter()
            flow.execute(folder, [binary, mode, str(windows)], "solver.log", 45)
            result["solver_seconds"] = time.perf_counter() - started
            stage = "流场验证"
            result.update(collect(folder, cfg))
            result.update(ok=True, monitor_csv=f"{folder.name}/monitor.csv", build_dir=binary.parent.name,
                          monitor_text=(folder / "monitor.csv").read_text(encoding="utf-8"),
                          detail="通过当前通道判据。" if result["accepted"] else "完成求解，未通过全部物理判据。")
            flow.write_json(folder / "summary.json", result)
        except (ValueError, OSError, ArithmeticError, subprocess.TimeoutExpired) as exc:
            failure = dict(ok=False, accepted=False, case_dir=folder.name, stage=stage,
                           detail=f"{stage}失败。{exc}")
            flow.write_json(folder / "summary.json", failure)
            raise RuntimeError(f"{folder.name} {failure['detail']}") from exc
        return result
