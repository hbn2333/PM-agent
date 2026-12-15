# PM-Agent 初步系统设计工作台实施计划

**目标**　给定热源、负荷或回路约束，提出系统构成、运行策略和部件指标。在同一工作台中查询可复用的工具，只有研究者主动操作才发起咨询或运行基准。

**架构**　浏览器访问本机 Python 服务。系统核算、SQLite 项目存储、Codex 会话、工具登记与微型验证相互独立。交付本机可运行版，暂不将个人登录环境暴露到局域网。当前目录没有 Git 历史，原型作为独立文件保留。

1. [x] 在 `tests/test_design.py` 先定义无候选、容量不足、时序和压降边界。在 `design.py` 实现 `plan(spec)`，储热示例返回 80 kWh，冷板示例回路需 47 kPa。
2. [x] 用 `tests/test_codex_bridge.py` 核对咨询会话隔离、超时与权限拒绝。在 `codex_bridge.py` 实现 `probe()`、`ask(question, context, thread_id)`，保留会话归属。
3. [x] 先用失败案例检查基准输出，再把导热、传质、流动、对流和 COMSOL 登记在 `tools/*.json`。在 `scripts/verify_*` 中使用独立工作目录。检查数值、返回码和输出，保留验证局限。
4. [x] 在 `tests/test_workbench.py` 中先验证项目持久化、并发修改冲突、复核失效、未知工具拒绝和入口限制。在 `workbench.py` 与 `server.py` 实现存储及回环地址上的服务，浏览器不得指定任意命令或路径。
5. [x] 在 `web/index.html`、`web/app.js`、`web/style.css` 接通真实接口。在浏览器用修改泵压、改变证据、无候选配置和刷新任务验证，确认对话只在主动发送时调用 Codex。
6. [x] 执行 `python -m unittest discover -s tests -v`，检查 `node --check web/app.js`，验证工具摘要、操作路径和启动说明。检查 `README.md` 中的使用边界。
