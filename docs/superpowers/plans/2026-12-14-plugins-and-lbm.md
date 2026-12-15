# 插件与 LBM 算例诊断

从系统需求出发选择研究层级。系统结果、部件性能、介观输运和微观物理可以独立工作。判断依据不足时，先确定该补什么。基准、诊断和假设计算各有独立记录，不能自动改写正式设计。

1. 在 tests/test_plugins.py 先检查插件发现、授权、版本指纹、错误隔离和禁止任意执行。plugin_host.py 统一调度，plugins 下每个扩展有自己的说明和入口。
2. 在 scripts/debug_flow.py 用相同无量纲条件比较边界实现和三档网格。在 scripts/debug_mass.py 追踪首个负值并做单变量对照。将修正和原版证据同时保存，禁止用裁剪代替修正。
3. 在 diagnostics.py 分开检查有限性、物理界限、守恒、目标量、残差趋势和非稳态。用 tests/test_diagnostics.py 覆盖各支路。
4. 在 workbench.py 和 server.py 将插件结果关联至任务版本。在 web/lab.js 提供带单位的参数输入、诊断曲线、对照表和记录导出。
5. 执行 python -X utf8 -m unittest discover -s tests -v 和 node tests/test_ui.cjs。浏览器核实第三方扩展、不同层级与调试记录。
