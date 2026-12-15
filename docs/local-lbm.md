# 本机泡沫碳导热 LBM

2026-12-14 在 Windows 本机核查。以下路径属于这台工作站，测试均使用独立目录，没有提交集群任务。

## 可复用材料

- [042_new 导热工程](D:/code/LB_conduct_anisotropism/042_new/README.md) 的 `input/binary_ZYX.tif` 和 `input/smt.am` 为配套二值 CT 与骨架。X、Z 向求解器位于 `cpp`。原点裁块为 240 × 245 × 250 体素，Z 向加缓冲层后为 240 × 245 × 350，正式算例分 324 个 MPI 进程。
- [四模型历史汇总](D:/code/LB_conduct_anisotropism/042_new/work/sample_01/four_model_summary.json) 中，约 0.42 g/cm³、γ = 1.6 的 m3 模型在编号 400000 时给出 X、Z 方向导热率 33.2514、68.6638 W/(m·K)。已核对两个目录各有 324 个分区文件，未重跑整块 CT。两项仅是该模型的方向值，尚不足以定义 PCM 填充后的导热张量。默认 `config/sample.yaml` 使用 γ = 1.3，复核时需区分版本。

- 旧样品的 CT 与结果还可见 `E:\ct\042\binary042_500\_out` 和 `D:\LBM-case\carbon\042\block000`。操作前核对样品、轴序和裁块，不与 `042_new` 混用。`E:\code\LBM_phase` 做双组分伪势流动和液滴基准，不能据其输出提取这里的导热率。

## 复现本机检查

在 PM-Agent 根目录运行以下命令。需安装 Visual Studio 2022 Community 的 x64 C++17 工具、MS-MPI SDK 和运行时。`scripts/verify_lbm.ps1` 使用已有[单直棒编译脚本](D:/carbonfoam/benchmarks/note7/01_single_straight_rod/solver/build.cmd)中的本机安装路径。每次只在独立副本中略去未使用的 Linux 头文件 `unistd.h`，不改动 Z 向求解器原件。

```powershell
powershell.exe -NoProfile -NonInteractive -File .\scripts\verify_lbm.ps1
```

工具以单个 MPI 进程计算 8 × 8 × 16 的均匀导热体。输入含一层通信节点，共 1800 行 `mask phi theta`。验收要求编号 500 的输出包含 1024 个内部节点，材料标记均为 0，节点温度均有限。第 z 层从 0 开始编号，参考温度为 `1 - (z + 0.5)/16`，逐点最大绝对误差须小于 `1e-6`。

- 每次在 `.runtime/lbm/<run_id>/` 保留输入、源码副本、编译与求解日志、`run/LBM_500/Proc0.dat` 及 `summary.json`。最近一次检查的摘要同时写入 `.runtime/lbm/summary.json` 和标准输出，包含 `ok`、`detail`、运行编号和误差。
- 本机 Windows PowerShell 5.1 和 PowerShell 7 分别运行通过，退出码 0，按文件精度最大绝对误差均为 0。用 `-SourcePath` 指向缺失文件时，返回 `ok=false` 和退出码 1。此项只验证均匀导热与调用流程，不能验证真实 CT 的材料模型、方向映射或相变过程。

另用 Python 3 与 NumPy 做了补充检查。在[单直棒基准](D:/carbonfoam/benchmarks/note7/01_single_straight_rod/README.md)的独立临时副本中执行了 `& .\solver\build.cmd`、`.\run.ps1 -Steps 20` 和 `python -B .\postprocess\analyze.py --steps 20 --smoke`。8 个分区覆盖完整，末次温度残差约 0.0365，状态为 `smoke_only`，未获得收敛导热率。
