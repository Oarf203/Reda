# Reda 引擎

[返回首页](../README.md) · [架构与回归](../docs/architecture/ARCHITECTURE.md) · [逐文件说明](../docs/FILES.md#引擎与工程) · [测试目录](../tests/README.md)

## 从界面追到实现

桌面工作台由 [UI](../ui/README.md) 发起操作，[Rust 外壳](../shell/src/main.rs) 启动 Python 子进程。[命令行入口](engine/__main__.py) 负责独立检查，[工作台入口](engine/dashboard.py) 负责桌面动作。要追查一次回复，先找动作名，再核对项目、工序键和该轮的回执。

| 要定位的问题 | 实现入口 | 对应回归 |
|---|---|---|
| 工序编号为什么变了 | [顺序与存储键](pipeline/catalog.py) · [模板](pipeline/templates.py) · [工序状态](pipeline/stages.py) | [工序身份](../tests/workspace/test_stage_identity.py) |
| 模型调用了什么工具 | [对话](model/conversations.py) · [调用循环](model/orchestrator.py) · [工具分派](model/stage_tools.py) | [代理运行](../tests/agent/test_agent_runtime.py) |
| 哪次请求获得了授权 | [策略与审批](core/security.py) · [任务回执](model/turn_evidence.py) | [授权范围](../tests/workspace/test_ad_grants.py) |
| 回复来自哪次派工 | [分段读取](model/turn_history.py) · [关联派工和答复](model/turn_trace.py) | [分页](../tests/agent/test_ak_history.py) · [来路](../tests/agent/test_ak_trace.py) |
| 交付物是否仍是同一版 | [文件版本核对](engine/delivery_review.py) · [制造证据](pipeline/board_evidence.py) | [交付卡](../tests/workflow/test_ak_delivery.py) |
| 网表和 DRC 的结果从哪来 | [引脚比对](checks/netlist.py) · [DRC 解析](checks/drc.py) | [网表反例](../tests/analysis/test_netlist_cli.py) · [DRC 反例](../tests/analysis/test_drc_cli.py) |
| 四层候选怎样生成和读回 | [约束](pcb/autoboard/planning.py) · [布线](pcb/autoboard/routing.py) · [核验](pcb/autoboard/verify.py) · [光绘](pcb/autoboard/cam.py) | [候选](../tests/pcb/test_aj_autoboard.py) · [光绘](../tests/pcb/test_aj_cam.py) |

## 按工程阶段查找

- 调研与规划会用到[需求](requirements/)、[参考检索](references/)、[判据](acceptance/)、[计划](planning/)和[器件](components/)。
- [工程读写](ops/)、[统一硬件模型](hardware_ir/)、[原理图](schematic/)、[PCB](pcb/)和[外部接口](integrations/)负责图纸、工程副本与工具交互。
- [工程理解](understanding/)、[知识预审](knowledge/)、[决策](caba/)、[候选生成](generation/)、[仿真](simulation/)和[逆变器分析](inverter/)提供检查依据。
- 复核和输出依次查[评审](review/)、[变更验证](verification/)、[交付](delivery/)及[工程经验](learning/)。硬件学堂的课程与互动脚本在 [ui/learning](../ui/learning/)。
- 公共约束见[核心能力](core/)、[应用服务](application/)、[技能引擎](skill_engine/)及[工程技能](skills/)。

修改模块依赖后，在仓库根目录运行 `python -B -X utf8 scripts/check_architecture.py`。
