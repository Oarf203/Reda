# 回归测试

[返回首页](../README.md) · [逐文件测试说明](../docs/FILES.md#回归测试) · [验收脚本](../scripts/README.md) · [旧路径对照](../docs/versions/AM-paths.csv)

## 在仓库根目录运行

| 想检查什么 | 命令 |
|---|---|
| [AP 项目复用、固定模块包、接线与检索](../docs/versions/AP-MODULES.md) | `python -B scripts/isolated_regression.py test_ap_library test_ap_matching test_ap_reuse test_ap_references` |
| [AO 新手选型、改稿、工具额度和续读](../docs/versions/AO-SELECTION.md) | `python -B scripts/isolated_regression.py test_ao_selection test_ao_advice test_ao_changes test_ao_turns` |
| [AN 分压、选料、工具和交接](../docs/versions/AN-ENGINEERING.md) | `python -B scripts/isolated_regression.py test_an_divider test_an_passives test_an_recovery test_ac_devices test_ad_parts test_an_labels test_an_handoff` |
| 一个模块 | `python -B scripts/isolated_regression.py test_ak_trace` |
| 指定类中的单个方法 | `python -B scripts/isolated_regression.py tests.analysis.test_engineering.EngineeringTests.test_fabrication` |
| 一个功能目录 | `python -B scripts/isolated_regression.py discover -s tests/pcb -t .` |
| 前端离线交互、嵌套脚本语法 | `python -B scripts/isolated_regression.py --ui` |
| Python 全部回归、两组严格基准及性能采样 | `python -B -X utf8 scripts/isolated_regression.py --all` |

[隔离入口](../scripts/isolated_regression.py)把临时项目、设置和子进程缓存放在临时目录。旧名称 `test_ak_trace`、`tests.test_ak_trace` 和完整名 `tests.agent.test_ak_trace` 都能使用。直接运行标准库 unittest 时，请用完整模块名或 `python -B -m unittest discover -s tests -t .`。

## 按维护对象查找

| 目录 | 覆盖范围 | 示例 |
|---|---|---|
| [agent](agent/) | 模型、工具调用、对话与派工 | [消息分页](agent/test_ak_history.py) · [来路追溯](agent/test_ak_trace.py) |
| [workspace](workspace/) | 工作区、授权、配置、任务恢复 | [授权](workspace/test_ad_grants.py) · [工序身份](workspace/test_stage_identity.py) |
| [workflow](workflow/) | 需求、工序衔接、证据和交付 | [文件版本](workflow/test_ak_delivery.py) · [首件边界](workflow/test_ai_first_article.py) |
| [eda](eda/) | 原生工程、画布、原理图与实时观察 | [画布](eda/test_canvas.py) · [网关](eda/test_ab_gateway.py) |
| [analysis](analysis/) | 手册、电路、选料、参考检索和仿真 | [工程检查](analysis/test_engineering.py) · [拓扑](analysis/test_topology.py) |
| [pcb](pcb/) | 布局布线、铜箔、装配和四层候选 | [候选](pcb/test_aj_autoboard.py) · [光绘](pcb/test_aj_cam.py) |
| [decisions](decisions/) | 预审、证据决策、候选和增量调度 | [预审](decisions/test_x_preflight.py) · [调度](decisions/test_y_schedule.py) |
| [understanding](understanding/) | 工程理解、格式解析、制造资料 | [图纸解析](understanding/test_z_understanding.py) · [制造资料](understanding/test_z_fabrication.py) |
| [maintenance](maintenance/) | 版本、架构、基准和文件归档 | [架构](maintenance/test_structure.py) · [仓库检查](maintenance/test_repository.py) |
| [ui](ui/) | Node.js 内存测试，离线运行 | [学堂](ui/test-learning.mjs) · [聊天](ui/test-chat.mjs) |
| [desktop](desktop/) | WebView2 与桌面程序 | [工作台](desktop/test-workbench.mjs) · [原生画布](desktop/test-native-canvas.ps1) |

新测试放在对应功能目录，文件名沿用 `test_<专题>_<行为>.py`，跨目录的文件短名保持唯一。共享夹具使用 `from tests.<功能目录>...` 导入。顶层四个版本化 JSON 是基准用例与历史结果，部分路径参与套件摘要计算。[参考检索样本](reference_cases.json)由测试与专题回放共享。

## 桌面与外部工具

`--ui` 只需 Node.js 和 Python。`--desktop` 会离线构建并启动 Windows 桌面程序，使用临时项目、模拟模型和本地网关。运行前按[架构说明](../docs/architecture/ARCHITECTURE.md#本地验证)准备工具链，并确保本机回环端口 `49809` 可用。

[原生画布测试](desktop/test-native-canvas.ps1)会打开嘉立创 EDA 验证副本，单独执行。实物测试、真实模型和工程生产签认各有独立依据。
