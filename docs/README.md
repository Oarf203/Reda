# Reda 文档导航

[返回首页](../README.md) · [Windows v1.12.0 下载](../README.md#windows-单文件版) · [工程样板](../projects/README.md) · [源码索引](FILES.md)

## 按用途选目录

这里收录 Reda 的软件说明、通用方法和版本验证。查找某块板的需求、原理图、PCB、物料、光绘或评审记录时，从 [PCB 工程目录](../projects/README.md)按版次进入。

| 目录 | 查什么 |
|---|---|
| [guides](guides/) | 工作台、代理、技能和工程视图的操作 |
| [engineering](engineering/) · [methods](methods/) | 参考检索、手册、电路、PCB 和设计方法 |
| [architecture](architecture/) · [decisions](decisions/) | 实现边界、依赖、交接和技术选型 |
| [versions](versions/README.md) | 版本、专题、提交、回归与发布附件，也能按[旧文件名](versions/AM-paths.csv)查现位置 |
| [proofs](proofs/) · [refs](refs/) | 跨工程回放证据、软件界面截图、通用背景资料与实验笔记 |
| [archive](archive/) | 早期计划、提案、参赛资料。当前能力请查对应版本的验收范围 |

[MP4 原始工程](AI-MP4-FM.md)、[逆变器](INVERTER.md)和 [Archify](ARCHIFY.md) 的入口保留在文档顶层，方便从工程快照与组件说明直接跳转。

## 开始使用

| 想做什么 | 建议入口 |
|---|---|
| 在 Windows 版先试 LED 限流，或跟着自己的图纸学硬件 | [硬件学堂与工作台](versions/AL-LEARNING.md) · [本地网页入口](../ui/learn.html) · [器件学习与认网](guides/ENGINEERING-VIEW.md#从器件学硬件) |
| 不连接模型，先确认引擎能工作 | [呼吸灯的网表与 DRC 正反例](../README.md#先跑一个离线案例) |
| 新建项目，配置模型和密钥 | [工作台操作](guides/WORKBENCH.md) · [调研与需求确认](versions/ah/AH8-RESEARCH.md) · [模型对话与评审](versions/ah/AH-DIALOGUE.md) |
| 复用旧项目、补齐模块缺口、登记参考电路 | [AP 模块复用](versions/AP-MODULES.md) · [工作台操作](guides/WORKBENCH.md#组合与复用模块) |
| 挑选柜门灯、复核清单合计、对比改稿和查看剩余额度 | [AO 选型与变更核验](versions/AO-SELECTION.md) · [工作台操作](guides/WORKBENCH.md#核对选型和改稿) |
| 复算双通道分压、检查阻容错值或排查查料超时 | [AN 源码操作与验收](versions/AN-ENGINEERING.md) · [工作台核对步骤](guides/WORKBENCH.md#复算分压并核对阻容) |
| 让 Reda 先拟案、分组回答问题，或继续核对已保存的网表 | [AM 源码操作与验收](versions/AM-WORKFLOW.md) · [工作台协作](guides/WORKBENCH.md#选择设计协作方式) |
| 从工程文件回查委托、答复、审批和当前版本 | [AK 来路侧栏与交付卡](versions/AK-TRACE.md) · [长对话翻页](guides/WORKBENCH.md#从回复回查交付) |
| 给代理派工、控制授权、处理中断 | [主代理指南](guides/AGENT.md) · [任务授权](versions/ah/AH7-APPROVALS.md) · [中断恢复](versions/AG-RECOVERY.md) · [技能与插件](guides/SKILL-ENGINE.md) |
| 查看图纸、引脚和模块关系 | [工程视图](guides/ENGINEERING-VIEW.md) · [电路拓扑](engineering/topology.md) · [模块复用](engineering/SYNTHESIS.md) · [本地图解](ARCHIFY.md) |
| 从资料到原理图 | [参考检索](engineering/REFERENCES.md) · [数据手册](engineering/datasheet.md) · [绘制与回读](engineering/SCHEMATIC.md) |
| 规划 PCB 并验证副本 | [PCB 与 FreeCAD](engineering/PCB-DESIGN.md) · [同步空板生成四层候选](versions/AJ-AUTOBOARD.md) · [工程模型与变更](engineering/HARDWARE-IR.md) |
| 对照方案或诊断失败 | [工程预审](versions/X-PREFLIGHT.md) · [决策与修复](versions/VW-CABA.md) · [按需调度](versions/y/Y-ACCEPTANCE.md) · [原生验收范围](versions/t/T-EXTERNAL.md) |

## 复核样板

- **MP4 播放器与 FM 收音机**。看工序、播放器和五页原理图时打开 [R1 原始工程](../projects/MP4-FM-R1/README.md)。检查自动布线和按网返工时打开 [AJ 候选](../projects/MP4-FM-AJ/README.md)。两者使用不同的 PCB 和光绘文件。
- **单节锂电呼吸灯**。[R3 工程](../projects/BREATH-555-R3/README.md)附网表、PCB 和检查记录。请同时查看[验收报告](../projects/BREATH-555-R3/docs/验收报告.md)和[外部复查](versions/t/T-EXTERNAL.md)中的未解决问题。
- **48 W 离网逆变器**。[分析方法](INVERTER.md)介绍损耗预算与仿真。[R10 工程](../projects/INV48-CN/R10/README.md)保存预研快照。

以上样板均不具有生产授权。离线检查不能确认首件性能、制造工艺或整机安全。

## 开发与维护

| 任务 | 文档 |
|---|---|
| 按文件名查用途 | [逐文件索引](FILES.md) · [Archify 上游文件](architecture/ARCHIFY-FILES.md) · [四层布线](FILES.md#aj-四层自动布局布线) · [回归测试](FILES.md#回归测试) · [工程文件](FILES.md#项目目录) |
| 维护索引与本地工作区 | [核对文件索引](FILES.md#核对文件索引) · [本地数据位置](FILES.md#本地数据位置) · [开发交接](architecture/HANDOFF.md) |
| 看实现边界、运行测试 | [架构与回归](architecture/ARCHITECTURE.md) · [架构基线](architecture/ARCHITECTURE-BASELINE.md) · [离线回放](versions/Q-AUTOMATION.md) |
| 核对版本、打包与清理 | [版本规划与构建](VERSIONING.md) · [逐项改动](CHANGES.md) · [早期版本回顾](HISTORY.md) |
| 追溯设计决策 | [桌面技术选型](decisions/0001-desktop-shell.md) · [初版设计](architecture/DESIGN.md) · [实施记录](archive/IMPLEMENTATION.md) · [开发路线](ROADMAP.md) · [代理改进提案](archive/AGENT-ROADMAP.md) |

[验证记录](proofs/)和[工作台截图](proofs/screenshots/)与[参考笔记](refs/)分开归档。设计方法见[布局布线方法](methods/布局布线方法.md)。制造附件随[样板项目](../projects/README.md)保存。
