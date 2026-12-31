# Reda 版本回顾

[当前版本与实现](versions/README.md) · [近期仓库整理](versions/AM-ORGANIZATION.md) · [历史编号](CHANGES.md#历史对照表)

[当前版本与下载](../README.md#windows-单文件版) · [按编号查改动](CHANGES.md) · [版本规则](VERSIONING.md)

下文按各版本交付时的状态记录。部分版本仅发布了源码或本机构建，旧版便携程序已下架。历史版本的实测范围、问题与硬件限制以对应专题记录为准。

## v1.9.0 及更早版本

v1.9.0 · [四层板项目与工序复核](AI-MP4-FM.md)。从本轮查料结果按页展开接线，核对同版 BOM、布线、DRC 和制造附件。工程索引区分同步板和布线板。未实测的首件演练稿可显式禁止签认。

v1.8.8 · [先调研，再确认需求](versions/ah/AH8-RESEARCH.md)。P1 的报告和 P2 的需求规格合并签认。参考检索可选择「本地无结果时自动联网」，确认公开词与来源后按顺序查找。未配置密钥、连接失败和没有匹配结果会分别说明。

v1.8.7 · [审批与工序协作](versions/ah/AH7-APPROVALS.md)支持一次允许主代理和你选中的工序使用同一云端模型。安全中心可直接从当前对话继续，也可只批准稍后处理。对话或模型变化后，旧审批会与可继续的任务分开显示。

v1.8.6 · [当前进度、派工与审批](versions/ah/AH6-STATUS.md)在项目顶部给出下一步。缺正文时可填写起草请求，准备好后由评审人查看全文并签认。对话区分真实审批、历史提示和没有派工回执的回复，批量查料显示超时与跳过数量。

v1.8.5 · [工程变更与回执恢复](versions/ah/AH5-CORE-FIXES.md)修复共享需求改版后仍发布旧草稿、过孔孔径变化漏报、循环引用阻塞复核、重复调用 ID 导致成功回执丢失四个问题。

v1.8.4 · [版本规划](VERSIONING.md)从 AH.4 开始统一源码、桌面、便携包和网关版本。完成 Z 对应 v1.0.0，完成 AZ 对应 v2.0.0。早期构建保留当时的版本标识。

v0.5.2+AH.4 · [参考与对标](versions/ah/AH4-REFERENCES.md)修复参考工序反复查询同版清单的问题，支持直接读取上游规格。DeepSeek 官方 Responses 默认使用原生函数。追问重复调用时可以根据已有回执直接解释。

v0.5.2+AH.3 · [任务授权和重复复核](versions/ah/AH3-TASKS.md)增加云端模型的任务级审批。推荐项与选项不匹配或漏写理由时，保留问题供你自行选择。重复的普通项目复核先核对版本，同版沿用原回执。

v0.5.2+AH.2 · [代理协作](versions/ah/AH2-COORDINATION.md)统一了同工序的前后台占用检查。工序对话标注派工来源与时间，答复后显示实时工具进度。主代理在下一次模型请求前获取新回执，界面区分工序答复、已保存的草稿和同版签认。主代理的累计 Token 上限包含这一轮派出的任务。

v0.5.0 · [AC 从对话到工程交付](versions/AC-WORKFLOW.md)增加策略差量保存、创建时可选授权、审批后续跑、共享记录草稿、跨段历史搜索、工序依赖调度、批量查料与器件证据核对、L0/L1 分级草图、原生复验及普通用户全流程回归（AC-18，脚本化模型）。[Archify 本地图解](ARCHIFY.md)可在对话和本地 CLI 渲染流程、架构、时序等图型，并分析源码依赖。离线回归可运行 `scripts/isolated_regression.py discover -s tests -p 'test_ac*.py'`；真实模型、嘉立创编辑器、源码分析和现场联测尚未执行。

v0.4.0 · [Z 工程理解](versions/Z-UNDERSTANDING.md)只读解析并对照多种工程资料；[AA 分级求解](versions/AA-SOLVER.md)可在 PCB 分析中选择档位、查看拓扑建议和独立回放，再确认是否生成副本。[AB 实时 EDA](versions/AB-GATEWAY.md)可观察当前图页、查询系统库，并按需与本地工程及隔离 CLI 副本核对。真实扩展联调待验；观察不替代正式验收。[RVP-02](versions/RVP-02.md) 是离线故障实验，不是生产设计。

v0.3.0 · [V＋W 决策中心](versions/VW-CABA.md)可保存会话、比较候选并核对回执；[X 工程预审](versions/X-PREFLIGHT.md)把风险整理成优先反问；[Y 按需调度](versions/y/Y-ACCEPTANCE.md)可按目标安排复核，显示复用、延期和待补证据。默认全量，不自动放行。

S-01～S-08 已接入「设计工具 → 仿真记录 / 模型库」。可用 ngspice 运行受控网表，并核对输入变化。未安装引擎时标记为未验证。仿真结果不代替实测。

T-01～T-17 已接入源码和 Windows 工作台。见 [T 系列使用说明](versions/t/T-CABA.md)和[外部验收记录](versions/t/T-EXTERNAL.md)。原生 EDA、FreeCAD 和 ngspice 已在隔离副本上复核，板厂与实物验收尚未通过。

[改动编号规则](CHANGES.md) · [按时间查看新旧编号对照](CHANGES.md#历史对照表) · [Q 系列工程自动化与离线回放](versions/Q-AUTOMATION.md)

| 日期 | 提交 | 源码版更新 |
|---|---|---|
| 2026-12-18 | [`a69d570`](https://github.com/Oarf203/Reda/commit/a69d5708b8e14c28251a9b82f00534a812ec88e3) | 发布 [INV48-CN R10 预研主板](../projects/INV48-CN/R10/README.md)、控制模型和复核记录。53 个网络均已连通，整机安全尚未验证，禁止投板、上电或并网。 |
| 2026-12-18 | [`6a9dbae`](https://github.com/Oarf203/Reda/commit/6a9dbae63c66622a75fb17c1b0f0979cd0997ba4) | **O** · 可在嘉立创 EDA 中[自动绘制多页原理图](engineering/SCHEMATIC.md)。保存并重新打开工程后，逐项核对引脚接线和 PCB 焊盘。 |
| 2026-12-17 | [`cc88bd9`](https://github.com/Oarf203/Reda/commit/cc88bd9134c18542ef0552c05171d1f518acb911) | **J–N** · 把工具分派、模型通信和回执存储拆成独立模块，新增代理和硬件技能的[离线回归检查](architecture/ARCHITECTURE.md)。 |
| 2026-12-16 | [`0c5bb51`](https://github.com/Oarf203/Reda/commit/0c5bb51544f886c85c9d5dff7fc97e622b0b05d2) | **I** · [比较 PCB 布局布线方案](engineering/PCB-DESIGN.md)时，可查看未连通的网络数、走线总长和过孔数。选定方案后，可在工程副本上运行原生 DRC。 |
| 2026-12-15 | [`a288a69`](https://github.com/Oarf203/Reda/commit/a288a69224363e567226d7aa80b8c4272a801bf4) | **E–H** · [工程视图](guides/ENGINEERING-VIEW.md)按项目和工序保留图页与选区。支持用嘉立创 EDA 打开临时副本、对比两块板的器件差异和检查模块复用条件。 |
