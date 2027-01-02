# 版本、实现与验收

[首页](../../README.md) · [文档导航](../README.md) · [改动编号](../CHANGES.md) · [版本规则](../VERSIONING.md) · [路径迁移表](AM-paths.csv) · [GitHub 发布页](https://github.com/Oarf203/Reda/releases)

## 先选版本

**[源码版 v1.16.0](AP-MODULES.md)** 支持在同一工作区共享固定版本的模块，把参考电路放入待核区，并从已保存的复用计划生成逻辑候选。**[Windows 单文件版 v1.12.0](../../README.md#windows-单文件版)** 包含交付追溯和硬件学堂。AM-01 至 AM-10 的仓库整理已随 AL 归档。下面的提交链接保留各阶段的代码快照。

| 版本与记录 | 实现入口 | 验证与交付 |
|---|---|---|
| [AP · v1.16.0](AP-MODULES.md)  跨项目复用与参考模块 | [模块库](../../reda/ops/module_library.py) · [候选复核](../../reda/ops/module_references.py) · [接线](../../reda/hardware_ir/matching.py) | [计划执行](../../tests/eda/test_ap_reuse.py) · [外部参考](../../tests/analysis/test_ap_references.py) · 源码版 |
| [AO · v1.15.0](AO-SELECTION.md)  新手选型与变更核验 | [选型复算](../../reda/checks/selection.py) · [建议检查](../../reda/model/advice.py) · [变更对比](../../reda/pipeline/record_changes.py) | [提案与收尾](../../tests/workflow/test_ao_changes.py) · [余额和续读](../../tests/agent/test_ao_turns.py) · 源码版 |
| [AN · v1.14.0](AN-ENGINEERING.md)  工程核验与工具效率 | [分压端点](../../reda/checks/divider.py) · [阻容核对](../../reda/components/passives.py) · [查料](../../reda/model/part_queries.py) | [交接与设计回放](../../tests/workflow/test_an_handoff.py) · [标签反例](../../tests/eda/test_an_labels.py) · 源码版 |
| [AM · v1.13.0](AM-WORKFLOW.md)  设计协作与绘图恢复 | [协作偏好](../../reda/model/assistance.py) · [器件预检](../../reda/schematic/device_check.py) · [工序选板](../../reda/pipeline/board_selection.py) | [隔离回放](../../tests/workflow/test_am_replay.py) · [桌面验收](../../tests/desktop/test-workbench.mjs) · 源码版 |
| [AM 仓库整理](AM-ORGANIZATION.md) | [检查脚本](../../scripts/check_repository.py) · [旧路径对照](AM-paths.csv) | [维护测试](../../tests/maintenance/test_repository.py) · [逐文件说明](../FILES.md) |
| [AL · v1.12.0](AL-LEARNING.md)  工作台与硬件学堂 | [课程](../../ui/learning/hardware-lessons.js) · [认网与回图](../../ui/learning/learning.js) | [学堂测试](../../tests/ui/test-learning.mjs) · [认网截图](../proofs/screenshots/al-learning.png) · [Windows 发行说明](https://github.com/Oarf203/Reda/releases/tag/v1.12.0) · [开发快照](https://github.com/Oarf203/Reda/tree/07654f6e917d2c1bb874a1f1ae0ec72b59eb8e0a) |
| [AK · v1.11.0](AK-TRACE.md)  工程交付追溯 | [来路](../../reda/model/turn_trace.py) · [交付核对](../../reda/engine/delivery_review.py) · [侧栏](../../ui/chat/turn-inspector.js) | [千轮与四层候选复验](../../scripts/acceptance/ak_acceptance.py) · [源码快照](https://github.com/Oarf203/Reda/tree/7f0abd8ddfb42fe0ec228f0307ca38cdf4a77153) |
| [AJ · v1.10.0](AJ-AUTOBOARD.md)  四层自动布局布线 | [约束](../../projects/MP4-FM-AJ/board-constraints.json) · [求解与读回](../../reda/pcb/autoboard/) | [复核程序](../../scripts/acceptance/aj_acceptance.py) · [AJ 候选审查包与历史说明](https://github.com/Oarf203/Reda/releases/tag/v1.10.0) |
| [AI · v1.9.0](../AI-MP4-FM.md)  播放器和收音机 | [R1 原工程](../../projects/MP4-FM-R1/README.md) · [问题记录](../../projects/MP4-FM-R1/engineering-log.md) | [同版核验](../../projects/MP4-FM-R1/checks/verify_project.py) · [原始样例包](https://github.com/Oarf203/Reda/releases/tag/v1.9.0) |

## 从问题追到一次提交

以“选中 C12 后，为什么有时不能回到焊盘”为例。

1. [操作说明](AL-LEARNING.md#跟着一颗器件看图)列出板版本、选区和图页条件。查[改动表](../CHANGES.md)中的 `AL-09`。
2. [实现提交 3603420](https://github.com/Oarf203/Reda/commit/3603420)保留了修改时的文件名。现在可从[学习面板](../../ui/learning/learning.js)和[工程画布](../../ui/engineering/canvas.js)查找实现。
3. 先运行 `node --test tests/ui/test-learning.mjs` 检查课程和焊盘选择逻辑。再看[桌面联测](../../tests/desktop/test-workbench.mjs)如何校验选区、焦点和失效条件。

从 Git 查看两个版本之间的变化或文件改名前的历史，可以在仓库根目录执行以下命令。

```powershell
git log --reverse --oneline 6e5b6e4..7f0abd8
git log --reverse --oneline 7f0abd8..07654f6
git log --oneline --fixed-strings --grep="(AL-09)"
git log --follow --oneline -- ui/learning/learning.js
```

在线比较 [AJ 后续至 AK](https://github.com/Oarf203/Reda/compare/6e5b6e4b244afa0f604a3e059e6392baa32b8b30...7f0abd8ddfb42fe0ec228f0307ca38cdf4a77153) 或 [AK 至 AL](https://github.com/Oarf203/Reda/compare/7f0abd8ddfb42fe0ec228f0307ca38cdf4a77153...07654f6e917d2c1bb874a1f1ae0ec72b59eb8e0a)。

## 更早的专题

| 专题 | 资料 |
|---|---|
| AH | [对话](ah/AH-DIALOGUE.md) · [协调](ah/AH2-COORDINATION.md) · [授权](ah/AH3-TASKS.md) · [参考](ah/AH4-REFERENCES.md) · [核心修复](ah/AH5-CORE-FIXES.md) · [进度](ah/AH6-STATUS.md) · [审批](ah/AH7-APPROVALS.md) · [调研](ah/AH8-RESEARCH.md) |
| AC 至 AG | [交付工作流](AC-WORKFLOW.md) · [从零复测](AD-RVP02.md) · [AE 改动登记](../CHANGES.md) · [代理收敛](AF-CONVERGENCE.md) · [中断恢复](AG-RECOVERY.md) |
| Z 至 AB | [工程理解](Z-UNDERSTANDING.md) · [分级求解](AA-SOLVER.md) · [RVP-02](RVP-02.md) · [实时 EDA](AB-GATEWAY.md) |
| X、Y | [工程预审](X-PREFLIGHT.md) · [调度提案](y/Y-PROPOSAL.md) · [文献核查](y/Y-REFERENCES.md) · [实施计划](y/Y-PLAN.md) · [验收](y/Y-ACCEPTANCE.md) |
| V、W | [决策中心](VW-CABA.md) · [回放与预览](VW-ACCEPTANCE.md) |
| Q、T | [工程自动化](Q-AUTOMATION.md) · [决策](t/T-CABA.md) · [选料](t/T-PARTS.md) · [原理图](t/T-SCHEMATIC.md) · [布局布线](t/T-STRATEGY.md) · [铜箔](t/T-COPPER.md) · [装配](t/T-ASSEMBLY.md) · [外部复查](t/T-EXTERNAL.md) |

没有独立专题文档的改动可查[历史编号](../CHANGES.md#历史对照表)和[版本回顾](../HISTORY.md)。若早期提交号已查不到，见[原编号与主线提交对照](../HISTORY.md#旧提交号对照)。早期计划与参赛文案保存在[历史资料](../archive/)。
