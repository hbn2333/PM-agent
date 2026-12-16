# PM-Agent 4.2 本机安装与复测

## 在 Windows 上启动

推荐用 64 位 Python 3.13。开发机使用 3.13.5。基础工作台只依赖标准库和带 JSON 支持的 SQLite。把项目完整解压到当前用户可写的目录，在含有 `server.py` 的目录打开 PowerShell。

```powershell
python --version
python -B -X utf8 tools/check_local.py
```

看到“核心检查通过”后，双击 [start.cmd](../start.cmd) 自动打开 [本机工作台](http://127.0.0.1:8765/)。

关闭浏览器标签页会保留本机服务。更新代码后再次双击 `start.cmd`，启动器会核对工作目录和后端代码。两者一致时直接打开网页。由新版启动器启动的服务可在空闲时交接端口，保留原有研究记录。若有实验或咨询正在进行，窗口会说明原因，稍后再双击即可。若提示仍在运行不支持交接的旧版服务，请在原先显示 PM-Agent 地址的终端按 Ctrl+C，再双击 `start.cmd`。

也可以用下列命令手动启动，再在浏览器打开该地址。

```powershell
python -X utf8 server.py
```

首次启动会创建 `.runtime/workbench.sqlite` 并加载示例。打开“余热回收 · 初步容量设计”，核对示例的 80 kWh 可用容量，再从“研究计划”开始。服务仅监听本机。按 Ctrl+C 停止手动启动的服务。如端口被其他程序占用，可改用 `python -X utf8 server.py --port 8766` 和 [备用地址](http://127.0.0.1:8766/)。同一份工作目录只运行一个服务，避免另一进程把进行中的实验标成中断。

## 看懂检查结果

[检查命令](../tools/check_local.py) 导入工作台模块、核对前端文件和初始模板，用内存查询检查 SQLite。可加 `--json` 取得分项状态和路径。核心项通过时退出码为 0，存在问题时为 1。可选项缺失只影响对应能力。

检查不启动服务或外部程序，不打开项目数据库，不发起网络请求。找到程序路径只说明文件存在，尚未检验编译能力、许可证、登录状态或求解精度。检查报告含本机绝对路径，分享前请检查用户名和目录名。

## 按需安装数值工具

要复现三维几何和热学计算，可用 Python 3.13 在项目内建独立环境，按[开发机版本清单](../requirements.txt)安装 NumPy、SciPy。安装步骤会访问已配置的 Python 包源。如离线安装，先准备匹配系统和 Python 版本的 wheel 文件，再给安装命令加 `--no-index --find-links D:\wheels`，换成实际存放目录。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -B -X utf8 tools/check_local.py
.\.venv\Scripts\python.exe -X utf8 launch.py
```

以后继续使用最后一行启动该环境。双击 `start.cmd` 会使用系统 PATH 中的 `python`。

| 要使用的功能 | 需要核对的依赖 |
| --- | --- |
| 储热站与冷却回路核算、研究计划、日志诊断 | Python 标准库。随附数值插件需保留原始字节，换行变化也会改变指纹。请按[插件说明](plugins.md)核对。 |
| 理想泡沫铜预览和三维流动 | 预览需要 NumPy。求解另需 PATH 中支持 C++17、OpenMP 的 `g++`。代码随项目提供，见[孔尺度计算](pore-study.md)。 |
| [介观 MPI 求解器](mesoscale-40.md) | Windows x64、PATH 中的 64 位 MinGW `g++.exe`（C++17）、Microsoft MPI 运行时和 SDK。使用默认安装目录或 `MSMPI_BIN`、`MSMPI_INC`、`MSMPI_LIB64`。Kelvin 骨架另需 NumPy。运行 `python -X utf8 tools/check_local.py` 可检查文件路径和并行建议。可通过面板或已授权的 Codex 对话启动求解。 |
| 冷板热点与流热独立复核 | NumPy 和 SciPy。完整的[流热复核](copper-cht.md)还需 COMSOL。 |
| [COMSOL 自主建模](modeling-42.md)、[快速算例](comsol-41.md)、充热、流热及平板基准 | 在 Windows 注册表和默认安装目录查找 COMSOL，可在启动前设置 `PM_COMSOL_HOME` 指向 `Multiphysics` 根目录。已在本机 6.4 验证。需要可用的许可证、随附 Java 和 `comsolcompile.exe`，平板基准另用 `comsolbatch.exe` 和示例模型。自主建模还需可用的 Codex CLI。 |
| 历史流动、对流、传质和导热基准 | 依赖原机源码及编译工具，部分还用 MS-MPI。按检查报告和 `scripts/verify_*` 逐项核对。仅改工具清单中的路径不会改变脚本。 |
| Codex 咨询与假设建议 | PATH 中可找到已登录的 Codex CLI。页面会探测本机账户状态。手动发送前确认问题、设计数据、来源或摘要允许交给所配置的模型。 |
| 前端回归测试 | 使用 Node.js，浏览工作台无需构建前端。 |

## 离线复测

以下两组测试使用标准库。第一组检查系统核算，第二组在临时副本中模拟缺失可选依赖、页面损坏和插件变更，同时监测是否启动外部进程、访问网络或打开项目库。

```powershell
python -B -X utf8 -m unittest discover -s tests -p test_design.py -v
python -B -X utf8 -m unittest discover -s tests -p test_check_local.py -v
```

安装 Node.js 后可再运行 `node tests/test_ui.cjs`。这些命令不调用 Codex 或实际求解器。有关物理算例与验收边界，参见[项目说明](../README.md)。

## 备份与迁移

1. 等实验完成，停止服务。保留当前代码、插件和配置版本，把整个 `.runtime` 目录复制到受控的备份位置。数据库保存设计、研究和实验索引，子目录还保存重新审查需要的原始数据、模型和日志。
2. 在新目录准备相同版本的代码，恢复完整的 `.runtime` 后再启动。保留旧目录，避免覆盖已有项目库。迁移时按上文重建 Python 环境，重新检查外部工具及 `.runtime/trusted` 中的插件授权。
3. 启动后核对项目版本、研究记录和一组原始输出。单次 JSON 导出只包含对应记录。备份可能含咨询内容、实验数据与本机路径，请按项目权限保存。
