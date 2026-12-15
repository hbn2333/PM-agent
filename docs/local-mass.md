# 本机传质 LBM 工具核对

本次在 2026-12-14 复核。完整的源文件和相关数据位置见 [工具索引](../tools/mass.json)。传质工具只在问题涉及物质扩散、跨相或反应时使用。储热和冷却设计中的导热率、渗透率不能由本清单的氧输运结果替代。

## 从问题选择程序

| 所需能力 | 首选本地源码 | 输入和解释范围 |
| --- | --- | --- |
| 无液水截面氧传质和阻力分配 | [TRT 版本](E:/code/research2/deliverables/hsc7_dry_fullslice_lbm_20261112/src/oxygen_lbm.cpp) | 首行给出宽和高，随后按行存放孔隙、离聚物、碳、铂相标 0–3。输出 metrics.json、monitor.csv、final_field.csv 和 pt_faces.csv。该版本拒绝水相。 |
| 给定水膜下的传质变化 | [含水版本](E:/code/research2/results/hsc7_saturation_sensitivity_20261110/strong_lbm/oxygen_lbm.cpp) | 额外接受相标 4，表示事先指定的液水分布。标准输出为监测记录，结果写入指定 JSON。需要独立给出液水几何。 |
| 分块结构的跨相输运与反应 | [D3Q7 MPI 版本](E:/code/pemfc_mass_diffusion/Final/src/LBM_csr.cpp) | 在编译期指定物性、网格、分区和输出频率。每个进程读入带一层外延格点的 dataNNNN.dat，写出各时刻 ProcN.dat 两列浓度和相标。 |
| 仅检查单个边界模型 | [原基准工作流](E:/code/pemfc_mass_diffusion/workflow.md) | 索引收录纯扩散、Robin、瞬时分配、有限溶解和耦合反应五类历史基准，并标明各自的输出文件。 |

两个名为 oxygen_lbm.cpp 的程序有不同的相标、横向边界和命令行接口。选择时按完整路径区分。另有 [Henry 瞬时平衡批处理包](E:/code/research2/deliverables/hsc7_henry_net_cloud_20261106/README.md) 的 19 个工况，本次未提交集群。仅需根据配方估计电流与阻力时，还可先检查 [recipe_v1 两区域解析模型](E:/code/research2/versions/recipe_v1/README.md) 的适用性，它单独作为低阶候选，不计入 LBM 工具。

## 重做本地微型检查

在 PM-Agent 根目录执行以下命令。

~~~powershell
python scripts/verify_mass.py
~~~

[检查脚本](../scripts/verify_mass.py) 只处理三个固定源码路径，先核对 SHA-256，再复制到独立临时目录，用本机 MinGW-w64 g++ 14.2 和 MS-MPI SDK 编译。只运行生成的微型几何，MPI 限单进程。原始工程、原用户算例和原有可执行文件均保持不变。退出码 0 表示以下微型检查通过，1 表示某项失败。

每次检查都生成独立的 `run_id`。`.runtime/mass/<run_id>/summary.json` 保留本轮摘要，`.runtime/mass/summary.json` 保存最近一轮的相同内容。摘要中的 `source_sha256` 按 `trt`、`film`、`mpi` 记录已读取的各程序源码指纹。遇到版本不符时脚本停止编译，保留已读取的实际指纹和失败原因。

读取结果时应同时检查 `ok` 和 `warnings`。四相第 10 步若出现负浓度，摘要会记录格点数，即使末帧通过也不能据此使用瞬态结果。详见[四相负浓度诊断](debug-mass.md)。

| 复核对象 | 观测结果 | 判据 |
| --- | --- | --- |
| TRT，3×6 平板，反应强度倍率 0.001 和 1 | 解析通量最大相对误差 1.86×10⁻⁸ | 误差低于 3×10⁻⁶，质量与功平衡相对误差均低于 10⁻⁷，无负反应面或负浓度格点 |
| 水膜模型，单列干、湿平板，反应强度倍率 0.01 和 1 | 四组解析通量最大相对误差 2.29×10⁻⁹ | 误差低于 10⁻⁶，质量与功平衡相对误差均不超过 10⁻⁸ |
| MPI，8×12×1，均匀孔隙和四相两组 | 第 10000 步每组 96 点，全孔浓度均为 1，四相浓度范围 0–1 | 核对行数、相标、有限性和末帧范围。第 10 步四相有 16 个负值，最低 −0.000436202，最高 1.29167，不用于瞬态预测 |

TRT 解析对照沿用 [原测试](E:/code/research2/deliverables/hsc7_dry_fullslice_lbm_20261112/tests/test_physics.py) 的气相、离聚物与外部反应串联阻力。两个工况的等效总阻力分别为 2.716 和 0.1574 μs，贡献加和的相对偏差小于 10⁻⁶。内部反应支路关闭，内部输运和反应阻力均未定义。含水算例沿用 [原脚本](E:/code/research2/results/hsc7_saturation_sensitivity_20261110/strong_lbm/check_and_compare.py) 的气相、水、离聚物与反应项，四项加和相对偏差不超过 2×10⁻⁸。干、湿平板的总高度不同，仅用于各自的解析核对。

## 历史结果的适用限制

原 HSC7 切片的 [200 万步监测摘要](E:/code/pemfc_mass_diffusion/Final/output/hsc7_slice_z107_pady2_px12py16_csr_daN15170/analysis/summary.md) 记录相对变化 0.00123488，高于原阈值 0.001，仍有 3 个负值点。该记录只能作为待复查结果。微型检查通过不能证明整片收敛、并行分区精度、跨材料可迁移性，也不能验证内部碳孔或完整燃料电池性能。
