# Reda 逐文件说明

按仓库根目录列出路径和职责。点击路径可在 GitHub 打开原文件。按 Ctrl+F 搜索文件名、工序、专题号或关键词。查旧名称请打开[目录迁移对照](versions/AM-paths.csv)，追溯实现和验证请看[版本索引](versions/README.md)。

[界面](#界面) · [引擎](#引擎与工程) · [代理](#代理与工序) · [PCB](#aj-四层自动布局布线) · [工序模板](#工序模板) · [脚本](#评测脚本与基线) · [回归测试](#回归测试) · [文档与样例](#文档与样例) · [硬件工程](#项目目录) · [参考资料](#参考资料) · [本地数据](#本地数据位置) · [核对索引](#核对文件索引)

Archify 的本地入口、样例和测试列在[本地图解](#archify-本地图解)。上游文件按用途分组，见[Archify 逐文件说明](architecture/ARCHIFY-FILES.md)和[带摘要的来源清单](../third_party/archify/UPSTREAM.json)。运行数据、构建缓存和下载包不属于源码索引。

## 按任务查找

| 要查的问题 | 从哪里开始 |
|---|---|
| 桌面操作如何进入 Python | [界面](#界面) 的 `ui/app.js` → `shell/src/main.rs` → [引擎与工程](#引擎与工程) 的 `reda/engine/dashboard.py`。 |
| 模型如何选用工具 | [代理与工序](#代理与工序) 中先看 `conversations.py` 选择代理和模型，再看 `orchestrator.py` 分派工具、`providers.py` 发出请求。 |
| 技能为何未出现或无法调用 | 先查[技能引擎](#技能引擎-n-01n-10)的工序范围、版本和手动限制，再查[代理偏好](#本地数据位置)与模型的数据范围。具体操作见[技能使用说明](guides/SKILL-ENGINE.md)。 |
| 如何从需求走到工程交付 | [项目工作流](#项目工作流-h-01h-08) 负责阶段衔接，[参考检索](#参考设计检索-f-01f-08) 负责证据交接，[统一硬件模型](#统一硬件模型与模块组合) 负责工程读取与候选变更。 |
| 一份交付来自哪次委托、是否仍为同版 | [AK 操作与验收](versions/AK-TRACE.md)。先看 `turn_evidence.py` 的原回执和 `turn_trace.py` 的关联，再查 `delivery_review.py` 的版本核对。 |
| 新建项目如何选择协作方式，绘图后如何继续 | [AM 设计协作与绘图恢复](versions/AM-WORKFLOW.md) · [工作台操作](guides/WORKBENCH.md#选择设计协作方式) |
| 想改课程、出题或图上的互动 | [硬件学堂](versions/AL-LEARNING.md)。先看 `hardware-lessons.js`，再按需修改 `hardware-labs.js`、`hardware-figures.js` 和 `learning.js`。 |
| 如何核查板上连接和性能 | 分别查[逻辑拓扑](#电路分析与手册)、[铜箔与布线](#pcb-布局布线与机械协同)、[逆变器分析](#单相逆变器-m-01m-10)和[工程视图](guides/ENGINEERING-VIEW.md)。 |
| 如何复现问题 | 从[回归测试](#回归测试)找对应模块，用[评测脚本与基线](#评测脚本与基线)比较结果。 |

按改动编号查阅[改动编号对照表](CHANGES.md)。执行引擎从 D-01 开始，逆变器分析从 M-01 开始。工序 P 编号的显示规则见[工序模板](#工序模板)。

## 安全中心

「工作区设置 → 安全中心」管理全局、项目和当前代理的策略、审批及最近 100 条操作记录。审批通过后重新执行原操作。单次审批绑定具体请求指纹，任务授权限同一后台任务的重试链，项目授权限当前代理和请求资源。停止按钮或窗口内 Ctrl+Alt+Esc 使旧任务授权失效。点击原位置或安全中心的「恢复运行」并确认后可重新发起任务，不自动重试。已发出的网络请求无法撤回。策略变更可能中断其他在途调用。

AC 系列起，保存策略前可先预览差异与受影响授权，等价策略不重置审批，只有受影响的授权会失效。新建项目时可单独勾选「允许常规项目草稿」（30 天、限本项目主代理和创建时已有工序）或选择已配置的云端模型并确认外发范围，两项默认均不选。审批通过后，带断点的请求可在安全中心点「继续此任务」续跑同一任务；续跑绑定项目、代理、任务、模型、输入与审批，领取一次后失效，不重放已成功步骤。

模型配置可选仅问题、工序上下文或完整历史范围。仅问题模式不执行工具。工序模式包含当前证据、角色、选中的旧版指令及允许的工具返回值，排除历史问答和旧交接。技能包推荐、读取和计算工具仅在完整范围下可用。权限控制覆盖应用已接入的入口，请勿把凭据写入问题、记忆或工程证据。

## 工作台操作

- 左栏顶部「全部项目」管理置顶与分组，「＋ 新建项目」展开后填写名称和模型方案，并可选新项目安全选项（常规草稿预授权或指定云端模型授权）。「工作区设置」收纳安全中心、模型设置、回收站、诊断、实时 EDA 和壁纸。「停止」固定在左栏底部。
- 「工作区设置」旁显示当前版本，悬停查看实际运行路径。新建模型配置默认「自动」，旧配置不变；详见 [AF 的协议选择和待确认项](versions/AF-CONVERGENCE.md)。
- 中栏工序头显示当前工序状态、上一/下一工序和「运行 Pn」。项目主代理的工序头显示通过进度、「决策台账」和「检查报告」。
- 选择项目主代理或某道工序，打开「技能与插件 → 能力管理」。技能页统一列出内置指令、自建指令、文件扩展和技能包，支持搜索、预览、自测、风险提示、调用记录与反馈、版本激活/对比/回退/卸载、失效版本迁移、选择性导入和删除自建指令；每个代理最多勾选四项，保存时可复制到其他代理。
- 「能力管理 → 插件」按当前代理列出内置工具，按只读、写入、检查、流程分组并显示说明；取消勾选后保存即可停用。后台分析仍受只读限制，此处不加载外部可执行插件。
- 「能力管理 → 预设」保存当前代理的能力组合，可应用到其他代理或设为新项目的全局默认值；「记录」页汇总调用、反馈和标记版本，并显示项目级与全局管理变更记录。
- 「代理」弹层设置代理模型、职责、记忆和会话分段。
- 左栏「＋ 新建工序」可选模板，表单显示模板默认技能与停用插件。所有工序可从工序头「⋯」菜单或右键编辑名称、模板与位置；自定义工序可删除，内置工序确认后可停用，并在「工作区设置 → 回收站」恢复。内置工序内部键保留且不复用，编号随当前工序序列重排；有输出或检查记录的工序只能归档，不能彻底删除。
- 「工作区设置 → 回收站」可查看、复制项目根目录和各条目的路径。移入回收站只做归档，不移动文件；工序显示输出目录，没有输出目录时显示工序目录库的位置。点击「清空回收站」先核对清单，可取消或返回恢复。**确认永久删除会直接删除清单中的整个项目目录，包括对话、工程文件和本地快照，不经过系统回收站。** 未归档项目中的内置工序和有输出、检查或派工记录的自定义工序将保留；占用、权限或链接等错误会逐项提示。
- 右栏页签为「文件」「证据」「动态」。「动态」合并后台任务、共享需求与变更和最近运行记录，可按类别筛选。
- 对话发送后立即显示本轮问题并释放输入框，不等模型响应；断流或历史同步失败时先核对消息，不自动重发。「查看更早消息」可跨段翻阅，「搜索对话」在当前项目、当前代理内跨段查找。检查报告可查看各工序的交付草稿（`refs/refs.md`、`spec.md`、`arch.md`、`power.md`、`parts.csv` 等）及版本、路径，手工修改的文件标为待复核；草稿不是原生网表或签核。原理图面板可预览并保存 L0/L1 分级草图。
- 右栏「设计工具」打开工程工具窗口，按设计（设计流程、参考检索、工程索引）、记录（时间线）和诊断（断点检查、环境体检、离线评测）分组。「动态 → 运行记录 → 完整时间线」和「工作区设置 → 诊断」直接打开对应页。
- 工程视图停靠时，BOM、电路拓扑、对比与复用和 PCB 布局布线以面板覆盖对话栏，工程视图仍可操作，Esc 关闭。工程视图未停靠时改为弹窗。
- 检查结果标记包含状态和来源，例如「离线几何计算」「离线联合检查」「立创原生复验」「立创原生 DRC」「副本回读」。副本回读或单项通过不代表整板验收。
- Ctrl+K 或顶部「命令」打开命令面板，可搜索运行工序、跳转工序或项目、打开分析和设计工具等操作。下拉菜单支持 Esc 和方向键。

## 本地数据位置

用户配置目录默认是 `~/.reda`，可用 `REDA_CONFIG_HOME` 更改。项目根目录由 `REDA_PROJECTS` 指定。未指定时，开发版读取仓库下的 `projects/`，Windows 单文件版使用 `%LOCALAPPDATA%\Reda\projects`。下表中的路径按所在目录分别列出。

| 所在目录 | 相对路径 | 内容 |
|---|---|---|
| 开发目录 | `projects/<工程名>/` | 板级需求、图纸、物料、约束、检查与归档。本机附件在工程内的 `.local/`，生成结果写入工程内的 `out/`。 |
| 开发目录 | `dist/` | 本机构建、发行清单和校验表绑定的发行附件。公开下载以 GitHub Releases 的附件为准。 |
| 开发目录 | `tmp/` | 临时工作材料和导出中间文件，清理前先核对是否还在使用。 |
| 开发目录 | `refs/`、`tools/` | 本机参考工程与外部工具。仓库中可公开的背景材料在 `docs/refs/`。 |
| 开发目录 | `.vendor/`、`.venv/` | 本机第三方源码及 Python 虚拟环境，随仓库分发的组件单独放在 `third_party/`。 |
| 开发目录 | `shell/target/` | Cargo 的调试、发行构建和依赖缓存。开发版可执行文件仍需配套源码与环境。 |
| 用户配置 | `providers.json`、`project-model-scheme.json`、`model-health.sqlite3` | 模型配置与环境变量名或 Windows 当前用户加密的密钥、新建项目的模型方案、端点冷却与恢复记录。请勿分享配置文件。 |
| 浏览器或桌面 WebView2 | `localStorage` 的 `reda.learning.v1` | 最近课程 ID、每题答题状态。跨项目共用，独立网页另存，不含工程器件信息。 |
| 用户配置 | `security.sqlite3` | 策略、审批指纹、停止状态、审计记录，以及短期续跑断点和重试帧。 |
| 用户配置 | `skills.json`、`skills/*.json` | 界面新建的短指令和用户手动放入的旧版 JSON 技能。 |
| 用户配置 | `skill-engine.sqlite3` | 外部技能快照、激活版本、切换历史、管理变更审计、读取与计算记录、人工反馈。内置硬件技能随源码提供。 |
| 用户配置 | `agent.sqlite3` | 按项目、代理和任务隔离的虚拟草稿、工具证据和分析计划。 |
| 用户配置 | `references/<项目摘要>/` | `index.sqlite3` 保存参考索引、隔离候选、固定模块包和项目模块。目录中另有参考文件快照。 |
| 用户配置 | `module-library/<工作区摘要>/` | 仅保存经授权共享的逻辑模块包。按项目父目录隔离，撤回后停止新导入。 |
| 项目 | `reuse/`、`candidates/design-*/` | 按工序保存的双项目计划，以及复核后单独生成的逻辑网表、配置、物料和来源记录。 |
| 用户配置 | `canvas/<项目摘要>/` | 立创查看会话的归属和版本记录。 |
| 用户配置 | `lessons.sqlite3`、`observations.sqlite3` | 前者保存跨项目工序经验，后者登记 H-08 按项目隔离的交付观察。 |
| 用户配置 | `skill-defaults.json`、`capability-presets.json`、`capability-templates.json` | 按工序模板保存默认技能与插件、能力预设和用户自定义工序模板。 |
| 项目 | `engineering/`、`refs/`、`parts/catalog.json` | 导入工程和副本、F-06 参考交接材料、项目自备的器件与报价资料。 |
| 项目内 `.pipeline/` | `P*.json`、`catalog.sqlite3`、`archived.json` | 工序状态、自定义工序与内置工序位置/停用覆盖、项目回收站标记。 |
| 项目内 `.pipeline/` | `stage-audit.jsonl` | 工序新建、编辑、移动、停用、恢复与彻底删除记录。 |
| 项目内 `.pipeline/` | `extensions.json`、`library-audit.jsonl` | 按代理保存已选技能及停用工具，技能包选择绑定根技能和全部依赖的摘要；管理操作记录追加到审计日志。 |
| 项目内 `.pipeline/` | `conversations.sqlite3`、`shared.sqlite3`、`ledger.jsonl` | 对话、代理、后台任务与记忆，共享记录、变更与交付草稿清单，以及决定台账。 |
| 项目内 `.pipeline/` | `operations.db`、`checkpoints.json`、`boards/` | 运行时间线和模型用量、专业检查的复用条件、板级索引缓存。 |
| 项目内 `.pipeline/` | `edit-journal.sqlite3`、`version-policy.sqlite3`、`versions.git` | 副本写入和待对账记录、版本策略、本地 Git 快照。 |

备份项目时保留隐藏的 `.pipeline/`。只复制项目目录不会带走本机已安装的外部技能、审批或代理草稿。参考索引和部分调用记录按项目路径区分，换路径后要重新核对来源与可用版本。

## 仓库与发布

| 文件 | 用途 |
|---|---|
| [`.gitignore`](../.gitignore) | 排除本地工程、运行数据、配置与构建缓存。 |
| [`LICENSE`](../LICENSE) | 项目 MIT 授权条款。 |
| [`README.md`](../README.md) | GitHub 首页入口，区分源码版、Windows 下载、工程样板，按用途定位操作、实现与验证。 |
| [`requirements-datasheet.txt`](../requirements-datasheet.txt) | 本地 PDF 文本与表格提取的可选依赖 pdfplumber。 |
| [`requirements-pcb.txt`](../requirements-pcb.txt) | PCB 几何计算与四层布线依赖 Shapely、NumPy。 |
| [`reda/README.md`](../reda/README.md) | 从桌面命令追踪到引擎、代理、工序、工程检查和交付的模块入口及依赖检查。 |
| [`shell/.gitignore`](../shell/.gitignore) | 忽略 Rust 构建和生成目录。 |
| [`shell/Cargo.lock`](../shell/Cargo.lock) | 锁定 Rust 依赖的具体版本，随发布脚本更新桌面包自身版本。 |
| [`shell/Cargo.toml`](../shell/Cargo.toml) | 声明 Rust 包、产品版本、依赖和构建特性。 |
| [`shell/build.rs`](../shell/build.rs) | 调用 Tauri 构建辅助程序。 |
| [`shell/icons/icon-small.svg`](../shell/icons/icon-small.svg) | 16–24 px 用的简化图标：走线加粗、焊盘实心、无钻孔。 |
| [`shell/icons/icon.ico`](../shell/icons/icon.ico) | Windows 程序图标，含 16–256 px 共 9 个尺寸，由 `scripts/build-icon.py` 生成，勿手改。 |
| [`shell/src/main.rs`](../shell/src/main.rs) | 窗口启动、Python 子进程调用、流式消息通道。 |
| [`shell/tauri.conf.json`](../shell/tauri.conf.json) | 桌面产品版本、应用标识、窗口尺寸（默认 1280×800，最小 960×600）与前端资源路径。 |

[开发命令和构建脚本](#评测脚本与基线) · [版本与发布](VERSIONING.md)

## Archify 本地图解

[Archify 3.4.0](../third_party/archify/README.md) 的上游文件由 [UPSTREAM.json](../third_party/archify/UPSTREAM.json) 逐项记录路径和 SHA-256，保留原许可和第三方声明。下表列出 Reda 在该目录中维护的文件。另有[上游 427 个文件的中文职责索引](architecture/ARCHIFY-FILES.md)。

| 文件 | 用途 |
|---|---|
| [`third_party/archify/.gitattributes`](../third_party/archify/.gitattributes) | 避免 Git 转换文件行尾，保持校验所用的原始字节。 |
| [`third_party/archify/README.md`](../third_party/archify/README.md) | 记录提取范围、上游修改、许可位置和本地测试方法。 |
| [`third_party/archify/UPSTREAM.json`](../third_party/archify/UPSTREAM.json) | 登记上游来源、版本、文件摘要及修改前的摘要，供打包核验。 |
| [`third_party/archify/package.json`](../third_party/archify/package.json) | 声明本地模块入口、Node.js 要求、测试和查看器构建命令。 |
| [`third_party/archify/index.mjs`](../third_party/archify/index.mjs) | 为本地调用提供图解校验、渲染和导出接口。 |
| [`third_party/archify/analysis.mjs`](../third_party/archify/analysis.mjs) | 在本地分析源码结构与依赖，分析时不执行目标项目。 |
| [`third_party/archify/cli.mjs`](../third_party/archify/cli.mjs) | 解析图解和源码分析命令，处理输入、输出及覆盖摘要。 |
| [`third_party/archify/examples/review.workflow.json`](../third_party/archify/examples/review.workflow.json) | 用原理图评审步骤演示工作流图的节点与分支。 |
| [`third_party/archify/examples/review.archify.md`](../third_party/archify/examples/review.archify.md) | 用中文评审说明演示带图解的 Markdown 文档。 |
| [`third_party/archify/test/core.test.mjs`](../third_party/archify/test/core.test.mjs) | 验证图解核心、命令行、渲染与源码分析。 |
| [`third_party/archify/test/browser.test.mjs`](../third_party/archify/test/browser.test.mjs) | 在浏览器中检查生成的查看器和图解交互。 |

## 界面

[界面维护说明](../ui/README.md)列出两个页面的依赖关系。下表按目录分组，实际脚本和样式加载顺序由 [index.html](../ui/index.html) 与 [learn.html](../ui/learn.html) 决定。

### 页面入口与基础样式

| 文件 | 用途 |
|---|---|
| [`ui/README.md`](../ui/README.md) | 工作台和独立学堂的脚本依赖、界面分区、样式资源与前端复测入口。 |
| [`ui/app.js`](../ui/app.js) | 启动与项目树、紧凑工序头、折叠输入、搜索、证据与动态页、交付草稿、草图预览和学习上下文。 |
| [`ui/icon.svg`](../ui/icon.svg) | Reda 图标：字母 R 画成一条 45° 倒角走线，连接两个金色通孔焊盘，底色为应用青绿。用于 32 px 以上尺寸、左栏标志和页面图标。 |
| [`ui/index.html`](../ui/index.html) | 三栏工作台、工程视图、学习页签和管理弹窗，按依赖顺序加载学堂、交付、追溯、分段与聊天脚本。 |
| [`ui/layout.css`](../ui/layout.css) | 工序头、相邻导航、可展开的检查输入、窄栏操作、项目创建、动态页、分析面板和命令面板。 |
| [`ui/learn.html`](../ui/learn.html) | 浏览器本地入口，限制资源来源，复用桌面课程和实验，无需 Tauri。 |
| [`ui/controls.js`](../ui/controls.js) | 工作台共用的表单控件、折叠详情和异步请求有效性检查。 |
| [`ui/state.js`](../ui/state.js) | 按项目与稳定工序键保存草稿和当前请求，按帧合并文字显示，刷新工具进度，过滤迟到消息并保留结束前的文字。 |
| [`ui/style.css`](../ui/style.css) | 工作台基础布局、表单、状态与模型卡片的通用样式。 |
| [`ui/tokens.css`](../ui/tokens.css) | 强调色、状态色和圆角变量，状态标记样式。各主题只覆盖这些变量。 |

### 工作区与设置

| 文件 | 用途 |
|---|---|
| [`ui/workspace/decisions.js`](../ui/workspace/decisions.js) | 「待决定 · 查证与修复」面板：工程预审、决策中心、许愿与参考、器件与订单、层叠与布线、铺铜与装配等只读预览入口。 |
| [`ui/workspace/library.css`](../ui/workspace/library.css) | 工作区设置、菜单、管理窗口、技能正文与附件预览、工程工具窗口样式。 |
| [`ui/workspace/library.js`](../ui/workspace/library.js) | 能力管理弹窗（技能、插件、预设、记录页签）、停靠分析面板、技能选择与版本操作、预览自测、反馈、插件开关、默认值与预设、删除确认与回收站。 |
| [`ui/workspace/operations.js`](../ui/workspace/operations.js) | 组织设计流程、逆变器波形和工况、参考检索、工程索引、时间线、断点检查、环境体检与离线评测。 |
| [`ui/workspace/palette.js`](../ui/workspace/palette.js) | Ctrl+K 命令面板，按项目、工序和画布状态生成命令。未选项目也能打开硬件学堂。 |
| [`ui/workspace/providers.js`](../ui/workspace/providers.js) | 编辑模型、接口参数和工序分配方案，展示健康状态。 |
| [`ui/workspace/security.js`](../ui/workspace/security.js) | 安全中心的审批、策略差异预览与保存、待续跑任务、记录，全局停止及 Ctrl+Alt+Esc。 |
| [`ui/workspace/timeline.js`](../ui/workspace/timeline.js) | 展示项目及工序时间线、用量汇总和待核对的工程副本。 |
| [`ui/workspace/versions.js`](../ui/workspace/versions.js) | 版本保留方式、历史预览、差异与恢复。 |
| [`ui/workspace/workbench.css`](../ui/workspace/workbench.css) | 项目与任务页、分析窗口、PCB 分组按钮和低窗口下的对话工具栏。 |
| [`ui/workspace/workbench.js`](../ui/workspace/workbench.js) | 多项目标签、全部项目与任务、模型分配和费用，器件引用、位号回链、查询跟随及学习页签恢复。 |

### 对话与交付追溯

| 文件 | 用途 |
|---|---|
| [`ui/chat/archify.css`](../ui/chat/archify.css) | 图解卡片、预览弹窗和导出菜单样式。 |
| [`ui/chat/archify.js`](../ui/chat/archify.js) | 对话图解卡片、本地预览与导出；只接收 workflow 和 architecture，不开放脚本、文件路径或源码分析。 |
| [`ui/chat/chat-actions.css`](../ui/chat/chat-actions.css) | 对话卡片布局、主题、选择状态与提交反馈。 |
| [`ui/chat/chat-actions.js`](../ui/chat/chat-actions.js) | 根据本机待办显示问题、封装提示、写入预览、单次审批和人工评审入口。 |
| [`ui/chat/chat-history.js`](../ui/chat/chat-history.js) | 显示当前段、归档、交接和回执，按游标翻页，按轮次追加入库的新回复并保留阅读位置。 |
| [`ui/chat/chat.js`](../ui/chat/chat.js) | 区分提问者与回复，处理代理选择、记忆、历史、流式发送、恢复、图纸引用、交付卡和来路侧栏入口。 |
| [`ui/chat/tool-progress.js`](../ui/chat/tool-progress.js) | 渲染工具实时进度、查料命中和停止阶段、重试、耗时与历史回执。 |
| [`ui/chat/turn-deliveries.js`](../ui/chat/turn-deliveries.js) | 渲染方案、草稿和候选交付卡，按步骤核对当前版本和报告，从候选详情进入 DRC 与 CAM 课。 |
| [`ui/chat/turn-inspector.css`](../ui/chat/turn-inspector.css) | 设置只读侧栏、交付卡、关联条目、文件预览和搜索结果的布局，适配三种主题。 |
| [`ui/chat/turn-inspector.js`](../ui/chat/turn-inspector.js) | 在独立侧栏查看原文、关联轮次、工序委托、消息和分段目录，维护返回栈并丢弃过期结果。 |

### 工程视图与实时观察

| 文件 | 用途 |
|---|---|
| [`ui/engineering/autoboard.js`](../ui/engineering/autoboard.js) | 显示四层候选，切换图层、按网高亮并按选定方案生成或打开工程。 |
| [`ui/engineering/boardview.css`](../ui/engineering/boardview.css) | 板图、交互式装配表与制造预检结果的样式。 |
| [`ui/engineering/boardview.js`](../ui/engineering/boardview.js) | 渲染板级几何，联动物料、差异与制造预检定位。 |
| [`ui/engineering/canvas.css`](../ui/engineering/canvas.css) | 图纸停靠、分隔条、最大化与器件操作。窄栏下协调搜索框、列表与详情的布局。 |
| [`ui/engineering/canvas.js`](../ui/engineering/canvas.js) | 工程文档、选区与联动会话，检查画布同步版本。单选时传递学习快照。返回前复核原焊盘行，保留器件引用和跨图定位。 |
| [`ui/engineering/drawing-surface.js`](../ui/engineering/drawing-surface.js) | 处理画布图像、缩放与选取、分栏拖动和最大化。 |
| [`ui/engineering/gateway.css`](../ui/engineering/gateway.css) | 实时 EDA 连接对话框和观察视图样式。 |
| [`ui/engineering/gateway.js`](../ui/engineering/gateway.js) | 「工作区设置 → 实时 EDA」连接对话框：本机端口与令牌授权、观察、系统库检索和局部视图；连接不跨弹窗保留。 |
| [`ui/engineering/inspector.js`](../ui/engineering/inspector.js) | BOM 与替代料核对、交互式装配图入口、电路拓扑、工程对比、模块匹配与组合、立创查看会话管理。 |
| [`ui/engineering/module-fields.js`](../ui/engineering/module-fields.js) | 计算选区边界，编辑端口与报告，提取、复核并确认参考模块。 |
| [`ui/engineering/module-library.js`](../ui/engineering/module-library.js) | 独立模块库、单次共享审批、导入、撤回、已存计划和组合缺口检索入口。 |
| [`ui/engineering/pcb.js`](../ui/engineering/pcb.js) | PCB 布局布线工作台：重算、版本比较与差异图、交互式装配图、联合检查、原生 DRC 与 DFM 预检、原理图重排和 FreeCAD 导出，结果带来源标记。 |
| [`ui/engineering/understanding.css`](../ui/engineering/understanding.css) | 工程理解弹窗与报告样式。 |
| [`ui/engineering/understanding.js`](../ui/engineering/understanding.js) | 「工程理解」弹窗：选择本机图纸与资料，查看只读解析、对照结果与未验证项。 |

### 离线硬件学堂

| 文件 | 用途 |
|---|---|
| [`ui/learning/hardware-figures.js`](../ui/learning/hardware-figures.js) | 根据当前参数绘制 SVG 电路、充电曲线、封装和回流图，附文字描述。 |
| [`ui/learning/hardware-labs.js`](../ui/learning/hardware-labs.js) | 十项实验的控件、单位、默认值、范围与步长验证、教学公式和适用条件。 |
| [`ui/learning/hardware-lessons.js`](../ui/learning/hardware-lessons.js) | 15 课、术语、案例、练习解析、搜索与推荐。按打开时的焊盘快照出认网题，单独管理本机进度。 |
| [`ui/learning/learning.css`](../ui/learning/learning.css) | 学堂的侧栏、阅读器、独立页面、窄屏目录、实验控件、错题反馈与主题样式。 |
| [`ui/learning/learning.js`](../ui/learning/learning.js) | 空工作区引导、推荐卡、目录和课程阅读器。处理拖动、案例切换、术语、答题、复习和认网后的焊盘定位。 |

### 界面主题

| 文件 | 用途 |
|---|---|
| [`ui/themes/ark.css`](../ui/themes/ark.css) | 方舟主题的信号色、工序标记、点阵背景和提问区分。 |
| [`ui/themes/glass.css`](../ui/themes/glass.css) | 默认玻璃主题的三栏尺寸、输入区、提问与回复区分、交付提示和响应式样式。 |
| [`ui/themes/icon-ark.svg`](../ui/themes/icon-ark.svg) | 方舟风格主题的图标变体：信号黄底、黑色走线与焊盘。 |
| [`ui/themes/pixel.css`](../ui/themes/pixel.css) | 像素主题的控件、纹理、选中状态和按角色区分的聊天内容。 |

## 引擎与工程

| 文件 | 用途 |
|---|---|
| [`reda/checks/drc.py`](../reda/checks/drc.py) | 验证 PCB DRC 状态、计数和违规明细一致性。 |
| [`reda/checks/study.py`](../reda/checks/study.py) | 数值工况扫描、硬约束筛选和多方案加权排序。 |
| [`reda/checks/selection.py`](../reda/checks/selection.py) | 按给定门控行为、供电范围、必选条件和单价数量核对候选与分组合计。 |
| [`reda/checks/engineering.py`](../reda/checks/engineering.py) | 供电、功耗、封装、布局和制造包五个检查器。 |
| [`reda/checks/netlist.py`](../reda/checks/netlist.py) | 逐引脚对照导出网表与设计意图。 |
| [`reda/core/arguments.py`](../reda/core/arguments.py) | 工具参数的基础类型、必填项、未知字段与参考检索参数校验。 |
| [`reda/core/capabilities.py`](../reda/core/capabilities.py) | 保留旧的能力目录导入路径，实际汇总由 application 层完成。 |
| [`reda/application/capabilities.py`](../reda/application/capabilities.py) | 从主代理、工序、硬件工具和 H-05 技能声明汇总只读能力目录。 |
| [`reda/core/contracts/__init__.py`](../reda/core/contracts/__init__.py) | 定义项目、代理、执行上下文和工具、证据、变更与复验的数据契约。 |
| [`reda/core/contracts/operations.py`](../reda/core/contracts/operations.py) | 维护工具字段、工作流和硬件操作权限，供注册和安全分级共同读取。 |
| [`reda/core/config.py`](../reda/core/config.py) | 按当前配置根目录定位模型与全局数据。 |
| [`reda/core/preferences.py`](../reda/core/preferences.py) | 按工程和代理读取技能与插件开关。 |
| [`reda/core/database.py`](../reda/core/database.py) | 统一 SQLite 连接、只读模式、超时、提交、回滚和关闭。 |
| [`reda/core/http.py`](../reda/core/http.py) | 禁止带凭据或受限内容的请求自动重定向。 |
| [`reda/core/text.py`](../reda/core/text.py) | 为技能匹配和历史检索切分中文词组与英文标识。 |
| [`reda/core/version.py`](../reda/core/version.py) | 里程碑与字母序号到产品版本的换算，供引擎、桌面换版脚本、网关与便携包共同使用。 |
| [`reda/core/pagination.py`](../reda/core/pagination.py) | 按字符偏移和 JSON 编码长度生成限长摘录。 |
| [`reda/core/expression.py`](../reda/core/expression.py) | 在节点数和长度限制内解释数值表达式，拒绝任意代码。 |
| [`reda/core/paths.py`](../reda/core/paths.py) | 限制工程相对路径、隐私文件、扩展名和链接。 |
| [`reda/core/digest.py`](../reda/core/digest.py) | 计算原始字节、结构化数据、计划与审批策略的 SHA-256，保留各自的序列化规则。 |
| [`reda/core/graph.py`](../reda/core/graph.py) | 共用图遍历与并查集，边的含义和判定条件由调用方决定。 |
| [`reda/core/jsonio.py`](../reda/core/jsonio.py) | 严格读取 JSON、拒绝重复键并原子写回。 |
| [`reda/core/locks.py`](../reda/core/locks.py) | 跨进程工程写锁和任务存活锁。 |
| [`reda/core/security.py`](../reda/core/security.py) | 识别动作等级和只读历史接口，检查项目路径、代理权限和审批指纹，处理撤权、停止与审计。 |
| [`reda/engine/__main__.py`](../reda/engine/__main__.py) | `python -m reda.engine` 命令行入口。 |
| [`reda/engine/dashboard.py`](../reda/engine/dashboard.py) | 校验项目范围和操作权限，分派桌面请求，包括历史分页、来路查询、交付核对、技能预览、续跑与设置写入。 |
| [`reda/engine/delivery_review.py`](../reda/engine/delivery_review.py) | 按轮次和步骤核对草稿或候选板当前版本，检查源工程、约束和报告绑定，返回限定类型的只读预览。 |
| [`reda/engine/project_view.py`](../reda/engine/project_view.py) | 读取桌面项目树、原生工程和交付物索引，按版本返回工序状态，倒序分页读取决策台账。 |
| [`reda/engine/files.py`](../reda/engine/files.py) | 文件栏目录跳转、预览、链接路径校验，以及交付草稿与分级草图索引。 |
| [`reda/engine/operations.py`](../reda/engine/operations.py) | 记录工具调用与模型用量，提供时间线、环境诊断、项目索引、离线评测和断点复查。 |
| [`reda/engine/recycle.py`](../reda/engine/recycle.py) | 归档、原位恢复和路径展示；清空前复核清单、受保护项和目录边界。 |
| [`reda/pipeline/templates.py`](../reda/pipeline/templates.py) | 内置与用户工序模板：规则、默认技能、默认停用插件和技能匹配标签。 |
| [`reda/engine/schematic_eval.py`](../reda/engine/schematic_eval.py) | 在内存中构造原理图变体，检查结构错误能否被识别。 |
| [`reda/engine/versions.py`](../reda/engine/versions.py) | 独立 Git 库、保存、比较和恢复到新目录。 |
| [`reda/engine/archify.py`](../reda/engine/archify.py) | 本地图解 CLI：validate、render、check 和源码依赖分析，只处理用户显式指定的可信输入。 |
| [`reda/integrations/archify.py`](../reda/integrations/archify.py) | 桌面图解的有界调用：限定 Node 环境、临时目录、超时和输出大小，不注册为模型工具。 |
| [`reda/integrations/archify.mjs`](../reda/integrations/archify.mjs) | 从标准输入接收图结构并导出 SVG、HTML 或 Excalidraw 的 Node 工作进程。 |
| [`reda/ops/board_diff.py`](../reda/ops/board_diff.py) | 比较器件增删、位置和引脚网络。 |
| [`reda/ops/driver.py`](../reda/ops/driver.py) | 官方 CLI 调用、超时、工程副本和失败恢复。 |
| [`reda/ops/move.js`](../reda/ops/move.js) | 在 EDA 编辑器中定位唯一位号并保存坐标修改。 |
| [`reda/ops/parse_eprj3.py`](../reda/ops/parse_eprj3.py) | 解析文件夹工程的 PCB 器件、坐标和焊盘网络。 |
| [`reda/simulation/runner.py`](../reda/simulation/runner.py) | 受控 ngspice 批处理运行器：隔离目录、超时、日志与输出收集。 |
| [`reda/simulation/whitelist.py`](../reda/simulation/whitelist.py) | 仿真网表与模型白名单校验，拒绝控制块、外部引用和脚本词。 |
| [`reda/simulation/analyses.py`](../reda/simulation/analyses.py) | 仿真工况规范化、测量语句、受控控制块与结果解析。 |
| [`reda/simulation/circuit.py`](../reda/simulation/circuit.py) | 从结构化电路或 `design.json` 生成仿真网表并解析模型。 |
| [`reda/simulation/models.py`](../reda/simulation/models.py) | 仿真模型库：导入校验、摘要绑定、项目覆盖与删除。 |
| [`reda/simulation/report.py`](../reda/simulation/report.py) | 仿真计划、执行、结果目录、证据绑定与失效检查。 |
| [`reda/simulation/__init__.py`](../reda/simulation/__init__.py) | 调用本机 ngspice 批处理仿真 555 定时周期及容差角点。只用固定网表模板和经检查的器件模型，结果是模型值而非实测值。 |

## 电路分析与手册

| 文件 | 用途 |
|---|---|
| [`reda/checks/schematic.py`](../reda/checks/schematic.py) | 读取立创原理图页，检查符号、单元、导线、标签与引脚的几何关系。 |
| [`reda/checks/topology.py`](../reda/checks/topology.py) | 从板级记录或网表建立逻辑连接图，识别支路、极性和供电关系。铜箔连通性另查 PCB 审计。 |
| [`reda/checks/electrical.py`](../reda/checks/electrical.py) | 解析无源器件参数和单位，可保留十进制标称值的精确分数，估算分压、RC、定时与负载并检查供电。 |
| [`reda/checks/divider.py`](../reda/checks/divider.py) | 按独立分压支路枚举端点工况，计算误差、静态电流和建立时间，核对实接网络。 |
| [`reda/checks/datasheet.py`](../reda/checks/datasheet.py) | 从本地 PDF 提取约束候选，保留页码和依据，校验人工确认后供电气检查使用。 |
| [`reda/checks/ocr.ps1`](../reda/checks/ocr.ps1) | 调用 Windows OCR 识别指定页面图像，供扫描版手册提取使用。 |

## 工程副本与画布联动

| 文件 | 用途 |
|---|---|
| [`reda/ops/workspace.py`](../reda/ops/workspace.py) | 限定可导入的 EDA 文件，管理工程快照、只读索引、查看副本与坐标修改。 |
| [`reda/ops/board_facts.py`](../reda/ops/board_facts.py) | AI-10 单独统计启用铜层、物理层序、矩形板框、线段、过孔和铺铜区。 |
| [`reda/ops/evidence.py`](../reda/ops/evidence.py) | 关联板级实例、器件库属性和原理图页证据，保留缺失与冲突信息。 |
| [`reda/ops/edit_journal.py`](../reda/ops/edit_journal.py) | 登记候选写入意图与发布状态，阻止未完成对账时重复修改。 |
| [`reda/ops/canvas.py`](../reda/ops/canvas.py) | 从指定板和关联页面生成只读绘图数据，分派工程视图操作。 |
| [`reda/ops/canvas_bridge.py`](../reda/ops/canvas_bridge.py) | 管理 Reda 创建的立创查看会话和临时副本，核对文档版本及会话归属后同步或关闭。 |
| [`reda/ops/canvas_bridge.js`](../reda/ops/canvas_bridge.js) | 在立创编辑器内选择文档与图元，读取选区、渲染图像和原理图整页。 |
| [`reda/ops/workbench.py`](../reda/ops/workbench.py) | 校验对话中的工程引用，支持多项目对照、器件查询与复用计划。 |
| [`reda/ops/module_library.py`](../reda/ops/module_library.py) | 核验模块状态，按工作区共享，复查来源后原子导入并支持撤回。 |
| [`reda/ops/module_references.py`](../reda/ops/module_references.py) | 管理项目内参考候选、补证、人工许可确认和正式模块登记。 |
| [`reda/ops/schematic_generation.py`](../reda/ops/schematic_generation.py) | 用本地逻辑符号绘制可编辑的立创原理图草案，不伪造 ENET。 |
| [`reda/ops/export_schematic.js`](../reda/ops/export_schematic.js) | 在编辑器中只读导出原理图 ENET；未保存、空白或无关文档不作为来源。 |
| [`reda/acceptance/rvp02.py`](../reda/acceptance/rvp02.py) | RVP-02 合成离线故障实验，不是发布门槛。 |
| [`reda/application/candidate_flow.py`](../reda/application/candidate_flow.py) | 桌面端 CABA 会话：提案、声明与审批相互独立。 |
| [`reda/application/candidate_tools.py`](../reda/application/candidate_tools.py) | V/W 宿主适配：只提供已登记、非写入的检查与预览。 |

## 代理与工序

| 文件 | 用途 |
|---|---|
| [`reda/model/adapters.py`](../reda/model/adapters.py) | 在 Chat、Responses 和 Messages 协议间转换消息、工具声明和回执，按窗口裁剪上下文。 |
| [`reda/model/agent_tasks.py`](../reda/model/agent_tasks.py) | 校验并执行有依赖的分析步骤，保存断点与证据，按原始回执生成工作流文件。 |
| [`reda/model/agent_tools.py`](../reda/model/agent_tools.py) | 登记主代理工具，转发工作流、硬件服务、技能调用、检索和草稿操作。 |
| [`reda/model/agent_workspace.py`](../reda/model/agent_workspace.py) | 限定工程文本读取范围，管理代理草稿版本和回退，解释数值表达式。 |
| [`reda/model/activation.py`](../reda/model/activation.py) | AC-03 按任务生成本轮工具菜单，管理短期资源租约；菜单不授予权限。 |
| [`reda/model/advice.py`](../reda/model/advice.py) | 记录用户动手限制，组织初始选型问题，检查购买、极性、安装建议和清单行价。 |
| [`reda/model/action_claims.py`](../reda/model/action_claims.py) | AH-45 比对审批、派工和入队说法与实际回执，标注缺乏依据的历史提示。 |
| [`reda/model/assertions.py`](../reda/model/assertions.py) | AC-05/10 区分模型正文与本地回执，识别混写工具指令，并对常见完成声明做提示性核对。 |
| [`reda/model/continuations.py`](../reda/model/continuations.py) | AC-04 审批后短期续跑断点与重试帧，绑定项目、代理、任务、模型、输入和审批。 |
| [`reda/model/questions.py`](../reda/model/questions.py) | 对话提问、用户答复和选项校验，恢复原工具回执。 |
| [`reda/model/cloud_tasks.py`](../reda/model/cloud_tasks.py) | 前台模型请求的任务标识、断点继承和授权结束条件。 |
| [`reda/model/team_consent.py`](../reda/model/team_consent.py) | 生成并复核本次可选工序名单，限定同一模型配置、主代理和同步派工。 |
| [`reda/model/coordination.py`](../reda/model/coordination.py) | 同工序互斥、部分回执、签认状态与交付检查。 |
| [`reda/model/mailbox.py`](../reda/model/mailbox.py) | 项目内代理通信、任务版本及结果通知。 |
| [`reda/model/team_budget.py`](../reda/model/team_budget.py) | 主代理、前台工序及后台任务的 Token 统计和限额。 |
| [`reda/model/dialogue.py`](../reda/model/dialogue.py) | 本机待回答问题与答复复用，核对有效期、模型、权限和工程输入。 |
| [`reda/model/inline_actions.py`](../reda/model/inline_actions.py) | 生成对话待办与操作预览，处理桌面答复、批准、拒绝和取消。 |
| [`reda/model/project_security.py`](../reda/model/project_security.py) | AC-02 新建项目时的常规草稿预授权与指定云端模型授权，校验外发范围。 |
| [`reda/model/assistance.py`](../reda/model/assistance.py) | 按项目记录协作偏好，只使用内置指导语，保持暂停任务原有设置，与执行授权分开。 |
| [`reda/model/scheduler.py`](../reda/model/scheduler.py) | AC-11 工序只读分析 DAG：按依赖分层、并行分支、复用有效结果和失效传播。 |
| [`reda/model/conversations.py`](../reda/model/conversations.py) | 组装完整模型历史与分页桌面视图，选择代理和记忆，保存对话、用量、接续步骤数和派工关联。 |
| [`reda/model/health.py`](../reda/model/health.py) | 跨进程记录模型端点的失败冷却、试探请求、恢复状态和近期原生检测结果。 |
| [`reda/model/jobs.py`](../reda/model/jobs.py) | 后台只读任务排队、计划派工、并行分析、结果查询、取消、重试与恢复。 |
| [`reda/model/batches.py`](../reda/model/batches.py) | 只读派工批次去重、缺项补派和执行前输入版本核对。 |
| [`reda/model/library.py`](../reda/model/library.py) | 统一旧版指令、技能包和 H-05 推荐条目，提供工具元数据与分组、按代理选择与禁用、多代理复制、全局默认值、能力预设、管理审计、版本生命周期、差异、自测与反馈汇总。 |
| [`reda/model/native.py`](../reda/model/native.py) | 生成原生函数声明，校验调用 ID、工具名、参数与只读批次。 |
| [`reda/model/catalog_design.py`](../reda/model/catalog_design.py) | 将本轮查料和分组接线简表展开为器件与模块，带入可识别的标称值、公差及独立位号要求。 |
| [`reda/model/part_queries.py`](../reda/model/part_queries.py) | 按批次、料号、偏移与摘要复用本轮详情，隔离冲突，列出缺项或提示准备设计。 |
| [`reda/model/drawing_context.py`](../reda/model/drawing_context.py) | 刷新当前有效草图，核对答复引用的图纸摘要、引脚及网络数量。 |
| [`reda/model/orchestrator.py`](../reda/model/orchestrator.py) | 驱动推理循环，控制可用工具、调用去重和最终回复。 |
| [`reda/model/decide_args.py`](../reda/model/decide_args.py) | 工程决策的模型参数声明、旧输入合并、冲突检查、逐模式校验和原生调用历史转换。 |
| [`reda/model/search_args.py`](../reda/model/search_args.py) | 工程联合检索的同层字段、旧版输入兼容和外发参数配对检查。 |
| [`reda/model/reference_turn.py`](../reda/model/reference_turn.py) | 读取调研报告、引导交付，按保存回执和当前工序核对交接与同版签认。 |
| [`reda/model/turn_diagnostics.py`](../reda/model/turn_diagnostics.py) | 根据同会话回执解释重复请求、写入缺项和委托停止原因。 |
| [`reda/model/turn_control.py`](../reda/model/turn_control.py) | 仅本轮有效的回执复用、重复写入防护和审批续跑。 |
| [`reda/model/turn_evidence.py`](../reda/model/turn_evidence.py) | 识别原始派工和正式交付，过滤继承、回放或来源损坏的步骤，同事务写入定位索引并计算发布摘要。 |
| [`reda/model/turn_history.py`](../reda/model/turn_history.py) | 只读查询段界、问答和回执游标，生成轻量目录，处理历史提示、受限工序和会话替换。 |
| [`reda/model/turn_trace.py`](../reda/model/turn_trace.py) | 复核答复、审批、重试、派工、回传和代理消息的直接关系，区分确定轮次、来源段和未查完的历史。 |
| [`reda/model/turn_goals.py`](../reda/model/turn_goals.py) | 依据匹配的草稿或提案回执结束单项任务。 |
| [`reda/model/turn_guidance.py`](../reda/model/turn_guidance.py) | 依据规划回执反问，限制参数纠错，保留失败说明并过滤诊断数据。 |
| [`reda/model/dispatch.py`](../reda/model/dispatch.py) | 检查工序与工具范围，分派调用，在额度内并发读取和重试。 |
| [`reda/model/budget.py`](../reda/model/budget.py) | 累计当前轮次的调用次数、Token 数和估算费用，识别缺失用量。 |
| [`reda/model/receipts.py`](../reda/model/receipts.py) | 整理工具回执、压缩较早批次，在快照变化时标记失效。 |
| [`reda/model/contract_errors.py`](../reda/model/contract_errors.py) | 定义可用于停止和重试判定的本地失败类型及恢复提示。 |
| [`reda/model/profiles.py`](../reda/model/profiles.py) | 管理模型配置、默认与备用路由及稳定的代理绑定；旧绑定按原名解析，删除后同名重建不接管旧项目。 |
| [`reda/model/local_key.py`](../reda/model/local_key.py) | Windows 当前用户 DPAPI 加解密，绑定 API 基址；不可用时不回退到明文存储。 |
| [`reda/model/routing.py`](../reda/model/routing.py) | 在数据范围、工具协议和价格匹配时进行一次备用路由。 |
| [`reda/model/transport.py`](../reda/model/transport.py) | 构造请求，核对授权与模型冷却，解析文本、流式及原生工具响应。 |
| [`reda/model/request_errors.py`](../reda/model/request_errors.py) | 将模型请求失败转换为固定类别、公开提示和可选 HTTP 状态码，供对话与时间线共用。 |
| [`reda/model/proposals.py`](../reda/model/proposals.py) | 分离正文、完整调用和协议错误，控制纠正上限并配对回执。 |
| [`reda/model/request_recovery.py`](../reda/model/request_recovery.py) | 限时重试当前模型请求，流式中断时切换响应方式。 |
| [`reda/model/thread_store.py`](../reda/model/thread_store.py) | 初始化会话与任务表，并在同一事务交付后台任务回执。 |
| [`reda/model/job_inputs.py`](../reda/model/job_inputs.py) | 绑定后台任务独享的输入副本，拒绝其他项目或工序读取。 |
| [`reda/model/pages.py`](../reda/model/pages.py) | 为工程输入、共享记录和板级查询分页，区分文件字节数、全文行数和本页字符数，保留当轮查料结果。 |
| [`reda/model/providers.py`](../reda/model/providers.py) | 保留原模型调用入口，连接配置、路由、传输和健康探测。 |
| [`reda/model/recall.py`](../reda/model/recall.py) | 相关性检索、长上下文预算和历史分页。 |
| [`reda/model/review_status.py`](../reda/model/review_status.py) | AH-44 工序正文、签认归属、当前进度和历史对照。 |
| [`reda/model/schemes.py`](../reda/model/schemes.py) | 保存模型方案，创建项目时应用各工序模型。 |
| [`reda/model/segments.py`](../reda/model/segments.py) | 对话分段、检查点、交接与跨段派单。 |
| [`reda/model/stage_tools.py`](../reda/model/stage_tools.py) | 按工序登记并分派检查、技能读取与计算、参考检索和工程查询。 |
| [`reda/model/streaming.py`](../reda/model/streaming.py) | 解码流式响应及输入、缓存 token 统计。 |
| [`reda/model/tool_errors.py`](../reda/model/tool_errors.py) | 将本地异常分类为参数、审批、快照、暂时性读取或待对账错误，给出处理提示。 |
| [`reda/model/tool_progress.py`](../reda/model/tool_progress.py) | 向桌面发送当前工序的工具开始、重试与完成事件。 |
| [`reda/model/tool_registry.py`](../reda/model/tool_registry.py) | 统一文本和原生工具的参数、代理范围、只读批次、外发范围及权限过滤。 |
| [`reda/pipeline/catalog.py`](../reda/pipeline/catalog.py) | 固定存储键与可变显示编号、插入及归档顺序。 |
| [`reda/pipeline/board_evidence.py`](../reda/pipeline/board_evidence.py) | AI-13～17 核对布线、DRC 和制造资料中的同版 PCB、制造附件、配置与独立引脚意图。 |
| [`reda/pipeline/board_selection.py`](../reda/pipeline/board_selection.py) | 按已核对的工序、绑定路径与文件摘要区分原理图同步板、布局板和布线板。 |
| [`reda/pipeline/evidence.py`](../reda/pipeline/evidence.py) | 复核工序依赖、文件摘要、原生 BOM 来源与未实测标记，不改写项目状态。 |
| [`reda/pipeline/divider_report.py`](../reda/pipeline/divider_report.py) | 从调研记录生成分压复算段，重算数值、核实摘要并阻止超限候选自动交接。 |
| [`reda/pipeline/human_review.py`](../reda/pipeline/human_review.py) | 桌面预览及签认，绑定正文、旧版签认、原生工程、上游、共享输入及附件。 |
| [`reda/pipeline/dashboard.py`](../reda/pipeline/dashboard.py) | 旧版桌面命令兼容入口。 |
| [`reda/pipeline/lessons.py`](../reda/pipeline/lessons.py) | 从已闭环变更保存和检索跨项目经验。 |
| [`reda/pipeline/progress.py`](../reda/pipeline/progress.py) | 按当前工序目录复核工程证据、签认、前置阻断与审查缺项。 |
| [`reda/pipeline/prerequisites.py`](../reda/pipeline/prerequisites.py) | 核对原理图上游的验收与产物摘要，按权限复算当前调研稿中声明的分压约束。 |
| [`reda/pipeline/rules.py`](../reda/pipeline/rules.py) | 解释验收规则、复核人工签认和哈希。 |
| [`reda/pipeline/shared.py`](../reda/pipeline/shared.py) | 共享记录、版本引用、变更申请和影响传播。 |
| [`reda/pipeline/record_changes.py`](../reda/pipeline/record_changes.py) | 按真实基版对照正文、依据、合并章节和导出状态，区分模型摘要与本地预览。 |
| [`reda/pipeline/shared_graph.py`](../reda/pipeline/shared_graph.py) | 引用环检测、影响范围预览及人工解除后的复核项重算。 |
| [`reda/pipeline/stages.py`](../reda/pipeline/stages.py) | 初始化工序、检查前置、更新状态与中断恢复。 |
| [`reda/pipeline/shared_drafts.py`](../reda/pipeline/shared_drafts.py) | AC-06 从生效共享记录生成未签核交付草稿，保护人工编辑并拒绝覆盖受保护文件。 |

## 技能引擎 N-01–N-10

`reda/skill_engine/` 管理方法、资料和数值公式。`reda/skills/` 负责 H-05 工程副本操作。启用技能包不会授予工程修改权限。可在桌面「能力管理 → 技能」中导入、激活或回退版本，再按代理勾选。命令行操作见[技能包管理](guides/SKILL-ENGINE.md#导入切换与回退)。若标为仅手动，请在当前对话开头输入 `/技能短名` 和空格。组合中任一依赖仅手动时，按根技能名触发。

| 文件 | 用途 |
|---|---|
| [`reda/skill_engine/__init__.py`](../reda/skill_engine/__init__.py) | 声明版本化技能包，独立于 H-05 工程操作执行器。 |
| [`reda/skill_engine/__main__.py`](../reda/skill_engine/__main__.py) | 用户命令行入口，支持扫描、导入、查看、激活、停用、回退、卸载、差异、自测、更新检查、审计、公式计算和反馈汇总导出。 |
| [`reda/skill_engine/packages.py`](../reda/skill_engine/packages.py) | 管理激活、停用、按历史回退、依赖安全卸载、版本差异、风险审阅、数值自测、更新检查和变更审计。 |
| [`reda/skill_engine/numeric.py`](../reda/skill_engine/numeric.py) | 解释受限 `.calc` 数值脚本，供运行时和自测共用。 |
| [`reda/skill_engine/manifest.py`](../reda/skill_engine/manifest.py) | 解析 SKILL.md 受限元数据并计算技能版本摘要。 |
| [`reda/skill_engine/scanner.py`](../reda/skill_engine/scanner.py) | 扫描技能目录并逐项报告错误，限制深度和大小，记录许可证与附件摘要并隔离脚本。 |
| [`reda/skill_engine/dependencies.py`](../reda/skill_engine/dependencies.py) | 按依赖顺序解析技能，检测循环、缺包及超限。 |
| [`reda/skill_engine/storage.py`](../reda/skill_engine/storage.py) | 安装不可变快照，读取活动目录和任意历史摘要，记录管理审计。 |
| [`reda/skill_engine/instructions.py`](../reda/skill_engine/instructions.py) | 读取内置短指令、自建指令和按内容固定的本地扩展。 |
| [`reda/skill_engine/runtime.py`](../reda/skill_engine/runtime.py) | 按词项、关键词和同义词推荐并说明原因，结合反馈权重，校验选择、手动触发和依赖版本，分页返回资料或执行受限计算。 |
| [`reda/skill_engine/metrics.py`](../reda/skill_engine/metrics.py) | 按项目、代理和组合版本汇总调用与评价，标记问题版本，支持导出、CSV 与清理旧记录。 |

## 内置硬件技能与附件

16 个技能包共享 `skill_read` 按需读取机制。`hw-factory` 声明的调用链为 `hw-clarify` → `hw-spec` → `hw-plan` → `hw-acceptance` → `hw-factory`。`skill_run` 只解释已登记的 `scripts/*.calc` 数值脚本。

| 文件 | 用途 |
|---|---|
| [`reda/skill_engine/hardware/hw-clarify/SKILL.md`](../reda/skill_engine/hardware/hw-clarify/SKILL.md) | 按安全影响和方案分歧确定追问顺序，区分已知、推导、建议与未知项。 |
| [`reda/skill_engine/hardware/hw-spec/SKILL.md`](../reda/skill_engine/hardware/hw-spec/SKILL.md) | 把确认后的需求整理为带工况、单位、出处和验收编号的规格表。 |
| [`reda/skill_engine/hardware/hw-plan/SKILL.md`](../reda/skill_engine/hardware/hw-plan/SKILL.md) | 把规格拆为有依赖、负责人、证据和回退点的工序任务。 |
| [`reda/skill_engine/hardware/hw-research/SKILL.md`](../reda/skill_engine/hardware/hw-research/SKILL.md) | 研究手册与参考设计，按来源、许可、测试条件和适用性筛选。 |
| [`reda/skill_engine/hardware/hw-topology/SKILL.md`](../reda/skill_engine/hardware/hw-topology/SKILL.md) | 从统一硬件模型和引脚证据还原端口、供电与信号路径。 |
| [`reda/skill_engine/hardware/hw-power/SKILL.md`](../reda/skill_engine/hardware/hw-power/SKILL.md) | 定义功率边界并比较分项损耗和剩余裕量。 |
| [`reda/skill_engine/hardware/hw-power/scripts/loss.calc`](../reda/skill_engine/hardware/hw-power/scripts/loss.calc) | 校验输出功率 watts 和小数形式的效率 eta，按 watts / eta − watts 计算损耗上限。 |
| [`reda/skill_engine/hardware/hw-prototype/SKILL.md`](../reda/skill_engine/hardware/hw-prototype/SKILL.md) | 设计正常工况和反例，记录仿真模型、激励和实测缺口。 |
| [`reda/skill_engine/hardware/hw-acceptance/SKILL.md`](../reda/skill_engine/hardware/hw-acceptance/SKILL.md) | 先验证检查器能否识别越界反例，再复验候选。 |
| [`reda/skill_engine/hardware/hw-acceptance/references/matrix.md`](../reda/skill_engine/hardware/hw-acceptance/references/matrix.md) | 验收矩阵示例，覆盖恰好达标、略低于下限和输入证据缺失。 |
| [`reda/skill_engine/hardware/hw-implement/SKILL.md`](../reda/skill_engine/hardware/hw-implement/SKILL.md) | 根据已审查的差异计划预览、授权、修改副本并回读比对。 |
| [`reda/skill_engine/hardware/hw-review/SKILL.md`](../reda/skill_engine/hardware/hw-review/SKILL.md) | 独立推导边界，检查设计依据、遗漏、阻断项与复验条件。 |
| [`reda/skill_engine/hardware/hw-diagnose/SKILL.md`](../reda/skill_engine/hardware/hw-diagnose/SKILL.md) | 从故障现象列出竞争假设，设计可区分根因的检查。 |
| [`reda/skill_engine/hardware/hw-repair/SKILL.md`](../reda/skill_engine/hardware/hw-repair/SKILL.md) | 限制修复轮次、时间和费用，遇到错误重复或指标退化时停止。 |
| [`reda/skill_engine/hardware/hw-delivery/SKILL.md`](../reda/skill_engine/hardware/hw-delivery/SKILL.md) | 核对候选、制造文件、BOM、首件记录和交付范围。 |
| [`reda/skill_engine/hardware/hw-handoff/SKILL.md`](../reda/skill_engine/hardware/hw-handoff/SKILL.md) | 整理跨模型和工序交接需要的路径、版本、证据与复验责任。 |
| [`reda/skill_engine/hardware/hw-retro/SKILL.md`](../reda/skill_engine/hardware/hw-retro/SKILL.md) | 将实测纠正和失败案例整理为带适用边界的经验草案。 |
| [`reda/skill_engine/hardware/hw-factory/SKILL.md`](../reda/skill_engine/hardware/hw-factory/SKILL.md) | 组合澄清、规格、规划和验收技能，协调检索、审查、修改、复验与交付。 |

## 项目工作流 H-01–H-08

| 文件 | 用途 |
|---|---|
| [`reda/application/__init__.py`](../reda/application/__init__.py) | 按项目统一调度需求规划、修改建议、派工、复验、交付和经验检索，沿用各执行器的权限检查。 |
| [`reda/application/__main__.py`](../reda/application/__main__.py) | 解析项目路径、操作名和 JSON 参数，运行本地工作流并输出结构化结果。 |
| [`reda/requirements/__init__.py`](../reda/requirements/__init__.py) | H-01 从原话提取需求、来源、待确认项和冲突，生成参考检索条件。 |
| [`reda/requirements/spec.py`](../reda/requirements/spec.py) | 将需求草稿渲染为现有规格读取器能识别的 Markdown，保留未签认状态。 |
| [`reda/requirements/__main__.py`](../reda/requirements/__main__.py) | 从命令行读取需求原文，输出或保存需求草稿。 |
| [`reda/acceptance/__init__.py`](../reda/acceptance/__init__.py) | H-02 将需求编为带来源的验收判据，对照观测值检查阈值和证据缺口。 |
| [`reda/acceptance/__main__.py`](../reda/acceptance/__main__.py) | 读取需求 JSON，输出验收标准和待核实问题。 |
| [`reda/planning/__init__.py`](../reda/planning/__init__.py) | H-03 将验收编号映射到任务，检查依赖、阻断条件和可派工状态。 |
| [`reda/planning/__main__.py`](../reda/planning/__main__.py) | 读取需求与验收文件，生成任务计划及可读摘要。 |
| [`reda/review/__init__.py`](../reda/review/__init__.py) | H-04 独立核对需求、验收、任务、参考材料及拟议变更，列出阻断项。 |
| [`reda/review/handoff.py`](../reda/review/handoff.py) | 只读解析 F-06 已发布的交接材料，核对来源、文件摘要与选择记录。 |
| [`reda/review/__main__.py`](../reda/review/__main__.py) | 从命令行汇合 H-01–H-03 文件与参考目录，生成审查报告。 |
| [`reda/skills/__init__.py`](../reda/skills/__init__.py) | H-05 核对 H-04 审查结果和预览指纹，消费单次授权，在副本执行工程操作。 |
| [`reda/skills/registry.py`](../reda/skills/registry.py) | 定义修改原理图、同步 PCB、调值、换料、布局、布线六种操作及对应工序的参数约束。 |
| [`reda/skills/__main__.py`](../reda/skills/__main__.py) | H-05 命令行入口，预览或按授权请求执行硬件操作。 |
| [`reda/verification/__init__.py`](../reda/verification/__init__.py) | H-06 对照当前审查材料、基线与候选文件，独立核验 H-05 回执及预期差异。 |
| [`reda/verification/repair.py`](../reda/verification/repair.py) | 为网表漏同步生成从原始快照重新执行的修复建议，保留失败候选。 |
| [`reda/verification/__main__.py`](../reda/verification/__main__.py) | 复查已保存的操作回执，可导出需要重新审批的 H-05 建议。 |
| [`reda/delivery/__init__.py`](../reda/delivery/__init__.py) | H-07 汇总复验、DRC、制造与样品证据，生成、导出并回查本地交付草案。 |
| [`reda/delivery/render.py`](../reda/delivery/render.py) | 将交付结果渲染为设计摘要和测试计划。 |
| [`reda/delivery/__main__.py`](../reda/delivery/__main__.py) | 创建交付目录或复查已有交付，命令成功不表示准予制造。 |
| [`reda/learning/__init__.py`](../reda/learning/__init__.py) | H-08 登记本项目的交付观察，按证据重算经验条目并检索。 |
| [`reda/learning/__main__.py`](../reda/learning/__main__.py) | 预览、登记或查询本项目的经验来源。 |

## 参考设计检索 F-01–F-08

| 文件 | 用途 |
|---|---|
| [`reda/references/__init__.py`](../reda/references/__init__.py) | 声明参考设计检索、评价与交接包。 |
| [`reda/references/catalog.py`](../reda/references/catalog.py) | 发现本地候选，按项目建立来源索引和证据快照，支持不创建数据库的发布记录查询。 |
| [`reda/references/external_search.py`](../reda/references/external_search.py) | 规划公开词检索顺序，核对授权，限定来源并汇总各次结果。 |
| [`reda/references/network.py`](../reda/references/network.py) | 检索连接的证书校验和安全错误提示。 |
| [`reda/references/sources.py`](../reda/references/sources.py) | 读取公开 GitHub 文件树和 TI 资料，限制下载目标、大小和重定向。 |
| [`reda/references/content.py`](../reda/references/content.py) | 按版本提取设计内容特征并计算相似度，供检索排序使用。 |
| [`reda/references/topology.py`](../reda/references/topology.py) | 离线匹配参考电路的拓扑与约束，将分组和邻近关系转为待复核的布局建议。 |
| [`reda/references/analysis.py`](../reda/references/analysis.py) | 评估适用性和工程证据，区分硬冲突与未知项，给候选评分排序。 |
| [`reda/references/handoff.py`](../reda/references/handoff.py) | 对照规格找出差异和可复用部分，生成待复核的参考选择材料。 |
| [`reda/references/changes.py`](../reda/references/changes.py) | 将 F-06 交接材料编为 H-04 可读取的拟议变更清单。 |
| [`reda/references/service.py`](../reda/references/service.py) | 为桌面、命令行和工序代理提供检索、检查、快照、分析、比较及选择入口。 |
| [`reda/references/research.py`](../reda/references/research.py) | 使用公开关键词查询 Crossref 或 Brave，返回资料线索，不自动访问结果链接。 |
| [`reda/references/hub.py`](../reda/references/hub.py) | AC-13/14 `engineering_search` 与 `verify_part_evidence` 工序入口，先查本地再按显式授权外查。 |
| [`reda/references/module_input.py`](../reda/references/module_input.py) | 按固定文件恢复参考电路，复核许可、比较结果、规格和补充证据，禁止覆盖原有冲突。 |
| [`reda/references/keywords.py`](../reda/references/keywords.py) | 批量查料与显式外部检索共用的公开检索词校验。 |
| [`reda/references/part_evidence.py`](../reda/references/part_evidence.py) | AC-14 按完整订货号复核手册、封装引脚、同版工程证据及报价库存，不签发批准。 |

## 统一硬件模型与模块组合

| 文件 | 用途 |
|---|---|
| [`reda/hardware_ir/__init__.py`](../reda/hardware_ir/__init__.py) | 读取同一版本的原理图、PCB、网表与约束，汇合基线、冲突和差异，支持请求内复用。 |
| [`reda/hardware_ir/__main__.py`](../reda/hardware_ir/__main__.py) | 从命令行指定项目、来源和操作，调用硬件模型服务。 |
| [`reda/hardware_ir/service.py`](../reda/hardware_ir/service.py) | 注册硬件操作、权限等级和参数入口，对接工程分析、候选编辑与复验。 |
| [`reda/hardware_ir/system.py`](../reda/hardware_ir/system.py) | 把声明的模块、电源域和信号端口关联到工程引脚，复核电压及变更影响。 |
| [`reda/hardware_ir/modules.py`](../reda/hardware_ir/modules.py) | 检测、提取、保存和查询版本化模块，核对端口并组合逻辑连接。 |
| [`reda/hardware_ir/packages.py`](../reda/hardware_ir/packages.py) | 生成固定版本的逻辑模块包，保留选区引脚、物料、手册约束和验证依据，复算导入摘要。 |
| [`reda/hardware_ir/matching.py`](../reda/hardware_ir/matching.py) | 解析模块来源，按接口方向和约束枚举可匹配的组合。 |
| [`reda/hardware_ir/netlist.py`](../reda/hardware_ir/netlist.py) | 生成逻辑候选网表，回查原模块的实例和逐引脚网络分配。 |
| [`reda/hardware_ir/parts.py`](../reda/hardware_ir/parts.py) | 检查项目提供的报价、供货时间和替代料兼容性，保留原 BOM。 |
| [`reda/components/__init__.py`](../reda/components/__init__.py) | 根据物理引脚、参数范围和有效报价筛选本地候选，再与器件库的符号、封装及几何信息核对。 |
| [`reda/components/passives.py`](../reda/components/passives.py) | 按位号比对独立阻容要求、预选参数、库属性与 ENET，区分冲突和证据不足。 |
| [`reda/hardware_ir/parameters.py`](../reda/hardware_ir/parameters.py) | 核对参数化阻容模块的许可与验证记录，按公式生成副本并回读。 |
| [`reda/hardware_ir/synthesis.py`](../reda/hardware_ir/synthesis.py) | 在计算预算内比较组合与修正方案，重新验证后发布逻辑候选。 |
| [`reda/hardware_ir/sheets.py`](../reda/hardware_ir/sheets.py) | 依据嵌入的引脚定义重排已有符号和连线，生成原理图预览或副本。 |
| [`reda/hardware_ir/edit.py`](../reda/hardware_ir/edit.py) | 对单板立创工程副本执行确定性变更、回读和恢复。 |
| [`reda/hardware_ir/document.py`](../reda/hardware_ir/document.py) | 编辑原生文档记录，保留未变行、删除标记和库数据。 |
| [`reda/hardware_ir/facts.py`](../reda/hardware_ir/facts.py) | 统一硬件证据摘要、基线状态、版本差异和快照复验。 |
| [`reda/hardware_ir/layout.py`](../reda/hardware_ir/layout.py) | 读取符号引脚，按位号优先级排版并生成原理图连线。 |
| [`reda/hardware_ir/expansion.py`](../reda/hardware_ir/expansion.py) | 把有界层次展开到物理引脚，不查阅独立接线意图。 |
| [`reda/hardware_ir/part_repair.py`](../reda/hardware_ir/part_repair.py) | W-09 针对已安装器件的只读供电反例，范围限定在单个 T 版本。 |
| [`reda/hardware_ir/selection.py`](../reda/hardware_ir/selection.py) | 只读、证据绑定的器件选型与有界整单比较。 |
| [`reda/hardware_ir/sheet_reflow.py`](../reda/hardware_ir/sheet_reflow.py) | 可选的既有图纸重排，按分组与网络范围编辑并回读。 |
| [`reda/hardware_ir/symbol_units.py`](../reda/hardware_ir/symbol_units.py) | 从内嵌库读取符号几何，供两条放置路径共用。 |
| [`reda/verification/candidate_contracts.py`](../reda/verification/candidate_contracts.py) | 宿主验证策略：提案只能指定对象，不能指定验证器。 |
| [`reda/generation/composition.py`](../reda/generation/composition.py) | 在已限定范围内组合候选，不执行或记录全局历史。 |

## PCB 布局布线与机械协同

### AJ 四层自动布局布线

[前端](../ui/engineering/autoboard.js) · [约束输入](../projects/MP4-FM-AJ/board-constraints.json) · [验收脚本](../scripts/acceptance/aj_acceptance.py) · [PCB 测试](../tests/pcb/)

[使用与验收记录](versions/AJ-AUTOBOARD.md)说明如何从同步空板生成候选，再检查原生工程和实际光绘。按数据流查阅以下文件。

| 文件 | 用途 |
|---|---|
| [`reda/pcb/autoboard/__init__.py`](../reda/pcb/autoboard/__init__.py) | 声明从已同步、未布局的立创 PCB 生成四层候选的 Python 包。 |
| [`reda/pcb/autoboard/design.py`](../reda/pcb/autoboard/design.py) | 将空板与设计约束统一为以毫米计的封装、焊盘、禁布区和网络数据。 |
| [`reda/pcb/autoboard/placement.py`](../reda/pcb/autoboard/placement.py) | 固定板边接口，按功能分区和引脚关系生成多组布局并检查碰撞。 |
| [`reda/pcb/autoboard/grid.py`](../reda/pcb/autoboard/grid.py) | 在 0.1 mm 网格上标记双面信号线与通孔的可用位置和避障范围。 |
| [`reda/pcb/autoboard/routing.py`](../reda/pcb/autoboard/routing.py) | 构造多端网络走线，连接内层电源和地平面，补充地缝合孔。 |
| [`reda/pcb/autoboard/verify.py`](../reda/pcb/autoboard/verify.py) | 用独立的矢量几何检查候选连通性和间距，计算布线质量指标。 |
| [`reda/pcb/autoboard/planning.py`](../reda/pcb/autoboard/planning.py) | 比较候选方案，核对输入快照，根据受影响网络限定局部返工范围。 |
| [`reda/pcb/autoboard/render.py`](../reda/pcb/autoboard/render.py) | 在隔离工程副本中写入四层叠层、板框、铜区、走线、过孔与标识。 |
| [`reda/pcb/autoboard/artwork.py`](../reda/pcb/autoboard/artwork.py) | 裁剪封装丝印与钢网图形，保留原焊盘、孔和库标识。 |
| [`reda/pcb/autoboard/native_review.py`](../reda/pcb/autoboard/native_review.py) | 在独立会话中重建、关闭并重开工程，核对文档身份、原生检查结果和导出数据。 |
| [`reda/pcb/autoboard/publish.py`](../reda/pcb/autoboard/publish.py) | 核对同版验收资料，备份来源并发布可恢复的完整副本。 |
| [`reda/pcb/autoboard/plot_reader.py`](../reda/pcb/autoboard/plot_reader.py) | 解析受支持的 Gerber 图元与 Excellon 钻孔，遇到不支持的格式即停止。 |
| [`reda/pcb/autoboard/cam.py`](../reda/pcb/autoboard/cam.py) | 按实际铜箔、金属孔和 IPC-D-356A 网络重建连通关系，复核间距、阻焊与钢网。 |
| [`reda/model/board_tools.py`](../reda/model/board_tools.py) | 为布局、布线和项目主代理提供方案与候选摘要，保留预览快照、正式板文件和发布记录摘要，分派布线与返工请求。 |

### PCB 工作台与通用能力

| 文件 | 用途 |
|---|---|
| [`reda/pcb/__init__.py`](../reda/pcb/__init__.py) | PCB 操作入口，按需加载几何计算依赖。 |
| [`reda/pcb/geometry.py`](../reda/pcb/geometry.py) | 从立创记录解析板框、铺铜、焊盘、过孔、走线和障碍物，内部长度使用 mil。 |
| [`reda/pcb/rules.py`](../reda/pcb/rules.py) | 校验网络分类、叠层和设计规则，估算阻抗，区分名称提示和已确认约束。 |
| [`reda/pcb/router.py`](../reda/pcb/router.py) | 评估布局线长，搜索避障路径、换层、差分走线和长度调整方案。 |
| [`reda/pcb/electrical.py`](../reda/pcb/electrical.py) | 带来源的隔离区、回路周长和采样网络长度约束，供布局与独立复核使用。 |
| [`reda/pcb/audit.py`](../reda/pcb/audit.py) | 独立重建铜箔连通关系，检查断网、间距和布线质量。 |
| [`reda/pcb/service.py`](../reda/pcb/service.py) | 组织候选生成、排序与比较，将发布限定到已预览的工程版本；按同一快照提供装配图与 DFM 预检。 |
| [`reda/pcb/joint.py`](../reda/pcb/joint.py) | 重新读取目标版本，联合核对工程数据、PCB 和可用仿真证据。 |
| [`reda/pcb/native.py`](../reda/pcb/native.py) | 在独立立创会话内运行原生 DRC，保存 H-06 可读取的证据并清理会话。 |
| [`reda/pcb/native.js`](../reda/pcb/native.js) | 在编辑器内核对目标板及页面，调用原生检查并返回结果。 |
| [`reda/pcb/mechanical.py`](../reda/pcb/mechanical.py) | 保留 FreeCAD 机械交换的原有调用入口。 |
| [`reda/integrations/freecad.py`](../reda/integrations/freecad.py) | 生成和校验与快照绑定的毫米制 FreeCAD 机械交换数据。 |
| [`reda/integrations/lceda.py`](../reda/integrations/lceda.py) | 核验立创会话对应的工程副本路径，回收已确认的编辑和检查会话。 |
| [`reda/integrations/git.py`](../reda/integrations/git.py) | 绑定项目私有 Git 版本库，隔离环境变量与索引并限制执行时间。 |
| [`reda/integrations/ngspice.py`](../reda/integrations/ngspice.py) | 定位 ngspice，运行固定的定时器和逆变器滤波仿真模板。 |
| [`reda/pcb/dfm.py`](../reda/pcb/dfm.py) | 依照工艺配置对已解析的铜箔、孔和板边等几何做制造预检。 |
| [`reda/pcb/diff.py`](../reda/pcb/diff.py) | 结构化比较 PCB 版本，标注器件和几何差异。 |
| [`reda/pcb/ibom.py`](../reda/pcb/ibom.py) | 将物料、器件位置和焊盘几何关联为交互式装配视图。 |
| [`reda/pcb/coordinates.py`](../reda/pcb/coordinates.py) | 封装局部坐标到顶视板坐标的统一换算，不按碰撞猜测镜像轴。 |
| [`reda/pcb/spacing.py`](../reda/pcb/spacing.py) | 内部 mil 的安全间距下三角表，不按数值反推对象顺序。 |
| [`reda/pcb/copper.py`](../reda/pcb/copper.py) | 按层解析覆铜与孔位的只读复核，距离单位为 mil。 |
| [`reda/pcb/copper_graph.py`](../reda/pcb/copper_graph.py) | 层几何与单孔连通图，不访问项目。 |
| [`reda/pcb/local_copper.py`](../reda/pcb/local_copper.py) | T 系列钻孔裁切走线的只读见证。 |
| [`reda/pcb/fill_cache.py`](../reda/pcb/fill_cache.py) | 重铺缓存的有效性检查，只有完整唯一匹配的整组可作预检。 |
| [`reda/pcb/assembly.py`](../reda/pcb/assembly.py) | 毫米制只读装配筛选，不访问 CAD 或文件。 |
| [`reda/pcb/review_schedule.py`](../reda/pcb/review_schedule.py) | 两个只读 PCB 复核器的单次调用调度。 |
| [`reda/pcb/strategy.py`](../reda/pcb/strategy.py) | 离线叠层、布局与布线试验，只有 service.run 可发布副本。 |
| [`reda/pcb/strategy_schedule.py`](../reda/pcb/strategy_schedule.py) | 单次策略计划，不缓存项目状态、审批、原生检查或回执。 |
| [`reda/pcb/strategy_trials.py`](../reda/pcb/strategy_trials.py) | 项目计划与离线策略比较共用的有界 PCB 试验。 |
| [`reda/pcb/solver.py`](../reda/pcb/solver.py) | AA 逐预览 PCB 求解契约，JSON 不含模型、插件路径或授权。 |
| [`reda/pcb/solver_registry.py`](../reda/pcb/solver_registry.py) | 受信任、绑定上下文的求解器适配器，不是命令或插件加载器。 |
| [`reda/pcb/solver_evidence.py`](../reda/pcb/solver_evidence.py) | 求解回执绑定范围，求解成功不代表实物就绪。 |
| [`reda/pcb/equivalence.py`](../reda/pcb/equivalence.py) | AA-11–14 单次 PCB 搜索的布局置换轨道，在布线前识别。 |
| [`reda/pcb/hierarchical.py`](../reda/pcb/hierarchical.py) | AA-15–19 粗聚类与有界联合布局。 |
| [`reda/pcb/negotiation.py`](../reda/pcb/negotiation.py) | AA-20–24 试板上协商布线。 |
| [`reda/pcb/assurance.py`](../reda/pcb/assurance.py) | AA-29–31 对已解析 Board 模型的独立只读检查。 |

## 单相逆变器 M-01–M-10

| 文件 | 用途 |
|---|---|
| [`reda/inverter/__init__.py`](../reda/inverter/__init__.py) | 汇总逆变器设计输入、检查结果和实测缺口，提供工程分析入口。 |
| [`reda/inverter/bridge.py`](../reda/inverter/bridge.py) | 根据已知开关引脚推断桥臂，另行核对实际布局与铜箔证据。 |
| [`reda/inverter/loss.py`](../reda/inverter/loss.py) | 核算额定损耗预算，估算功率级与辅助电源损耗并比较方案。 |
| [`reda/inverter/control.py`](../reda/inverter/control.py) | 生成单极性 SPWM 开关区间，模拟数字 PI 电压环，扫描工况并分析频谱。 |
| [`reda/inverter/spice.py`](../reda/inverter/spice.py) | 生成独立 LC 求解用的网表，交叉核对内部桥压波形的滤波结果。 |
| [`reda/inverter/firmware.py`](../reda/inverter/firmware.py) | 生成便携的控制参考代码，定时器配置和硬件保护仍由目标平台实现。 |
| [`reda/inverter/measure.py`](../reda/inverter/measure.py) | 根据实测有功功率和真有效值记录独立复核效率与负载调整率。 |

## 原理图生成与分级草图

| 文件 | 用途 |
|---|---|
| [`reda/schematic/__init__.py`](../reda/schematic/__init__.py) | 原生原理图候选入口，与逻辑草图和制造签认分开。 |
| [`reda/schematic/preflight.py`](../reda/schematic/preflight.py) | 绘制原生原理图前检查设计输入、独立逐脚意图和上游状态，列出缺项与后续工序，不启动编辑器。 |
| [`reda/schematic/native.py`](../reda/schematic/native.py) | 在新建的 Reda 工作区调用编辑器，分步计时并在超时后停批，不接受模型提供的 JS 或会话 ID。 |
| [`reda/schematic/native.js`](../reda/schematic/native.js) | 在原生编辑器中试放器件、回读引脚和属性、检查料号匹配，并执行绘制和整图导出。 |
| [`reda/schematic/layout.py`](../reda/schematic/layout.py) | 按原生坐标做语义分页与有界正交布线，预判 Source 隐式标签冲突。 |
| [`reda/schematic/semantics.py`](../reda/schematic/semantics.py) | 为原生渲染器提供有界语义提示，不从提示推导接线。 |
| [`reda/schematic/review.py`](../reda/schematic/review.py) | 不调用编辑器的独立物理端点与已保存图纸检查。 |
| [`reda/schematic/reflow.py`](../reda/schematic/reflow.py) | 可选的本地放置重排，旧图只提供坐标不提供判定。 |
| [`reda/schematic/audit.py`](../reda/schematic/audit.py) | 从磁盘回读 EDA 输出，分别核对连接、器件身份、阻容属性、图面、BOM 与焊盘。 |
| [`reda/schematic/workflow.py`](../reda/schematic/workflow.py) | 构建不可变尝试，只有独立磁盘回读通过后才接受修订。 |
| [`reda/schematic/tools.py`](../reda/schematic/tools.py) | 工序面向的小型 API，所有编辑限于当前项目。 |
| [`reda/schematic/diagram.py`](../reda/schematic/diagram.py) | AC-15 为未验证草稿生成静态 SVG，用户文本只作为转义文本。 |
| [`reda/schematic/draft.py`](../reda/schematic/draft.py) | AC-15 项目内 L0/L1 分级草图：预览与保存，不生成 ENET、不写签核记录。 |
| [`reda/schematic/device_check.py`](../reda/schematic/device_check.py) | 在连线前核对器件库、阻容数值与公差、试放后的引脚及封装属性，保留位号与差异。 |
| [`reda/schematic/registration.py`](../reda/schematic/registration.py) | 只读显示同版网表登记状态，在工序写锁内重新校验原生工程版本。 |

## 工程理解 Z-01–Z-32

| 文件 | 用途 |
|---|---|
| [`reda/understanding/__init__.py`](../reda/understanding/__init__.py) | 只读工程理解入口，候选数据不是设计或回执。 |
| [`reda/understanding/__main__.py`](../reda/understanding/__main__.py) | 本地诊断入口，JSON 输出到标准输出，不改写项目。 |
| [`reda/understanding/service.py`](../reda/understanding/service.py) | Z 系列单次只读分析，来源标识由宿主掌握，不写工程。 |
| [`reda/understanding/sources.py`](../reda/understanding/sources.py) | 来源标识、文件预算、ENET 适配与同版表示核对。 |
| [`reda/understanding/desktop.py`](../reda/understanding/desktop.py) | 桌面文件选择由宿主打开，WebView 不能提供外部路径。 |
| [`reda/understanding/native.py`](../reda/understanding/native.py) | Z01–03 原生档案只读提取，返回可 JSON 序列化的候选记录。 |
| [`reda/understanding/native_common.py`](../reda/understanding/native_common.py) | 原生只读提取的共同边界与单次调用限额。 |
| [`reda/understanding/native_io.py`](../reda/understanding/native_io.py) | 只读本地普通文件及 ZIP 中指定数据流，不按清单路径打开文件。 |
| [`reda/understanding/native_lceda.py`](../reda/understanding/native_lceda.py) | 嘉立创原生文档的器件、焊盘锚点与直线提取，PCB 统一为顶视 mm。 |
| [`reda/understanding/native_kicad.py`](../reda/understanding/native_kicad.py) | 只读 KiCad 文本 S 表达式，不加载外部符号库、子页或模型。 |
| [`reda/understanding/native_records.py`](../reda/understanding/native_records.py) | 将两代嘉立创记录整理为按文档隔离的图元表。 |
| [`reda/understanding/topology.py`](../reda/understanding/topology.py) | Z13–16 从输入几何与标识重建电气连接，不证明布线或电气合格。 |
| [`reda/understanding/topo_geometry.py`](../reda/understanding/topo_geometry.py) | 拓扑内部几何，按页扫描、整数判定相交。 |
| [`reda/understanding/topo_netlist.py`](../reda/understanding/topo_netlist.py) | Z15 以物理引脚为键比对两份独立标量网表。 |
| [`reda/understanding/vector.py`](../reda/understanding/vector.py) | Z09–12 本地矢量原理图候选提取入口。 |
| [`reda/understanding/vector_pdf.py`](../reda/understanding/vector_pdf.py) | 在限时子进程中从内存读取 PDF。 |
| [`reda/understanding/vector_svg.py`](../reda/understanding/vector_svg.py) | 只读 SVG 子集，支持局部 use、仿射变换与内联样式。 |
| [`reda/understanding/vector_geometry.py`](../reda/understanding/vector_geometry.py) | PDF 与 SVG 共用的页内坐标和图元，不推断电气连接。 |
| [`reda/understanding/vector_classify.py`](../reda/understanding/vector_classify.py) | Z10–11 图元分类、点线接触与交叉证据。 |
| [`reda/understanding/vector_bind.py`](../reda/understanding/vector_bind.py) | Z12 按页绑定位号、参数、引脚与标签。 |
| [`reda/understanding/raster.py`](../reda/understanding/raster.py) | Z25–28 单页栅格输入，只读本地图片。 |
| [`reda/understanding/raster_input.py`](../reda/understanding/raster_input.py) | 栅格图片边界、坐标校验与候选容器。 |
| [`reda/understanding/raster_geometry.py`](../reda/understanding/raster_geometry.py) | 栅格几何：将连续墨迹横竖线压成中心线。 |
| [`reda/understanding/raster_ocr.py`](../reda/understanding/raster_ocr.py) | 离线小字符集 OCR，使用 Pillow 内置字体，不运行外部引擎。 |
| [`reda/understanding/raster_sina.py`](../reda/understanding/raster_sina.py) | Z26 离线 SINA 类候选接口。 |
| [`reda/understanding/fabrication.py`](../reda/understanding/fabrication.py) | Z06/07 制造资料只读交叉核对。 |
| [`reda/understanding/fab_io.py`](../reda/understanding/fab_io.py) | 制造输入只读边界，对原文件、归档、展开量与表格分别限额。 |
| [`reda/understanding/fab_cam.py`](../reda/understanding/fab_cam.py) | Z07 双面板制造证据：绝对坐标绘图、闪绘锚点与 Excellon 孔位。 |
| [`reda/understanding/fab_tables.py`](../reda/understanding/fab_tables.py) | Z06 表格按列名与坐标语义对齐，不按扩展名推断分隔符。 |
| [`reda/understanding/fab_probe.py`](../reda/understanding/fab_probe.py) | 飞针锚点与原生板数据，坐标统一为顶视绝对 mm。 |
| [`reda/understanding/semantics.py`](../reda/understanding/semantics.py) | Z17–20/24 有界结构模式与物理路径假设，不产出引脚事实。 |
| [`reda/understanding/manual.py`](../reda/understanding/manual.py) | Z21–23 本地手册检索，命中只是定位线索。 |
| [`reda/understanding/governance.py`](../reda/understanding/governance.py) | 只读投影到 V 的冲突前沿，不产生回执、编辑或审批。 |

## 工程决策与候选生成 T/V/W/Y/AA

| 文件 | 用途 |
|---|---|
| [`reda/caba/__init__.py`](../reda/caba/__init__.py) | 有界、咨询性工程决策入口，不授权写入或放行。 |
| [`reda/caba/decision.py`](../reda/caba/decision.py) | T-01/02 可重放有限单元与工况判定，不给出区间外壳或放行结论。 |
| [`reda/caba/wish.py`](../reda/caba/wish.py) | T-03/04 可复用问题键与有界离线参考发现。 |
| [`reda/caba/turn_progress.py`](../reda/caba/turn_progress.py) | 比较本轮新增观测、未决项和重复状态，提示纠偏或停止。 |
| [`reda/caba/conflicts.py`](../reda/caba/conflicts.py) | 依赖前沿与来自 T 评审的当前反例。 |
| [`reda/caba/receipts.py`](../reda/caba/receipts.py) | 解释受信任的 T 回执，不执行、不授权。 |
| [`reda/caba/project.py`](../reda/caba/project.py) | T-16 重新读取当前产物，不提升导入结论。 |
| [`reda/caba/study.py`](../reda/caba/study.py) | T-17 可选 rank-one 交叉采样，仅用于排序。 |
| [`reda/caba/proposals.py`](../reda/caba/proposals.py) | V/W 有界候选预览，提案不是执行授权。 |
| [`reda/caba/planner.py`](../reda/caba/planner.py) | V 咨询调度器：为单步排序候选，不执行。 |
| [`reda/caba/memory.py`](../reda/caba/memory.py) | 纯回执重放，方法键、上下文摘要与花费由宿主掌握。 |
| [`reda/caba/ledger.py`](../reda/caba/ledger.py) | 项目内 CABA 会话，仅宿主提供载荷与回执。 |
| [`reda/caba/boundaries.py`](../reda/caba/boundaries.py) | 显式条件模型的闭区间诊断。 |
| [`reda/caba/adaptive.py`](../reda/caba/adaptive.py) | Y-01/03 仅 JSON 策略，不接受调用方提供的结果或权限。 |
| [`reda/caba/study_schedule.py`](../reda/caba/study_schedule.py) | Y-14 离线搜索预算与冻结 R10 模型回放。 |
| [`reda/caba/horizon.py`](../reda/caba/horizon.py) | AA-25..28 可选离线单单元实验规划。 |
| [`reda/generation/__init__.py`](../reda/generation/__init__.py) | 咨询性候选生成，访问与验证由宿主掌握。 |
| [`reda/generation/catalog.py`](../reda/generation/catalog.py) | 目标与提案共用的封闭语义动作词表。 |
| [`reda/generation/contracts.py`](../reda/generation/contracts.py) | 咨询生成 JSON 边界，拒绝多余字段。 |
| [`reda/generation/orchestrator.py`](../reda/generation/orchestrator.py) | 由受信任的进程内纯函数生成有界确定性预览。 |
| [`reda/generation/proposer.py`](../reda/generation/proposer.py) | 将模型输出限定为归一化目标上的选择。 |
| [`reda/generation/registry.py`](../reda/generation/registry.py) | 只允许访问打包的分发器，不加载外部命令或插件。 |
| [`reda/generation/schematic.py`](../reda/generation/schematic.py) | 为固定分页布局提供只读分组提示。 |
| [`reda/generation/plugins/__init__.py`](../reda/generation/plugins/__init__.py) | 检查目标标识和参数，按输入顺序为每个目标生成一个候选动作，选择和预算由宿主管理。 |
| [`reda/generation/plugins/plans.py`](../reda/generation/plugins/plans.py) | 领域建议插件，计算值仅为预览估计。 |

## 工程知识与预审 X-01–X-24

| 文件 | 用途 |
|---|---|
| [`reda/knowledge/__init__.py`](../reda/knowledge/__init__.py) | X 工程预审入口，输入为声明而非受信任回执。 |
| [`reda/knowledge/board.py`](../reda/knowledge/board.py) | 按指定修订只读导入设计，不复用结果缓存。 |
| [`reda/knowledge/design.py`](../reda/knowledge/design.py) | X-06..11 有界离线设计评审，不授予批准。 |
| [`reda/knowledge/relations.py`](../reda/knowledge/relations.py) | X-05/20 有向工程依赖与进程内纯检查复用。 |
| [`reda/knowledge/experience.py`](../reda/knowledge/experience.py) | X-03/04/21/22 对不可信 JSON 案例库的有界只读评审。 |
| [`reda/knowledge/power.py`](../reda/knowledge/power.py) | X-12..15 对声明 PCB 路径的有界只读检查，不是 SI/PI 证明。 |
| [`reda/knowledge/production.py`](../reda/knowledge/production.py) | X-16/17 热、装配、工艺与治具的有界筛选。 |
| [`reda/knowledge/priorities.py`](../reda/knowledge/priorities.py) | X-18/19 受限比较与单条建议下一步，不授予批准。 |
| [`reda/knowledge/rules.py`](../reda/knowledge/rules.py) | 评审主题规则，不等同于 66 项无条件 DRC 检查。 |
| [`reda/knowledge/schedule.py`](../reda/knowledge/schedule.py) | Y-02/04 在花费可支配预览步骤前冻结工作清单。 |

## 实时 EDA 观察 AB-01–AB-18

| 文件 | 用途 |
|---|---|
| [`reda/integrations/gateway.py`](../reda/integrations/gateway.py) | 面向 Run API Gateway 2.0.1 的只读 MCP 传输。 |
| [`reda/integrations/gateway_view.py`](../reda/integrations/gateway_view.py) | Gateway 2.0.1 视图契约及纯内存预览，图片可解码不等于已验证。 |
| [`reda/integrations/gateway_data.py`](../reda/integrations/gateway_data.py) | 对解包后的 Gateway v2 观察做有界投影，不是发布证据。 |
| [`reda/integrations/gateway_compare.py`](../reda/integrations/gateway_compare.py) | AB-16 独立读取隔离原生副本做交叉核对，不把实时板标为已验证。 |
| [`reda/integrations/gateway_compare.js`](../reda/integrations/gateway_compare.js) | 仅在私有立创副本上运行的交叉核对辅助脚本。 |
| [`reda/integrations/live.py`](../reda/integrations/live.py) | AB 可选、仅观察的桥接，不接受模型端点、原始脚本或编辑器写入。 |

## 工序模板

文件名使用稳定存储键。界面 P0 是项目主代理，下列显示编号指初始顺序，插入后会顺延。

| 文件 | 用途 |
|---|---|
| [`steps/README.md`](../steps/README.md) | 13 道内置工序显示顺序、稳定键、输入检查及模板维护入口。 |
| [`steps/P1.json`](../steps/P1.json) | P1 调研和可行性分析，将 `refs/refs.md` 交给需求工序。 |
| [`steps/P0.json`](../steps/P0.json) | P2 结合调研结果核对需求规格 `spec.md` 和签认记录 `reviews/P0.json`。 |
| [`steps/P2.json`](../steps/P2.json) | P3 需求确认后复核架构选型 `arch.md` 和签认记录 `reviews/P2.json`。 |
| [`steps/P3.json`](../steps/P3.json) | P4 依据架构复核电源树 `power.md` 和签认记录 `reviews/P3.json`。 |
| [`steps/P4.json`](../steps/P4.json) | P5 逐脚比对原理图网表 `schematic.net` 与接线意图 `intent.json`。 |
| [`steps/P5.json`](../steps/P5.json) | P6 复核器件和封装清单 `parts.csv` 及签认记录 `reviews/P5.json`。 |
| [`steps/P6.json`](../steps/P6.json) | P7 复核 `placement.json`、`reviews/P6.json`，设置 3 mm 去耦距离上限。 |
| [`steps/P7.json`](../steps/P7.json) | P8 布局后复核布线说明 `routing.md` 与签认记录 `reviews/P7.json`。 |
| [`steps/P8.json`](../steps/P8.json) | P9 读取 `pcb-drc.json` 判断 PCB 设计规则检查结果。 |
| [`steps/P9.json`](../steps/P9.json) | P10 复核可制造性报告 `dfm.md` 与签认记录 `reviews/P9.json`。 |
| [`steps/P10.json`](../steps/P10.json) | P11 检查制造文件清单 `fab-manifest.json` 与签认记录 `reviews/P10.json`。 |
| [`steps/P11.json`](../steps/P11.json) | P12 复核首件测试记录 `first-article.md` 和签认记录 `reviews/P11.json`。 |
| [`steps/P12.json`](../steps/P12.json) | P13 复核项目复盘报告 `review.md` 与签认记录 `reviews/P12.json`。 |

## 评测脚本与基线

在仓库根目录运行。查用途和执行条件见[脚本导航](../scripts/README.md)，按功能复测见[回归测试](#回归测试)。

### 维护命令与基准工具

| 文件 | 用途 |
|---|---|
| [`scripts/PortableLauncher.cs`](../scripts/PortableLauncher.cs) | 按内置包哈希释放运行时并启动桌面程序。 |
| [`scripts/README.md`](../scripts/README.md) | 常用检查、评测、验收和构建命令，标明哪些操作会连接模型、打开窗口或写入工程。 |
| [`scripts/RedaPCB.FCMacro`](../scripts/RedaPCB.FCMacro) | 在 FreeCAD 中按交换文件建板，或导出当前 Reda 文档的机械调整。 |
| [`scripts/agent_eval.py`](../scripts/agent_eval.py) | K-12 代理用例和 N-09 技能评测。默认离线核对工具回执，`--skills` 选择技能组，`--live` 显式使用配置的模型。 |
| [`scripts/benchmark.py`](../scripts/benchmark.py) | 在合成工程执行查询、换料、影响传播、副本和恢复用例，逐项对比工程基线。 |
| [`scripts/build-icon.py`](../scripts/build-icon.py) | 用带 librsvg 的 ffmpeg 渲染图标 SVG，再用 Pillow 打包多尺寸 `icon.ico`。找不到 ffmpeg 时设置 `REDA_FFMPEG`。 |
| [`scripts/build-portable.py`](../scripts/build-portable.py) | 将便携外壳单独编译到 `shell/target/portable/`，校验嵌入式 Python，收集源码、工序模板、内置技能与计算附件、8 个指定诊断输入、Archify 运行文件和桌面程序。 |
| [`scripts/check-native.py`](../scripts/check-native.py) | 检查原生编辑器与工具链可用性。 |
| [`scripts/check_architecture.py`](../scripts/check_architecture.py) | 静态检查顶层依赖环、直接双向依赖、分层约束和数据库访问入口。 |
| [`scripts/check_repository.py`](../scripts/check_repository.py) | 默认按 Git 索引检查两份逐文件说明、路径链接、Markdown 标题、界面资源和 Archify 上游摘要。加 `--worktree` 可检查未暂存的移动，只读且不联网。 |
| [`scripts/isolated_regression.py`](../scripts/isolated_regression.py) | 隔离项目、配置和临时缓存，兼容旧测试短名，退出时清理 Windows 长路径。用 `--all` 跑 Python 与基准，`--ui` 检查前端，`--desktop` 另做桌面联测。 |
| [`scripts/model_samples.py`](../scripts/model_samples.py) | 需显式指定配置名的固定接口样本，每次运行上限六个请求。 |
| [`scripts/profile_workflow.py`](../scripts/profile_workflow.py) | 在合成工程上采集 H-06、H-07、H-08 的耗时与关键调用次数。 |
| [`scripts/release_version.py`](../scripts/release_version.py) | 预览专题对应版本，检查并同步源码、桌面、Cargo 与 README 的产品版本。 |
| [`scripts/tool_benchmark.py`](../scripts/tool_benchmark.py) | 评测工具选择、参数、并发、版本、恢复、分页、上下文和权限，检测评测期间的代码变化。 |
| [`scripts/tool_scenarios.py`](../scripts/tool_scenarios.py) | 构造隔离项目和模拟模型提议，调用实际注册表、分派器与证据读取器。 |

### 专题验收与回放

| 文件 | 用途 |
|---|---|
| [`scripts/acceptance/aa_acceptance.py`](../scripts/acceptance/aa_acceptance.py) | AA 分级求解与独立回放的离线验收脚本。 |
| [`scripts/acceptance/aa_faults.py`](../scripts/acceptance/aa_faults.py) | 生成 RVP-02 合成故障输入。 |
| [`scripts/acceptance/ab_acceptance.py`](../scripts/acceptance/ab_acceptance.py) | AB 实时观察离线协议、桌面与原生副本验收，可选真实桥接检查。 |
| [`scripts/acceptance/ae_benchmark.py`](../scripts/acceptance/ae_benchmark.py) | 构造三种规模的临时项目，测量进程内重复读取和桌面命令行子进程的耗时。 |
| [`scripts/acceptance/aj_acceptance.py`](../scripts/acceptance/aj_acceptance.py) | 从同步空板回放候选，支持原生生成、离线复核和故障返工实验。 |
| [`scripts/acceptance/aj_plots.py`](../scripts/acceptance/aj_plots.py) | 按已核验的光绘资料渲染图层和离线查板页，需要 Pillow。 |
| [`scripts/acceptance/aj_review.html`](../scripts/acceptance/aj_review.html) | 离线查板页模板，承载图层、位号与网络定位控件。 |
| [`scripts/acceptance/ak_acceptance.py`](../scripts/acceptance/ak_acceptance.py) | 实测三档对话的命令行传输量，核对 50 页历史，可用原始 AJ 审查包复验交付卡的四类预览和五类变化。 |
| [`scripts/acceptance/q_replay.py`](../scripts/acceptance/q_replay.py) | 离线回放 BREATH-555 R3 和 INV48-CN R10 验证记录与反例。 |
| [`scripts/acceptance/rvp02.py`](../scripts/acceptance/rvp02.py) | RVP-02 离线故障实验入口。 |
| [`scripts/acceptance/t_external.py`](../scripts/acceptance/t_external.py) | 显式启用后，在公开样例的隔离副本上进行立创原生重绘、铺铜与回读验收。 |
| [`scripts/acceptance/t_replay.py`](../scripts/acceptance/t_replay.py) | 离线回放 R10 参考工程，对比精确搜索和自适应搜索结果。 |
| [`scripts/acceptance/t_repour.js`](../scripts/acceptance/t_repour.js) | 在确认身份的 R3 测试副本中重铺两处地铜，核对元件和铺铜数量后保存。 |
| [`scripts/acceptance/vw_acceptance.py`](../scripts/acceptance/vw_acceptance.py) | 只读回放 R3 与逆变器 R10 归档，核对决策证据并测量预览开销。 |
| [`scripts/acceptance/x_acceptance.py`](../scripts/acceptance/x_acceptance.py) | 以归档快照和 R10 分析模型复验工程预审结果。 |
| [`scripts/acceptance/y_acceptance.py`](../scripts/acceptance/y_acceptance.py) | 通过桌面同源的 JSON 分派入口回放按需调度与增量复核。 |
| [`scripts/acceptance/y_benchmark.py`](../scripts/acceptance/y_benchmark.py) | 在独立解释器中按同一编辑序列成对测量调度策略和冷、热耗时。 |
| [`scripts/acceptance/z_acceptance.py`](../scripts/acceptance/z_acceptance.py) | 按清单盲测图纸解析，比较位号、引脚及拓扑预期，输出去路径报告。 |

### 固定输入与基线

部分基准把脚本与用例相对路径纳入套件摘要。移动前应确认前后结果仍然可比。

| 文件 | 用途 |
|---|---|
| [`tests/baseline-v1.json`](../tests/baseline-v1.json) | 工程基准的历史结果、套件摘要和误放行记录。 |
| [`tests/benchmark-v1.json`](../tests/benchmark-v1.json) | 工程基准的输入情景与逐项预期。 |
| [`tests/reference_cases.json`](../tests/reference_cases.json) | 参考检索测试用的候选设计和查询集合。 |
| [`tests/tool-baseline-v1.json`](../tests/tool-baseline-v1.json) | 工具基准的逐例结果和运行指标。 |
| [`tests/tool-cases-v1.json`](../tests/tool-cases-v1.json) | 工具基准的场景编号与预期行为。 |

## 回归测试

[测试指南](../tests/README.md) · [对话和模型](#代理模型与对话) · [工序与交付](#工序证据与交付) · [离线前端](#前端交互) · [桌面](#桌面联测)

可直接用 `python -B scripts/isolated_regression.py test_ak_trace` 指定文件短名，也可以使用完整模块名 `tests.agent.test_ak_trace`。

| 文件 | 用途 |
|---|---|
| [`tests/README.md`](../tests/README.md) | 按功能选择测试，解释短名、完整模块名、界面测试、外部工具与基准边界。 |
| [`tests/__init__.py`](../tests/__init__.py) | 固定仓库测试包的导入根路径，使跨功能夹具与 unittest 发现使用相同模块名。 |

### 代理、模型与对话

| 文件 | 用途 |
|---|---|
| [`tests/agent/__init__.py`](../tests/agent/__init__.py) | 将代理、模型与对话测试标记为可由 unittest 递归发现的包。 |
| [`tests/agent/test_ad_protocol.py`](../tests/agent/test_ad_protocol.py) | 单轮工具协议纠错、超限截断、重试次数和审批后续跑的边界。 |
| [`tests/agent/test_adapters.py`](../tests/agent/test_adapters.py) | 协议转换、缓存用量、截断回复和回退处理。 |
| [`tests/agent/test_ae_context.py`](../tests/agent/test_ae_context.py) | 模型上下文预算、费用预留、重复工具名省略及裁剪时保留失败证据。 |
| [`tests/agent/test_af_auto.py`](../tests/agent/test_af_auto.py) | 自动模式的协议探测、已验证结果复用、过期和人工指定方式。 |
| [`tests/agent/test_af_context.py`](../tests/agent/test_af_context.py) | 单轮操作索引、回执复用、长内容压缩和提案编号保留。 |
| [`tests/agent/test_af_decide.py`](../tests/agent/test_af_decide.py) | 决策参数的同层与旧格式兼容、冲突拒绝及原生调用校验。 |
| [`tests/agent/test_af_goals.py`](../tests/agent/test_af_goals.py) | 单目标写入成功后的收尾条件和多目标请求的继续处理。 |
| [`tests/agent/test_af_guidance.py`](../tests/agent/test_af_guidance.py) | 首轮流式追问、无效参数纠错及后续请求失败时的回退。 |
| [`tests/agent/test_af_orchestrator.py`](../tests/agent/test_af_orchestrator.py) | 相同版本复用、外部变更失效、重复写入防护与权限复查。 |
| [`tests/agent/test_af_progress.py`](../tests/agent/test_af_progress.py) | 按回执顺序识别实际进展、循环和重复查询，避免复用结果重复计数。 |
| [`tests/agent/test_af_questions.py`](../tests/agent/test_af_questions.py) | 工具失败与历史压缩后保留仍可回答的问题和对应证据。 |
| [`tests/agent/test_ag_recovery.py`](../tests/agent/test_ag_recovery.py) | 六轮合成回放、断流降级、断点与权限、写入去重和样本边界。 |
| [`tests/agent/test_am_recovery.py`](../tests/agent/test_am_recovery.py) | 用隔离编辑器复现绘图保存后超时，核对同版成果、输入漂移、已登记与继承回执。 |
| [`tests/agent/test_am_guidance.py`](../tests/agent/test_am_guidance.py) | 覆盖分组问答、续读的版本和上下文绑定、缺失文件与权限隔离。 |
| [`tests/agent/test_an_recovery.py`](../tests/agent/test_an_recovery.py) | 验证计算纠错、超额批次、本轮查料复用、过期、撤权和缺项提示。 |
| [`tests/agent/test_ao_advice.py`](../tests/agent/test_ao_advice.py) | 用新手和自制两种路线核对问题、建议、危险操作拦截、价格和推荐依据。 |
| [`tests/agent/test_ao_turns.py`](../tests/agent/test_ao_turns.py) | 检查工具余额、批次拒绝、原稿纠错、完整输入复用和恢复后的显式版次。 |
| [`tests/agent/test_agent_eval.py`](../tests/agent/test_agent_eval.py) | 离线评分、模型缺失时的阻断，以及从修改建议到复验的证据交接。 |
| [`tests/agent/test_agent_extensions.py`](../tests/agent/test_agent_extensions.py) | 联网审批、外部资料隔离、旧版 JSON 技能和并行派工。 |
| [`tests/agent/test_agent_routing.py`](../tests/agent/test_agent_routing.py) | 模型继承与代理切换后的对话归属。 |
| [`tests/agent/test_agent_runtime.py`](../tests/agent/test_agent_runtime.py) | 主代理工程工具、草稿版本、数值计算限制、证据存储与权限。 |
| [`tests/agent/test_agent_tasks.py`](../tests/agent/test_agent_tasks.py) | 计划续跑、失效断点、草稿修复回退和证据检索。 |
| [`tests/agent/test_ah2_coordination.py`](../tests/agent/test_ah2_coordination.py) | 派工冲突、消息回传、预算与签认的离线回归。 |
| [`tests/agent/test_ah3_tasks.py`](../tests/agent/test_ah3_tasks.py) | 任务授权隔离、提问校验和重复复核的离线回归。 |
| [`tests/agent/test_ah_dialogue.py`](../tests/agent/test_ah_dialogue.py) | 询问、续答、派工、跨项目策略或撤权时的问答隔离、停止和过期检查。 |
| [`tests/agent/test_ak_history.py`](../tests/agent/test_ak_history.py) | 在千轮临时会话验证固定边界、跨段翻页、旧库只读、权限、轻量目录、回执和同名替换。 |
| [`tests/agent/test_ak_trace.py`](../tests/agent/test_ak_trace.py) | 复现用户答复、获批保存草稿、后台委托和中断恢复，核对旧库歧义、接续记录损坏、消息、索引误命中和读取范围。 |
| [`tests/agent/test_background_process.py`](../tests/agent/test_background_process.py) | 子进程执行期间主对话追问与换段。 |
| [`tests/agent/test_conversations.py`](../tests/agent/test_conversations.py) | 记忆隔离、历史重放和跨进程续聊。 |
| [`tests/agent/test_e2_health.py`](../tests/agent/test_e2_health.py) | D-02 模型端点冷却、限流等待、并发试探和恢复。 |
| [`tests/agent/test_e2_roundtrip.py`](../tests/agent/test_e2_roundtrip.py) | D-02 本地模拟接口的真实 HTTP 序列化、工具调用配对、纠错与归档。 |
| [`tests/agent/test_e2_streaming.py`](../tests/agent/test_e2_streaming.py) | D-02 Responses 和 Messages 流式分片、终止事件、异常与长度上限。 |
| [`tests/agent/test_pages.py`](../tests/agent/test_pages.py) | 长证据分页、UTF-8 边界、多板选择和续读来源校验。 |
| [`tests/agent/test_recall.py`](../tests/agent/test_recall.py) | 长回执预算、变更理由和历史追溯。 |
| [`tests/agent/test_segments.py`](../tests/agent/test_segments.py) | 归档、换段与迟到回执。 |
| [`tests/agent/test_tool_progress.py`](../tests/agent/test_tool_progress.py) | 当前工序进度、重试计数、审批阻断和敏感参数过滤。 |

### 桌面、项目与权限

| 文件 | 用途 |
|---|---|
| [`tests/workspace/__init__.py`](../tests/workspace/__init__.py) | 将桌面、项目与权限测试标记为可由 unittest 递归发现的包。 |
| [`tests/workspace/test_ac_security.py`](../tests/workspace/test_ac_security.py) | AC-01/02：策略差量保存、创建时授权与外发范围校验。 |
| [`tests/workspace/test_ac_security_ui.py`](../tests/workspace/test_ac_security_ui.py) | AC 安全中心界面脚本的离线 DOM 检查。 |
| [`tests/workspace/test_am_assistance.py`](../tests/workspace/test_am_assistance.py) | 覆盖协作方式切换、拟案答复保持待定、授权独立撤销和模型数据范围。 |
| [`tests/workspace/test_ad_grants.py`](../tests/workspace/test_ad_grants.py) | 创建项目时授权的范围、到期与撤销，核对续跑和历史拒绝的约束。 |
| [`tests/workspace/test_ad_jobs.py`](../tests/workspace/test_ad_jobs.py) | 后台任务遇到审批时的暂停、显式续跑、并行恢复和单次交付。 |
| [`tests/workspace/test_ae_jobs.py`](../tests/workspace/test_ae_jobs.py) | 任务领取、队列容量、暂停恢复和崩溃后防止重复执行与交付。 |
| [`tests/workspace/test_ae_view.py`](../tests/workspace/test_ae_view.py) | 跨块倒序读取决策台账、大项目响应上限和目录裁剪。 |
| [`tests/workspace/test_af_audit.py`](../tests/workspace/test_af_audit.py) | 工具复用审计、脱敏、历史记录兼容和界面展示。 |
| [`tests/workspace/test_ah5_inputs.py`](../tests/workspace/test_ah5_inputs.py) | AH-40 跨线程、跨进程、审批恢复和手工草稿回归。 |
| [`tests/workspace/test_ah6_status.py`](../tests/workspace/test_ah6_status.py) | AH-44～48 进度、签认、审批、派工、历史提示、断点保留与签认前检查的隔离测试。 |
| [`tests/workspace/test_ah7_approvals.py`](../tests/workspace/test_ah7_approvals.py) | AH-49～51 前台工序授权、断点核对、界面待办和到期时间的隔离测试。 |
| [`tests/workspace/test_application.py`](../tests/workspace/test_application.py) | 应用层、桌面及工序代理的权限边界和跨阶段交接。 |
| [`tests/workspace/test_jobs.py`](../tests/workspace/test_jobs.py) | 后台取消、重试和只读边界。 |
| [`tests/workspace/test_library.py`](../tests/workspace/test_library.py) | 旧版短指令的代理隔离、插件停用、项目和工序的回收恢复与记忆保留。 |
| [`tests/workspace/test_local_key.py`](../tests/workspace/test_local_key.py) | DPAPI 往返、错误基址、密文损坏、内存释放与不支持的平台。 |
| [`tests/workspace/test_operations.py`](../tests/workspace/test_operations.py) | 工具时间线、断点复查、输入变化和旧结果失效。 |
| [`tests/workspace/test_profile_management.py`](../tests/workspace/test_profile_management.py) | 旧模型配置迁移、改名与删除、代理绑定、方案复核和密钥切换。 |
| [`tests/workspace/test_recovery.py`](../tests/workspace/test_recovery.py) | 跨进程互斥和崩溃恢复。 |
| [`tests/workspace/test_recycle.py`](../tests/workspace/test_recycle.py) | 回收站清单变更、受保护项和删除边界。 |
| [`tests/workspace/test_security.py`](../tests/workspace/test_security.py) | 全局与代理策略、授权有效期、撤权、任务隔离和停止恢复。 |
| [`tests/workspace/test_skill_engine.py`](../tests/workspace/test_skill_engine.py) | 技能导入、依赖与升级、手动调用、分页、脚本限制、桌面预览、人工反馈和 N-09 评测。 |
| [`tests/workspace/test_stage_identity.py`](../tests/workspace/test_stage_identity.py) | 插入后派工映射和过期任务拒绝。 |
| [`tests/workspace/test_stages.py`](../tests/workspace/test_stages.py) | 工序模板、增删改移、回收站与默认能力。 |
| [`tests/workspace/test_versions.py`](../tests/workspace/test_versions.py) | 中文文件版本、删除和保留模式。 |
| [`tests/workspace/test_workspace.py`](../tests/workspace/test_workspace.py) | 工程副本导入、路径权限、增量索引、坐标回读和快照变化。 |

### 工序、证据与交付

| 文件 | 用途 |
|---|---|
| [`tests/workflow/__init__.py`](../tests/workflow/__init__.py) | 将工序、证据与交付测试标记为可由 unittest 递归发现的包。 |
| [`tests/workflow/test_ac18_user_flow.py`](../tests/workflow/test_ac18_user_flow.py) | AC-18：普通用户对话全流程回归，以脚本化模型和临时工程继续 RVP-02。 |
| [`tests/workflow/test_ac_scheduler.py`](../tests/workflow/test_ac_scheduler.py) | AC-11：工序只读分析 DAG、并行、复用与失效传播。 |
| [`tests/workflow/test_ac_shared_drafts.py`](../tests/workflow/test_ac_shared_drafts.py) | AC-06/07/17：共享记录、交付草稿与增量上下文。 |
| [`tests/workflow/test_ac_workflow.py`](../tests/workflow/test_ac_workflow.py) | AC-01–05/10/17：审批续跑、工具协议、回执核对与预算沿用。 |
| [`tests/workflow/test_acceptance.py`](../tests/workflow/test_acceptance.py) | 需求到判据的覆盖、上下限、测量数据和来源追溯。 |
| [`tests/workflow/test_ae_states.py`](../tests/workflow/test_ae_states.py) | 上游变更后旧证据、签认和评审预览失效。 |
| [`tests/workflow/test_ah5_cycles.py`](../tests/workflow/test_ah5_cycles.py) | AH-42 新引用环拦截、历史环人工处理和事务回滚测试。 |
| [`tests/workflow/test_ah8_research.py`](../tests/workflow/test_ah8_research.py) | P1 报告交接、权限与分页、P2 问答及两份文档联合签认。 |
| [`tests/workflow/test_ai_board_evidence.py`](../tests/workflow/test_ai_board_evidence.py) | PCB 与制造附件变更、清单路径、旧版文档和过期签认。 |
| [`tests/workflow/test_am_board_selection.py`](../tests/workflow/test_am_board_selection.py) | 核对临时副本隔离、同版查板、过期证据、权限和手动选板。 |
| [`tests/workflow/test_am_replay.py`](../tests/workflow/test_am_replay.py) | 临时工程内从两组需求、一次审批、绘图超时到网表登记和工程选版的完整回放。 |
| [`tests/workflow/test_an_handoff.py`](../tests/workflow/test_an_handoff.py) | 离线回放调研复算、审批、交接、同版签认失效和查料后保存设计。 |
| [`tests/workflow/test_ao_changes.py`](../tests/workflow/test_ao_changes.py) | 验证提案对照、正文要求、审批预览、受保护文件、签认读取和本地收尾。 |
| [`tests/workflow/test_ai_first_article.py`](../tests/workflow/test_ai_first_article.py) | 首件演练禁签、旧通过失效、独立两脚样例的全部工序和补件复核。 |
| [`tests/workflow/test_ak_delivery.py`](../tests/workflow/test_ak_delivery.py) | 验证长路径候选、回放去重和同版预览，覆盖板文件、源工程、约束、报告或发布索引异常时的失效处理。 |
| [`tests/workflow/test_delivery.py`](../tests/workflow/test_delivery.py) | 交付草案、证据有效期、实测记录、导出复查与防覆盖。 |
| [`tests/workflow/test_learning.py`](../tests/workflow/test_learning.py) | 项目隔离、经验去重、版本关联和复用前重验。 |
| [`tests/workflow/test_pipeline.py`](../tests/workflow/test_pipeline.py) | 模板共享、项目隔离与前置检查。 |
| [`tests/workflow/test_planning.py`](../tests/workflow/test_planning.py) | 判据覆盖、任务依赖顺序、阻断传播和就绪任务。 |
| [`tests/workflow/test_project_dispatch.py`](../tests/workflow/test_project_dispatch.py) | 主代理派工和实际 DRC 回执。 |
| [`tests/workflow/test_q_progress.py`](../tests/workflow/test_q_progress.py) | 工序证据、快照恢复、目录变化、只读批次和计划依赖。 |
| [`tests/workflow/test_requirements.py`](../tests/workflow/test_requirements.py) | 参数来源、否定需求、单位换算、范围合并和冲突保留。 |
| [`tests/workflow/test_review.py`](../tests/workflow/test_review.py) | 独立审查的参考依据、待确认项、证据缺口和只读边界。 |
| [`tests/workflow/test_shared_rework.py`](../tests/workflow/test_shared_rework.py) | 需求返工与跨项目经验复用。 |
| [`tests/workflow/test_skills.py`](../tests/workflow/test_skills.py) | H-05 操作顺序、授权和批处理，副本变更、独立网表同步及恢复。 |
| [`tests/workflow/test_verification.py`](../tests/workflow/test_verification.py) | H-06 防回执替换、版本失效、证据不足和修复重新审批。 |

### 工程副本、图纸与 EDA 接口

| 文件 | 用途 |
|---|---|
| [`tests/eda/__init__.py`](../tests/eda/__init__.py) | 将工程副本、图纸与 EDA 接口测试标记为可由 unittest 递归发现的包。 |
| [`tests/eda/test_ab_data.py`](../tests/eda/test_ab_data.py) | 观察结果中的 PCB、原理图、DRC 数据投影及不完整结果处理。 |
| [`tests/eda/test_ab_gateway.py`](../tests/eda/test_ab_gateway.py) | 在内存中验证本地网关握手、连接参数、只读操作与返回格式。 |
| [`tests/eda/test_ab_live.py`](../tests/eda/test_ab_live.py) | 桌面观察的授权、停止、文档切换、版本比对和双通道交接。 |
| [`tests/eda/test_ab_view.py`](../tests/eda/test_ab_view.py) | 内嵌图像重编码、裁剪、元数据清理及图像大小限制。 |
| [`tests/eda/test_ac15_16_schematic.py`](../tests/eda/test_ac15_16_schematic.py) | AC-15/16：L0/L1 草图与 L2/L3 原生复验（离线合成数据）。 |
| [`tests/eda/test_ad_native.py`](../tests/eda/test_ad_native.py) | 原生绘图的输入预检、独立逐脚意图、隔离执行、回读和上游失效。 |
| [`tests/eda/test_am_registration.py`](../tests/eda/test_am_registration.py) | 验证网表登记只作用于当前项目、工序和同版 L3 原理图，检查停用、重复和过期分支。 |
| [`tests/eda/test_am_precheck.py`](../tests/eda/test_am_precheck.py) | 覆盖跨页试放、真实引脚差异、封装与属性冲突、前置检查和最终 DRC 的边界。 |
| [`tests/eda/test_am_native_timeout.py`](../tests/eda/test_am_native_timeout.py) | 模拟编辑器请求和进程超时，核对当前步骤、只读复核提示、停止重试、保留旧版及隐藏调用信息。 |
| [`tests/eda/test_an_labels.py`](../tests/eda/test_an_labels.py) | 用多分支网对照 Source 隐式标签与 Canvas，检查局部重排范围和逐脚意图。 |
| [`tests/eda/test_an_passives.py`](../tests/eda/test_an_passives.py) | 验证显式和简表选料、实值及虚报反例、原生网表属性和无源板供电检查适用性。 |
| [`tests/eda/test_archify.py`](../tests/eda/test_archify.py) | 图解按需提示、输入校验、运行时隔离、预览与导出边界、源码分析与便携包清单。 |
| [`tests/eda/test_board_versions.py`](../tests/eda/test_board_versions.py) | 模拟写入失败、误改网络和 Git 恢复。 |
| [`tests/eda/test_canvas.py`](../tests/eda/test_canvas.py) | 画布引用、双向选区、过期视图、查看副本和会话清理。 |
| [`tests/eda/test_design.py`](../tests/eda/test_design.py) | 联合复验、原理图重排、板框、禁布区与复杂布线。 |
| [`tests/eda/test_e3_index.py`](../tests/eda/test_e3_index.py) | D-03 器件库、图页、实例与引脚证据关联及冲突提示。 |
| [`tests/eda/test_g_design.py`](../tests/eda/test_g_design.py) | 工程设计服务的默认板选择、电源与引脚检查、原生验收和下游状态更新。 |
| [`tests/eda/test_hardware_ir.py`](../tests/eda/test_hardware_ir.py) | 同版解析复用、工程差异、编辑回执、未完成写入和恢复。 |
| [`tests/eda/test_native.py`](../tests/eda/test_native.py) | 工具声明、调用范围、批次校验、预算、重复调用与回执。 |
| [`tests/eda/test_project_inspect.py`](../tests/eda/test_project_inspect.py) | PCB 读取范围、格式错误与只读行为。 |
| [`tests/eda/test_schematic.py`](../tests/eda/test_schematic.py) | 原理图多页选择、结构反例、文件变化与命令行返回值。 |
| [`tests/eda/test_schematic_generation.py`](../tests/eda/test_schematic_generation.py) | 原生图页生成、未接线或歧义输入拒绝、网表回读与来源变更后的失效处理。 |
| [`tests/eda/test_synthesis.py`](../tests/eda/test_synthesis.py) | 模块匹配、报价汇总、组合预算、回读及过期来源拒绝。 |
| [`tests/eda/test_ap_library.py`](../tests/eda/test_ap_library.py) | 本机工作区隔离、单次共享、跨项目导入与撤回、来源和包内容失效。 |
| [`tests/eda/test_ap_matching.py`](../tests/eda/test_ap_matching.py) | 模块版本一致性、负载分配穷举对照和按组合缺口检索的授权边界。 |
| [`tests/eda/test_ap_reuse.py`](../tests/eda/test_ap_reuse.py) | 双项目同路径计划执行与回读、原文件保护、写入期间来源变化。 |
| [`tests/eda/test_t_schematic.py`](../tests/eda/test_t_schematic.py) | 原理图阅读顺序、锁定位置、引脚与未接脚核对及分支点。 |
| [`tests/eda/test_w_schematic.py`](../tests/eda/test_w_schematic.py) | 原理图只读语义分组、跨页端口、页面容量与受保护模块。 |
| [`tests/eda/test_y_schematic.py`](../tests/eda/test_y_schematic.py) | 多页原理图局部重排、全量回退和未改页面的引脚回读。 |
| [`tests/eda/test_y_sheets.py`](../tests/eda/test_y_sheets.py) | 归档工程的图页局部编辑范围、位置锁、线段保护及变更回放。 |

### 电路分析、选料与参考检索

| 文件 | 用途 |
|---|---|
| [`tests/analysis/__init__.py`](../tests/analysis/__init__.py) | 将电路分析、选料与参考检索测试标记为可由 unittest 递归发现的包。 |
| [`tests/analysis/test_aa_references.py`](../tests/analysis/test_aa_references.py) | 参考拓扑跨位号和网络名称的匹配、歧义拒绝及只读迁移。 |
| [`tests/analysis/test_ac_devices.py`](../tests/analysis/test_ac_devices.py) | AC-12：批量查料会话、参数与清理（模拟 CLI）。 |
| [`tests/analysis/test_ac_reference_hub.py`](../tests/analysis/test_ac_reference_hub.py) | AC-13/14：工程联合检索与器件证据核对。 |
| [`tests/analysis/test_ad_handoff.py`](../tests/analysis/test_ad_handoff.py) | 对话交接时区分检索命中、引用与采纳，核对器件证据和当前有效草图。 |
| [`tests/analysis/test_ad_parts.py`](../tests/analysis/test_ad_parts.py) | 分批查料的缺项补查、部分命中、超时保留和跨批次冲突处理。 |
| [`tests/analysis/test_an_divider.py`](../tests/analysis/test_an_divider.py) | 覆盖双路 512 个工况、单位和公差、单一候选失败、报告失效与读取权限。 |
| [`tests/analysis/test_ao_selection.py`](../tests/analysis/test_ao_selection.py) | 验证开关状态表、额定输入、分组金额、候选排序和弱相关结果的使用边界。 |
| [`tests/analysis/test_ap_references.py`](../tests/analysis/test_ap_references.py) | 用固定 GitHub 树与本地文件复验参考提取、隔离、补证、许可和组合。 |
| [`tests/analysis/test_ah4_references.py`](../tests/analysis/test_ah4_references.py) | 参考工序的原生工具、实际草稿、权限和追问短回归。 |
| [`tests/analysis/test_ah8_search.py`](../tests/analysis/test_ah8_search.py) | 检索授权、来源切换、敏感词拦截和证书校验。 |
| [`tests/analysis/test_ai_catalog_design.py`](../tests/analysis/test_ai_catalog_design.py) | 当轮查料、紧凑接线、冲突来源、漏脚和显式针号。 |
| [`tests/analysis/test_datasheet.py`](../tests/analysis/test_datasheet.py) | 手册导入、表格单位、模糊候选、人工复核及约束传递。 |
| [`tests/analysis/test_drc_cli.py`](../tests/analysis/test_drc_cli.py) | DRC 正例、违规和损坏输入。 |
| [`tests/analysis/test_electrical.py`](../tests/analysis/test_electrical.py) | 参数单位、定时、分压、偏置和供电范围检查。 |
| [`tests/analysis/test_engineering.py`](../tests/analysis/test_engineering.py) | 验证电压、功率、封装、布局与制造五项检查的三种状态及跨工序拒绝，制造附件取自 R3 工程。 |
| [`tests/analysis/test_inverter.py`](../tests/analysis/test_inverter.py) | 桥臂识别、损耗、控制波形、仿真、测量判据与参考固件编译。 |
| [`tests/analysis/test_netlist_cli.py`](../tests/analysis/test_netlist_cli.py) | 网表接错、漏脚、多脚与文件读取失败。 |
| [`tests/analysis/test_q_analysis.py`](../tests/analysis/test_q_analysis.py) | 工况分析、候选方案、模型路由与工程回放。 |
| [`tests/analysis/test_q_system.py`](../tests/analysis/test_q_system.py) | 接口反例、换件复核、候选手册与两版工程的断点失效。 |
| [`tests/analysis/test_reference_changes.py`](../tests/analysis/test_reference_changes.py) | 本地 F-06 快照到 H-04 的交接、许可限制和失效输入。 |
| [`tests/analysis/test_references.py`](../tests/analysis/test_references.py) | 多来源检索、相似度、排序、许可、工况冲突和离线缓存。 |
| [`tests/analysis/test_simulation.py`](../tests/analysis/test_simulation.py) | 模型检查、数值边界、网表模板、周期测量和容差角点；本机有 ngspice 时另跑真实仿真。 |
| [`tests/analysis/test_simulation_backend.py`](../tests/analysis/test_simulation_backend.py) | 通用仿真后端 S-01–S-08：白名单、工况、模型库、结果失效与工具接入。 |
| [`tests/analysis/test_t_parts.py`](../tests/analysis/test_t_parts.py) | 手册条件与单位换算、封装几何、价格时效和库存比较。 |
| [`tests/analysis/test_topology.py`](../tests/analysis/test_topology.py) | 驱动关系、极性、充电支路、网络路径和物理焊盘证据。 |
| [`tests/analysis/test_w_part_repair.py`](../tests/analysis/test_w_part_repair.py) | 用 PCB、网表和手册回读验证替代料的供电、封装及证据时效。 |
| [`tests/analysis/test_y_parts.py`](../tests/analysis/test_y_parts.py) | 供电来源、引脚证据及报价时效变化时的选择性重算。 |

### 四层候选、铜箔与布线

| 文件 | 用途 |
|---|---|
| [`tests/pcb/__init__.py`](../tests/pcb/__init__.py) | 将四层候选、铜箔与布线测试标记为可由 unittest 递归发现的包。 |
| [`tests/pcb/test_aa_assurance.py`](../tests/pcb/test_aa_assurance.py) | 独立整板审查、受保护铜箔、锁定器件和工程快照完整性。 |
| [`tests/pcb/test_aa_equivalence.py`](../tests/pcb/test_aa_equivalence.py) | 通过引脚、姿态、焊盘和既有铜箔判断器件交换是否等价。 |
| [`tests/pcb/test_aa_hierarchical.py`](../tests/pcb/test_aa_hierarchical.py) | 分组布局、固定器件、联合位置调整和试布线反馈。 |
| [`tests/pcb/test_aa_integration.py`](../tests/pcb/test_aa_integration.py) | 公开求解入口的档位、预算、独立复核失败和超时处理。 |
| [`tests/pcb/test_aa_negotiation.py`](../tests/pcb/test_aa_negotiation.py) | 多端树、局部拆线重布、冲突协商、差分对和失败回滚。 |
| [`tests/pcb/test_aj_autoboard.py`](../tests/pcb/test_aj_autoboard.py) | 在合成空板和 MP4 同步板上验证约束、开短路识别、版本失效和指定网络返工。 |
| [`tests/pcb/test_aj_cam.py`](../tests/pcb/test_aj_cam.py) | 验证光绘的封装尺寸、槽孔、刀具、图层与 IPC 电测网表一致性。 |
| [`tests/pcb/test_aj_permissions.py`](../tests/pcb/test_aj_permissions.py) | 检查副本和项目两项授权同时生效、成对消耗，以及换版、过期和停止时的处理。 |
| [`tests/pcb/test_pcb.py`](../tests/pcb/test_pcb.py) | 几何、布局布线、差分与时序、机械交换、原生 DRC 和候选发布。 |
| [`tests/pcb/test_pcb_insight.py`](../tests/pcb/test_pcb_insight.py) | 核验交互式装配数据、板级差异与制造规则反例。 |
| [`tests/pcb/test_q_layout.py`](../tests/pcb/test_q_layout.py) | 参数化模块副本、布局约束、双引擎搜索、预算及 DRC 报告版本匹配。 |
| [`tests/pcb/test_t_assembly.py`](../tests/pcb/test_t_assembly.py) | 装配高度、公差、开孔、翻转与运动路径的干涉反例。 |
| [`tests/pcb/test_t_copper.py`](../tests/pcb/test_t_copper.py) | 覆铜断裂、回流路径、孤岛、窄颈和孔工艺的几何反例。 |
| [`tests/pcb/test_t_strategy.py`](../tests/pcb/test_t_strategy.py) | 层叠与参考面选择、布局保护、局部拆线和搜索预算。 |
| [`tests/pcb/test_w_local_copper.py`](../tests/pcb/test_w_local_copper.py) | 在钻孔附近核对铜箔和跨层连接，识别局部断线与邻线干扰。 |
| [`tests/pcb/test_y_assembly.py`](../tests/pcb/test_y_assembly.py) | 按需安排装配、铺铜及回流检查，验证模型缺失和预算限制。 |
| [`tests/pcb/test_y_holdout.py`](../tests/pcb/test_y_holdout.py) | 用独立样例复核差分对、改线、删除恢复和参考面分裂。 |
| [`tests/pcb/test_y_project.py`](../tests/pcb/test_y_project.py) | 预览与应用时校验同一项目的快照、选项、线宽与工艺限制。 |
| [`tests/pcb/test_y_routing.py`](../tests/pcb/test_y_routing.py) | 两种搜索引擎的间距、线宽、差分对、参考面与独立铜箔回读。 |
| [`tests/pcb/test_y_strategy.py`](../tests/pcb/test_y_strategy.py) | 单轮策略的几何差异、变更失效、预算隔离和独立回放。 |
| [`tests/pcb/test_y_strategy_matrix.py`](../tests/pcb/test_y_strategy_matrix.py) | 在相同计算总量下重放 6 × 4 组布线障碍对照实验。 |

### 工程决策、预审与增量调度

| 文件 | 用途 |
|---|---|
| [`tests/decisions/__init__.py`](../tests/decisions/__init__.py) | 将工程决策、预审与增量调度测试标记为可由 unittest 递归发现的包。 |
| [`tests/decisions/test_aa_horizon.py`](../tests/decisions/test_aa_horizon.py) | 多步前瞻调度的依赖、覆盖率、剪枝与分数预算。 |
| [`tests/decisions/test_aa_performance.py`](../tests/decisions/test_aa_performance.py) | 统计预览复用时实际执行的几何编码与依赖计算次数。 |
| [`tests/decisions/test_aa_rvp02.py`](../tests/decisions/test_aa_rvp02.py) | RVP-02 的采样电压、接线、跨页和供电故障反例与修复。 |
| [`tests/decisions/test_t_caba.py`](../tests/decisions/test_t_caba.py) | 证据来源、撤回和冲突，以及行动预算、审批和会话续跑。 |
| [`tests/decisions/test_v_acceptance.py`](../tests/decisions/test_v_acceptance.py) | 只读回放 R3 和 R10 归档，验证反例归属和预览成本比较。 |
| [`tests/decisions/test_v_ledger.py`](../tests/decisions/test_v_ledger.py) | 决策会话的持久化、并发预留、暂停、重放与预算结算。 |
| [`tests/decisions/test_v_planner.py`](../tests/decisions/test_v_planner.py) | 按依赖、证据状态和历史成本选择待查证目标，重开已失效事项。 |
| [`tests/decisions/test_v_receipts.py`](../tests/decisions/test_v_receipts.py) | 复核工具回执与检查条件、模型、工况及工程版本的绑定。 |
| [`tests/decisions/test_w_flow.py`](../tests/decisions/test_w_flow.py) | 通过桌面入口串联预览、暂停、反例发现和受约束的方案组合。 |
| [`tests/decisions/test_w_host_guards.py`](../tests/decisions/test_w_host_guards.py) | 宿主的计算预算、回执复用、检查中断与契约升级处理。 |
| [`tests/decisions/test_w_orchestrator.py`](../tests/decisions/test_w_orchestrator.py) | 限定可分派动作、目标、参数与配额，核对重复目标和异常返回。 |
| [`tests/decisions/test_w_plugins.py`](../tests/decisions/test_w_plugins.py) | 各候选插件独立生成预览，组合时保留目标、限制和冲突。 |
| [`tests/decisions/test_x_design.py`](../tests/decisions/test_x_design.py) | 设计约束与需求冲突、优先反问和启动依赖环的识别。 |
| [`tests/decisions/test_x_experience.py`](../tests/decisions/test_x_experience.py) | 经验卡的适用条件、失效模式、反馈可比性和只读回放。 |
| [`tests/decisions/test_x_power.py`](../tests/decisions/test_x_power.py) | 电源回路、叠层与过孔电阻、路径压降和参考面缺口。 |
| [`tests/decisions/test_x_preflight.py`](../tests/decisions/test_x_preflight.py) | 从桌面入口核对预审范围、风险、待确认项及放行限制。 |
| [`tests/decisions/test_x_production.py`](../tests/decisions/test_x_production.py) | 热裕量、装配高度、工艺窗口和测试探针可达性。 |
| [`tests/decisions/test_x_relations.py`](../tests/decisions/test_x_relations.py) | 依赖闭包、缺少映射时的全量复核和不同范围间的缓存隔离。 |
| [`tests/decisions/test_y_cache.py`](../tests/decisions/test_y_cache.py) | 将缓存预览与独立全量结果比对，覆盖局部失效和中断恢复。 |
| [`tests/decisions/test_y_schedule.py`](../tests/decisions/test_y_schedule.py) | 调度预算、分页续跑、影子对照和验收时重新获取证据。 |
| [`tests/decisions/test_y_study.py`](../tests/decisions/test_y_study.py) | 工况扫描的边界与内部反例、断点恢复和 R10 归档复核。 |

### 工程理解、文件解析与制造资料

| 文件 | 用途 |
|---|---|
| [`tests/understanding/__init__.py`](../tests/understanding/__init__.py) | 将工程理解、文件解析与制造资料测试标记为可由 unittest 递归发现的包。 |
| [`tests/understanding/test_z_fabrication.py`](../tests/understanding/test_z_fabrication.py) | 制造附件与板版本、逐脚意图、光绘图层和电测点的匹配。 |
| [`tests/understanding/test_z_geometry.py`](../tests/understanding/test_z_geometry.py) | 双面器件的旋转、翻转、孔位、丝印和坐标单位转换。 |
| [`tests/understanding/test_z_geometry_evidence.py`](../tests/understanding/test_z_geometry_evidence.py) | 分层间距规则、线宽、矩阵选择与独立铺铜证据。 |
| [`tests/understanding/test_z_native.py`](../tests/understanding/test_z_native.py) | 立创单文件和文件夹工程的版本、库、符号与图页归属。 |
| [`tests/understanding/test_z_native_kicad.py`](../tests/understanding/test_z_native_kicad.py) | 只读解析 KiCad 单板与单图页，处理缺网、歧义和端点冲突。 |
| [`tests/understanding/test_z_raster.py`](../tests/understanding/test_z_raster.py) | 位图解码、裁剪范围、依赖缺失、损坏输入和资源上限。 |
| [`tests/understanding/test_z_topo_schematic.py`](../tests/understanding/test_z_topo_schematic.py) | 原理图结构检查的兼容行为、异常记录隔离和诊断上限。 |
| [`tests/understanding/test_z_topology.py`](../tests/understanding/test_z_topology.py) | 交叉与分支、连接点、端口和标签作用域对网络连通的影响。 |
| [`tests/understanding/test_z_understanding.py`](../tests/understanding/test_z_understanding.py) | 工程理解的读取权限、缓存隔离、来源变化和多种证据的冲突。 |
| [`tests/understanding/test_z_vector.py`](../tests/understanding/test_z_vector.py) | SVG 变换、复用图形、文本、连接点和引脚标签的识别。 |
| [`tests/understanding/test_z_vector_pdf.py`](../tests/understanding/test_z_vector_pdf.py) | PDF 多页旋转、曲线、虚线和文字提取，覆盖解析失败和资源限制。 |
| [`tests/understanding/test_z_vias.py`](../tests/understanding/test_z_vias.py) | 核对不同格式的过孔候选与孔径，防止仅凭钻孔判定电气连接。 |
| [`tests/understanding/z_fab_fixture.py`](../tests/understanding/z_fab_fixture.py) | 在临时目录生成双面板、钻孔、飞针和物料表，供制造资料测试共用。 |

### 版本、架构、基准与仓库维护

| 文件 | 用途 |
|---|---|
| [`tests/maintenance/__init__.py`](../tests/maintenance/__init__.py) | 将版本、架构、基准与仓库维护测试标记为可由 unittest 递归发现的包。 |
| [`tests/maintenance/test_af_build_info.py`](../tests/maintenance/test_af_build_info.py) | 桌面版本、路径提示和便携版与开发版构建目录隔离。 |
| [`tests/maintenance/test_benchmark.py`](../tests/maintenance/test_benchmark.py) | 按具体案例识别回归，拒绝混用不同评测集。 |
| [`tests/maintenance/test_contracts.py`](../tests/maintenance/test_contracts.py) | 摘要兼容性、能力目录、写入竞争及单次审批。 |
| [`tests/maintenance/test_release_version.py`](../tests/maintenance/test_release_version.py) | 跨 Z 进位、版本一致性、历史保留和换版失败回滚。 |
| [`tests/maintenance/test_repository.py`](../tests/maintenance/test_repository.py) | 模拟索引缺项、错链、大小写、重复项、上游篡改、遗漏脚本和短名冲突。检查跨目录调用、Windows 网络路径及异常退出时的深层缓存清理。 |
| [`tests/maintenance/test_structure.py`](../tests/maintenance/test_structure.py) | 回归导入顺序、边界、权限、预算、工程证据、会话归属、存储与缓存。 |
| [`tests/maintenance/test_tool_benchmark.py`](../tests/maintenance/test_tool_benchmark.py) | 逐项基准差异、版本变化、异常隔离与报告兼容性。 |
| [`tests/maintenance/test_y_benchmark.py`](../tests/maintenance/test_y_benchmark.py) | 成对基准的执行顺序、结果一致性、测量噪声与启用门槛。 |

### 前端交互

| 文件 | 用途 |
|---|---|
| [`tests/ui/test-archify-ui.mjs`](../tests/ui/test-archify-ui.mjs) | 加载聊天与来路模块，离线检查图解卡片、历史回复、预览与导出流程。 |
| [`tests/ui/test-autoboard.mjs`](../tests/ui/test-autoboard.mjs) | 检查四层预览、图层切换、网络高亮和候选操作的前端交互。 |
| [`tests/ui/test-chat.mjs`](../tests/ui/test-chat.mjs) | 对话发送、跨段翻页、来路、目录、Esc、草稿、交付预览失效、候选学堂入口与迟到回包回归。 |
| [`tests/ui/test-schematic-adapter.mjs`](../tests/ui/test-schematic-adapter.mjs) | 用内存编辑器运行原生试放适配器，核对器件属性、检查缺失和活动文档切换。 |
| [`tests/ui/test-decisions.mjs`](../tests/ui/test-decisions.mjs) | 检查「待决定 · 查证与修复」面板脚本。 |
| [`tests/ui/test-gateway.mjs`](../tests/ui/test-gateway.mjs) | 检查实时 EDA 对话框的授权、视图与失效处理。 |
| [`tests/ui/test-learning.mjs`](../tests/ui/test-learning.mjs) | 校验课程、术语、工序和位号映射、焊盘练习、实验边界、SVG、错题复习及存储降级。 |
| [`tests/ui/test-workspace.mjs`](../tests/ui/test-workspace.mjs) | 校验技能、停用插件、跨代理保存、模型配置、版本恢复和异步回执隔离。 |
| [`tests/ui/test-ui-state.mjs`](../tests/ui/test-ui-state.mjs) | 验证多项目并发、迟到消息隔离、文字合帧、工具即时刷新和中断末字保留。 |
| [`tests/ui/test-understanding.mjs`](../tests/ui/test-understanding.mjs) | 检查工程理解弹窗的解析与对照流程。 |

### 桌面联测

| 文件 | 用途 |
|---|---|
| [`tests/desktop/m0-recycle-test.ps1`](../tests/desktop/m0-recycle-test.ps1) | 早期工作台启动与退出循环检查，依赖当时的窗口标题和进程关系。 |
| [`tests/desktop/test-native-canvas.ps1`](../tests/desktop/test-native-canvas.ps1) | 启用立创原生画布测试，对照运行前后的样板窗口，可选桌面联测。 |
| [`tests/desktop/test-workbench.mjs`](../tests/desktop/test-workbench.mjs) | 用隔离 WebView2 验证协作偏好、同版网表登记、工程选板、模型、技能、草稿追溯、搜索、学堂与画布交互。 |

## 文档与样例

[文档导航](README.md) · [离线样例](../examples/README.md) · [样板项目](../projects/README.md)

### 总览与固定入口

| 文件 | 用途 |
|---|---|
| [`docs/AI-MP4-FM.md`](AI-MP4-FM.md) | AI 四层播放器的真实模型流程、评审接口、原生板绑定和离线复核。 |
| [`docs/ARCHIFY.md`](ARCHIFY.md) | 本地图解与源码分析：对话卡片、CLI 用法、分析范围、预览与导出的证据边界。 |
| [`docs/CHANGES.md`](CHANGES.md) | 系列编号、实现提交、验收条件及历史编号对照。 |
| [`docs/FILES.md`](FILES.md) | 逐个文件的职责与可点击路径，说明本地数据、上游清单和入库核对方法。 |
| [`docs/HISTORY.md`](HISTORY.md) | 按交付时的状态回查 v1.9.0 及更早版本的能力、限制和旧版程序下架情况。 |
| [`docs/INVERTER.md`](INVERTER.md) | M-01–M-10 逆变器分析、仿真与实测验证说明。 |
| [`docs/README.md`](README.md) | 按使用、学习、复核、开发和历史查阅组织文档，标出必须保留的工程入口。 |
| [`docs/ROADMAP.md`](ROADMAP.md) | 源码维护路线、AL 硬件学习和 AK 交付追溯，另存早期 C 系列规划及工序输入示例。 |
| [`docs/VERSIONING.md`](VERSIONING.md) | 专题、产品版本和修订号的关系，源码换版、Windows 打包、历史发布与本地清理规则。 |

### 操作与工程设计

| 文件 | 用途 |
|---|---|
| [`docs/engineering/HARDWARE-IR.md`](engineering/HARDWARE-IR.md) | 硬件模型、模块接口、工程副本变更与核验流程。 |
| [`docs/engineering/PCB-DESIGN.md`](engineering/PCB-DESIGN.md) | PCB 约束、布局布线候选、原生 DRC 与 FreeCAD 协同。 |
| [`docs/engineering/REFERENCES.md`](engineering/REFERENCES.md) | 参考来源、检索与筛选、缓存和审查交接流程。 |
| [`docs/engineering/SCHEMATIC.md`](engineering/SCHEMATIC.md) | O-01–O-14 原生原理图生成与接线复核。 |
| [`docs/engineering/SYNTHESIS.md`](engineering/SYNTHESIS.md) | 模块匹配、项目报价、组合预算与候选回读。 |
| [`docs/engineering/datasheet.md`](engineering/datasheet.md) | 本地 PDF 提取、手动确认、证据定位与电气约束使用方法。 |
| [`docs/engineering/topology.md`](engineering/topology.md) | 电路支路、引脚查询、电源网络与路径判断的适用范围。 |
| [`docs/guides/AGENT.md`](guides/AGENT.md) | 主代理、分析计划、证据与草稿、并行派工和模型评测的使用说明。 |
| [`docs/guides/ENGINEERING-VIEW.md`](guides/ENGINEERING-VIEW.md) | 工程分栏、多项目、图纸引用、器件学习与认网、立创原生画布联动。 |
| [`docs/guides/SKILL-ENGINE.md`](guides/SKILL-ENGINE.md) | 技能格式、16 个硬件技能、导入与启用、版本回退及效果评测。 |
| [`docs/guides/WORKBENCH.md`](guides/WORKBENCH.md) | 工作台布局、硬件学习、交付回查、模型配置、审批、恢复和设计任务操作。 |
| [`docs/methods/布局布线方法.md`](methods/布局布线方法.md) | 布局、布线经验和复核流程。 |

### 架构与维护

| 文件 | 用途 |
|---|---|
| [`docs/architecture/ARCHIFY-FILES.md`](architecture/ARCHIFY-FILES.md) | 按 14 个分区说明 Archify 上游文件用途，标明提取时经调整的 4 项。 |
| [`docs/architecture/ARCHITECTURE-BASELINE.md`](architecture/ARCHITECTURE-BASELINE.md) | 架构分层、共享契约、工作流整合、性能基线与回退边界。 |
| [`docs/architecture/ARCHITECTURE.md`](architecture/ARCHITECTURE.md) | 模块边界、历史与交付查询、离线学堂数据流和前后端回归入口。 |
| [`docs/architecture/DESIGN.md`](architecture/DESIGN.md) | 工序设计、权限与验收目标。 |
| [`docs/architecture/HANDOFF.md`](architecture/HANDOFF.md) | 源码版交接、学堂与历史交付复验入口、已发布样板及待核对事项。 |
| [`docs/decisions/0001-desktop-shell.md`](decisions/0001-desktop-shell.md) | Tauri 和 Python 组合的选型理由。 |

### 版本专题

| 文件 | 用途 |
|---|---|
| [`docs/versions/AA-SOLVER.md`](versions/AA-SOLVER.md) | AA 分级 PCB 求解：档位、求解器注册、拓扑建议、独立回放与边界。 |
| [`docs/versions/AB-GATEWAY.md`](versions/AB-GATEWAY.md) | AB 实时 EDA 观察：本机 Gateway V2 连接、只读快照、视图与交叉核对。 |
| [`docs/versions/AC-WORKFLOW.md`](versions/AC-WORKFLOW.md) | AC-01–AC-18 从对话到工程交付：安全选项、续跑、共享草稿、调度、检索、分级草图、普通用户全流程与隔离检查。 |
| [`docs/versions/AD-RVP02.md`](versions/AD-RVP02.md) | RVP-02 从零对话复测，记录审批、工序交接、器件证据和图纸版本问题的根因与修复。 |
| [`docs/versions/AF-CONVERGENCE.md`](versions/AF-CONVERGENCE.md) | AF-01～AF-24 工具调用收敛、工程决策参数兼容、协议纠错和隔离回放结果。 |
| [`docs/versions/AG-RECOVERY.md`](versions/AG-RECOVERY.md) | AG-01～AG-12 请求重试、回执复用、断点与真实固定样本验证。 |
| [`docs/versions/AJ-AUTOBOARD.md`](versions/AJ-AUTOBOARD.md) | 四层自动布局布线候选、离线复核、原生返工与独立光绘验收。 |
| [`docs/versions/AK-TRACE.md`](versions/AK-TRACE.md) | 只读对话追溯与交付卡操作，说明分页、版本核对、旧库兼容边界和复验结果。 |
| [`docs/versions/AL-LEARNING.md`](versions/AL-LEARNING.md) | 硬件学堂、工序与课程对照、四层板认网、公式前提、进度边界和实测结果。 |
| [`docs/versions/AM-ORGANIZATION.md`](versions/AM-ORGANIZATION.md) | 记录 AK 与 AL 的合入边界、目录分类依据、保留项、迁移命令和实测结果。 |
| [`docs/versions/AM-WORKFLOW.md`](versions/AM-WORKFLOW.md) | 说明 v1.13.0 的协作方式、分组答复、器件预检、同版登记、选板与隔离验收。 |
| [`docs/versions/AN-ENGINEERING.md`](versions/AN-ENGINEERING.md) | 说明 v1.14.0 的独立分压、阻容与标签核验、查料、调研交接和隔离复验。 |
| [`docs/versions/AO-SELECTION.md`](versions/AO-SELECTION.md) | 说明 v1.15.0 的门控选型、提案差异、工具额度和无依赖收尾，附离线核对方法。 |
| [`docs/versions/AP-MODULES.md`](versions/AP-MODULES.md) | AP 版本的共享模块、跨项目复用计划、检索与参考待核区操作和验收。 |
| [`docs/versions/AM-paths.csv`](versions/AM-paths.csv) | AM 整理时的完整旧路径与新路径对照，区别普通移动和内容相同的制造附件合并。 |
| [`docs/versions/Q-AUTOMATION.md`](versions/Q-AUTOMATION.md) | Q 系列工程复核、模型任务路由、自动化工具、回放和后续计划。 |
| [`docs/versions/README.md`](versions/README.md) | 按专题从版本与提交追溯到实现、测试、样板和发布物，列出合并前的两个源码检查点。 |
| [`docs/versions/RVP-02.md`](versions/RVP-02.md) | RVP-02 离线故障实验，不是生产设计或发布门槛。 |
| [`docs/versions/VW-ACCEPTANCE.md`](versions/VW-ACCEPTANCE.md) | 记录 V/W 工程回放、预览成本测量与验收边界。 |
| [`docs/versions/VW-CABA.md`](versions/VW-CABA.md) | 介绍决策中心的查证、修复、预览和会话操作。 |
| [`docs/versions/X-PREFLIGHT.md`](versions/X-PREFLIGHT.md) | X 工程预审：风险、优先反问与证据缺口。 |
| [`docs/versions/Z-UNDERSTANDING.md`](versions/Z-UNDERSTANDING.md) | Z 工程理解：多来源只读解析、对照范围与证据边界。 |
| [`docs/versions/ah/AH-DIALOGUE.md`](versions/ah/AH-DIALOGUE.md) | AH-01～AH-15 对话询问、一次授权、人工评审和验证范围。 |
| [`docs/versions/ah/AH2-COORDINATION.md`](versions/ah/AH2-COORDINATION.md) | AH.2 派工、信箱、验收和用量说明。 |
| [`docs/versions/ah/AH3-TASKS.md`](versions/ah/AH3-TASKS.md) | AH.3 模型授权范围、重复复核和待答问题说明。 |
| [`docs/versions/ah/AH4-REFERENCES.md`](versions/ah/AH4-REFERENCES.md) | AH.4 参考交付、DeepSeek 工具协议和局部回归。 |
| [`docs/versions/ah/AH5-CORE-FIXES.md`](versions/ah/AH5-CORE-FIXES.md) | AH.5 工程变更、过孔对比、循环引用和中断恢复说明。 |
| [`docs/versions/ah/AH6-STATUS.md`](versions/ah/AH6-STATUS.md) | AH.6 当前进度、起草与评审、派工回执和历史审批提示说明。 |
| [`docs/versions/ah/AH7-APPROVALS.md`](versions/ah/AH7-APPROVALS.md) | AH.7 选择本次同步派工范围、批准并继续、撤销与重新审批的说明。 |
| [`docs/versions/ah/AH8-RESEARCH.md`](versions/ah/AH8-RESEARCH.md) | AH.8 先调研再确认需求、一次签认和外部检索排障。 |
| [`docs/versions/t/T-ASSEMBLY.md`](versions/t/T-ASSEMBLY.md) | 介绍装配包络、运动路径和三维干涉复核。 |
| [`docs/versions/t/T-CABA.md`](versions/t/T-CABA.md) | 说明如何根据证据、权限和预算决定下一项工程检查。 |
| [`docs/versions/t/T-COPPER.md`](versions/t/T-COPPER.md) | 说明如何只读检查覆铜、回流路径和孔工艺。 |
| [`docs/versions/t/T-EXTERNAL.md`](versions/t/T-EXTERNAL.md) | 汇总原生编辑器外部复验步骤、反例和制造验收限制。 |
| [`docs/versions/t/T-PARTS.md`](versions/t/T-PARTS.md) | 演示离线选料、封装比对和整单成本比较。 |
| [`docs/versions/t/T-SCHEMATIC.md`](versions/t/T-SCHEMATIC.md) | 记录原生原理图的布局、分支点与落盘回读检查。 |
| [`docs/versions/t/T-STRATEGY.md`](versions/t/T-STRATEGY.md) | 说明层叠选择、布局约束及局部布线策略的离线比较。 |
| [`docs/versions/y/Y-ACCEPTANCE.md`](versions/y/Y-ACCEPTANCE.md) | 记录按需调度、增量复核和分级求解的实测结果及默认启用条件。 |
| [`docs/versions/y/Y-PLAN.md`](versions/y/Y-PLAN.md) | 列出 Y 系列的实施顺序、检查范围与验收目标。 |
| [`docs/versions/y/Y-PROPOSAL.md`](versions/y/Y-PROPOSAL.md) | 保留按需调度的实施前提案、基线和对照实验设计。 |
| [`docs/versions/y/Y-REFERENCES.md`](versions/y/Y-REFERENCES.md) | 核对调度研究所引用的文献和参考项目及其适用限制。 |

### 验证记录与截图

| 文件 | 用途 |
|---|---|
| [`docs/proofs/T-external.json`](proofs/T-external.json) | T 系列原生复验的脱敏回执。保留 v0.2.0 的 10 个源文件路径与摘要、工程副本校验及制造阻断状态。 |
| [`docs/proofs/cli-smoke.md`](proofs/cli-smoke.md) | 官方 CLI 能力探测记录。 |
| [`docs/proofs/screenshots/al-learning.png`](proofs/screenshots/al-learning.png) | 四层候选 C12 的认网反馈、快照信息和去耦回路实验截图。 |
| [`docs/proofs/screenshots/al-workbench.png`](proofs/screenshots/al-workbench.png) | P7 布局的工序头、对话、候选 PCB 交付卡和右栏推荐的桌面截图。 |
| [`docs/proofs/screenshots/m4-report.png`](proofs/screenshots/m4-report.png) | 早期 Reda 工作台的工程、工序与报告切换入口。 |
| [`docs/proofs/screenshots/r6-workspace.png`](proofs/screenshots/r6-workspace.png) | 三栏工作台原型，展示工序树、对话输入区和右侧项目资料。 |
| [`docs/proofs/screenshots/wall-ark.png`](proofs/screenshots/wall-ark.png) | 方舟风格工作台中并排显示 PCB 布局布线工具和工程视图。 |
| [`docs/proofs/screenshots/wall-glass.png`](proofs/screenshots/wall-glass.png) | 液态玻璃主题下的交互装配图、器件列表和原理图联动。 |
| [`docs/proofs/screenshots/wall-pixel.png`](proofs/screenshots/wall-pixel.png) | 像素主题下的物料表和原理图定位，展示位号与图上器件的对应关系。 |
| [`docs/proofs/screenshots/workspace-tree.png`](proofs/screenshots/workspace-tree.png) | 旧版 BREATH-555 的项目树、工序状态和检查输入界面。 |

### 历史规划与参赛资料

| 文件 | 用途 |
|---|---|
| [`docs/archive/AGENT-ROADMAP.md`](archive/AGENT-ROADMAP.md) | 从派工到验收的改进建议、实施顺序和回归场景。 |
| [`docs/archive/IMPLEMENTATION.md`](archive/IMPLEMENTATION.md) | 桌面技术栈和 B-00–B-05 实施记录。 |
| [`docs/archive/LITZ.md`](archive/LITZ.md) | Litz 固件仿真接入提案，含 ESP32-C3 改线实验、接口差异与复跑步骤。 |
| [`docs/archive/PLAN.md`](archive/PLAN.md) | 参赛计划和基线对照安排。 |
| [`docs/archive/合规检查.md`](archive/合规检查.md) | 赛事规则与交付前核验清单。 |
| [`docs/archive/报名表文案.md`](archive/报名表文案.md) | 以 USB-C 充电呼吸灯为例介绍工序代理、图纸和工程检查的早期报名材料。 |

### 最小输入和检查反例

| 文件 | 用途 |
|---|---|
| [`examples/README.md`](../examples/README.md) | 离线样例输入、预期结果、与完整工程及生产授权的区别。 |
| [`examples/buck-boost-ports/board.enet.json`](../examples/buck-boost-ports/board.enet.json) | 离线升降压接口样例的器件、物理引脚和网络连接。 |
| [`examples/buck-boost-ports/reviews.json`](../examples/buck-boost-ports/reviews.json) | 指定换料后要复核的器件、网络、工序和前后依赖。 |
| [`examples/buck-boost-ports/system.json`](../examples/buck-boost-ports/system.json) | 声明示例的功能模块、驱动端、负载端及允许电压范围。 |
| [`examples/inverter48/demo.json`](../examples/inverter48/demo.json) | 逆变器分析使用的合成演示输入，工作台以 @demo 加载。 |
| [`examples/inverter48/measurements.template.json`](../examples/inverter48/measurements.template.json) | 样品、仪表、测量边界和各负载点的记录模板。 |
| [`examples/native-divider/design.json`](../examples/native-divider/design.json) | 为原生原理图示例声明分压电阻的候选料号、端口、模块和接线。 |
| [`examples/native-divider/intent.json`](../examples/native-divider/intent.json) | 单独列明四个电阻的逐引脚目标网络，供原生图纸回读比对。 |
| [`examples/schematic-v1.esch2`](../examples/schematic-v1.esch2) | 离线原理图结构评测的基础图页。 |

## 项目目录

按项目查看 [MP4 原板](#四层-mp4-播放器与-fm-收音机)、[AJ 独立候选](#aj-独立候选)、[逆变器预研工程](#逆变器预研工程)或[呼吸灯 R3](#呼吸灯-r3-工程与评审资料)。下面只列随仓库保存的工程文件。各项目的工序编号以当时记录为准，模拟签认和软件复核均不代表实物验收。

| 文件 | 用途 |
|---|---|
| [`projects/.gitattributes`](../projects/.gitattributes) | 固定 R3 原生工程文件的字节，避免 Windows 检出时转换换行导致历史回执失效。 |
| [`projects/README.md`](../projects/README.md) | 四个 PCB 工程目录的评审状态、文件位置及本机资料存放规则。 |

## 四层 MP4 播放器与 FM 收音机

从 [MP4-FM-R1](../projects/MP4-FM-R1/README.md) 进入，文件摘要见 [files.sha256](../projects/MP4-FM-R1/verification/files.sha256)。`board/` 保存 R1 四层布线板，`engineering/` 保存同步空板。[AJ 候选](#aj-独立候选)使用同步空板另行计算，独立交付。

[工程与原理图](#r1-工程与原理图) · [查看与制造资料](#r1-查看与制造资料) · [软件与仿真](#r1-软件与仿真) · [复核与记录](#r1-复核与记录)

| 文件 | 用途 |
|---|---|
| [`projects/MP4-FM-R1/README.md`](../projects/MP4-FM-R1/README.md) | 项目总览、四层板阅读方法、样机使用条件和未完成的实物验证。 |
| [`projects/MP4-FM-R1/.gitattributes`](../projects/MP4-FM-R1/.gitattributes) | 保持工程、原生报表与光绘数据的原始字节和行尾，避免快照摘要变化。 |
| [`projects/MP4-FM-R1/.gitignore`](../projects/MP4-FM-R1/.gitignore) | 排除可在本地重建的十分钟台架视频，保留五秒测试片。 |
| [`projects/MP4-FM-R1/engineering-log.md`](../projects/MP4-FM-R1/engineering-log.md) | 按工序记录设计决策、错误原因、修订和复核过程。 |
| [`projects/MP4-FM-R1/refs/refs.md`](../projects/MP4-FM-R1/refs/refs.md) | 参考设计与器件资料的来源、适用条件及调研交接。 |
| [`projects/MP4-FM-R1/spec.md`](../projects/MP4-FM-R1/spec.md) | 播放与收音模式、接口、性能目标及验收要求。 |
| [`projects/MP4-FM-R1/arch.md`](../projects/MP4-FM-R1/arch.md) | 核心板、显示、音频、收音与按键的功能分工及信号路径。 |
| [`projects/MP4-FM-R1/power.md`](../projects/MP4-FM-R1/power.md) | 供电分支、负载假设、功耗和余量估算。 |
| [`projects/MP4-FM-R1/connections.txt`](../projects/MP4-FM-R1/connections.txt) | 按模块和器件列出的引脚网络顺序，供构建设计输入。 |
| [`projects/MP4-FM-R1/design.json`](../projects/MP4-FM-R1/design.json) | 候选料号、模块与实例定义，作为原生原理图生成输入。 |
| [`projects/MP4-FM-R1/engineering-intent.json`](../projects/MP4-FM-R1/engineering-intent.json) | 独立逐脚接线目标，供导出网表逐项比对。 |
| [`projects/MP4-FM-R1/native-schematic.json`](../projects/MP4-FM-R1/native-schematic.json) | 原生图纸和同步板的版本清单，指向 engineering 下的基线。 |
| [`projects/MP4-FM-R1/placement.json`](../projects/MP4-FM-R1/placement.json) | 板上元件的位置和去耦距离检查约束。 |
| [`projects/MP4-FM-R1/routing.md`](../projects/MP4-FM-R1/routing.md) | 四层网络分配、走线、回流路径及复核依据。 |
| [`projects/MP4-FM-R1/pcb-drc.json`](../projects/MP4-FM-R1/pcb-drc.json) | 对应 R1 布线板的原生设计规则检查结果。 |
| [`projects/MP4-FM-R1/dfm.md`](../projects/MP4-FM-R1/dfm.md) | 四层板工艺、装配与板厂待确认事项。 |
| [`projects/MP4-FM-R1/fab-manifest.json`](../projects/MP4-FM-R1/fab-manifest.json) | 核对制造评审附件和对应板版本的清单。 |
| [`projects/MP4-FM-R1/first-article.md`](../projects/MP4-FM-R1/first-article.md) | 首件测试规程与预留记录，尚无实物测量。 |
| [`projects/MP4-FM-R1/review.md`](../projects/MP4-FM-R1/review.md) | 研发复盘草案，保留首件测试前的待核实事项。 |

### R1 工程与原理图

| 文件 | 用途 |
|---|---|
| [`projects/MP4-FM-R1/board/board.eprj3`](../projects/MP4-FM-R1/board/board.eprj3) | R1 布线版的立创工程入口，打开时保留同目录的原理图和 PCB。 |
| [`projects/MP4-FM-R1/board/pcb/PCB1.epcb2`](../projects/MP4-FM-R1/board/pcb/PCB1.epcb2) | R1 正式评审板，四层、309 段走线，配合本项目的光绘和 DRC 记录检查。 |
| [`projects/MP4-FM-R1/board/sch/Schematic1/P5.esch2`](../projects/MP4-FM-R1/board/sch/Schematic1/P5.esch2) | R1 布线版第 1 页，PCM5102A 音频解码与输出滤波。 |
| [`projects/MP4-FM-R1/board/sch/Schematic1/P5_2.esch2`](../projects/MP4-FM-R1/board/sch/Schematic1/P5_2.esch2) | R1 布线版第 2 页，V5 输入及 V33、V30 稳压电路。 |
| [`projects/MP4-FM-R1/board/sch/Schematic1/P5_3.esch2`](../projects/MP4-FM-R1/board/sch/Schematic1/P5_3.esch2) | R1 布线版第 3 页，FM 收音、晶振和天线接口。 |
| [`projects/MP4-FM-R1/board/sch/Schematic1/P5_4.esch2`](../projects/MP4-FM-R1/board/sch/Schematic1/P5_4.esch2) | R1 布线版第 4 页，核心板、显示接口及按键。 |
| [`projects/MP4-FM-R1/board/sch/Schematic1/P5_5.esch2`](../projects/MP4-FM-R1/board/sch/Schematic1/P5_5.esch2) | R1 布线版第 5 页，音源切换与线路输出保护。 |
| [`projects/MP4-FM-R1/board/sch/Schematic1/Schematic1.ecfg`](../projects/MP4-FM-R1/board/sch/Schematic1/Schematic1.ecfg) | R1 布线版的图集配置，记录原理图与板的关联。 |
| [`projects/MP4-FM-R1/engineering/G-9ba5b73babb742d9/G-9ba5b73babb742d9.eprj3`](../projects/MP4-FM-R1/engineering/G-9ba5b73babb742d9/G-9ba5b73babb742d9.eprj3) | R1 同步基线的立创工程入口，打开时保留同目录的原理图和 PCB。 |
| [`projects/MP4-FM-R1/engineering/G-9ba5b73babb742d9/pcb/PCB1.epcb2`](../projects/MP4-FM-R1/engineering/G-9ba5b73babb742d9/pcb/PCB1.epcb2) | 原理图同步后的双层空板，尚无走线，是 AJ 四层布线回放的输入。 |
| [`projects/MP4-FM-R1/engineering/G-9ba5b73babb742d9/sch/Schematic1/P5.esch2`](../projects/MP4-FM-R1/engineering/G-9ba5b73babb742d9/sch/Schematic1/P5.esch2) | R1 同步基线第 1 页，PCM5102A 音频解码与输出滤波。 |
| [`projects/MP4-FM-R1/engineering/G-9ba5b73babb742d9/sch/Schematic1/P5_2.esch2`](../projects/MP4-FM-R1/engineering/G-9ba5b73babb742d9/sch/Schematic1/P5_2.esch2) | R1 同步基线第 2 页，V5 输入及 V33、V30 稳压电路。 |
| [`projects/MP4-FM-R1/engineering/G-9ba5b73babb742d9/sch/Schematic1/P5_3.esch2`](../projects/MP4-FM-R1/engineering/G-9ba5b73babb742d9/sch/Schematic1/P5_3.esch2) | R1 同步基线第 3 页，FM 收音、晶振和天线接口。 |
| [`projects/MP4-FM-R1/engineering/G-9ba5b73babb742d9/sch/Schematic1/P5_4.esch2`](../projects/MP4-FM-R1/engineering/G-9ba5b73babb742d9/sch/Schematic1/P5_4.esch2) | R1 同步基线第 4 页，核心板、显示接口及按键。 |
| [`projects/MP4-FM-R1/engineering/G-9ba5b73babb742d9/sch/Schematic1/P5_5.esch2`](../projects/MP4-FM-R1/engineering/G-9ba5b73babb742d9/sch/Schematic1/P5_5.esch2) | R1 同步基线第 5 页，音源切换与线路输出保护。 |
| [`projects/MP4-FM-R1/engineering/G-9ba5b73babb742d9/sch/Schematic1/Schematic1.ecfg`](../projects/MP4-FM-R1/engineering/G-9ba5b73babb742d9/sch/Schematic1/Schematic1.ecfg) | R1 同步基线的图集配置，记录原理图与板的关联。 |
| [`projects/MP4-FM-R1/engineering/G-9ba5b73babb742d9/actual.json`](../projects/MP4-FM-R1/engineering/G-9ba5b73babb742d9/actual.json) | 从原生工程导出的器件和逐脚网络，用来与独立意图比对。 |
| [`projects/MP4-FM-R1/engineering/G-9ba5b73babb742d9/parts.csv`](../projects/MP4-FM-R1/engineering/G-9ba5b73babb742d9/parts.csv) | 位号对应的厂商料号、供应商编码、封装和焊盘库名称。 |
| [`projects/MP4-FM-R1/engineering/G-9ba5b73babb742d9/physical-ir.json`](../projects/MP4-FM-R1/engineering/G-9ba5b73babb742d9/physical-ir.json) | 原生图页中的物理器件、引脚和网络记录，供独立回读检查。 |
| [`projects/MP4-FM-R1/engineering/G-9ba5b73babb742d9/report.json`](../projects/MP4-FM-R1/engineering/G-9ba5b73babb742d9/report.json) | 原生原理图的器件库、图页、DRC 和重开检查记录。 |

### R1 查看与制造资料

| 文件 | 用途 |
|---|---|
| [`projects/MP4-FM-R1/docs/MP4-FM-R1-schematic.pdf`](../projects/MP4-FM-R1/docs/MP4-FM-R1-schematic.pdf) | 供离线阅读和按图页定位的五页原理图。 |
| [`projects/MP4-FM-R1/docs/board.html`](../projects/MP4-FM-R1/docs/board.html) | 离线查板入口，支持切换铜层、查位号和跳转原理图。 |
| [`projects/MP4-FM-R1/docs/board.css`](../projects/MP4-FM-R1/docs/board.css) | 查板页的工具栏、板图、定位结果与响应式布局。 |
| [`projects/MP4-FM-R1/docs/board.js`](../projects/MP4-FM-R1/docs/board.js) | 控制图层切换、缩放、图面选点和焊盘或网络查找。 |
| [`projects/MP4-FM-R1/docs/board-data.js`](../projects/MP4-FM-R1/docs/board-data.js) | 查板页读取的器件、焊盘、网络、坐标和图页索引。 |
| [`projects/MP4-FM-R1/docs/PCB-GTL.png`](../projects/MP4-FM-R1/docs/PCB-GTL.png) | 顶层重绘图，显示器件、顶层走线和标识。 |
| [`projects/MP4-FM-R1/docs/PCB-G1.png`](../projects/MP4-FM-R1/docs/PCB-G1.png) | 第二层地参考平面的光绘重建图。 |
| [`projects/MP4-FM-R1/docs/PCB-G2.png`](../projects/MP4-FM-R1/docs/PCB-G2.png) | 第三层 V33、V30 分区与 V5 走线重建图。 |
| [`projects/MP4-FM-R1/docs/PCB-GBL.png`](../projects/MP4-FM-R1/docs/PCB-GBL.png) | 从焊接面观察的底层镜像图，定位读数仍用顶视坐标。 |
| [`projects/MP4-FM-R1/docs/playback.png`](../projects/MP4-FM-R1/docs/playback.png) | 使用模拟屏幕和按键的桌面播放界面预演图。 |
| [`projects/MP4-FM-R1/fab/README.md`](../projects/MP4-FM-R1/fab/README.md) | 制造评审材料的坐标、工艺、重复表格和交接限制。 |
| [`projects/MP4-FM-R1/fab/MP4-FM-R1-Gerber.zip`](../projects/MP4-FM-R1/fab/MP4-FM-R1-Gerber.zip) | 立创专业版导出的原始光绘与钻孔归档，仅供评审。 |
| [`projects/MP4-FM-R1/fab/MP4-FM-R1.356a`](../projects/MP4-FM-R1/fab/MP4-FM-R1.356a) | IPC-D-356A 电测网表，供焊盘归属与铜箔连通复核。 |
| [`projects/MP4-FM-R1/fab/BOM.csv`](../projects/MP4-FM-R1/fab/BOM.csv) | 按料号汇总的全板物料清单，含 67 个位号。 |
| [`projects/MP4-FM-R1/fab/CPL.csv`](../projects/MP4-FM-R1/fab/CPL.csv) | 全板器件的中心坐标与角度，包含通孔件。 |
| [`projects/MP4-FM-R1/fab/SMT.csv`](../projects/MP4-FM-R1/fab/SMT.csv) | 从全板分出的 62 个贴片器件装配记录。 |
| [`projects/MP4-FM-R1/fab/THT.csv`](../projects/MP4-FM-R1/fab/THT.csv) | 从全板分出的 5 个插件装配记录。 |
| [`projects/MP4-FM-R1/fab/externals.csv`](../projects/MP4-FM-R1/fab/externals.csv) | 核心板、屏、天线及线材等另备件清单。 |
| [`projects/MP4-FM-R1/fab/copper-check.json`](../projects/MP4-FM-R1/fab/copper-check.json) | 重建铜区、孔、网络、阻焊和钢网后的检查结果。 |
| [`projects/MP4-FM-R1/fab/native/BOM.tsv`](../projects/MP4-FM-R1/fab/native/BOM.tsv) | 原生导出的 UTF-16 制表符分隔物料表。 |
| [`projects/MP4-FM-R1/fab/native/CPL.tsv`](../projects/MP4-FM-R1/fab/native/CPL.tsv) | 原生导出的 UTF-16 制表符分隔坐标表。 |
| [`projects/MP4-FM-R1/fab/native/board-info.txt`](../projects/MP4-FM-R1/fab/native/board-info.txt) | 原生编辑器导出的板级统计原文。 |
| [`projects/MP4-FM-R1/fab/native/checks.json`](../projects/MP4-FM-R1/fab/native/checks.json) | 原生导出摘要和重开工程后的检查记录。 |

### R1 软件与仿真

| 文件 | 用途 |
|---|---|
| [`projects/MP4-FM-R1/software/README.md`](../projects/MP4-FM-R1/software/README.md) | 播放器安装、桌面验证、接线和收音干扰对照步骤。 |
| [`projects/MP4-FM-R1/software/requirements.txt`](../projects/MP4-FM-R1/software/requirements.txt) | 播放器和桌面验证脚本使用的 Python 依赖。 |
| [`projects/MP4-FM-R1/software/player.py`](../projects/MP4-FM-R1/software/player.py) | 连接实物时的树莓派播放器入口，枚举媒体并启动主循环。 |
| [`projects/MP4-FM-R1/software/controls.py`](../projects/MP4-FM-R1/software/controls.py) | 处理实体键和模式切换，等待用户确认机械音源开关位置。 |
| [`projects/MP4-FM-R1/software/media.py`](../projects/MP4-FM-R1/software/media.py) | 校验本地媒体格式，按统一时间基准读取音频块和视频帧。 |
| [`projects/MP4-FM-R1/software/playback.py`](../projects/MP4-FM-R1/software/playback.py) | 以音频进度为基准调度画面，处理同步和跳帧。 |
| [`projects/MP4-FM-R1/software/alsa_out.py`](../projects/MP4-FM-R1/software/alsa_out.py) | 对接指定的 ALSA PCM 设备，提供非阻塞音频输出。 |
| [`projects/MP4-FM-R1/software/panel.py`](../projects/MP4-FM-R1/software/panel.py) | 绘制横屏界面，转换 RGB565 像素并刷新播放区域。 |
| [`projects/MP4-FM-R1/software/radio.py`](../projects/MP4-FM-R1/software/radio.py) | 通过 I²C 访问 RDA5807M，处理频率步进、调谐和接收状态。 |
| [`projects/MP4-FM-R1/software/host_demo.py`](../projects/MP4-FM-R1/software/host_demo.py) | 在电脑端用模拟外设演示真实应用的按键和界面流程。 |
| [`projects/MP4-FM-R1/software/host_play.py`](../projects/MP4-FM-R1/software/host_play.py) | 在主机上运行实际解码与播放调度，用模拟音频和屏幕输出测量时序。 |
| [`projects/MP4-FM-R1/software/make_clip.py`](../projects/MP4-FM-R1/software/make_clip.py) | 生成带画面标记与音频脉冲的同步测试视频。 |
| [`projects/MP4-FM-R1/software/inspect_clip.py`](../projects/MP4-FM-R1/software/inspect_clip.py) | 解码测试片，核对画面标记、声道和音频脉冲时刻。 |
| [`projects/MP4-FM-R1/software/test_player.py`](../projects/MP4-FM-R1/software/test_player.py) | 在无硬件条件下测试收音、按键互锁、显示、媒体和音频故障处理。 |
| [`projects/MP4-FM-R1/media/markers-5s.mp4`](../projects/MP4-FM-R1/media/markers-5s.mp4) | 随库保存的五秒音画同步标记样片。 |
| [`projects/MP4-FM-R1/simulation/README.md`](../projects/MP4-FM-R1/simulation/README.md) | 解释两个无源小信号模型、复算命令与适用条件。 |
| [`projects/MP4-FM-R1/simulation/antenna.cir`](../projects/MP4-FM-R1/simulation/antenna.cir) | FM 天线支路的小信号模型，用于观察寄生电容影响。 |
| [`projects/MP4-FM-R1/simulation/lineout.cir`](../projects/MP4-FM-R1/simulation/lineout.cir) | 线路输出支路的小信号模型，用于评估滤波响应。 |
| [`projects/MP4-FM-R1/simulation/verify.py`](../projects/MP4-FM-R1/simulation/verify.py) | 重跑两项交流分析，按独立传递函数核对结果。 |
| [`projects/MP4-FM-R1/simulation/results.json`](../projects/MP4-FM-R1/simulation/results.json) | 保存两项无源网络分析的计算结果，供重复运行时核对。 |

### R1 复核与记录

| 文件 | 用途 |
|---|---|
| [`projects/MP4-FM-R1/checks/requirements.txt`](../projects/MP4-FM-R1/checks/requirements.txt) | 工程快照、几何和图层复核所需的 Python 依赖。 |
| [`projects/MP4-FM-R1/checks/verify_project.py`](../projects/MP4-FM-R1/checks/verify_project.py) | 离线核对文件摘要、原理图、PCB、物料、制造资料和模拟签认版本。 |
| [`projects/MP4-FM-R1/checks/test_snapshot.py`](../projects/MP4-FM-R1/checks/test_snapshot.py) | 用临时副本和内存反例检查快照与走线验证能否发现不一致。 |
| [`projects/MP4-FM-R1/checks/fabrication.json`](../projects/MP4-FM-R1/checks/fabrication.json) | 指向光绘、BOM、坐标表和板文件，并绑定 PCB 与接线意图摘要。 |
| [`projects/MP4-FM-R1/checks/plot_reader.py`](../projects/MP4-FM-R1/checks/plot_reader.py) | 解析该版立创 Gerber 和 Excellon 所用的图元、轮廓与孔。 |
| [`projects/MP4-FM-R1/checks/check_copper.py`](../projects/MP4-FM-R1/checks/check_copper.py) | 根据光绘和钻孔独立重建连通区域，并按电测网表复核。 |
| [`projects/MP4-FM-R1/checks/check_routes.py`](../projects/MP4-FM-R1/checks/check_routes.py) | 对照光绘检查原生走线、焊盘和过孔，汇总逐网平面长度。 |
| [`projects/MP4-FM-R1/checks/render_layers.py`](../projects/MP4-FM-R1/checks/render_layers.py) | 从原始光绘重绘四层板图，默认在内存中逐像素对照已有图片。 |
| [`projects/MP4-FM-R1/checks/board_index.py`](../projects/MP4-FM-R1/checks/board_index.py) | 按已保存的板坐标、BOM 和原理图页生成离线查板索引。 |
| [`projects/MP4-FM-R1/checks/bench_metrics.py`](../projects/MP4-FM-R1/checks/bench_metrics.py) | 比较同一连续十分钟台架记录中的画面、光沿和音频时刻。 |
| [`projects/MP4-FM-R1/checks/test_bench_metrics.py`](../projects/MP4-FM-R1/checks/test_bench_metrics.py) | 用合成数据验证台架指标计算及异常输入处理。 |
| [`projects/MP4-FM-R1/reviews/P0.json`](../projects/MP4-FM-R1/reviews/P0.json) | 调研与需求规格联合模拟签认，记录两份输入的摘要。 |
| [`projects/MP4-FM-R1/reviews/P2.json`](../projects/MP4-FM-R1/reviews/P2.json) | 架构方案的模拟签认与上游版本。 |
| [`projects/MP4-FM-R1/reviews/P3.json`](../projects/MP4-FM-R1/reviews/P3.json) | 电源树和预算的模拟签认记录。 |
| [`projects/MP4-FM-R1/reviews/P5.json`](../projects/MP4-FM-R1/reviews/P5.json) | 器件清单与封装的模拟签认记录。 |
| [`projects/MP4-FM-R1/reviews/P6.json`](../projects/MP4-FM-R1/reviews/P6.json) | 布局与去耦距离的模拟签认记录。 |
| [`projects/MP4-FM-R1/reviews/P7.json`](../projects/MP4-FM-R1/reviews/P7.json) | 走线与回流复核的模拟签认记录。 |
| [`projects/MP4-FM-R1/reviews/P9.json`](../projects/MP4-FM-R1/reviews/P9.json) | 可制造性评审的模拟签认记录。 |
| [`projects/MP4-FM-R1/reviews/P10.json`](../projects/MP4-FM-R1/reviews/P10.json) | 制造文件清单的模拟签认记录，不授权下单。 |
| [`projects/MP4-FM-R1/verification/README.md`](../projects/MP4-FM-R1/verification/README.md) | 说明文件核验、台架采集格式和仍待实测的项目。 |
| [`projects/MP4-FM-R1/verification/files.sha256`](../projects/MP4-FM-R1/verification/files.sha256) | R1 快照的逐文件摘要清单，清单自身不参与计算。 |
| [`projects/MP4-FM-R1/verification/engineering-progress.json`](../projects/MP4-FM-R1/verification/engineering-progress.json) | 记录工序进度、下一项首件检查和复盘缺口。 |
| [`projects/MP4-FM-R1/verification/model-runs.json`](../projects/MP4-FM-R1/verification/model-runs.json) | 模型调用与工序统计的脱敏结构化记录。 |
| [`projects/MP4-FM-R1/verification/model-runs.md`](../projects/MP4-FM-R1/verification/model-runs.md) | 说明模型参与的步骤、调用口径和统计范围。 |
| [`projects/MP4-FM-R1/verification/sources.json`](../projects/MP4-FM-R1/verification/sources.json) | 关键器件和设计资料的来源索引。 |
| [`projects/MP4-FM-R1/verification/components.md`](../projects/MP4-FM-R1/verification/components.md) | 关键器件、装配方向及选型限制的复核笔记。 |
| [`projects/MP4-FM-R1/verification/purchase-plan.csv`](../projects/MP4-FM-R1/verification/purchase-plan.csv) | 按单台样机整理的备料计划，不含外部配件。 |
| [`projects/MP4-FM-R1/verification/routes.csv`](../projects/MP4-FM-R1/verification/routes.csv) | 按网络登记走线长度和分层数据。 |
| [`projects/MP4-FM-R1/verification/spi-budget.json`](../projects/MP4-FM-R1/verification/spi-budget.json) | 不同 SPI 时钟下的模拟传输时间与跳帧对比。 |
| [`projects/MP4-FM-R1/verification/host-decode.json`](../projects/MP4-FM-R1/verification/host-decode.json) | 十分钟标记片的文件解码、像素与音频脉冲验证结果。 |
| [`projects/MP4-FM-R1/verification/host-10min.json`](../projects/MP4-FM-R1/verification/host-10min.json) | 主机计时播放十分钟的调度记录，外设输出为模拟。 |
| [`projects/MP4-FM-R1/verification/bench-template.csv`](../projects/MP4-FM-R1/verification/bench-template.csv) | 留给首件的 28 项台架测量空表。 |

### AJ 独立候选

[AJ 工程](../projects/MP4-FM-AJ/README.md)按版本保留约束和原生复核入口。审查包在本机工程内单独展开，保留原有清单。

| 文件 | 用途 |
|---|---|
| [`projects/MP4-FM-AJ/README.md`](../projects/MP4-FM-AJ/README.md) | 321 段候选的原始输入、审查包、复核命令及与 R1 原板的区别。 |
| [`projects/MP4-FM-AJ/.gitattributes`](../projects/MP4-FM-AJ/.gitattributes) | 固定约束文件为 LF 行尾，保持跨平台输入摘要一致。 |
| [`projects/MP4-FM-AJ/board-constraints.json`](../projects/MP4-FM-AJ/board-constraints.json) | 声明 MP4/FM 同步板的板框、层叠、器件区域及网络布线要求。 |

## 逆变器预研工程

[INV48-CN](../projects/INV48-CN/README.md) 保存从早期仿真到 R10 主板的预研资料。打开工程时先核对目录，多个副本沿用相同的工程名和图页名。**整机未验证，禁止据此投板、上电或并网。**

[逻辑草案与派工](#逆变器逻辑草案与派工) · [仿真](#逆变器历史仿真) · [R9 原理图](#逆变器-r9-原理图) · [R9 布局](#逆变器-r9-布局与复核) · [R10 布线](#逆变器-r10-布线与控制模型) · [第五版](#逆变器-r10-第五版布线) · [第六版](#逆变器-r10-第六版布线)

| 文件 | 用途 |
|---|---|
| [`projects/INV48-CN/README.md`](../projects/INV48-CN/README.md) | 汇总各轮设计假设、主板状态、评审记录和整机验证缺口。 |
| [`projects/INV48-CN/.gitattributes`](../projects/INV48-CN/.gitattributes) | 保留工程证据的字节和换行方式，防止跨平台检出改变摘要。 |
| [`projects/INV48-CN/verify_snapshot.py`](../projects/INV48-CN/verify_snapshot.py) | 离线核对公开的 46 份快照文件、板与报告版本及制造阻断状态。 |
| [`projects/INV48-CN/workbench.txt`](../projects/INV48-CN/workbench.txt) | 工作台需求输入，保留原始目标和建议参数。 |
| [`projects/INV48-CN/requirements.json`](../projects/INV48-CN/requirements.json) | 从需求中拆出的结构化指标及来源记录。 |
| [`projects/INV48-CN/acceptance.json`](../projects/INV48-CN/acceptance.json) | 与需求版本关联的验收条件和待确认问题。 |
| [`projects/INV48-CN/design-basis.json`](../projects/INV48-CN/design-basis.json) | 设计依据、假设工况与尚未确认的限制。 |
| [`projects/INV48-CN/spec.md`](../projects/INV48-CN/spec.md) | 当前规格，记录输入范围、输出目标和整流负载要求。 |
| [`projects/INV48-CN/arch.md`](../projects/INV48-CN/arch.md) | 架构草案，划分隔离升压、逆变、采样和保护模块。 |
| [`projects/INV48-CN/power.md`](../projects/INV48-CN/power.md) | 供电路径、效率目标和分项损耗预算。 |
| [`projects/INV48-CN/test-matrix.csv`](../projects/INV48-CN/test-matrix.csv) | 早期阻性负载假设下的分工况测试空表。 |
| [`projects/INV48-CN/test-matrix-rectifier.csv`](../projects/INV48-CN/test-matrix-rectifier.csv) | 针对后续整流负载要求修订的测试矩阵。 |
| [`projects/INV48-CN/planning/execution_plan.json`](../projects/INV48-CN/planning/execution_plan.json) | 按工序组织的任务、依赖关系和预期交付物。 |
| [`projects/INV48-CN/planning/power_budget.json`](../projects/INV48-CN/planning/power_budget.json) | 按效率目标计算的输入功率上限和允许总损耗。 |
| [`projects/INV48-CN/refs/refs.md`](../projects/INV48-CN/refs/refs.md) | 对照参考设计的适用范围、证据缺口和复用限制。 |
| [`projects/INV48-CN/refs/initial.json`](../projects/INV48-CN/refs/initial.json) | 首轮检索词、候选记录及警告。 |
| [`projects/INV48-CN/refs/initial-comparison.json`](../projects/INV48-CN/refs/initial-comparison.json) | 首轮参考筛选、比较结果和证据缺口。 |
| [`projects/INV48-CN/refs/broad.json`](../projects/INV48-CN/refs/broad.json) | 放宽检索条件后的候选与来源。 |
| [`projects/INV48-CN/refs/broad-comparison.json`](../projects/INV48-CN/refs/broad-comparison.json) | 扩展候选的比较、入围情况和未满足条件。 |
| [`projects/INV48-CN/refs/tiduay6e.json`](../projects/INV48-CN/refs/tiduay6e.json) | 针对 TI TIDUAY6E 的检索结果与来源记录。 |
| [`projects/INV48-CN/refs/tidub21d.json`](../projects/INV48-CN/refs/tidub21d.json) | 针对 TI TIDUB21D 的检索结果与来源记录。 |

### 逆变器初版需求评审稿

初版采用阻性负载。后续预研使用整流负载，复核时按相应轮次选择依据。

| 文件 | 用途 |
|---|---|
| [`projects/INV48-CN/history/initial-spec/README.md`](../projects/INV48-CN/history/initial-spec/README.md) | 48 W 单相离网逆变器需求评审稿，说明适用负载和待确认事项。 |
| [`projects/INV48-CN/history/initial-spec/acceptance.json`](../projects/INV48-CN/history/initial-spec/acceptance.json) | 绑定需求摘要的 H-02 验收判据与待核实问题。 |
| [`projects/INV48-CN/history/initial-spec/design-basis.json`](../projects/INV48-CN/history/initial-spec/design-basis.json) | 设计依据、用户目标、建议工况和验证状态。 |
| [`projects/INV48-CN/history/initial-spec/requirements.json`](../projects/INV48-CN/history/initial-spec/requirements.json) | H-01 结构化需求、来源和待确认项。 |
| [`projects/INV48-CN/history/initial-spec/test-matrix.csv`](../projects/INV48-CN/history/initial-spec/test-matrix.csv) | 分工况列出的测试项目和判定要求。 |
| [`projects/INV48-CN/history/initial-spec/workbench.txt`](../projects/INV48-CN/history/initial-spec/workbench.txt) | 可直接粘贴到需求规划页的原始目标与建议参数。 |

### 逆变器逻辑草案与派工

| 文件 | 用途 |
|---|---|
| [`projects/INV48-CN/R8.md`](../projects/INV48-CN/R8.md) | R8 整流负载设计、损耗估算与数值验证边界。 |
| [`projects/INV48-CN/P5.png`](../projects/INV48-CN/P5.png) | 早期单页逻辑原理图的高清预览，图中仍有功能符号。 |
| [`projects/INV48-CN/intent.json`](../projects/INV48-CN/intent.json) | R8 逻辑网表的独立逐脚连接目标。 |
| [`projects/INV48-CN/schematic-parts.json`](../projects/INV48-CN/schematic-parts.json) | 逻辑符号、引脚和预定位置，供原理图绘制使用。 |
| [`projects/INV48-CN/schematic-source.json`](../projects/INV48-CN/schematic-source.json) | 记录逻辑工程入口、图页、导出网表路径和数量统计。 |
| [`projects/INV48-CN/schematic.net`](../projects/INV48-CN/schematic.net) | 修订后从原生逻辑图导出的网表。 |
| [`projects/INV48-CN/engineering/P5-d16755e914c1482f/P5-d16755e914c1482f.eprj3`](../projects/INV48-CN/engineering/P5-d16755e914c1482f/P5-d16755e914c1482f.eprj3) | R8 逻辑工程入口，器件尚缺实体封装。 |
| [`projects/INV48-CN/engineering/P5-d16755e914c1482f/sch/Schematic1/P5.esch2`](../projects/INV48-CN/engineering/P5-d16755e914c1482f/sch/Schematic1/P5.esch2) | 早期逻辑图页，记录桥臂、栅极和外部功能块接线。 |
| [`projects/INV48-CN/engineering/P5-d16755e914c1482f/export.net`](../projects/INV48-CN/engineering/P5-d16755e914c1482f/export.net) | 逻辑工程内保存的原生网表导出副本。 |
| [`projects/INV48-CN/engineering/P5-d16755e914c1482f/generation.json`](../projects/INV48-CN/engineering/P5-d16755e914c1482f/generation.json) | 生成该逻辑图和回读网表的过程记录。 |
| [`projects/INV48-CN/dispatch/README.md`](../projects/INV48-CN/dispatch/README.md) | 对照主代理派单、工序交付、纠错与当时的检查状态。 |
| [`projects/INV48-CN/dispatch/P1.md`](../projects/INV48-CN/dispatch/P1.md) | 需求与验收矩阵的工序交付及复核意见。 |
| [`projects/INV48-CN/dispatch/P2.md`](../projects/INV48-CN/dispatch/P2.md) | 参考设计选择和可复用范围的工序记录。 |
| [`projects/INV48-CN/dispatch/P3.md`](../projects/INV48-CN/dispatch/P3.md) | 隔离架构、异常联锁和接口约束的工序记录。 |
| [`projects/INV48-CN/dispatch/P4.md`](../projects/INV48-CN/dispatch/P4.md) | 电源树、负载和效率预算的工序记录。 |
| [`projects/INV48-CN/dispatch/P5.md`](../projects/INV48-CN/dispatch/P5.md) | 逻辑原理图生成前的接口草案和复核意见。 |
| [`projects/INV48-CN/dispatch/P5-first-check.json`](../projects/INV48-CN/dispatch/P5-first-check.json) | 首版逐脚检查发现的四处回流连接差异。 |
| [`projects/INV48-CN/dispatch/P6.md`](../projects/INV48-CN/dispatch/P6.md) | 器件和封装待核实事项及布局前置条件。 |
| [`projects/INV48-CN/dispatch/P6-pins.csv`](../projects/INV48-CN/dispatch/P6-pins.csv) | 从原生逻辑图网表整理的逐引脚清单。 |
| [`projects/INV48-CN/dispatch/receipts.json`](../projects/INV48-CN/dispatch/receipts.json) | 早期主代理派工与工序交付回执。 |
| [`projects/INV48-CN/dispatch/receipts-P5.json`](../projects/INV48-CN/dispatch/receipts-P5.json) | P5 绘图、返工和复核相关的派工回执。 |

### 逆变器历史仿真

| 文件 | 用途 |
|---|---|
| [`projects/INV48-CN/studies/audit_dispatch.py`](../projects/INV48-CN/studies/audit_dispatch.py) | 只读回放预研派工与 R8 数值证据，完整复查需要本机工序数据。 |
| [`projects/INV48-CN/studies/render_p5.py`](../projects/INV48-CN/studies/render_p5.py) | 从保存的立创原理图几何记录绘制 P5 预览。 |
| [`projects/INV48-CN/studies/bridge-r1.json`](../projects/INV48-CN/studies/bridge-r1.json) | R1 阻性负载模型输入，滤波参数为 10 mH 与 0.47 µF。 |
| [`projects/INV48-CN/studies/bridge-r1.report.json`](../projects/INV48-CN/studies/bridge-r1.report.json) | R1 工况扫描与未收敛点的检查报告。 |
| [`projects/INV48-CN/studies/r1-counterexample.json`](../projects/INV48-CN/studies/r1-counterexample.json) | R1 延长计算后仍交替波动的电压记录。 |
| [`projects/INV48-CN/studies/bridge-r2.json`](../projects/INV48-CN/studies/bridge-r2.json) | R2 模型输入，将滤波电感改为 15 mH。 |
| [`projects/INV48-CN/studies/bridge-r2.report.json`](../projects/INV48-CN/studies/bridge-r2.report.json) | R2 在不同母线和负载下的稳态检查报告。 |
| [`projects/INV48-CN/studies/bridge-r3.json`](../projects/INV48-CN/studies/bridge-r3.json) | R3 模型输入，采用 10 mH 与 0.33 µF 并延长观察周期。 |
| [`projects/INV48-CN/studies/bridge-r3.report.json`](../projects/INV48-CN/studies/bridge-r3.report.json) | R3 工况结果和稳态窗口的检查报告。 |
| [`projects/INV48-CN/studies/bridge-r4.json`](../projects/INV48-CN/studies/bridge-r4.json) | R4 模型输入，采用 18 mH 与 0.33 µF。 |
| [`projects/INV48-CN/studies/bridge-r4.report.json`](../projects/INV48-CN/studies/bridge-r4.report.json) | R4 阻性基线检查报告，供后续工况对照。 |
| [`projects/INV48-CN/studies/harmonics.py`](../projects/INV48-CN/studies/harmonics.py) | 计算不同模型下输出波形的谐波分量。 |
| [`projects/INV48-CN/studies/harmonics-r3.json`](../projects/INV48-CN/studies/harmonics-r3.json) | R3 各工况的谐波计算结果。 |
| [`projects/INV48-CN/studies/harmonics-r4.json`](../projects/INV48-CN/studies/harmonics-r4.json) | R4 各工况的谐波计算结果。 |
| [`projects/INV48-CN/studies/corners.py`](../projects/INV48-CN/studies/corners.py) | 扫描电感、电容偏差与工况组合，复算 60 个容差点。 |
| [`projects/INV48-CN/studies/r4-extended-corners.json`](../projects/INV48-CN/studies/r4-extended-corners.json) | R4 扩展容差组合的扫描结果。 |
| [`projects/INV48-CN/studies/r4-sensitivity.json`](../projects/INV48-CN/studies/r4-sensitivity.json) | R4 参数敏感度和周期变化记录。 |
| [`projects/INV48-CN/studies/r5.py`](../projects/INV48-CN/studies/r5.py) | 复算长时间窗口、开关与控制因素、储能和损耗敏感度。 |
| [`projects/INV48-CN/studies/r5-long-window.json`](../projects/INV48-CN/studies/r5-long-window.json) | R5 将 60 个阻性基线工况延长至 80 周期后的结果。 |
| [`projects/INV48-CN/studies/r5-factors.json`](../projects/INV48-CN/studies/r5-factors.json) | 对出现波动的四个工况切换控制与开关假设的对照结果。 |
| [`projects/INV48-CN/studies/r5-energy.json`](../projects/INV48-CN/studies/r5-energy.json) | R5 能量波动、母线储能和纹波预算。 |
| [`projects/INV48-CN/studies/r5-loss.json`](../projects/INV48-CN/studies/r5-loss.json) | R5 导通、开关及辅助供电损耗的敏感度对照。 |
| [`projects/INV48-CN/studies/rectifier.c`](../projects/INV48-CN/studies/rectifier.c) | 非线性整流负载和储能元件的离线数值积分核心。 |
| [`projects/INV48-CN/studies/rectifier.py`](../projects/INV48-CN/studies/rectifier.py) | 组织整流负载工况、参数筛查和扩展扫描，调用 C 计算模型。 |
| [`projects/INV48-CN/studies/r6-rectifier.json`](../projects/INV48-CN/studies/r6-rectifier.json) | R6 从阻性负载切换至整流负载后的失真与工作点记录。 |
| [`projects/INV48-CN/studies/r7-screen.json`](../projects/INV48-CN/studies/r7-screen.json) | R7 首轮 36 组参数的筛选结果。 |
| [`projects/INV48-CN/studies/r7-expanded.json`](../projects/INV48-CN/studies/r7-expanded.json) | R7 对两组候选分别进行扩展工况扫描的结果。 |
| [`projects/INV48-CN/studies/r8-balance.json`](../projects/INV48-CN/studies/r8-balance.json) | R8 在 117 个工况下平衡损耗、失真与电流的记录。 |

### 逆变器 R9 原理图

| 文件 | 用途 |
|---|---|
| [`projects/INV48-CN/design.json`](../projects/INV48-CN/design.json) | 实体主板的器件候选、引脚定义与网络输入。 |
| [`projects/INV48-CN/engineering-intent.json`](../projects/INV48-CN/engineering-intent.json) | 独立的实体主板逐脚意图，用于核对四页原理图。 |
| [`projects/INV48-CN/native-schematic.json`](../projects/INV48-CN/native-schematic.json) | 关联 R9 原生工程、图页与导出物版本的清单。 |
| [`projects/INV48-CN/checks/voltage.json`](../projects/INV48-CN/checks/voltage.json) | 驱动与供电电压检查的输入条件。 |
| [`projects/INV48-CN/checks/power.json`](../projects/INV48-CN/checks/power.json) | 直流母线供电能力与预计负载的预算输入。 |
| [`projects/INV48-CN/checks/footprint.json`](../projects/INV48-CN/checks/footprint.json) | 用于核对器件与封装尺寸的数据。 |
| [`projects/INV48-CN/checks/placement.json`](../projects/INV48-CN/checks/placement.json) | 去耦电容与对应供电焊盘的坐标和距离约束。 |
| [`projects/INV48-CN/engineering/G-e166b84aefe64698/G-e166b84aefe64698.eprj3`](../projects/INV48-CN/engineering/G-e166b84aefe64698/G-e166b84aefe64698.eprj3) | R9 原理图基线的立创工程入口，打开时保留同目录的原理图和 PCB。 |
| [`projects/INV48-CN/engineering/G-e166b84aefe64698/pcb/PCB1.epcb2`](../projects/INV48-CN/engineering/G-e166b84aefe64698/pcb/PCB1.epcb2) | 从 R9 原理图同步器件的板文件，布局结果另存于 layout-05。 |
| [`projects/INV48-CN/engineering/G-e166b84aefe64698/sch/Schematic1/P5.esch2`](../projects/INV48-CN/engineering/G-e166b84aefe64698/sch/Schematic1/P5.esch2) | R9 原理图基线第 1 页，STM32 主控与栅极驱动电路。 |
| [`projects/INV48-CN/engineering/G-e166b84aefe64698/sch/Schematic1/P5_2.esch2`](../projects/INV48-CN/engineering/G-e166b84aefe64698/sch/Schematic1/P5_2.esch2) | R9 原理图基线第 2 页，副边整流、母线电容及 Q2、Q4 支路。 |
| [`projects/INV48-CN/engineering/G-e166b84aefe64698/sch/Schematic1/P5_3.esch2`](../projects/INV48-CN/engineering/G-e166b84aefe64698/sch/Schematic1/P5_3.esch2) | R9 原理图基线第 3 页，Q1、Q3、Q5 及外部接口。 |
| [`projects/INV48-CN/engineering/G-e166b84aefe64698/sch/Schematic1/P5_4.esch2`](../projects/INV48-CN/engineering/G-e166b84aefe64698/sch/Schematic1/P5_4.esch2) | R9 原理图基线第 4 页，直流输入、变压器原边接口及 Q6 支路。 |
| [`projects/INV48-CN/engineering/G-e166b84aefe64698/sch/Schematic1/Schematic1.ecfg`](../projects/INV48-CN/engineering/G-e166b84aefe64698/sch/Schematic1/Schematic1.ecfg) | R9 原理图基线的图集配置，记录原理图与板的关联。 |
| [`projects/INV48-CN/engineering/G-e166b84aefe64698/actual.json`](../projects/INV48-CN/engineering/G-e166b84aefe64698/actual.json) | 从原生工程导出的器件和逐脚网络，用来与独立意图比对。 |
| [`projects/INV48-CN/engineering/G-e166b84aefe64698/parts.csv`](../projects/INV48-CN/engineering/G-e166b84aefe64698/parts.csv) | 位号对应的厂商料号、供应商编码、封装和焊盘库名称。 |
| [`projects/INV48-CN/engineering/G-e166b84aefe64698/physical-ir.json`](../projects/INV48-CN/engineering/G-e166b84aefe64698/physical-ir.json) | 原生图页中的物理器件、引脚和网络记录，供独立回读检查。 |
| [`projects/INV48-CN/engineering/G-e166b84aefe64698/report.json`](../projects/INV48-CN/engineering/G-e166b84aefe64698/report.json) | 原生原理图的器件库、图页、DRC 和重开检查记录。 |

### 逆变器 R9 布局与复核

| 文件 | 用途 |
|---|---|
| [`projects/INV48-CN/R9/README.md`](../projects/INV48-CN/R9/README.md) | R9 原生图纸、母线与负载模型、候选布局和未完成的评审事项。 |
| [`projects/INV48-CN/R9/audit.py`](../projects/INV48-CN/R9/audit.py) | 复核原始派工和工程证据，不改动已有工序与评审快照。 |
| [`projects/INV48-CN/R9/pre-r9-P5.json`](../projects/INV48-CN/R9/pre-r9-P5.json) | 开始 R9 前保存的原理图工序状态和来源版本。 |
| [`projects/INV48-CN/R9/board.py`](../projects/INV48-CN/R9/board.py) | 根据器件库候选建立实体主板设计，组织元件与引脚连接。 |
| [`projects/INV48-CN/R9/library-first.json`](../projects/INV48-CN/R9/library-first.json) | 首轮元器件库查询和原始选型记录。 |
| [`projects/INV48-CN/R9/library.json`](../projects/INV48-CN/R9/library.json) | 修订后采用的器件库候选、型号和封装数据。 |
| [`projects/INV48-CN/R9/selection.csv`](../projects/INV48-CN/R9/selection.csv) | 按候选料号聚合的数量、位号、来源与未签认状态。 |
| [`projects/INV48-CN/R9/drc-attempt1.json`](../projects/INV48-CN/R9/drc-attempt1.json) | 第一次原生原理图生成因器件匹配告警中断的记录。 |
| [`projects/INV48-CN/R9/drc-original.json`](../projects/INV48-CN/R9/drc-original.json) | 原始 DRC 的器件属性与匹配码告警详情。 |
| [`projects/INV48-CN/R9/before-c21/checks.json`](../projects/INV48-CN/R9/before-c21/checks.json) | 修正 C21 选型前的检查记录，保留器件尺寸与封装冲突反例。 |
| [`projects/INV48-CN/R9/checks.py`](../projects/INV48-CN/R9/checks.py) | 根据原生回读和候选物料生成供电、封装检查输入及选型表。 |
| [`projects/INV48-CN/R9/checks.json`](../projects/INV48-CN/R9/checks.json) | 修正候选后重新运行电压、功率和封装检查的结果。 |
| [`projects/INV48-CN/R9/review.py`](../projects/INV48-CN/R9/review.py) | 独立核对原生导出网表和电路模型，检查引脚与连接的异常情况。 |
| [`projects/INV48-CN/R9/review.json`](../projects/INV48-CN/R9/review.json) | 独立静态复核结果、反例和输入版本记录。 |
| [`projects/INV48-CN/R9/receipts.json`](../projects/INV48-CN/R9/receipts.json) | R9 工序派单、共享记录和工程证据摘要。 |
| [`projects/INV48-CN/R9/interface.py`](../projects/INV48-CN/R9/interface.py) | 模拟外部模块接口、状态切换与故障联锁逻辑。 |
| [`projects/INV48-CN/R9/interface.json`](../projects/INV48-CN/R9/interface.json) | 接口模拟的故障用例、输出轨迹与辅助功率预算。 |
| [`projects/INV48-CN/R9/link.c`](../projects/INV48-CN/R9/link.c) | 母线与逆变级联动的开关事件数值积分模型。 |
| [`projects/INV48-CN/R9/link-initial.py`](../projects/INV48-CN/R9/link-initial.py) | 初版母线及整流负载校准与稳态计算脚本。 |
| [`projects/INV48-CN/R9/link-initial.json`](../projects/INV48-CN/R9/link-initial.json) | 初版工况结果，留存功率匹配不足的问题。 |
| [`projects/INV48-CN/R9/link-160.py`](../projects/INV48-CN/R9/link-160.py) | 在 160 mA 母线限流假设下运行对照计算。 |
| [`projects/INV48-CN/R9/link-160.json`](../projects/INV48-CN/R9/link-160.json) | 160 mA 候选的工况、余量和异常点记录。 |
| [`projects/INV48-CN/R9/link.py`](../projects/INV48-CN/R9/link.py) | 在修订后的母线模型中校准负载并检查标称及不利工况。 |
| [`projects/INV48-CN/R9/link.json`](../projects/INV48-CN/R9/link.json) | 修订后 45 个标称点、边界组合与不利工况的计算结果。 |
| [`projects/INV48-CN/R9/place.py`](../projects/INV48-CN/R9/place.py) | 建立隔离工程副本，分组试排并调用原生布局脚本。 |
| [`projects/INV48-CN/R9/place.js`](../projects/INV48-CN/R9/place.js) | 在立创编辑器中按给定坐标调整器件并读取板上结果。 |
| [`projects/INV48-CN/R9/spacing.py`](../projects/INV48-CN/R9/spacing.py) | 从保存的 PCB 中提取供电引脚与去耦电容焊盘的实际距离。 |
| [`projects/INV48-CN/R9/layout-04/decoupling.json`](../projects/INV48-CN/R9/layout-04/decoupling.json) | 第四轮布局中两处去耦距离超限的反例。 |
| [`projects/INV48-CN/R9/layout-05/decoupling.json`](../projects/INV48-CN/R9/layout-05/decoupling.json) | 第五轮布局中 14 组焊盘距离的复核结果。 |
| [`projects/INV48-CN/R9/layout-05/layout.png`](../projects/INV48-CN/R9/layout-05/layout.png) | 第五轮器件布局预览，尚无走线。 |
| [`projects/INV48-CN/R9/layout-05/native.json`](../projects/INV48-CN/R9/layout-05/native.json) | 第五轮布局的原生 DRC 记录，保留 253 条未连接。 |
| [`projects/INV48-CN/R9/layout-05/readback.json`](../projects/INV48-CN/R9/layout-05/readback.json) | 从持久化工程回读的位置、旋转角、单位和焊盘几何。 |
| [`projects/INV48-CN/R9/layout-05/G-e166b84aefe64698/G-e166b84aefe64698.eprj3`](../projects/INV48-CN/R9/layout-05/G-e166b84aefe64698/G-e166b84aefe64698.eprj3) | R9 第五轮布局的立创工程入口，打开时保留同目录的原理图和 PCB。 |
| [`projects/INV48-CN/R9/layout-05/G-e166b84aefe64698/pcb/PCB1.epcb2`](../projects/INV48-CN/R9/layout-05/G-e166b84aefe64698/pcb/PCB1.epcb2) | 已放置器件、尚未布线的主板，作为后续 R10 布线实验基线。 |
| [`projects/INV48-CN/R9/layout-05/G-e166b84aefe64698/sch/Schematic1/P5.esch2`](../projects/INV48-CN/R9/layout-05/G-e166b84aefe64698/sch/Schematic1/P5.esch2) | R9 第五轮布局第 1 页，STM32 主控与栅极驱动电路。 |
| [`projects/INV48-CN/R9/layout-05/G-e166b84aefe64698/sch/Schematic1/P5_2.esch2`](../projects/INV48-CN/R9/layout-05/G-e166b84aefe64698/sch/Schematic1/P5_2.esch2) | R9 第五轮布局第 2 页，副边整流、母线电容及 Q2、Q4 支路。 |
| [`projects/INV48-CN/R9/layout-05/G-e166b84aefe64698/sch/Schematic1/P5_3.esch2`](../projects/INV48-CN/R9/layout-05/G-e166b84aefe64698/sch/Schematic1/P5_3.esch2) | R9 第五轮布局第 3 页，Q1、Q3、Q5 及外部接口。 |
| [`projects/INV48-CN/R9/layout-05/G-e166b84aefe64698/sch/Schematic1/P5_4.esch2`](../projects/INV48-CN/R9/layout-05/G-e166b84aefe64698/sch/Schematic1/P5_4.esch2) | R9 第五轮布局第 4 页，直流输入、变压器原边接口及 Q6 支路。 |
| [`projects/INV48-CN/R9/layout-05/G-e166b84aefe64698/sch/Schematic1/Schematic1.ecfg`](../projects/INV48-CN/R9/layout-05/G-e166b84aefe64698/sch/Schematic1/Schematic1.ecfg) | R9 第五轮布局的图集配置，记录原理图与板的关联。 |

### 逆变器 R10 布线与控制模型

| 文件 | 用途 |
|---|---|
| [`projects/INV48-CN/R10/README.md`](../projects/INV48-CN/R10/README.md) | 汇总 R10 布线迭代、控制模型和高压风险，说明仍受阻的制造与整机验证。 |
| [`projects/INV48-CN/R10/review.html`](../projects/INV48-CN/R10/review.html) | 离线交互查看两层铜线、器件、候选物料和高压网络间距。 |
| [`projects/INV48-CN/R10/view.py`](../projects/INV48-CN/R10/view.py) | 从已保存的板几何和评审结果生成离线交互页。 |
| [`projects/INV48-CN/R10/audit.py`](../projects/INV48-CN/R10/audit.py) | 回放 R10 派工与间距证据，核对工程资料且不改变工序状态。 |
| [`projects/INV48-CN/R10/receipts.json`](../projects/INV48-CN/R10/receipts.json) | 保存布线、检查、制造与复盘工序的派单和核验记录。 |
| [`projects/INV48-CN/R10/route.py`](../projects/INV48-CN/R10/route.py) | 在 R9 的新副本上组织立创原生自动布线实验。 |
| [`projects/INV48-CN/R10/route.js`](../projects/INV48-CN/R10/route.js) | 在原生编辑器中核对目标板并调用布线及检查操作。 |
| [`projects/INV48-CN/R10/copper.py`](../projects/INV48-CN/R10/copper.py) | 根据 R9 固定布局和铜箔要求生成 Specctra 路由实验输入。 |
| [`projects/INV48-CN/R10/import_ses.py`](../projects/INV48-CN/R10/import_ses.py) | 仅导入可识别的走线和过孔，保留原有器件布局。 |
| [`projects/INV48-CN/R10/native.py`](../projects/INV48-CN/R10/native.py) | 重开已布线的候选副本，读取原生 DRC 并保存预览。 |
| [`projects/INV48-CN/R10/silk.py`](../projects/INV48-CN/R10/silk.py) | 调整顶层丝印和位号，再核对铜箔与焊盘几何保持不变。 |
| [`projects/INV48-CN/R10/control.h`](../projects/INV48-CN/R10/control.h) | 主机端控制模型的数据结构、状态和接口定义。 |
| [`projects/INV48-CN/R10/control.c`](../projects/INV48-CN/R10/control.c) | 模拟启动抑制、预充、运行、故障锁存、数字 PI 和单极性 SPWM。 |
| [`projects/INV48-CN/R10/test_control.c`](../projects/INV48-CN/R10/test_control.c) | 以主机端断言覆盖状态切换、故障掩码、时序与计数回绕。 |
| [`projects/INV48-CN/R10/verify_control.py`](../projects/INV48-CN/R10/verify_control.py) | 编译并运行主机测试，将 PI 和 SPWM 输出与 Reda 模型交叉复算。 |
| [`projects/INV48-CN/R10/control.json`](../projects/INV48-CN/R10/control.json) | 控制逻辑和调制计数的对照结果，不含硬件运行记录。 |
| [`projects/INV48-CN/R10/system.py`](../projects/INV48-CN/R10/system.py) | 按合成工况估算外部磁件、供电和系统工作边界。 |
| [`projects/INV48-CN/R10/system.json`](../projects/INV48-CN/R10/system.json) | 系统模型假设、各工况结果和未实测状态。 |
| [`projects/INV48-CN/R10/route-01/native.json`](../projects/INV48-CN/R10/route-01/native.json) | 首轮原生布线超时未保存，重开后仍有未连接项。 |
| [`projects/INV48-CN/R10/route-02/geometry.json`](../projects/INV48-CN/R10/route-02/geometry.json) | 第二轮检出的四个驱动网络开路记录。 |
| [`projects/INV48-CN/R10/route-03/geometry.json`](../projects/INV48-CN/R10/route-03/geometry.json) | 第三轮连通性与几何记录，保留回流线宽问题。 |
| [`projects/INV48-CN/R10/route-04/geometry.json`](../projects/INV48-CN/R10/route-04/geometry.json) | 第四轮补充回流主干后的间距与铜箔连通检查。 |

### 逆变器 R10 第五版布线

| 文件 | 用途 |
|---|---|
| [`projects/INV48-CN/R10/route-05/board.dsn`](../projects/INV48-CN/R10/route-05/board.dsn) | 由固定器件、板框和规则生成的 Freerouting 输入。 |
| [`projects/INV48-CN/R10/route-05/board.ses`](../projects/INV48-CN/R10/route-05/board.ses) | 外部布线器返回的会话结果，供提取铜线和过孔。 |
| [`projects/INV48-CN/R10/route-05/unrouted.json`](../projects/INV48-CN/R10/route-05/unrouted.json) | 布线前的开路基线，用于对照后续连通性复核。 |
| [`projects/INV48-CN/R10/route-05/geometry.json`](../projects/INV48-CN/R10/route-05/geometry.json) | 调整功率网络间距后重建的铜箔拓扑和几何检查。 |
| [`projects/INV48-CN/R10/route-05/native.json`](../projects/INV48-CN/R10/route-05/native.json) | 第五版工程重开后的原生 DRC 回执。 |
| [`projects/INV48-CN/R10/route-05/dfm.json`](../projects/INV48-CN/R10/route-05/dfm.json) | 第五版制造预检记录，含封装丝印和位号间距警告。 |
| [`projects/INV48-CN/R10/route-05/ibom.json`](../projects/INV48-CN/R10/route-05/ibom.json) | 第五版板快照的交互式物料与器件定位数据。 |
| [`projects/INV48-CN/R10/route-05/preview.png`](../projects/INV48-CN/R10/route-05/preview.png) | 第五版已布线、尚未修订丝印的板图预览。 |
| [`projects/INV48-CN/R10/route-05/G-e166b84aefe64698/G-e166b84aefe64698.eprj3`](../projects/INV48-CN/R10/route-05/G-e166b84aefe64698/G-e166b84aefe64698.eprj3) | R10 第五版布线的立创工程入口，打开时保留同目录的原理图和 PCB。 |
| [`projects/INV48-CN/R10/route-05/G-e166b84aefe64698/pcb/PCB1.epcb2`](../projects/INV48-CN/R10/route-05/G-e166b84aefe64698/pcb/PCB1.epcb2) | 第五版布线板，保留尚未修正丝印间距时的工程。 |
| [`projects/INV48-CN/R10/route-05/G-e166b84aefe64698/sch/Schematic1/P5.esch2`](../projects/INV48-CN/R10/route-05/G-e166b84aefe64698/sch/Schematic1/P5.esch2) | R10 第五版布线第 1 页，STM32 主控与栅极驱动电路。 |
| [`projects/INV48-CN/R10/route-05/G-e166b84aefe64698/sch/Schematic1/P5_2.esch2`](../projects/INV48-CN/R10/route-05/G-e166b84aefe64698/sch/Schematic1/P5_2.esch2) | R10 第五版布线第 2 页，副边整流、母线电容及 Q2、Q4 支路。 |
| [`projects/INV48-CN/R10/route-05/G-e166b84aefe64698/sch/Schematic1/P5_3.esch2`](../projects/INV48-CN/R10/route-05/G-e166b84aefe64698/sch/Schematic1/P5_3.esch2) | R10 第五版布线第 3 页，Q1、Q3、Q5 及外部接口。 |
| [`projects/INV48-CN/R10/route-05/G-e166b84aefe64698/sch/Schematic1/P5_4.esch2`](../projects/INV48-CN/R10/route-05/G-e166b84aefe64698/sch/Schematic1/P5_4.esch2) | R10 第五版布线第 4 页，直流输入、变压器原边接口及 Q6 支路。 |
| [`projects/INV48-CN/R10/route-05/G-e166b84aefe64698/sch/Schematic1/Schematic1.ecfg`](../projects/INV48-CN/R10/route-05/G-e166b84aefe64698/sch/Schematic1/Schematic1.ecfg) | R10 第五版布线的图集配置，记录原理图与板的关联。 |

### 逆变器 R10 第六版布线

| 文件 | 用途 |
|---|---|
| [`projects/INV48-CN/R10/route-06/silk.json`](../projects/INV48-CN/R10/route-06/silk.json) | 记录丝印图形与位号修改前后的坐标及对应器件。 |
| [`projects/INV48-CN/R10/route-06/geometry.json`](../projects/INV48-CN/R10/route-06/geometry.json) | 丝印修订后重新计算的网络连通、间距和高压域几何结果。 |
| [`projects/INV48-CN/R10/route-06/native.json`](../projects/INV48-CN/R10/route-06/native.json) | 第六版保存并重开后的原生 DRC 结果。 |
| [`projects/INV48-CN/R10/route-06/dfm.json`](../projects/INV48-CN/R10/route-06/dfm.json) | 丝印修订后的局部制造预检结果，未覆盖全部工艺与安规要求。 |
| [`projects/INV48-CN/R10/route-06/ibom.json`](../projects/INV48-CN/R10/route-06/ibom.json) | 第六版工程快照的交互式物料表与定位数据。 |
| [`projects/INV48-CN/R10/route-06/preview.png`](../projects/INV48-CN/R10/route-06/preview.png) | 第六版布线与调整后丝印的原生预览。 |
| [`projects/INV48-CN/R10/route-06/G-e166b84aefe64698/G-e166b84aefe64698.eprj3`](../projects/INV48-CN/R10/route-06/G-e166b84aefe64698/G-e166b84aefe64698.eprj3) | R10 第六版布线的立创工程入口，打开时保留同目录的原理图和 PCB。 |
| [`projects/INV48-CN/R10/route-06/G-e166b84aefe64698/pcb/PCB1.epcb2`](../projects/INV48-CN/R10/route-06/G-e166b84aefe64698/pcb/PCB1.epcb2) | 当前预研评审板，含 730 段走线和 83 个过孔，整机和安全验证仍未完成。 |
| [`projects/INV48-CN/R10/route-06/G-e166b84aefe64698/sch/Schematic1/P5.esch2`](../projects/INV48-CN/R10/route-06/G-e166b84aefe64698/sch/Schematic1/P5.esch2) | R10 第六版布线第 1 页，STM32 主控与栅极驱动电路。 |
| [`projects/INV48-CN/R10/route-06/G-e166b84aefe64698/sch/Schematic1/P5_2.esch2`](../projects/INV48-CN/R10/route-06/G-e166b84aefe64698/sch/Schematic1/P5_2.esch2) | R10 第六版布线第 2 页，副边整流、母线电容及 Q2、Q4 支路。 |
| [`projects/INV48-CN/R10/route-06/G-e166b84aefe64698/sch/Schematic1/P5_3.esch2`](../projects/INV48-CN/R10/route-06/G-e166b84aefe64698/sch/Schematic1/P5_3.esch2) | R10 第六版布线第 3 页，Q1、Q3、Q5 及外部接口。 |
| [`projects/INV48-CN/R10/route-06/G-e166b84aefe64698/sch/Schematic1/P5_4.esch2`](../projects/INV48-CN/R10/route-06/G-e166b84aefe64698/sch/Schematic1/P5_4.esch2) | R10 第六版布线第 4 页，直流输入、变压器原边接口及 Q6 支路。 |
| [`projects/INV48-CN/R10/route-06/G-e166b84aefe64698/sch/Schematic1/Schematic1.ecfg`](../projects/INV48-CN/R10/route-06/G-e166b84aefe64698/sch/Schematic1/Schematic1.ecfg) | R10 第六版布线的图集配置，记录原理图与板的关联。 |

## 呼吸灯 R3 工程与评审资料

先看 [R3 使用说明](../projects/BREATH-555-R3/README.md)和[验收报告](../projects/BREATH-555-R3/docs/验收报告.md)。当前复核脚本在本工程的 `out/` 中生成评审包。另见[离线检查输入](#呼吸灯离线检查输入)和[早期实验](#呼吸灯早期实验)。

| 文件 | 用途 |
|---|---|
| [`projects/BREATH-555-R3/archive/BREATH-555-R3.zip`](../projects/BREATH-555-R3/archive/BREATH-555-R3.zip) | 含当时的说明、复核程序与设计文件，共 19 项。快照回放使用工程目录，差异见项目索引。 |
| [`projects/BREATH-555-R3/docs/验收报告.md`](../projects/BREATH-555-R3/docs/验收报告.md) | BREATH-555 R3 的电路和网表结果、供电与铜环限制、实物待验项和制造附件来源。 |
| [`projects/BREATH-555-R3/README.md`](../projects/BREATH-555-R3/README.md) | 接口限制、工作原理、首件验证顺序和重新生成注意事项。 |
| [`projects/BREATH-555-R3/build.py`](../projects/BREATH-555-R3/build.py) | 在独立工作区借用旧板的器件库重建 R3，并核对生成结果。 |
| [`projects/BREATH-555-R3/sch.js`](../projects/BREATH-555-R3/sch.js) | 在原生编辑器中放置符号、绘制接线并读取原理图结果。 |
| [`projects/BREATH-555-R3/pcb.js`](../projects/BREATH-555-R3/pcb.js) | 在原生编辑器中执行器件布局、布线和铺铜操作，读取板级检查结果。 |
| [`projects/BREATH-555-R3/BREATH-555-R3/BREATH-555-R3.eprj3`](../projects/BREATH-555-R3/BREATH-555-R3/BREATH-555-R3.eprj3) | 立创 EDA 文件夹工程入口，需保留相邻的原理图和 PCB 目录。 |
| [`projects/BREATH-555-R3/BREATH-555-R3/pcb/PCB1.epcb2`](../projects/BREATH-555-R3/BREATH-555-R3/pcb/PCB1.epcb2) | 保存器件位置、层、走线和铺铜的板文件。 |
| [`projects/BREATH-555-R3/BREATH-555-R3/sch/Schematic1/P5.esch2`](../projects/BREATH-555-R3/BREATH-555-R3/sch/Schematic1/P5.esch2) | R3 原理图页，包含充电、定时和 LED 驱动电路。 |
| [`projects/BREATH-555-R3/BREATH-555-R3/sch/Schematic1/Schematic1.ecfg`](../projects/BREATH-555-R3/BREATH-555-R3/sch/Schematic1/Schematic1.ecfg) | Schematic1 原生图纸的文档标识、标题及所属电路板关联。 |
| [`projects/BREATH-555-R3/review.py`](../projects/BREATH-555-R3/review.py) | 离线复核导出物、网络和理论电流，按清单将新包写入项目 out/，保留原始归档与回执。 |
| [`projects/BREATH-555-R3/checks/actual.json`](../projects/BREATH-555-R3/checks/actual.json) | 原生工具导出的元件和网络记录。 |
| [`projects/BREATH-555-R3/checks/intent.json`](../projects/BREATH-555-R3/checks/intent.json) | 按器件引脚列出的预期连接。 |
| [`projects/BREATH-555-R3/checks/netlist.json`](../projects/BREATH-555-R3/checks/netlist.json) | 实际连接与预期连接的逐脚比对结果。 |
| [`projects/BREATH-555-R3/checks/pcb.js.json`](../projects/BREATH-555-R3/checks/pcb.js.json) | 板级生成、布线、铺铜、保存和 DRC 回执。 |
| [`projects/BREATH-555-R3/checks/sch.js.json`](../projects/BREATH-555-R3/checks/sch.js.json) | 原理图生成错误、几何检查和保存记录。 |
| [`projects/BREATH-555-R3/checks/review.json`](../projects/BREATH-555-R3/checks/review.json) | 引脚计数、器件、供电焊盘距离、定时周期和 LED 电流估算。 |
| [`projects/BREATH-555-R3/fab/R3-board.png`](../projects/BREATH-555-R3/fab/R3-board.png) | R3 全板预览，可核对位号、走线、覆铜和板边接口位置。 |
| [`projects/BREATH-555-R3/fab/R3-bom.tsv`](../projects/BREATH-555-R3/fab/R3-bom.tsv) | R3 按位号和用量汇总的 UTF-16 物料表，含封装、制造商和供应商信息。 |
| [`projects/BREATH-555-R3/fab/R3-gerber.zip`](../projects/BREATH-555-R3/fab/R3-gerber.zip) | R3 双面光绘、阻焊、丝印、板框、钻孔及飞针测试资料的归档。 |
| [`projects/BREATH-555-R3/fab/R3-pnp.xlsx`](../projects/BREATH-555-R3/fab/R3-pnp.xlsx) | R3 贴片坐标表，按位号记录封装、中心点、参考点、层和旋转角。 |

### 呼吸灯离线检查输入

| 文件 | 用途 |
|---|---|
| [`projects/BREATH-555-R3/checks/offline/intent.json`](../projects/BREATH-555-R3/checks/offline/intent.json) | 按位号和引脚列出预期网络，用于独立核对 R3 的 104 个逻辑引脚。 |
| [`projects/BREATH-555-R3/checks/offline/pcb-drc-fail.json`](../projects/BREATH-555-R3/checks/offline/pcb-drc-fail.json) | 旧版板框与开槽间距违规报告，用于验证检查器能检出一项问题并返回 1。 |
| [`projects/BREATH-555-R3/checks/offline/pcb-drc-pass.json`](../projects/BREATH-555-R3/checks/offline/pcb-drc-pass.json) | R3 的零违规 DRC 报告，首页离线案例使用它验证退出码 0。 |
| [`projects/BREATH-555-R3/checks/offline/pins.enet.json`](../projects/BREATH-555-R3/checks/offline/pins.enet.json) | 从样板导出网表提取的引脚记录。 |
| [`projects/BREATH-555-R3/checks/offline/r3.topology.json`](../projects/BREATH-555-R3/checks/offline/r3.topology.json) | R3 拓扑分析使用的来源、供电电压与器件参数。 |

### 呼吸灯早期实验

早期选料、板图和布线实验只用于追溯。R3 首件评审资料见上方同版工程。

| 文件 | 用途 |
|---|---|
| [`projects/BREATH-555-R3/history/early/backup-placement-check.json`](../projects/BREATH-555-R3/history/early/backup-placement-check.json) | 备份版逐件坐标差异与哈希。 |
| [`projects/BREATH-555-R3/history/early/backup-placement-check.xlsx`](../projects/BREATH-555-R3/history/early/backup-placement-check.xlsx) | 与早期备份同版的官方贴片表。 |
| [`projects/BREATH-555-R3/history/early/eda-cli-write-path.md`](../projects/BREATH-555-R3/history/early/eda-cli-write-path.md) | 原理图和 PCB 写入验证。 |
| [`projects/BREATH-555-R3/history/early/netlist-and-bom-check.md`](../projects/BREATH-555-R3/history/early/netlist-and-bom-check.md) | 网表、物料与设计复核过程。 |
| [`projects/BREATH-555-R3/history/early/breath-555-bom.csv`](../projects/BREATH-555-R3/history/early/breath-555-bom.csv) | 早期实验按位号记录的物料、立创编号、封装和数据手册来源。 |
| [`projects/BREATH-555-R3/history/early/breath-555-bom.md`](../projects/BREATH-555-R3/history/early/breath-555-bom.md) | 旧版物料选型与库编号说明。 |
| [`projects/BREATH-555-R3/history/early/images/breath-555-pcb-freerouting.png`](../projects/BREATH-555-R3/history/early/images/breath-555-pcb-freerouting.png) | Freerouting 外部布线结果，记录紧凑布局下的双层走线。 |
| [`projects/BREATH-555-R3/history/early/images/breath-555-pcb-hpwl.png`](../projects/BREATH-555-R3/history/early/images/breath-555-pcb-hpwl.png) | 按半周长线长估算优化的紧凑布局，供对照器件间连线。 |
| [`projects/BREATH-555-R3/history/early/images/breath-555-pcb-modular.png`](../projects/BREATH-555-R3/history/early/images/breath-555-pcb-modular.png) | 按功能分组后的器件布局，展示模块间的走线与连接器位置。 |
| [`projects/BREATH-555-R3/history/early/images/breath-555-pcb-routed.png`](../projects/BREATH-555-R3/history/early/images/breath-555-pcb-routed.png) | 在 EDA 编辑器中查看初版走线和局部焊盘的截图。 |
| [`projects/BREATH-555-R3/history/early/images/breath-555-pcb-shrunk.png`](../projects/BREATH-555-R3/history/early/images/breath-555-pcb-shrunk.png) | 缩小板框后的整体布线图，用于检查接口与板边的相对位置。 |
| [`projects/BREATH-555-R3/history/early/images/breath-555-pcb-v2.png`](../projects/BREATH-555-R3/history/early/images/breath-555-pcb-v2.png) | 第二版电路板的双层走线和位号，便于对照中部器件布局。 |
| [`projects/BREATH-555-R3/history/early/images/breath-555-pcb-v3.png`](../projects/BREATH-555-R3/history/early/images/breath-555-pcb-v3.png) | 第三版布线预览，供对照第二版的器件分布与板框空余区域。 |
| [`projects/BREATH-555-R3/history/early/images/breath-555-pcb-wide.png`](../projects/BREATH-555-R3/history/early/images/breath-555-pcb-wide.png) | 加宽走线后的紧凑版布线图，供对照焊盘附近的走线。 |
| [`projects/BREATH-555-R3/history/early/images/breath-555-schematic-v2.png`](../projects/BREATH-555-R3/history/early/images/breath-555-schematic-v2.png) | 修改后的呼吸灯原理图全页，供对照初版的器件与分组。 |
| [`projects/BREATH-555-R3/history/early/images/breath-555-schematic.png`](../projects/BREATH-555-R3/history/early/images/breath-555-schematic.png) | 初版呼吸灯原理图全页，包含器件符号、网络和标题栏。 |
| [`projects/BREATH-555-R3/history/early/images/breath-555-window.png`](../projects/BREATH-555-R3/history/early/images/breath-555-window.png) | 嘉立创 EDA 项目树中的 BREATH-555 原理图页与 PCB 入口。 |

## 参考资料

### 布局与布线参考

| 文件 | 用途 |
|---|---|
| [`docs/refs/pcb/pcb-layout-rules-v1.png`](refs/pcb/pcb-layout-rules-v1.png) | 布局守则视频截图，含实物板、连接器和局部布线示例。 |
| [`docs/refs/pcb/pcb-layout-rules-v2.png`](refs/pcb/pcb-layout-rules-v2.png) | 模块化布局的操作分镜，记录从原理图选取器件到板上分组的过程。 |
| [`docs/refs/pcb/pcb-layout-rules.md`](refs/pcb/pcb-layout-rules.md) | 汇总布局守则和模块化操作，列出呼吸灯早期布局的待改项。 |
| [`docs/refs/pcb/pcb-trace-rules-frames.png`](refs/pcb/pcb-trace-rules-frames.png) | 线宽与载流分析、计算示例及布线操作的参考画面。 |
| [`docs/refs/pcb/pcb-trace-rules.md`](refs/pcb/pcb-trace-rules.md) | 线宽、载流等布线笔记。 |

### 工具与教程笔记

| 文件 | 用途 |
|---|---|
| [`docs/refs/research/arturo-blender.md`](refs/research/arturo-blender.md) | 外部工具集成方法对照。 |
| [`docs/refs/research/gpt6-hardware-design.md`](refs/research/gpt6-hardware-design.md) | 梳理从原理图、PSpice 仿真到 PCB 的视频演示和验证范围。 |
| [`docs/refs/research/gpt6-hardware-frames1.png`](refs/research/gpt6-hardware-frames1.png) | 硬件设计视频前半段的计算曲线、原理图、仿真和板图画面。 |
| [`docs/refs/research/gpt6-hardware-frames2.png`](refs/research/gpt6-hardware-frames2.png) | 硬件设计视频后半段的板图、操作耗时和模型用量统计。 |
| [`docs/refs/research/lceda-tutorial.md`](refs/research/lceda-tutorial.md) | 对照四层板教程，记录经 CLI 调用嘉立创 EDA 专业版的设计步骤。 |
| [`docs/refs/research/lceda-video-8min.md`](refs/research/lceda-video-8min.md) | 嘉立创 EDA 入门演示笔记，按操作流程对照关键画面。 |
| [`docs/refs/research/lceda-video-stills.png`](refs/research/lceda-video-stills.png) | 入门演示的 12 格截图，展示编辑器、原理图和 PCB 操作。 |

## 核对文件索引

在仓库根目录执行。默认按 Git 索引核对，整理文件时可加 `--worktree` 核对尚未暂存的移动和新文件。两种检查均只读，不访问网络。

```powershell
python -B -X utf8 scripts/check_repository.py
```

若输出 `inventory unavailable`，先按错误中的路径补回索引或核对 `UPSTREAM.json` 的结构，再检查各文件。

每个跟踪文件只在本页或[上游文件说明](architecture/ARCHIFY-FILES.md)中登记一次。上游条目还要与原始清单逐一对应。新增条目时，沿用同组表格的格式，路径以仓库根目录为准，链接从 `docs/FILES.md` 出发。用途应指出这个文件负责的操作、输入或证据。

退出码为零表示清单覆盖、上游摘要、本仓库 Markdown 行内相对链接与标题、界面资源路径均通过检查。脚本按 Git 中的大小写比对，忽略外站可用性与上游文档内部链接。职责是否准确仍需对照实现、测试和验收记录。
