# AM · 源码合并与目录整理

2026-12-31 · [版本索引](README.md) · [旧路径对照](AM-paths.csv) · [逐文件说明](../FILES.md) · [改动登记](../CHANGES.md)

## 合并边界

| 节点 | 可追溯的依据 |
|---|---|
| AJ | [v1.10.0](https://github.com/Oarf203/Reda/releases/tag/v1.10.0) 发布后，主线又在 [6e5b6e4](https://github.com/Oarf203/Reda/commit/6e5b6e4) 补上逐文件索引。这是本轮合并起点。 |
| AK | 11 个提交截至 [7f0abd8](https://github.com/Oarf203/Reda/commit/7f0abd8)，加入长对话分页和工程交付追溯。 |
| AL | 接续 AK 的 10 个提交截至 [07654f6](https://github.com/Oarf203/Reda/commit/07654f6)，加入紧凑布局、硬件学堂和回图核对。 |
| AM | 在 AL 上完成[目录迁移提交 ee74973](https://github.com/Oarf203/Reda/commit/ee74973b3c6ffa6684ae7512576d443f43c93b2b)，原提交顺序和历史标签保留。源码和 Windows 单文件版沿用 AL 的 v1.12.0。AJ 候选审查包保留在 v1.10.0。 |

[早期 PR 1](https://github.com/Oarf203/Reda/pull/1) 与 [PR 2](https://github.com/Oarf203/Reda/pull/2) 的旧分支提交号与合入后的提交号不同。逐项比对 Git 树后，两对内容各自一致。后续 [PR 3](https://github.com/Oarf203/Reda/pull/3) 和 [PR 4](https://github.com/Oarf203/Reda/pull/4) 已在主线历史中。

[v1.9.0 的原始校验表](https://github.com/Oarf203/Reda/releases/download/v1.9.0/SHA256SUMS.txt)仍列出当年的程序摘要，现存工程包用其中的 `MP4-FM-R1.zip` 行核对。核对 `MP4-FM-AJ-review.zip` 时使用 [v1.10.0 校验表](https://github.com/Oarf203/Reda/releases/download/v1.10.0/SHA256SUMS.txt)。核对当前 Windows 程序时使用 [v1.12.0 校验表](https://github.com/Oarf203/Reda/releases/download/v1.12.0/SHA256SUMS.txt)。

## 文件如何分类

整理前读取 AL 的 1,562 个跟踪文件。对照 Python 语法树、模块依赖、页面资源、文档链接、结构化数据、原生工程记录、图片尺寸、表格、压缩包及媒体元数据，核对原有 1,135 条文件说明和 427 个上游摘要。清点范围以 Git 索引为界。

| 类别 | 迁移数量 | 现在从哪里查 |
|---|---:|---|
| 文档 | 89 | [文档导航](../README.md)按操作、工程设计、架构、版本、证据和历史资料分组。顶层从 65 个文件收拢到 9 个。保留 [MP4](../AI-MP4-FM.md)、[逆变器](../INVERTER.md)和 [Archify](../ARCHIFY.md) 的固定入口，便于工程快照与组件说明继续引用。 |
| 界面 | 42 | [界面目录](../../ui/README.md)按功能组织。工作台和独立学堂保留原页面入口与脚本执行顺序。 |
| 脚本 | 29 | [维护脚本](../../scripts/README.md)区分日常检查和专题验收。专题程序集中到 [acceptance](../../scripts/acceptance/)，与基准套件摘要关联的用例和脚本保留原名与原路径。 |
| 测试 | 185 | [测试目录](../../tests/README.md)分为 9 个 Python 功能目录、前端与桌面。旧短名和新模块名都可通过隔离入口执行。 |

[R3 制造附件](../../projects/BREATH-555-R3/fab/)与原文档目录中的 BOM、Gerber、贴片坐标表逐字节一致。三份原件保留在工程内，测试改从工程取数。与具体板卡绑定的离线输入随工程保管。归档包与工程目录的比对结果见[核对原始文件](../../projects/README.md#核对原始文件)。

## 按 PCB 版次整理

AM-10 将 32 个位置调整到[对应工程](../../projects/README.md)，另为 AJ 补充单独入口。呼吸灯归入 24 项，包括历史资料、5 个离线输入、验收报告与原始 ZIP。逆变器初版需求 6 项放在 `history/initial-spec/`。播放器 AJ 的约束和检出规则 2 项放在自己的目录，与 309 段的 R1 原板分开。

本机新建项目默认不跟踪。样板的本机附件、工作台状态和生成目录不进入版本库。Reda 保留通用测试、跨工程回放与发行记录。R3 复核仅打包清单中的 19 个成员，便携版只抽取 8 个诊断输入。修改这些路径后，可用 `python -B -X utf8 scripts/check_repository.py --worktree` 核对工作树。

### AM-10 复核

- 逐项对照原有 1,582 个文件。32 项移动中，27 项原字节保留，5 份 Markdown 更新相对路径与说明。新增 AJ 工程说明后共 1,583 项，主索引 1,156 项，上游索引 427 项。
- 开启 Windows 自动换行，用不含本机工程的临时副本复核文件索引、版本、架构、离线诊断和工程路径。R1 通过 113 项摘要核对，R10 通过 46 项。AJ 离线重算得到 321 段走线，AK 核对原包 30 条摘要。
- Python 隔离回归共 1,854 项，通过 1,848 项，默认跳过 6 项。两组基准分别通过 40 项和 20 项，前端通过 111 项。未调用真实模型或原生 EDA，未做实物测试。

## 如何查旧路径

[路径表](AM-paths.csv)前 348 行数据对应最初的 345 次移动与 3 份内容合并，末尾新增 32 条 PCB 路径。经历两次调整的文件，最初路径和中间路径都直接指向最终位置。先搜旧文件名，例如 `docs/AA-SOLVER.md` 对应 `docs/versions/AA-SOLVER.md`。用第一条命令查看整次迁移，第二条命令可以跨过重命名继续查到原始提交。

```powershell
git show --stat --find-renames ee74973
git log --follow --oneline -- docs/versions/AA-SOLVER.md
```

本机 `dist/`、`tmp/`、`refs/`、`tools/`、虚拟环境、开发缓存、模型设置与项目的 `.pipeline/` 不属于公开仓库，位置见[本地数据](../FILES.md#本地数据位置)。

<a id="本轮复核"></a>

## AM-01 至 AM-09 的复核记录

| 检查 | 结果 |
|---|---|
| 文件索引与资源 | 共 1,582 个跟踪文件，[主索引](../FILES.md)列出 1,155 项，[上游索引](../architecture/ARCHIFY-FILES.md)列出 427 项。[检查脚本](../../scripts/check_repository.py)核对两份索引、相对链接、标题、48 个界面资源和上游摘要。 |
| 版本与架构 | 源码、桌面与锁文件一致。347 个引擎模块，1,605 条静态依赖。 |
| 引擎与回归 | Windows 独立检出并开启自动换行，运行 [49f7d8c](https://github.com/Oarf203/Reda/commit/49f7d8c) 的 1,850 项测试，通过 1,844 项，默认跳过 6 项。含 12 项[仓库检查与隔离回归](../../tests/maintenance/test_repository.py)。两组离线基准 40/40 和 20/20。 |
| 工作台与学堂 | 8 组 Node.js 测试共 111 项通过。隐藏的 WebView2 窗口使用隔离项目、模拟模型与本机模拟网关，记录 162 条通过结果，覆盖学堂交互、图上切换、来路核对和审批恢复。 |
| 工程快照 | MP4 R1 核验 113 个文件，逆变器 R10 核验 46 个文件。Windows 开启自动换行后，R3 原生文件逐字节检出，42 项回放与关联测试通过。 |
| 候选与交付 | AJ 已有审查目录回放 321 段布线。AK 原包核对 30 个摘要、4 个预览和 5 类失效情形，1,000 轮对话共 50 页。 |

默认跳过的检查中，另行运行了 Archify 的 Rust、C 和 C++ 分析以及 FreeCAD 的 STEP 往返检查。原生分析连续两轮均能清理超过 260 个字符的临时构建路径。其余四项依赖嘉立创 EDA，未执行。

复测命令见[维护脚本](../../scripts/README.md)和[回归测试](../../tests/README.md)。本轮未调用真实模型或原生 EDA 编辑器，未进行实物测试，未新增生产授权。
