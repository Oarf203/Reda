# Reda 逐文件说明

路径从仓库根目录起算。索引包含源码、脚本、模板、测试、文档、样例和随库保存的硬件评审文件。项目统一收纳在 [projects/](../projects/README.md) 下，每个项目一个目录；临时目录 `tmp/`、本机配置和构建缓存不逐项列入。

## 按任务查找

| 要查的问题 | 从哪里开始 |
|---|---|
| 桌面操作如何进入 Python | [界面](#界面) 的 `ui/app.js` → `shell/src/main.rs` → [引擎与工程](#引擎与工程) 的 `reda/engine/dashboard.py`。 |
| 模型如何选用工具 | [代理与工序](#代理与工序) 中先看 `conversations.py` 选择代理和模型，再看 `orchestrator.py` 分派工具、`providers.py` 发出请求。 |
| 技能为何未出现或无法调用 | 先查[技能引擎](#技能引擎-n-01n-10)的工序范围、版本和手动限制，再查[代理偏好](#本地数据位置)与模型的数据范围。具体操作见[技能使用说明](SKILL-ENGINE.md)。 |
| 如何从需求走到工程交付 | [项目工作流](#项目工作流-h-01h-08) 负责阶段衔接，[参考检索](#参考设计检索-f-01f-08) 负责证据交接，[统一硬件模型](#统一硬件模型与模块组合) 负责工程读取与候选变更。 |
| 如何核查板上连接和性能 | 分别查[逻辑拓扑](#电路分析与手册)、[铜箔与布线](#pcb-布局布线与机械协同)、[逆变器分析](#单相逆变器-m-01m-10)和[工程视图](ENGINEERING-VIEW.md)。 |
| 如何复现问题 | 从[回归测试](#回归测试)找对应模块，用[评测脚本与基线](#评测脚本与基线)比较结果。 |

按提交时间查阅[改动编号对照表](CHANGES.md)。执行引擎从 D-01 开始，逆变器分析从 M-01 开始。工序 P 编号的显示规则见[工序模板](#工序模板)。

## 安全中心

「工作区设置 → 安全中心」管理全局、项目和当前代理的策略、审批及最近 100 条操作记录。审批通过后重新执行原操作。单次审批绑定具体请求指纹，任务授权限同一后台任务的重试链，项目授权限当前代理和请求资源。停止按钮或窗口内 Ctrl+Alt+Esc 使旧任务授权失效。点击原位置或安全中心的「恢复运行」并确认后可重新发起任务，不自动重试。已发出的网络请求无法撤回。策略变更可能中断其他在途调用。

模型配置可选仅问题、工序上下文或完整历史范围。仅问题模式不执行工具。工序模式包含当前证据、角色、选中的旧版指令及允许的工具返回值，排除历史问答和旧交接。技能包推荐、读取和计算工具仅在完整范围下可用。权限控制覆盖应用已接入的入口，请勿把凭据写入问题、记忆或工程证据。

## 工作台操作

- 左栏顶部「全部项目」管理置顶与分组，「＋ 新建项目」展开后填写名称和模型方案。「工作区设置」收纳安全中心、模型设置、回收站、诊断和壁纸。「停止」固定在左栏底部。
- 中栏工序头显示当前工序状态、上一/下一工序和「运行 Pn」。项目主代理的工序头显示通过进度、「决策台账」和「检查报告」。
- 选择项目主代理或某道工序，打开「技能与插件 → 能力管理」。技能页统一列出内置指令、自建指令、文件扩展和技能包，支持搜索、预览、自测、风险提示、调用记录与反馈、版本激活/对比/回退/卸载、失效版本迁移、选择性导入和删除自建指令；每个代理最多勾选四项，保存时可复制到其他代理。
- 「能力管理 → 插件」按当前代理列出内置工具，按只读、写入、检查、流程分组并显示说明；取消勾选后保存即可停用。后台分析仍受只读限制，此处不加载外部可执行插件。
- 「能力管理 → 预设」保存当前代理的能力组合，可应用到其他代理或设为新项目的全局默认值；「记录」页汇总调用、反馈和标记版本，并显示项目级与全局管理变更记录。
- 「代理」弹层设置代理模型、职责、记忆和会话分段。
- 左栏「＋ 新建工序」可选模板，表单显示模板默认技能与停用插件。所有工序可从工序头「⋯」菜单或右键编辑名称、模板与位置；自定义工序可删除，内置工序确认后可停用，并在「工作区设置 → 回收站」恢复。内置工序内部键保留且不复用，编号随当前工序序列重排；有输出或检查记录的工序只能归档，不能彻底删除。
- 右栏页签为「文件」「证据」「动态」。「动态」合并后台任务、共享需求与变更和最近运行记录，可按类别筛选。
- 右栏「设计工具」打开工程工具窗口，按设计（设计流程、参考检索、工程索引）、记录（时间线）和诊断（断点检查、环境体检、离线评测）分组。「动态 → 运行记录 → 完整时间线」和「工作区设置 → 诊断」直接打开对应页。
- 工程视图停靠时，BOM、电路拓扑、对比与复用和 PCB 布局布线以面板覆盖对话栏，工程视图仍可操作，Esc 关闭。工程视图未停靠时改为弹窗。
- 检查结果标记包含状态和来源，例如「离线几何计算」「离线联合检查」「立创原生复验」「立创原生 DRC」「副本回读」。副本回读或单项通过不代表整板验收。
- Ctrl+K 或顶部「命令」打开命令面板，可搜索运行工序、跳转工序或项目、打开分析和设计工具等操作。下拉菜单支持 Esc 和方向键。

## 本地数据位置

用户配置目录默认是 `~/.reda`，可用 `REDA_CONFIG_HOME` 更改。项目根目录由 `REDA_PROJECTS` 指定，默认使用仓库下的 `projects/`。下表中的路径按所在目录分别列出。

| 所在目录 | 相对路径 | 内容 |
|---|---|---|
| 用户配置 | `providers.json`、`project-model-scheme.json`、`model-health.sqlite3` | 模型配置与环境变量名或 Windows 当前用户加密的密钥、新建项目的模型方案、端点冷却与恢复记录。请勿分享配置文件。 |
| 用户配置 | `security.sqlite3` | 策略、审批指纹、停止状态和审计记录。 |
| 用户配置 | `skills.json`、`skills/*.json` | 界面新建的短指令和用户手动放入的旧版 JSON 技能。 |
| 用户配置 | `skill-engine.sqlite3` | 外部技能快照、激活版本、切换历史、管理变更审计、读取与计算记录、人工反馈。内置硬件技能随源码提供。 |
| 用户配置 | `skill-defaults.json`、`capability-presets.json` | 新项目默认技能与插件开关、可复用的能力组合预设。 |
| 用户配置 | `agent.sqlite3` | 按项目、代理和任务隔离的虚拟草稿、工具证据和分析计划。 |
| 用户配置 | `references/<项目摘要>/` | `index.sqlite3` 保存参考索引和模块记录，目录中另有参考文件快照。 |
| 用户配置 | `canvas/<项目摘要>/` | 立创查看会话的归属和版本记录。 |
| 用户配置 | `lessons.sqlite3`、`observations.sqlite3` | 前者保存跨项目工序经验，后者登记 H-08 按项目隔离的交付观察。 |
| 用户配置 | `skill-defaults.json`、`capability-presets.json`、`capability-templates.json` | 按工序模板保存默认技能与插件、能力预设和用户自定义工序模板。 |
| 项目 | `engineering/`、`refs/`、`parts/catalog.json` | 导入工程和副本、F-06 参考交接材料、项目自备的器件与报价资料。 |
| 项目内 `.pipeline/` | `P*.json`、`catalog.sqlite3`、`archived.json` | 工序状态、自定义工序与内置工序位置/停用覆盖、项目回收站标记。 |
| 项目内 `.pipeline/` | `stage-audit.jsonl` | 工序新建、编辑、移动、停用、恢复与彻底删除记录。 |
| 项目内 `.pipeline/` | `extensions.json`、`library-audit.jsonl` | 按代理保存已选技能及停用工具，技能包选择绑定根技能和全部依赖的摘要；管理操作记录追加到审计日志。 |
| 项目内 `.pipeline/` | `conversations.sqlite3`、`shared.sqlite3`、`ledger.jsonl` | 对话、代理、后台任务与记忆，共享记录和变更，以及决定台账。 |
| 项目内 `.pipeline/` | `operations.db`、`checkpoints.json`、`boards/` | 运行时间线和模型用量、专业检查的复用条件、板级索引缓存。 |
| 项目内 `.pipeline/` | `edit-journal.sqlite3`、`version-policy.sqlite3`、`versions.git` | 副本写入和待对账记录、版本策略、本地 Git 快照。 |

备份项目时保留隐藏的 `.pipeline/`。只复制项目目录不会带走本机已安装的外部技能、审批或代理草稿。参考索引和部分调用记录按项目路径区分，换路径后要重新核对来源与可用版本。

## 仓库与发布

| 文件 | 用途 |
|---|---|
| `.gitignore` | 排除本地工程、运行数据、配置与构建缓存。 |
| `LICENSE` | 项目 MIT 授权条款。 |
| `README.md` | 用户入口、运行依赖和离线案例。 |
| `requirements-datasheet.txt` | 本地 PDF 文本与表格提取的可选依赖 pdfplumber。 |
| `requirements-pcb.txt` | PCB 几何计算的可选依赖 Shapely。 |
| `scripts/PortableLauncher.cs` | 按内置包哈希释放运行时并启动桌面程序。 |
| `scripts/RedaPCB.FCMacro` | 在 FreeCAD 中按交换文件建板，或导出当前 Reda 文档的机械调整。 |
| `scripts/build-icon.py` | 用带 librsvg 的 ffmpeg 渲染图标 SVG，再用 Pillow 打包多尺寸 `icon.ico`。找不到 ffmpeg 时设置 `REDA_FFMPEG`。 |
| `scripts/build-portable.py` | 校验嵌入式 Python，收集源码、工序模板、内置技能 Markdown 与计算附件、样例和桌面程序。 |
| `scripts/m0-recycle-test.ps1` | 连续启动并关闭窗口，验证引擎就绪和子进程退出。 |
| `shell/.gitignore` | 忽略 Rust 构建和生成目录。 |
| `shell/Cargo.lock` | 锁定 Rust 依赖的具体版本。 |
| `shell/Cargo.toml` | 声明 Rust 包、依赖和构建特性。 |
| `shell/build.rs` | 调用 Tauri 构建辅助程序。 |
| `shell/icons/icon-small.svg` | 16–24 px 用的简化图标：走线加粗、焊盘实心、无钻孔。 |
| `shell/icons/icon.ico` | Windows 程序图标，含 16–256 px 共 9 个尺寸，由 `scripts/build-icon.py` 生成，勿手改。 |
| `shell/src/main.rs` | 窗口启动、Python 子进程调用、流式消息通道。 |
| `shell/tauri.conf.json` | 应用标识、窗口尺寸（默认 1280×800，最小 960×600）与前端资源路径。 |

## 界面

脚本按 `index.html` 中的顺序加载，后加载的文件可调用先加载文件的全局函数。样式中 `tokens.css` 最先加载，`layout.css` 和 `ark.css` 最后加载。

| 文件 | 用途 |
|---|---|
| `ui/index.html` | 三栏页面骨架、工程视图、模型与管理弹窗、样式和脚本加载顺序。 |
| `ui/app.js` | 工作台启动、项目树与工序切换、证据与动态页、菜单及快捷键。 |
| `ui/state.js` | 按项目与稳定工序键保存草稿和当前请求，过滤过期消息，发布设计进度事件。 |
| `ui/providers.js` | 编辑模型、接口参数和工序分配方案，展示健康状态。 |
| `ui/chat.js` | 处理代理选择、记忆、历史会话、流式问答和视图引用。 |
| `ui/tool-progress.js` | 渲染工具实时进度、重试状态、耗时与历史回执。 |
| `ui/timeline.js` | 展示项目及工序时间线、用量汇总和待核对的工程副本。 |
| `ui/drawing-surface.js` | 处理画布图像、缩放与选取、分栏拖动和最大化。 |
| `ui/boardview.js` | 渲染板级几何，联动物料、差异与制造预检定位。 |
| `ui/boardview.css` | 板图、交互式装配表与制造预检结果的样式。 |
| `ui/versions.js` | 版本保留方式、历史预览、差异与恢复。 |
| `ui/library.js` | 能力管理弹窗（技能、插件、预设、记录页签）、停靠分析面板、技能选择与版本操作、预览自测、反馈、插件开关、默认值与预设、删除确认与回收站。 |
| `ui/security.js` | 安全中心的审批、策略和记录，全局停止及 Ctrl+Alt+Esc。 |
| `ui/operations.js` | 组织设计流程、逆变器波形和工况、参考检索、工程索引、时间线、断点检查、环境体检与离线评测。 |
| `ui/canvas.js` | 组织工程文档导航、选中项和联动会话，核对画布同步版本。 |
| `ui/workbench.js` | 多项目标签、全部项目、全部任务、模型分配与费用，器件引用、回答中的位号回链和查询跟随。 |
| `ui/inspector.js` | BOM 与替代料核对、交互式装配图入口、电路拓扑、工程对比、模块匹配与组合、立创查看会话管理。 |
| `ui/pcb.js` | PCB 布局布线工作台：重算、版本比较与差异图、交互式装配图、联合检查、原生 DRC 与 DFM 预检、原理图重排和 FreeCAD 导出，结果带来源标记。 |
| `ui/palette.js` | Ctrl+K 命令面板，按当前项目、工序和工程视图状态生成命令。 |
| `ui/tokens.css` | 强调色、状态色和圆角变量，状态标记样式。各主题只覆盖这些变量。 |
| `ui/style.css` | 基础布局、表单、工序状态与模型卡片。 |
| `ui/glass.css` | 默认玻璃主题、三栏尺寸和响应式样式。 |
| `ui/library.css` | 工作区设置、菜单、管理窗口、技能正文与附件预览、工程工具窗口样式。 |
| `ui/pixel.css` | 像素主题的控件、纹理和色彩覆盖。 |
| `ui/canvas.css` | 工程视图停靠、分隔条、最大化和窄屏布局。 |
| `ui/workbench.css` | 项目标签栏、全部项目与任务窗口、分析窗口和 PCB 工作台分组按钮。 |
| `ui/layout.css` | 工序头、新建项目折叠、动态页、工具分组、分析面板和命令面板。 |
| `ui/icon.svg` | Reda 图标：字母 R 画成一条 45° 倒角走线，连接两个金色通孔焊盘，底色为应用青绿。用于 32 px 以上尺寸、左栏标志和页面图标。 |
| `ui/icon-ark.svg` | 方舟风格主题的图标变体：信号黄底、黑色走线与焊盘。 |
| `ui/ark.css` | 方舟风格主题，使用黄底黑字、直角分隔线、方括号工序编号和点阵标记。最后加载。 |

## 引擎与工程

| 文件 | 用途 |
|---|---|
| `reda/checks/drc.py` | 验证 PCB DRC 状态、计数和违规明细一致性。 |
| `reda/checks/study.py` | 数值工况扫描、硬约束筛选和多方案加权排序。 |
| `reda/checks/engineering.py` | 供电、功耗、封装、布局和制造包五个检查器。 |
| `reda/checks/netlist.py` | 逐引脚对照导出网表与设计意图。 |
| `reda/core/arguments.py` | 工具参数的基础类型、必填项、未知字段与参考检索参数校验。 |
| `reda/core/capabilities.py` | 保留旧的能力目录导入路径，实际汇总由 application 层完成。 |
| `reda/application/capabilities.py` | 从主代理、工序、硬件工具和 H-05 技能声明汇总只读能力目录。 |
| `reda/core/contracts/__init__.py` | 定义项目、代理、执行上下文和工具、证据、变更与复验的数据契约。 |
| `reda/core/contracts/operations.py` | 维护工具字段、工作流和硬件操作权限，供注册和安全分级共同读取。 |
| `reda/core/config.py` | 按当前配置根目录定位模型与全局数据。 |
| `reda/core/preferences.py` | 按工程和代理读取技能与插件开关。 |
| `reda/core/database.py` | 统一 SQLite 连接、只读模式、超时、提交、回滚和关闭。 |
| `reda/core/http.py` | 禁止带凭据或受限内容的请求自动重定向。 |
| `reda/core/text.py` | 为技能匹配和历史检索切分中文词组与英文标识。 |
| `reda/core/pagination.py` | 按字符偏移和 JSON 编码长度生成限长摘录。 |
| `reda/core/expression.py` | 在节点数和长度限制内解释数值表达式，拒绝任意代码。 |
| `reda/core/paths.py` | 限制工程相对路径、隐私文件、扩展名和链接。 |
| `reda/core/digest.py` | 计算原始字节、结构化数据、计划与审批策略的 SHA-256，保留各自的序列化规则。 |
| `reda/core/jsonio.py` | 严格读取 JSON、拒绝重复键并原子写回。 |
| `reda/core/locks.py` | 跨进程工程写锁和任务存活锁。 |
| `reda/core/security.py` | 识别动作等级，检查项目路径、代理权限和审批指纹，处理撤权、停止与审计。 |
| `reda/engine/__main__.py` | `python -m reda.engine` 命令行入口。 |
| `reda/engine/dashboard.py` | 校验项目范围和操作权限，分派桌面请求，区分技能预览、反馈查询与设置写入。 |
| `reda/engine/files.py` | 文件栏目录跳转、预览及内部目录过滤。 |
| `reda/engine/operations.py` | 记录工具调用与模型用量，提供时间线、环境诊断、项目索引、离线评测和断点复查。 |
| `reda/engine/recycle.py` | 标记删除项目、自定义工序与内置工序停用，列出回收站和原位恢复。 |
| `reda/pipeline/templates.py` | 内置与用户工序模板：规则、默认技能、默认停用插件和技能匹配标签。 |
| `reda/engine/schematic_eval.py` | 在内存中构造原理图变体，检查结构错误能否被识别。 |
| `reda/engine/versions.py` | 独立 Git 库、保存、比较和恢复到新目录。 |
| `reda/ops/board_diff.py` | 比较器件增删、位置和引脚网络。 |
| `reda/ops/driver.py` | 官方 CLI 调用、超时、工程副本和失败恢复。 |
| `reda/ops/move.js` | 在 EDA 编辑器中定位唯一位号并保存坐标修改。 |
| `reda/ops/parse_eprj3.py` | 解析文件夹工程的 PCB 器件、坐标和焊盘网络。 |
| `reda/simulation/runner.py` | 受控 ngspice 批处理运行器：隔离目录、超时、日志与输出收集。 |
| `reda/simulation/whitelist.py` | 仿真网表与模型白名单校验，拒绝控制块、外部引用和脚本词。 |
| `reda/simulation/analyses.py` | 仿真工况规范化、测量语句、受控控制块与结果解析。 |
| `reda/simulation/circuit.py` | 从结构化电路或 `design.json` 生成仿真网表并解析模型。 |
| `reda/simulation/models.py` | 仿真模型库：导入校验、摘要绑定、项目覆盖与删除。 |
| `reda/simulation/report.py` | 仿真计划、执行、结果目录、证据绑定与失效检查。 |
| `tests/test_simulation_backend.py` | 通用仿真后端 S-01–S-08：白名单、工况、模型库、结果失效与工具接入。 |
| `reda/simulation/__init__.py` | 调用本机 ngspice 批处理仿真 555 定时周期及容差角点。只用固定网表模板和经检查的器件模型，结果是模型值而非实测值。 |

## 电路分析与手册

| 文件 | 用途 |
|---|---|
| `reda/checks/schematic.py` | 读取立创原理图页，检查符号、单元、导线、标签与引脚的几何关系。 |
| `reda/checks/topology.py` | 从板级记录或网表建立逻辑连接图，识别支路、极性和供电关系。铜箔连通性另查 PCB 审计。 |
| `reda/checks/electrical.py` | 解析无源器件参数和单位，估算分压、RC、定时与负载，按器件工作范围检查供电。 |
| `reda/checks/datasheet.py` | 从本地 PDF 提取约束候选，保留页码和依据，校验人工确认后供电气检查使用。 |
| `reda/checks/ocr.ps1` | 调用 Windows OCR 识别指定页面图像，供扫描版手册提取使用。 |

## 工程副本与画布联动

| 文件 | 用途 |
|---|---|
| `reda/ops/workspace.py` | 限定可导入的 EDA 文件，管理工程快照、只读索引、查看副本与坐标修改。 |
| `reda/ops/evidence.py` | 关联板级实例、器件库属性和原理图页证据，保留缺失与冲突信息。 |
| `reda/ops/edit_journal.py` | 登记候选写入意图与发布状态，阻止未完成对账时重复修改。 |
| `reda/ops/canvas.py` | 从指定板和关联页面生成只读绘图数据，分派工程视图操作。 |
| `reda/ops/canvas_bridge.py` | 管理 Reda 创建的立创查看会话和临时副本，核对文档版本及会话归属后同步或关闭。 |
| `reda/ops/canvas_bridge.js` | 在立创编辑器内选择文档与图元，读取选区、渲染图像和原理图整页。 |
| `reda/ops/workbench.py` | 校验对话中的工程引用，支持多项目对照、器件查询与复用计划。 |

## 代理与工序

| 文件 | 用途 |
|---|---|
| `reda/model/adapters.py` | 在 Chat、Responses 和 Messages 协议间转换消息、工具声明和回执，按窗口裁剪上下文。 |
| `reda/model/agent_tasks.py` | 校验并执行有依赖的分析步骤，保存断点与证据，按原始回执生成工作流文件。 |
| `reda/model/agent_tools.py` | 登记主代理工具，转发工作流、硬件服务、技能调用、检索和草稿操作。 |
| `reda/model/agent_workspace.py` | 限定工程文本读取范围，管理代理草稿版本和回退，解释数值表达式。 |
| `reda/model/conversations.py` | 选择代理与模型，组装记忆和技能推荐，区分用户手动调用与派工消息，保存对话和用量。 |
| `reda/model/health.py` | 跨进程记录模型端点的失败冷却、试探请求和恢复状态。 |
| `reda/model/jobs.py` | 后台只读任务排队、计划派工、并行分析、结果查询、取消、重试与恢复。 |
| `reda/model/batches.py` | 只读派工批次去重、缺项补派和执行前输入版本核对。 |
| `reda/model/library.py` | 统一旧版指令、技能包和 H-05 推荐条目，提供工具元数据与分组、按代理选择与禁用、多代理复制、全局默认值、能力预设、管理审计、版本生命周期、差异、自测与反馈汇总。 |
| `reda/model/native.py` | 生成原生函数声明，校验调用 ID、工具名、参数与只读批次。 |
| `reda/model/orchestrator.py` | 驱动推理循环，控制可用工具、调用去重和最终回复。 |
| `reda/model/dispatch.py` | 检查工序与工具范围，分派调用，在额度内并发读取和重试。 |
| `reda/model/budget.py` | 累计当前轮次的调用次数、Token 数和估算费用，识别缺失用量。 |
| `reda/model/receipts.py` | 整理工具回执、压缩较早批次，在快照变化时标记失效。 |
| `reda/model/contract_errors.py` | 定义可用于停止和重试判定的本地失败类型及恢复提示。 |
| `reda/model/profiles.py` | 管理模型配置、默认与备用路由及稳定的代理绑定；旧绑定按原名解析，删除后同名重建不接管旧项目。 |
| `reda/model/local_key.py` | Windows 当前用户 DPAPI 加解密，绑定 API 基址；不可用时不回退到明文存储。 |
| `reda/model/routing.py` | 在数据范围、工具协议和价格匹配时进行一次备用路由。 |
| `reda/model/transport.py` | 构造请求，核对授权与模型冷却，解析文本、流式及原生工具响应。 |
| `reda/model/thread_store.py` | 初始化会话与任务表，并在同一事务交付后台任务回执。 |
| `reda/model/job_inputs.py` | 绑定后台任务独享的输入副本，拒绝其他项目或工序读取。 |
| `reda/model/pages.py` | 为工程输入和板级查询生成有大小限制的证据页，续读凭据仅在本轮有效。 |
| `reda/model/providers.py` | 保留原模型调用入口，连接配置、路由、传输和健康探测。 |
| `reda/model/recall.py` | 相关性检索、长上下文预算和历史分页。 |
| `reda/model/schemes.py` | 保存模型方案，创建项目时应用各工序模型。 |
| `reda/model/segments.py` | 对话分段、检查点、交接与跨段派单。 |
| `reda/model/stage_tools.py` | 按工序登记并分派检查、技能读取与计算、参考检索和工程查询。 |
| `reda/model/streaming.py` | 解码流式响应及输入、缓存 token 统计。 |
| `reda/model/tool_errors.py` | 将本地异常分类为参数、审批、快照、暂时性读取或待对账错误，给出处理提示。 |
| `reda/model/tool_progress.py` | 向桌面发送当前工序的工具开始、重试与完成事件。 |
| `reda/model/tool_registry.py` | 统一文本和原生工具的参数、代理范围、只读批次、外发范围及权限过滤。 |
| `reda/pipeline/catalog.py` | 固定存储键与可变显示编号、插入及归档顺序。 |
| `reda/pipeline/dashboard.py` | 旧版桌面命令兼容入口。 |
| `reda/pipeline/lessons.py` | 从已闭环变更保存和检索跨项目经验。 |
| `reda/pipeline/progress.py` | 按当前工序目录复核工程证据、签认、前置阻断与审查缺项。 |
| `reda/pipeline/rules.py` | 解释验收规则、复核人工签认和哈希。 |
| `reda/pipeline/shared.py` | 共享记录、版本引用、变更申请和影响传播。 |
| `reda/pipeline/stages.py` | 初始化工序、检查前置、更新状态与中断恢复。 |

## 技能引擎 N-01–N-10

`reda/skill_engine/` 管理方法、资料和数值公式。`reda/skills/` 负责 H-05 工程副本操作。启用技能包不会授予工程修改权限。导入与版本切换通过用户命令行完成，桌面按代理勾选。若标为仅手动，请在当前对话开头输入 `/技能短名` 和空格。组合中任一依赖仅手动时，按根技能名触发。

| 文件 | 用途 |
|---|---|
| `reda/skill_engine/__init__.py` | 声明版本化技能包，独立于 H-05 工程操作执行器。 |
| `reda/skill_engine/__main__.py` | 用户命令行入口，支持扫描、导入、查看、激活、停用、回退、卸载、差异、自测、更新检查、审计、公式计算和反馈汇总导出。 |
| `reda/skill_engine/packages.py` | 管理激活、停用、按历史回退、依赖安全卸载、版本差异、风险审阅、数值自测、更新检查和变更审计。 |
| `reda/skill_engine/numeric.py` | 解释受限 `.calc` 数值脚本，供运行时和自测共用。 |
| `reda/skill_engine/manifest.py` | 解析 SKILL.md 受限元数据并计算技能版本摘要。 |
| `reda/skill_engine/scanner.py` | 扫描技能目录并逐项报告错误，限制深度和大小，记录许可证与附件摘要并隔离脚本。 |
| `reda/skill_engine/dependencies.py` | 按依赖顺序解析技能，检测循环、缺包及超限。 |
| `reda/skill_engine/storage.py` | 安装不可变快照，读取活动目录和任意历史摘要，记录管理审计。 |
| `reda/skill_engine/instructions.py` | 读取内置短指令、自建指令和按内容固定的本地扩展。 |
| `reda/skill_engine/runtime.py` | 按词项、关键词和同义词推荐并说明原因，结合反馈权重，校验选择、手动触发和依赖版本，分页返回资料或执行受限计算。 |
| `reda/skill_engine/metrics.py` | 按项目、代理和组合版本汇总调用与评价，标记问题版本，支持导出、CSV 与清理旧记录。 |

## 内置硬件技能与附件

16 个技能包共享 `skill_read` 按需读取机制。`hw-factory` 声明的调用链为 `hw-clarify` → `hw-spec` → `hw-plan` → `hw-acceptance` → `hw-factory`。`skill_run` 只解释已登记的 `scripts/*.calc` 数值脚本。

| 文件 | 用途 |
|---|---|
| `reda/skill_engine/hardware/hw-clarify/SKILL.md` | 按安全影响和方案分歧确定追问顺序，区分已知、推导、建议与未知项。 |
| `reda/skill_engine/hardware/hw-spec/SKILL.md` | 把确认后的需求整理为带工况、单位、出处和验收编号的规格表。 |
| `reda/skill_engine/hardware/hw-plan/SKILL.md` | 把规格拆为有依赖、负责人、证据和回退点的工序任务。 |
| `reda/skill_engine/hardware/hw-research/SKILL.md` | 研究手册与参考设计，按来源、许可、测试条件和适用性筛选。 |
| `reda/skill_engine/hardware/hw-topology/SKILL.md` | 从统一硬件模型和引脚证据还原端口、供电与信号路径。 |
| `reda/skill_engine/hardware/hw-power/SKILL.md` | 定义功率边界并比较分项损耗和剩余裕量。 |
| `reda/skill_engine/hardware/hw-power/scripts/loss.calc` | 校验输出功率 watts 和小数形式的效率 eta，按 watts / eta − watts 计算损耗上限。 |
| `reda/skill_engine/hardware/hw-prototype/SKILL.md` | 设计正常工况和反例，记录仿真模型、激励和实测缺口。 |
| `reda/skill_engine/hardware/hw-acceptance/SKILL.md` | 先验证检查器能否识别越界反例，再复验候选。 |
| `reda/skill_engine/hardware/hw-acceptance/references/matrix.md` | 验收矩阵示例，覆盖恰好达标、略低于下限和输入证据缺失。 |
| `reda/skill_engine/hardware/hw-implement/SKILL.md` | 根据已审查的差异计划预览、授权、修改副本并回读比对。 |
| `reda/skill_engine/hardware/hw-review/SKILL.md` | 独立推导边界，检查设计依据、遗漏、阻断项与复验条件。 |
| `reda/skill_engine/hardware/hw-diagnose/SKILL.md` | 从故障现象列出竞争假设，设计可区分根因的检查。 |
| `reda/skill_engine/hardware/hw-repair/SKILL.md` | 限制修复轮次、时间和费用，遇到错误重复或指标退化时停止。 |
| `reda/skill_engine/hardware/hw-delivery/SKILL.md` | 核对候选、制造文件、BOM、首件记录和交付范围。 |
| `reda/skill_engine/hardware/hw-handoff/SKILL.md` | 整理跨模型和工序交接需要的路径、版本、证据与复验责任。 |
| `reda/skill_engine/hardware/hw-retro/SKILL.md` | 将实测纠正和失败案例整理为带适用边界的经验草案。 |
| `reda/skill_engine/hardware/hw-factory/SKILL.md` | 组合澄清、规格、规划和验收技能，协调检索、审查、修改、复验与交付。 |

## 项目工作流 H-01–H-08

| 文件 | 用途 |
|---|---|
| `reda/application/__init__.py` | 按项目统一调度需求规划、修改建议、派工、复验、交付和经验检索，沿用各执行器的权限检查。 |
| `reda/application/__main__.py` | 解析项目路径、操作名和 JSON 参数，运行本地工作流并输出结构化结果。 |
| `reda/requirements/__init__.py` | H-01 从原话提取需求、来源、待确认项和冲突，生成参考检索条件。 |
| `reda/requirements/spec.py` | 将需求草稿渲染为现有规格读取器能识别的 Markdown，保留未签认状态。 |
| `reda/requirements/__main__.py` | 从命令行读取需求原文，输出或保存需求草稿。 |
| `reda/acceptance/__init__.py` | H-02 将需求编为带来源的验收判据，对照观测值检查阈值和证据缺口。 |
| `reda/acceptance/__main__.py` | 读取需求 JSON，输出验收标准和待核实问题。 |
| `reda/planning/__init__.py` | H-03 将验收编号映射到任务，检查依赖、阻断条件和可派工状态。 |
| `reda/planning/__main__.py` | 读取需求与验收文件，生成任务计划及可读摘要。 |
| `reda/review/__init__.py` | H-04 独立核对需求、验收、任务、参考材料及拟议变更，列出阻断项。 |
| `reda/review/handoff.py` | 只读解析 F-06 已发布的交接材料，核对来源、文件摘要与选择记录。 |
| `reda/review/__main__.py` | 从命令行汇合 H-01–H-03 文件与参考目录，生成审查报告。 |
| `reda/skills/__init__.py` | H-05 核对 H-04 审查结果和预览指纹，消费单次授权，在副本执行工程操作。 |
| `reda/skills/registry.py` | 定义修改原理图、同步 PCB、调值、换料、布局、布线六种操作及对应工序的参数约束。 |
| `reda/skills/__main__.py` | H-05 命令行入口，预览或按授权请求执行硬件操作。 |
| `reda/verification/__init__.py` | H-06 对照当前审查材料、基线与候选文件，独立核验 H-05 回执及预期差异。 |
| `reda/verification/repair.py` | 为网表漏同步生成从原始快照重新执行的修复建议，保留失败候选。 |
| `reda/verification/__main__.py` | 复查已保存的操作回执，可导出需要重新审批的 H-05 建议。 |
| `reda/delivery/__init__.py` | H-07 汇总复验、DRC、制造与样品证据，生成、导出并回查本地交付草案。 |
| `reda/delivery/render.py` | 将交付结果渲染为设计摘要和测试计划。 |
| `reda/delivery/__main__.py` | 创建交付目录或复查已有交付，命令成功不表示准予制造。 |
| `reda/learning/__init__.py` | H-08 登记本项目的交付观察，按证据重算经验条目并检索。 |
| `reda/learning/__main__.py` | 预览、登记或查询本项目的经验来源。 |

## 参考设计检索 F-01–F-08

| 文件 | 用途 |
|---|---|
| `reda/references/__init__.py` | 声明参考设计检索、评价与交接包。 |
| `reda/references/catalog.py` | 发现本地候选，按项目建立来源索引和固定版本的证据快照。 |
| `reda/references/sources.py` | 读取公开 GitHub 文件树和 TI 资料，限制下载目标、大小和重定向。 |
| `reda/references/content.py` | 按版本提取设计内容特征并计算相似度，供检索排序使用。 |
| `reda/references/analysis.py` | 评估适用性和工程证据，区分硬冲突与未知项，给候选评分排序。 |
| `reda/references/handoff.py` | 对照规格找出差异和可复用部分，生成待复核的参考选择材料。 |
| `reda/references/changes.py` | 将 F-06 交接材料编为 H-04 可读取的拟议变更清单。 |
| `reda/references/service.py` | 为桌面、命令行和工序代理提供检索、检查、快照、分析、比较及选择入口。 |
| `reda/references/research.py` | 使用公开关键词查询 Crossref 或 Brave，返回资料线索，不自动访问结果链接。 |

## 统一硬件模型与模块组合

| 文件 | 用途 |
|---|---|
| `reda/hardware_ir/__init__.py` | 读取同一版本的原理图、PCB、网表与约束，汇合基线、冲突和差异，支持请求内复用。 |
| `reda/hardware_ir/__main__.py` | 从命令行指定项目、来源和操作，调用硬件模型服务。 |
| `reda/hardware_ir/service.py` | 注册硬件操作、权限等级和参数入口，对接工程分析、候选编辑与复验。 |
| `reda/hardware_ir/system.py` | 把声明的模块、电源域和信号端口关联到工程引脚，复核电压及变更影响。 |
| `reda/hardware_ir/modules.py` | 检测、提取、保存和查询版本化模块，核对端口并组合逻辑连接。 |
| `reda/hardware_ir/matching.py` | 解析模块来源，按接口方向和约束枚举可匹配的组合。 |
| `reda/hardware_ir/netlist.py` | 生成逻辑候选网表，回查原模块的实例和逐引脚网络分配。 |
| `reda/hardware_ir/parts.py` | 检查项目提供的报价、供货时间和替代料兼容性，保留原 BOM。 |
| `reda/hardware_ir/parameters.py` | 核对参数化阻容模块的许可与验证记录，按公式生成副本并回读。 |
| `reda/hardware_ir/synthesis.py` | 在计算预算内比较组合与修正方案，重新验证后发布逻辑候选。 |
| `reda/hardware_ir/sheets.py` | 依据嵌入的引脚定义重排已有符号和连线，生成原理图预览或副本。 |
| `reda/hardware_ir/edit.py` | 对单板立创工程副本执行确定性变更、回读和恢复。 |
| `reda/hardware_ir/document.py` | 编辑原生文档记录，保留未变行、删除标记和库数据。 |
| `reda/hardware_ir/facts.py` | 统一硬件证据摘要、基线状态、版本差异和快照复验。 |
| `reda/hardware_ir/layout.py` | 读取符号引脚，按位号优先级排版并生成原理图连线。 |

## PCB 布局布线与机械协同

| 文件 | 用途 |
|---|---|
| `reda/pcb/__init__.py` | PCB 操作入口，按需加载几何计算依赖。 |
| `reda/pcb/geometry.py` | 从立创记录解析板框、铺铜、焊盘、过孔、走线和障碍物，内部长度使用 mil。 |
| `reda/pcb/rules.py` | 校验网络分类、叠层和设计规则，估算阻抗，区分名称提示和已确认约束。 |
| `reda/pcb/router.py` | 评估布局线长，搜索避障路径、换层、差分走线和长度调整方案。 |
| `reda/pcb/electrical.py` | 带来源的隔离区、回路周长和采样网络长度约束，供布局与独立复核使用。 |
| `reda/pcb/audit.py` | 独立重建铜箔连通关系，检查断网、间距和布线质量。 |
| `reda/pcb/service.py` | 组织候选生成、排序与比较，将发布限定到已预览的工程版本；按同一快照提供装配图与 DFM 预检。 |
| `reda/pcb/joint.py` | 重新读取目标版本，联合核对工程数据、PCB 和可用仿真证据。 |
| `reda/pcb/native.py` | 在独立立创会话内运行原生 DRC，保存 H-06 可读取的证据并清理会话。 |
| `reda/pcb/native.js` | 在编辑器内核对目标板及页面，调用原生检查并返回结果。 |
| `reda/pcb/mechanical.py` | 保留 FreeCAD 机械交换的原有调用入口。 |
| `reda/integrations/freecad.py` | 生成和校验与快照绑定的毫米制 FreeCAD 机械交换数据。 |
| `reda/integrations/lceda.py` | 核验立创会话对应的工程副本路径，回收已确认的编辑和检查会话。 |
| `reda/integrations/git.py` | 绑定项目私有 Git 版本库，隔离环境变量与索引并限制执行时间。 |
| `reda/integrations/ngspice.py` | 定位 ngspice，运行固定的定时器和逆变器滤波仿真模板。 |
| `reda/pcb/dfm.py` | 依照工艺配置对已解析的铜箔、孔和板边等几何做制造预检。 |
| `reda/pcb/diff.py` | 结构化比较 PCB 版本，标注器件和几何差异。 |
| `reda/pcb/ibom.py` | 将物料、器件位置和焊盘几何关联为交互式装配视图。 |

## 单相逆变器 M-01–M-10

| 文件 | 用途 |
|---|---|
| `reda/inverter/__init__.py` | 汇总逆变器设计输入、检查结果和实测缺口，提供工程分析入口。 |
| `reda/inverter/bridge.py` | 根据已知开关引脚推断桥臂，另行核对实际布局与铜箔证据。 |
| `reda/inverter/loss.py` | 核算额定损耗预算，估算功率级与辅助电源损耗并比较方案。 |
| `reda/inverter/control.py` | 生成单极性 SPWM 开关区间，模拟数字 PI 电压环，扫描工况并分析频谱。 |
| `reda/inverter/spice.py` | 生成独立 LC 求解用的网表，交叉核对内部桥压波形的滤波结果。 |
| `reda/inverter/firmware.py` | 生成便携的控制参考代码，定时器配置和硬件保护仍由目标平台实现。 |
| `reda/inverter/measure.py` | 根据实测有功功率和真有效值记录独立复核效率与负载调整率。 |

## 工序模板

文件名使用稳定存储键。界面 P0 是项目主代理，下列显示编号指初始顺序，插入后会顺延。

| 文件 | 用途 |
|---|---|
| `steps/P0.json` | P1 需求规格与签认。 |
| `steps/P1.json` | P2 参考资料与对标复核。 |
| `steps/P2.json` | P3 架构选型复核。 |
| `steps/P3.json` | P4 电源树复核。 |
| `steps/P4.json` | P5 原理图网表与意图比对。 |
| `steps/P5.json` | P6 器件清单与封装签认。 |
| `steps/P6.json` | P7 布局复核和去耦距离上限。 |
| `steps/P7.json` | P8 布线结果复核。 |
| `steps/P8.json` | P9 PCB 设计规则检查。 |
| `steps/P9.json` | P10 可制造性签认。 |
| `steps/P10.json` | P11 制造文件清单复核。 |
| `steps/P11.json` | P12 首件测试记录签认。 |
| `steps/P12.json` | P13 复盘报告签认。 |

## 评测脚本与基线

在仓库根目录运行 `python -B scripts/isolated_regression.py test_skill_engine test_library` 可检查技能引擎及旧版兼容性。`python -B -m scripts.agent_eval --skills` 离线核对推荐和工具回执。真实模型评测需另行配置模型。

| 文件 | 用途 |
|---|---|
| `scripts/agent_eval.py` | K-12 代理用例和 N-09 技能评测。默认离线核对工具回执，`--skills` 选择技能组，`--live` 显式使用配置的模型。 |
| `scripts/benchmark.py` | 在合成工程执行查询、换料、影响传播、副本和恢复用例，逐项对比工程基线。 |
| `scripts/tool_benchmark.py` | 评测工具选择、参数、并发、版本、恢复、分页、上下文和权限，检测评测期间的代码变化。 |
| `scripts/tool_scenarios.py` | 构造隔离项目和模拟模型提议，调用实际注册表、分派器与证据读取器。 |
| `scripts/profile_workflow.py` | 在合成工程上采集 H-06、H-07、H-08 的耗时与关键调用次数。 |
| `scripts/test-native-canvas.ps1` | 启用立创原生画布测试，对照运行前后的样板窗口，可选桌面联测。 |
| `tests/benchmark-v1.json` | 工程基准的输入情景与逐项预期。 |
| `tests/baseline-v1.json` | 工程基准的历史结果、套件摘要和误放行记录。 |
| `tests/tool-cases-v1.json` | 工具基准的场景编号与预期行为。 |
| `tests/tool-baseline-v1.json` | 工具基准的逐例结果和运行指标。 |
| `tests/reference_cases.json` | 参考检索测试用的候选设计和查询集合。 |

## 回归测试

| 文件 | 验证对象 |
|---|---|
| `scripts/isolated_regression.py` | 在临时配置和项目目录运行指定测试、全量回归与基准，或构建调试版进行桌面回归。 |
| `scripts/check_architecture.py` | 静态检查顶层依赖环、直接双向依赖、分层约束和数据库访问入口。 |
| `scripts/q_replay.py` | 离线回放 BREATH-555 R3 和 INV48-CN R10 验证记录与反例。 |
| `scripts/test-ui-state.mjs` | 无需 WebView 即可验证多项目并发与迟到消息隔离。 |
| `scripts/test-workbench.mjs` | 在隔离的 WebView2 工作台验证技能预览与启停、项目切换、工程视图、设计工具、主题和模型交互。 |
| `tests/test_acceptance.py` | 需求到判据的覆盖、上下限、测量数据和来源追溯。 |
| `tests/test_adapters.py` | 协议转换、缓存用量、截断回复和回退处理。 |
| `tests/test_agent_eval.py` | 离线评分、模型缺失时的阻断，以及从修改建议到复验的证据交接。 |
| `tests/test_agent_extensions.py` | 联网审批、外部资料隔离、旧版 JSON 技能和并行派工。 |
| `tests/test_agent_routing.py` | 模型继承与代理切换后的对话归属。 |
| `tests/test_agent_runtime.py` | 主代理工程工具、草稿版本、数值计算限制、证据存储与权限。 |
| `tests/test_agent_tasks.py` | 计划续跑、失效断点、草稿修复回退和证据检索。 |
| `tests/test_application.py` | 应用层、桌面及工序代理的权限边界和跨阶段交接。 |
| `tests/test_background_process.py` | 子进程执行期间主对话追问与换段。 |
| `tests/test_benchmark.py` | 按具体案例识别回归，拒绝混用不同评测集。 |
| `tests/test_board_versions.py` | 模拟写入失败、误改网络和 Git 恢复。 |
| `tests/test_canvas.py` | 画布引用、双向选区、过期视图、查看副本和会话清理。 |
| `tests/test_contracts.py` | 摘要兼容性、能力目录、写入竞争及单次审批。 |
| `tests/test_conversations.py` | 记忆隔离、历史重放和跨进程续聊。 |
| `tests/test_datasheet.py` | 手册导入、表格单位、模糊候选、人工复核及约束传递。 |
| `tests/test_delivery.py` | 交付草案、证据有效期、实测记录、导出复查与防覆盖。 |
| `tests/test_design.py` | 联合复验、原理图重排、板框、禁布区与复杂布线。 |
| `tests/test_drc_cli.py` | DRC 正例、违规和损坏输入。 |
| `tests/test_e2_health.py` | D-02 模型端点冷却、限流等待、并发试探和恢复。 |
| `tests/test_e2_roundtrip.py` | D-02 本地模拟接口的真实 HTTP 序列化、工具调用配对、纠错与归档。 |
| `tests/test_e2_streaming.py` | D-02 Responses 和 Messages 流式分片、终止事件、异常与长度上限。 |
| `tests/test_e3_index.py` | D-03 器件库、图页、实例与引脚证据关联及冲突提示。 |
| `tests/test_electrical.py` | 参数单位、定时、分压、偏置和供电范围检查。 |
| `tests/test_engineering.py` | 五项专业检查的三态及跨工序拒绝。 |
| `tests/test_hardware_ir.py` | 同版解析复用、工程差异、编辑回执、未完成写入和恢复。 |
| `tests/test_inverter.py` | 桥臂识别、损耗、控制波形、仿真、测量判据与参考固件编译。 |
| `tests/test_jobs.py` | 后台取消、重试和只读边界。 |
| `tests/test_learning.py` | 项目隔离、经验去重、版本关联和复用前重验。 |
| `tests/test_library.py` | 旧版短指令的代理隔离、插件停用、项目和工序的回收恢复与记忆保留。 |
| `tests/test_native.py` | 工具声明、调用范围、批次校验、预算、重复调用与回执。 |
| `tests/test_netlist_cli.py` | 网表接错、漏脚、多脚与文件读取失败。 |
| `tests/test_operations.py` | 工具时间线、断点复查、输入变化和旧结果失效。 |
| `tests/test_pages.py` | 长证据分页、UTF-8 边界、多板选择和续读来源校验。 |
| `tests/test_pcb.py` | 几何、布局布线、差分与时序、机械交换、原生 DRC 和候选发布。 |
| `tests/test_pcb_insight.py` | 核验交互式装配数据、板级差异与制造规则反例。 |
| `tests/test_structure.py` | 回归导入顺序、边界、权限、预算、工程证据、会话归属、存储与缓存。 |
| `tests/test_pipeline.py` | 模板共享、项目隔离与前置检查。 |
| `tests/test_planning.py` | 判据覆盖、任务依赖顺序、阻断传播和就绪任务。 |
| `tests/test_project_dispatch.py` | 主代理派工和实际 DRC 回执。 |
| `tests/test_project_inspect.py` | PCB 读取范围、格式错误与只读行为。 |
| `tests/test_q_analysis.py` | 工况分析、候选方案、模型路由与工程回放。 |
| `tests/test_q_progress.py` | 工序证据、快照恢复、目录变化、只读批次和计划依赖。 |
| `tests/test_q_system.py` | 接口反例、换件复核、候选手册与两版工程的断点失效。 |
| `tests/test_q_layout.py` | 参数化模块副本、布局约束、双引擎搜索、预算及 DRC 报告版本匹配。 |
| `tests/test_recall.py` | 长回执预算、变更理由和历史追溯。 |
| `tests/test_recovery.py` | 跨进程互斥和崩溃恢复。 |
| `tests/test_reference_changes.py` | 本地 F-06 快照到 H-04 的交接、许可限制和失效输入。 |
| `tests/test_references.py` | 多来源检索、相似度、排序、许可、工况冲突和离线缓存。 |
| `tests/test_requirements.py` | 参数来源、否定需求、单位换算、范围合并和冲突保留。 |
| `tests/test_review.py` | 独立审查的参考依据、待确认项、证据缺口和只读边界。 |
| `tests/test_schematic.py` | 原理图多页选择、结构反例、文件变化与命令行返回值。 |
| `tests/test_security.py` | 全局与代理策略、授权有效期、撤权、任务隔离和停止恢复。 |
| `tests/test_profile_management.py` | 旧模型配置迁移、改名与删除、代理绑定、方案复核和密钥切换。 |
| `tests/test_local_key.py` | DPAPI 往返、错误基址、密文损坏、内存释放与不支持的平台。 |
| `tests/test_segments.py` | 归档、换段与迟到回执。 |
| `tests/test_shared_rework.py` | 需求返工与跨项目经验复用。 |
| `tests/test_simulation.py` | 模型检查、数值边界、网表模板、周期测量和容差角点；本机有 ngspice 时另跑真实仿真。 |
| `tests/test_skill_engine.py` | 技能导入、依赖与升级、手动调用、分页、脚本限制、桌面预览、人工反馈和 N-09 评测。 |
| `tests/test_skills.py` | H-05 操作顺序、授权和批处理，副本变更、独立网表同步及恢复。 |
| `tests/test_stage_identity.py` | 插入后派工映射和过期任务拒绝。 |
| `tests/test_synthesis.py` | 模块匹配、报价汇总、组合预算、回读及过期来源拒绝。 |
| `tests/test_tool_benchmark.py` | 逐项基准差异、版本变化、异常隔离与报告兼容性。 |
| `tests/test_tool_progress.py` | 当前工序进度、重试计数、审批阻断和敏感参数过滤。 |
| `tests/test_topology.py` | 驱动关系、极性、充电支路、网络路径和物理焊盘证据。 |
| `tests/test_verification.py` | H-06 防回执替换、版本失效、证据不足和修复重新审批。 |
| `tests/test_versions.py` | 中文文件版本、删除和保留模式。 |
| `tests/test_workspace.py` | 工程副本导入、路径权限、增量索引、坐标回读和快照变化。 |

## 文档与样例

| 文件 | 用途 |
|---|---|
| `docs/FILES.md` | 本索引。 |
| `docs/DESIGN.md` | 工序设计、权限与验收目标。 |
| `docs/HANDOFF.md` | 开发接手信息与待验证问题。 |
| `docs/IMPLEMENTATION.md` | 桌面技术栈和 B-00–B-05 实施记录。 |
| `docs/PLAN.md` | 参赛计划和基线对照安排。 |
| `docs/ROADMAP.md` | C-01–C-07 优化路线与检查输入示例。 |
| `docs/decisions/0001-desktop-shell.md` | Tauri 和 Python 组合的选型理由。 |
| `docs/合规检查.md` | 赛事规则与交付前核验清单。 |
| `docs/报名表文案.md` | 参赛项目简介。 |
| `docs/验收报告.md` | 样板实跑与软件复验结果。 |
| `docs/methods/布局布线方法.md` | 布局、布线经验和复核流程。 |
| `examples/breath555/intent.json` | 独立接线意图。 |
| `examples/breath555/pins.enet.json` | 从样板导出网表提取的引脚记录。 |
| `examples/breath555/pcb-drc-fail.json` | 旧版单条间距违规反例。 |
| `examples/breath555/pcb-drc-pass.json` | 零违规正例。 |
| `examples/buck-boost-ports/` | 合成接口网表、模块声明及换件复核依赖，仅用于离线测试。 |
| `docs/fab/breath555-bom.tsv` | 文档留存的呼吸灯物料清单，使用前核对工程版本。 |
| `docs/fab/breath555-gerber.zip` | 文档留存的呼吸灯制造图层归档。 |
| `docs/fab/breath555-pnp.xlsx` | 文档留存的呼吸灯贴片坐标表。 |
| `docs/proofs/backup-placement-check.json` | 备份版逐件坐标差异与哈希。 |
| `docs/proofs/backup-placement-check.xlsx` | 与早期备份同版的官方贴片表。 |
| `docs/proofs/cli-smoke.md` | 官方 CLI 能力探测记录。 |
| `docs/proofs/eda-cli-write-path.md` | 原理图和 PCB 写入验证。 |
| `docs/proofs/netlist-and-bom-check.md` | 网表、物料与设计复核过程。 |
| `docs/proofs/m4-report.png` | 早期报告界面截图。 |
| `docs/proofs/r6-workspace.png` | 三栏工作台原型截图。 |
| `docs/proofs/wall-glass.png` | 玻璃主题预览。 |
| `docs/proofs/wall-pixel.png` | 像素主题预览。 |
| `docs/proofs/wall-ark.png` | 方舟风格主题预览。 |
| `docs/proofs/workspace-tree.png` | 左侧工序树的原型截图。 |
| `docs/CHANGES.md` | 各系列的首次提交、专题范围和新旧编号对照。 |
| `docs/AGENT.md` | 主代理、分析计划、证据与草稿、并行派工和模型评测的使用说明。 |
| `docs/Q-AUTOMATION.md` | Q 系列工程复核、模型任务路由、自动化工具、回放和后续计划。 |
| `docs/AGENT-ROADMAP.md` | 从派工到验收的改进建议、实施顺序和回归场景。 |
| `docs/ARCHITECTURE-BASELINE.md` | 架构分层、共享契约、工作流整合、性能基线与回退边界。 |
| `docs/ARCHITECTURE.md` | 本轮架构分工、调用路径、兼容边界和离线回归命令。 |
| `docs/ENGINEERING-VIEW.md` | 工程视图、多项目管理、图纸引用和立创原生画布联动。 |
| `docs/HARDWARE-IR.md` | 硬件模型、模块接口、工程副本变更与核验流程。 |
| `docs/INVERTER.md` | M-01–M-10 逆变器分析、仿真与实测验证说明。 |
| `docs/PCB-DESIGN.md` | PCB 约束、布局布线候选、原生 DRC 与 FreeCAD 协同。 |
| `docs/REFERENCES.md` | 参考来源、检索与筛选、缓存和审查交接流程。 |
| `docs/SCHEMATIC.md` | O-01–O-14 原生原理图生成与接线复核。 |
| `docs/SKILL-ENGINE.md` | 技能格式、16 个硬件技能、导入与启用、版本回退及效果评测。 |
| `docs/SYNTHESIS.md` | 模块匹配、项目报价、组合预算与候选回读。 |
| `docs/datasheet.md` | 本地 PDF 提取、手动确认、证据定位与电气约束使用方法。 |
| `docs/topology.md` | 电路支路、引脚查询、电源网络与路径判断的适用范围。 |
| `examples/breath555/r3.topology.json` | R3 拓扑分析使用的来源、供电电压与器件参数。 |
| `examples/schematic-v1.esch2` | 离线原理图结构评测的基础图页。 |

## 逆变器示例与需求评审稿

`inverter48/` 用于演示工具链。`inverter48-cn/` 记录针对 220 V、50 Hz 离网目标的需求与判据，尚不能作为投板或上电依据。

| 文件 | 用途 |
|---|---|
| `examples/inverter48/demo.json` | 逆变器分析使用的合成演示输入，工作台以 @demo 加载。 |
| `examples/inverter48/measurements.template.json` | 样品、仪表、测量边界和各负载点的记录模板。 |
| `examples/inverter48-cn/README.md` | 48 W 单相离网逆变器需求评审稿，说明适用负载和待确认事项。 |
| `examples/inverter48-cn/workbench.txt` | 可直接粘贴到需求规划页的原始目标与建议参数。 |
| `examples/inverter48-cn/requirements.json` | H-01 结构化需求、来源和待确认项。 |
| `examples/inverter48-cn/acceptance.json` | 绑定需求摘要的 H-02 验收判据与待核实问题。 |
| `examples/inverter48-cn/design-basis.json` | 设计依据、用户目标、建议工况和验证状态。 |
| `examples/inverter48-cn/test-matrix.csv` | 分工况列出的测试项目和判定要求。 |

## 呼吸灯 R3 工程与评审资料

下列文件对应 R3 评审样板。查阅时先打开 [R3 使用说明](../projects/BREATH-555-R3/README.md) 和现有记录。复核脚本会写入文件，运行前请备份工程。实物状态以首件测试为准。

| 文件 | 用途 |
|---|---|
| `projects/BREATH-555-R3.zip` | R3 首件评审归档，包含工程与复核资料。 |
| `projects/BREATH-555-R3/README.md` | 接口限制、工作原理、首件验证顺序和重新生成注意事项。 |
| `projects/BREATH-555-R3/BREATH-555-R3/BREATH-555-R3.eprj3` | 立创 EDA 文件夹工程入口，需保留相邻的原理图和 PCB 目录。 |
| `projects/BREATH-555-R3/BREATH-555-R3/pcb/PCB1.epcb2` | 保存器件位置、层、走线和铺铜的板文件。 |
| `projects/BREATH-555-R3/BREATH-555-R3/sch/Schematic1/P5.esch2` | R3 原理图页，包含充电、定时和 LED 驱动电路。 |
| `projects/BREATH-555-R3/BREATH-555-R3/sch/Schematic1/Schematic1.ecfg` | 原理图配置文件。 |
| `projects/BREATH-555-R3/review.py` | 离线复核导出物、网络和理论电流，重新生成评审包，不重跑原生 DRC。 |
| `projects/BREATH-555-R3/checks/actual.json` | 原生工具导出的元件和网络记录。 |
| `projects/BREATH-555-R3/checks/intent.json` | 按器件引脚列出的预期连接。 |
| `projects/BREATH-555-R3/checks/netlist.json` | 实际连接与预期连接的逐脚比对结果。 |
| `projects/BREATH-555-R3/checks/pcb.js.json` | 板级生成、布线、铺铜、保存和 DRC 回执。 |
| `projects/BREATH-555-R3/checks/sch.js.json` | 原理图生成错误、几何检查和保存记录。 |
| `projects/BREATH-555-R3/checks/review.json` | 引脚计数、器件、供电焊盘距离、定时周期和 LED 电流估算。 |
| `projects/BREATH-555-R3/fab/R3-board.png` | R3 板图预览。 |
| `projects/BREATH-555-R3/fab/R3-bom.tsv` | R3 导出的物料清单。 |
| `projects/BREATH-555-R3/fab/R3-gerber.zip` | R3 导出的制造图层归档。 |
| `projects/BREATH-555-R3/fab/R3-pnp.xlsx` | R3 贴片坐标表。 |

## 参考资料

| 文件 | 用途 |
|---|---|
| `docs/refs/arturo-blender.md` | 外部工具集成方法对照。 |
| `docs/refs/breath-555-bom.csv` | 历史实验物料草表。 |
| `docs/refs/breath-555-bom.md` | 旧版物料选型与库编号说明。 |
| `docs/refs/breath-555-pcb-freerouting.png` | 外部布线器结果记录。 |
| `docs/refs/breath-555-pcb-hpwl.png` | 线长优化布局参考。 |
| `docs/refs/breath-555-pcb-modular.png` | 分模块布局结果。 |
| `docs/refs/breath-555-pcb-routed.png` | 初版走线结果。 |
| `docs/refs/breath-555-pcb-shrunk.png` | 缩小板框后的布局。 |
| `docs/refs/breath-555-pcb-v2.png` | 修订版 PCB 预览。 |
| `docs/refs/breath-555-pcb-v3.png` | 布局迭代对照。 |
| `docs/refs/breath-555-pcb-wide.png` | 加宽走线的现场记录。 |
| `docs/refs/breath-555-schematic-v2.png` | 改版原理图预览。 |
| `docs/refs/breath-555-schematic.png` | 初版原理图预览。 |
| `docs/refs/breath-555-window.png` | 样板编辑窗口截图。 |
| `docs/refs/gpt6-hardware-design.md` | 硬件设计视频的项目笔记。 |
| `docs/refs/gpt6-hardware-frames1.png` | 视频前组参考帧。 |
| `docs/refs/gpt6-hardware-frames2.png` | 视频后组参考帧。 |
| `docs/refs/lceda-tutorial.md` | 官方教程要点。 |
| `docs/refs/lceda-video-8min.md` | 快速入门视频笔记。 |
| `docs/refs/lceda-video-stills.png` | 入门视频参考帧。 |
| `docs/refs/pcb-layout-rules-v1.png` | 布局规则第一组画面。 |
| `docs/refs/pcb-layout-rules-v2.png` | 布局规则第二组画面。 |
| `docs/refs/pcb-layout-rules.md` | 布局判据整理。 |
| `docs/refs/pcb-trace-rules-frames.png` | 布线规则参考帧。 |
| `docs/refs/pcb-trace-rules.md` | 线宽、载流等布线笔记。 |
