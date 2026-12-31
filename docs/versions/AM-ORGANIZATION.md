# AM · 源码合并与目录整理

2026-12-31 · [版本索引](README.md) · [旧路径对照](AM-paths.csv) · [逐文件说明](../FILES.md) · [改动登记](../CHANGES.md)

## 合并边界

| 节点 | 可追溯的依据 |
|---|---|
| AJ | [v1.10.0](https://github.com/Oarf203/Reda/releases/tag/v1.10.0) 发布后，主线又在 [6e5b6e4](https://github.com/Oarf203/Reda/commit/6e5b6e4) 补上逐文件索引。这是本轮合并起点。 |
| AK | 11 个提交截至 [7f0abd8](https://github.com/Oarf203/Reda/commit/7f0abd8)，加入长对话分页和工程交付追溯。 |
| AL | 接续 AK 的 10 个提交截至 [07654f6](https://github.com/Oarf203/Reda/commit/07654f6)，加入紧凑布局、硬件学堂和回图核对。 |
| AM | 在 AL 上完成[目录迁移提交 ee74973](https://github.com/Oarf203/Reda/commit/ee74973b3c6ffa6684ae7512576d443f43c93b2b)，原提交顺序和历史标签保留。源码字段维持 v1.12.0。Windows 下载和带校验表的 AJ 审查包保持 v1.10.0。 |

[早期 PR 1](https://github.com/Oarf203/Reda/pull/1) 与 [PR 2](https://github.com/Oarf203/Reda/pull/2) 的旧分支提交号与合入后的提交号不同。逐项比对 Git 树后，两对内容各自一致。后续 [PR 3](https://github.com/Oarf203/Reda/pull/3) 和 [PR 4](https://github.com/Oarf203/Reda/pull/4) 已在主线历史中。

## 文件如何分类

整理前读取 AL 的 1,562 个跟踪文件。对照 Python 语法树、模块依赖、页面资源、文档链接、结构化数据、原生工程记录、图片尺寸、表格、压缩包及媒体元数据，核对原有 1,135 条文件说明和 427 个上游摘要。清点范围以 Git 索引为界。

- 文档顶层从 65 个文件收拢到 9 个。[操作指南](../guides/)、[工程设计](../engineering/)、[架构](../architecture/)、[版本专题](README.md)、[实测记录](../proofs/)和[历史资料](../archive/)分开查阅。保留 [MP4](../AI-MP4-FM.md)、[逆变器](../INVERTER.md)和 [Archify](../ARCHIFY.md) 的固定入口，避免改动快照内的引用。
- [界面](../../ui/README.md)按功能移动 42 个文件，保留两个页面入口及原脚本执行顺序。测试按 [9 个 Python 功能域、前端和桌面](../../tests/README.md)分开。
- 18 个专题验收程序和配套文件集中到 [scripts/acceptance](../../scripts/acceptance/)。与基准套件摘要关联的用例和脚本保留原名与原路径。
- [R3 制造附件](../../projects/BREATH-555-R3/fab/)与原文档目录中的 BOM、Gerber、贴片坐标表逐字节一致。原件保留在工程内，测试改从工程取数。独立示例和带版次的工程内相同的输入保留各自副本。
- [路径表](AM-paths.csv)记录本轮 345 次移动与 3 份内容合并。定位旧提交时可先按旧文件名找现路径，再用 `git log --follow -- 现路径` 追查。此表是 AM 整理时的快照。下列命令可直接查看这次迁移及单个文件的历史。

```powershell
git show --stat --find-renames ee74973
git log --follow --oneline -- docs/versions/AA-SOLVER.md
```

本机 `dist/`、`tmp/`、`refs/`、`tools/`、虚拟环境、开发缓存、模型设置与项目的 `.pipeline/` 不属于公开仓库，位置见[本地数据](../FILES.md#本地数据位置)。

## 本轮复核

| 检查 | 结果 |
|---|---|
| 文件索引与资源 | [检查脚本](../../scripts/check_repository.py)逐项核对文件、内部链接、标题和 UI 资源。[上游 427 份文件](../architecture/ARCHIFY-FILES.md)按原摘要核验，四项提取调整单独标记。 |
| 版本与架构 | 源码、桌面与锁文件一致。347 个引擎模块，1,605 条静态依赖。 |
| 引擎与回归 | 原有 1,838 项中通过 1,832 项、跳过 6 项。新增 8 项[仓库检查反例](../../tests/maintenance/test_repository.py)通过。两组离线基准 40/40 和 20/20。 |
| 工作台与学堂 | 8 组 Node.js 测试共 111 项通过。隐藏 WebView2 使用隔离项目、模拟模型与本机模拟网关，通过学堂交互、图上切换、来路核对和审批恢复。 |
| 工程快照 | MP4 R1 核验 113 个文件，逆变器 R10 核验 46 个文件。R3 复验离线输入及制造文件读取。 |
| 候选与交付 | AJ 已有审查目录回放 321 段布线。AK 原包核对 30 个摘要、4 个预览和 5 类失效情形，1,000 轮对话共 50 页。 |

复测命令见[维护脚本](../../scripts/README.md)和[回归测试](../../tests/README.md)。本轮未调用真实模型或原生 EDA 编辑器，未进行实物测试，未新增生产授权。
