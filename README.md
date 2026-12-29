# Reda（许愿机）· 嘉立创 EDA 硬件开发 Agent

**源码版 v1.10.0（AJ）** · [版本规划与换版命令](docs/VERSIONING.md)

Reda 是一款面向硬件开发者的 Windows 桌面工作台。你可以从一句话开始。

> 我想做一块呼吸灯板，用单节锂电池供电，支持 USB-C 充电。

在新项目点「开始调研」，用自己的话说想做什么。P1 先调研并分析可行性，报告直接交给 P2。P2 汇总结论，集中询问需要你决定的事项，整理需求规格。最后在「核对调研和需求」里对照两份全文，一次签认。详见[新项目上手与外部检索](docs/AH8-RESEARCH.md)。

每个项目默认有 13 道工序，各自保留对话、模型配置和工具权限。你可以在同一窗口查看图纸和检查结果，核对报告对应的工程版本，跟踪设计变更后需要复查的工序。

[下载 Windows 版](#windows-单文件版) · [运行离线案例](#先跑一个离线案例) · [启动源码版](#启动桌面开发版) · [主代理指南](docs/AGENT.md) · [近期更新](#近期更新)

## 先跑一个离线案例

用呼吸灯样例核对引脚接线，再对比两份 PCB 设计规则检查报告。在仓库根目录用 Python 3.11 或更高版本运行以下命令，无需模型密钥或 EDA 编辑器。

```powershell
python -m reda.engine check P4-netlist --netlist examples/breath555/pins.enet.json --intent examples/breath555/intent.json
python -m reda.engine check P8-drc --report examples/breath555/pcb-drc-pass.json
python -m reda.engine check P8-drc --report examples/breath555/pcb-drc-fail.json
```

| 检查 | 预期结果 | 退出码 |
|---|---|---|
| BREATH-555 R3 网表 | 104 个逻辑引脚与接线意图一致 | `0` |
| R3 PCB 设计规则检查（DRC） | 0 项违规 | `0` |
| 旧版 PCB 反例 | 检出 1 项违规，板框与开槽区域间距不足 | `1` |

**第三条命令应返回 `1`**，表示检查器识别出了报告中的已知问题。返回 `2` 表示输入无法验证。

命令中的 `P4` 和 `P8` 是固定工序标识，默认对应界面上的 P5 和 P9。插入自定义工序后，请按界面上的当前编号派工。

## 用 Agent 推进设计

**看流程和模块关系**：在项目或工序对话上方点「图解 → 载入本项目工序 → 预览」，无需模型。也可以直接问“用框图说明双探头到风扇的控制路径”。支持导出 SVG、交互式 HTML 和 Excalidraw。详见 [Archify 本地图解与源码分析](docs/ARCHIFY.md)。

**打开「动态 → 任务 → 待决定」**。输入设计需求，先回答影响方案的关键问题，或从已有工程中筛选候选设计。比较器件时看整单实付与余料，比较布局时看锁定项与回流缺口。展开当前工程可查看哪些证据已过期。详见 [T 系列使用说明与离线回放](docs/T-CABA.md)。这些结果不会自动改板、下单或放行。

**试用 [V＋W 决策中心](docs/VW-CABA.md)**。选「待决定 · 查证与修复 → 决策中心 · 查证与修复」，点「载入示例 → 只读预览」。无需模型或真实测板。先看建议、预算和必验项，预览不会创建会话。

**[X 系列工程预审](docs/X-PREFLIGHT.md)**：在同一面板选择「工程预审 → 载入示例 → 只读分析」，或从「许愿与参考」带入原话。先看主要风险和优先反问，再决定是否将待查项带入决策中心。不会把几何检查、案例或仿真当作制造验收。

**[Y 系列按需调度与增量复核](docs/Y-ACCEPTANCE.md)**：在「工程预审」选择目标、策略和预算。建议先用「影子调度」对照，再看执行明细、延期与可转交项。未指定策略仍走全量；配对计时未达到默认切换门槛。

点「保存并开始本轮 → 执行下一步」，查看最近回执。示例中有网格点超限，判据 `grid` 从查证转入修复，硬阻断保留。可从「最近会话」重新打开。换用自己的 PCB 时，先核对同版计划，再到安全中心批准「仅一次」。只生成候选副本，原生 DRC 等失效项仍需复验。详见[动作参数、审批与恢复](docs/VW-CABA.md)。

| 任务 | 操作与复核依据 |
|---|---|
| 明确需求 | [主代理](docs/AGENT.md)列出待确认项和验收条件。每道工序可单独配置模型，或继承项目配置。 |
| 查资料、选器件 | 从「设计工具 → 参考检索」查询[工程索引与 TI 资料](docs/REFERENCES.md)，按需检索 GitHub。查看来源、许可证、拓扑差异和供电冲突。 |
| 拆分与复用模块 | 在[工程视图](docs/ENGINEERING-VIEW.md)对比两块板，按[电路拓扑](docs/topology.md)追踪引脚和网络，通过[模块库](docs/SYNTHESIS.md)核对接口、物料与预算。 |
| 生成原理图 | 用[原生原理图工具](docs/SCHEMATIC.md)查找器件、展开模块、分页绘图。保存并重新打开后，对照独立接线意图逐项复核。 |
| 布局与布线 | 在[PCB 设计与 FreeCAD 协同](docs/PCB-DESIGN.md)中查看分层走线、比较候选方案，并在工程副本上运行原生 DRC。额外依赖见 `requirements-pcb.txt`。 |
| 审批与返工 | 通过[工程模型](docs/HARDWARE-IR.md)预览差异，授权后修改副本并回读。需求变更后，跟踪受影响工序的复核结果。 |

在「技能与插件 → 能力管理」中可按代理启用 [16 项硬件技能](docs/SKILL-ENGINE.md)，统一管理技能、插件、预设和调用记录：支持版本回退、差异对比、风险提示、数值自测、能力预设和变更审计。试用时，可以向主代理提出这项只读任务。

> 输出功率为 48 W，目标效率至少 88%。请用 workflow_plan 列出待确认项，再用 python_calc 计算总损耗上限。给出计算回执，区分设计目标和实测结果，不修改工程。

预期上限约为 **6.55 W**，计算式为 `48 / 0.88 - 48`。可在「设计工具 → 设计流程 → 逆变器分析」运行 [`@demo`](docs/INVERTER.md)，查看损耗分配和仿真波形。实物效率仍需测量。

## 工程样板

所有项目统一收纳在 [projects/](projects/README.md) 目录，每个项目一个文件夹。

### MP4-FM-R1 四层播放器与调频收音机

[项目与离线复核](projects/MP4-FM-R1/README.md) · [分层查板](projects/MP4-FM-R1/docs/board.html) · [五页原理图](projects/MP4-FM-R1/docs/MP4-FM-R1-schematic.pdf) · [问题记录](projects/MP4-FM-R1/engineering-log.md)

已配置模型参与了全部 13 道工序，工程人员按演练需求完成坐标设计和布线。98 × 76 mm 四层载板有 67 件器件、46 个网络、217 个焊盘。查看布线版请选工程索引中的 `4 层 · 309 段 · board/pcb/PCB1.epcb2`。在本机打开分层查板可逐网定位器件与焊盘。

前 11 道完成同版核验，其中 8 份为模拟评审。电脑完成了十分钟计时播放，屏幕、声卡和收音读回为模拟。**首件未测，正式复盘受阻，未授权生产。**

### BREATH-555 R3 单节锂电呼吸灯

[下载完整工程包](projects/BREATH-555-R3.zip) · [工程与接线](projects/BREATH-555-R3/) · [制造文件](projects/BREATH-555-R3/fab/) · [验收记录](docs/验收报告.md)

TLC555 产生缓慢变化的定时电压，TLV9002 缓冲该信号并调节红色 LED 电流。按标称值计算，一个呼吸周期约 **4.23 秒**。Type-C 接口提供 5 V 输入，TP4056 的充电电流设计目标约 200 mA。需另配带保护板的单节 4.2 V 锂电池包和 10 kΩ NTC 探头。

![BREATH-555 R3 电路板](projects/BREATH-555-R3/fab/R3-board.png)

**首件评审版，暂不投板或上电。** 35 个器件、104 个逻辑引脚，网表与预期接线一致，PCB DRC 为零违规。但 U2 的供电低于该料号推荐下限，J1 的四处铜环未通过本地工艺预检；原理图仍有 7 条警告。见[外部验收记录](docs/T-EXTERNAL.md)。呼吸效果、温升、充电终止和温度保护未实测，J2、J3 同型插座还有误插风险。

本版用嘉立创 EDA 专业版 CLI 和专用脚本完成改版。Reda 用这些文件做离线复核，独立完成全流程设计的验证仍在[计划](docs/PLAN.md)中。

### INV48-CN 48 W 离网逆变器

[项目说明](projects/INV48-CN/README.md) · [R10 审查记录](projects/INV48-CN/R10/README.md) · [工程快照核验脚本](projects/INV48-CN/verify_snapshot.py)

R10 预研主板的 53 个网络已连通，原生 PCB DRC 为零违规。物料尚未签认，首件和整机安全未经验证。**禁止据此投板、上电或并网。** 运行 `python -B projects/INV48-CN/verify_snapshot.py` 可核对已发布的工程文件及报告摘要。

## Windows 单文件版

[下载 Reda v1.9.0（Windows x64，87.5 MiB）](https://github.com/Oarf203/Reda/releases/download/v1.9.0/Reda.exe) · [下载四层 MP4 / FM 样例](https://github.com/Oarf203/Reda/releases/download/v1.9.0/MP4-FM-R1.zip) · [版本说明](https://github.com/Oarf203/Reda/releases/tag/v1.9.0) · [校验文件](https://github.com/Oarf203/Reda/releases/download/v1.9.0/SHA256SUMS.txt)

**v1.9.0** 支持合并核对调研与需求、按项目配置代理、从查料结果分组接线，并核对布线、DRC 和制造附件是否对应同一块板。四层样例单独下载，解压后从包内的 `README.md` 开始。样机尚未实测，禁止直接投产。

`Reda.exe` 未进行代码签名。运行 `Get-FileHash .\Reda.exe -Algorithm SHA256`，核对以下摘要。

```text
f7b44b4681397fa414df33f3a3ccce4798c7d6ca4b94a6696274df5d4a56941f  Reda.exe
```

双击 `Reda.exe` 启动。Windows x64 需要 WebView2 和 .NET Framework，内置 Python 与 Node 运行时。运行电路仿真还需另装 ngspice，可将环境变量 `REDA_NGSPICE` 指向其可执行文件。首次启动的模型列表为空。通过「模型设置」添加供应商，创建项目时可选统一继承或已保存的自定义模型方案。

在「工作区设置 → 壁纸」切换外观。下图均来自新版工作台的 BREATH-555-R3 示例，点击可查看大图。

| 液态玻璃 | 像素风格 | 方舟风格 |
|---|---|---|
| [![液态玻璃：交互式装配图](docs/proofs/wall-glass.png)](docs/proofs/wall-glass.png) | [![像素风格：物料清单与原理图定位](docs/proofs/wall-pixel.png)](docs/proofs/wall-pixel.png) | [![方舟风格：PCB 布局布线](docs/proofs/wall-ark.png)](docs/proofs/wall-ark.png) |
| 交互式装配图 | 物料清单与原理图定位 | PCB 布局布线 |

## 启动桌面开发版

Windows 需要 Python 3.11+、Rust/Cargo、MSVC C++ 构建工具和 WebView2。以下命令在源码根目录运行。

```powershell
cargo run --locked --manifest-path shell/Cargo.toml
```

运行 `cargo build --locked --release --manifest-path shell/Cargo.toml` 后，可双击 `shell/target/release/reda-shell.exe` 启动开发版。它依赖源码目录和本机 Python，默认读取仓库的 `projects/`。便携版请打开 `dist/` 下对应版本的 `Reda.exe`，默认项目目录为 `%LOCALAPPDATA%\Reda\projects`。两者均可用 `REDA_PROJECTS` 指定项目目录。

在左侧创建项目，再用「模型设置」填写 API 基址、模型 ID 并选择密钥来源。首次启动的供应商列表为空。保存后点击「设为默认」，也可在输入框下方只为本次消息选择模型。要实际操作 EDA 工程，需要安装带 `lceda-pro` CLI 的嘉立创 EDA 专业版。项目文件的 Git 快照功能需要本地 Git。

### 恢复运行与模型设置

从 v0.2.0 升级时，关闭旧版后启动新版即可沿用原有配置。旧版不支持新增的本机密钥和绑定方式，不建议交替编辑同一份配置。

- **恢复运行**：点击左下角「恢复运行」并确认，或从「安全中心」恢复。旧请求不会自动重发。核对结果后，聊天可重新发送，后台任务在「全部任务」选择「重试」。需要审批的操作请重新授权。
- **改名与删除**：「模型设置 → 编辑」可修改配置名称，无需改模型 ID。改名保留代理绑定；删除需要确认，只删除本地配置和关联的本机密钥，不删除云端模型、对话或环境变量。原先指定该配置的代理须重新选择模型或保存继承设置。
- **密钥来源**：环境变量模式只填变量名，更新系统变量后重启 Reda。Windows 下也可选择「直接输入 API Key」，确认基址后在密码框粘贴密钥。用当前 Windows 用户加密保存，编辑时留空沿用，更换基址必须重新输入。不要把密钥写进对话、项目或环境变量名字段。

Reda 支持 Chat Completions、Responses 和 Messages 三种协议。可在模型设置中选择文本 JSON 或原生工具调用。启用批量读取后，原生模式每批最多执行 4 个独立查询。检查、写入和派工单独执行。

### 在对话中选择方案

在 AH.1 中，代理可以在消息下方列出问题、选项和推荐理由。点「对比方案」看区别，单选直接答复，多选或自填后点「提交并继续」。点「稍后再答」会收起卡片，点「此项待定」会把这一项作为未知条件提交。已经入队的独立只读分析可以继续运行。

答复只用于需求草稿。遇到云端模型审批，先核对模型、网址和发送内容。只想发一次就选「仅允许这次请求」。允许当前代理在这次任务中多次调用，选「允许本次任务并继续」。如需主代理派工，可展开「同时允许指定工序」，逐项勾选。每次调用均可能产生费用。[任务授权](docs/AH7-APPROVALS.md)最迟在卡片显示的时间到期。项目写入仍需按策略核对，人工签认单独进行。详见[对话询问、审批与评审](docs/AH-DIALOGUE.md)。

遇到临时接口故障时，Reda 会在授权和预算内有限重试，可能产生额外模型费用。工具已有回执而后续模型请求仍失败时，如对话显示“从中断处继续”，可在 30 分钟内点按钮或输入“重试”。模型或工程输入已变化时会停止续跑。详见[工具调用与中断恢复](docs/AG-RECOVERY.md)。

每个代理每轮默认最多调用 12 次工具，运行 300 秒。Token 和费用按供应商返回的用量核算，单次请求可能超出预算。可在「工作区设置 → 安全中心」查看操作策略、云端授权和审计记录。

## 近期更新

v1.10.0 源码版 · [从同步空板自动生成四层候选](docs/AJ-AUTOBOARD.md)。P6、P7 可以按[工程约束](examples/mp4-fm/board-constraints.json)比较布局和走线，独立重开候选，核对原生 DRC、网表和光绘。MP4 / FM 样例的 46 网全部连通。另在隔离实验中断开 MOSI，只重布该网并保留另外 45 网。尚未实板验证。Windows 下载区保留已发布的 v1.9.0。

v1.9.0 · [四层板项目与工序复核](docs/AI-MP4-FM.md)。从本轮查料结果按页展开接线，核对同版 BOM、布线、DRC 和制造附件。工程索引区分同步板和布线板。未实测的首件演练稿可显式禁止签认。

v1.8.8 · [先调研，再确认需求](docs/AH8-RESEARCH.md)。P1 的报告和 P2 的需求规格合并签认。参考检索可选择「本地无结果时自动联网」，确认公开词与来源后按顺序查找。未配置密钥、连接失败和没有匹配结果会分别说明。

v1.8.7 · [审批与工序协作](docs/AH7-APPROVALS.md)支持一次允许主代理和你选中的工序使用同一云端模型。安全中心可直接从当前对话继续，也可只批准稍后处理。对话或模型变化后，旧审批会与可继续的任务分开显示。

v1.8.6 · [当前进度、派工与审批](docs/AH6-STATUS.md)在项目顶部给出下一步。缺正文时可填写起草请求，准备好后由评审人查看全文并签认。对话区分真实审批、历史提示和没有派工回执的回复，批量查料显示超时与跳过数量。

v1.8.5 · [工程变更与回执恢复](docs/AH5-CORE-FIXES.md)修复共享需求改版后仍发布旧草稿、过孔孔径变化漏报、循环引用阻塞复核、重复调用 ID 导致成功回执丢失四个问题。

v1.8.4 · [版本规划](docs/VERSIONING.md)从 AH.4 开始统一源码、桌面、便携包和网关版本。完成 Z 对应 v1.0.0，完成 AZ 对应 v2.0.0。下方历史构建保留原标识。

v0.5.2+AH.4 · [参考与对标](docs/AH4-REFERENCES.md)修复参考工序反复查询同版清单的问题，支持直接读取上游规格。DeepSeek 官方 Responses 默认使用原生函数。追问重复调用时可以根据已有回执直接解释。

v0.5.2+AH.3 · [任务授权和重复复核](docs/AH3-TASKS.md)增加云端模型的任务级审批。推荐项与选项不匹配或漏写理由时，保留问题供你自行选择。重复的普通项目复核先核对版本，同版沿用原回执。

v0.5.2+AH.2 · [代理协作](docs/AH2-COORDINATION.md)统一了同工序的前后台占用检查。工序对话标注派工来源与时间，答复后显示实时工具进度。主代理在下一次模型请求前获取新回执，界面区分工序答复、已保存的草稿和同版签认。主代理的累计 Token 上限包含这一轮派出的任务。

v0.5.0 · [AC 从对话到工程交付](docs/AC-WORKFLOW.md)增加策略差量保存、创建时可选授权、审批后续跑、共享记录草稿、跨段历史搜索、工序依赖调度、批量查料与器件证据核对、L0/L1 分级草图、原生复验及普通用户全流程回归（AC-18，脚本化模型）。[Archify 本地图解](docs/ARCHIFY.md)可在对话和本地 CLI 渲染流程、架构、时序等图型，并分析源码依赖。离线回归可运行 `scripts/isolated_regression.py discover -s tests -p 'test_ac*.py'`；真实模型、嘉立创编辑器、源码分析和现场联测尚未执行。

v0.4.0 · [Z 工程理解](docs/Z-UNDERSTANDING.md)只读解析并对照多种工程资料；[AA 分级求解](docs/AA-SOLVER.md)可在 PCB 分析中选择档位、查看拓扑建议和独立回放，再确认是否生成副本。[AB 实时 EDA](docs/AB-GATEWAY.md)可观察当前图页、查询系统库，并按需与本地工程及隔离 CLI 副本核对。真实扩展联调待验；观察不替代正式验收。[RVP-02](docs/RVP-02.md) 是离线故障实验，不是生产设计。

v0.3.0 · [V＋W 决策中心](docs/VW-CABA.md)可保存会话、比较候选并核对回执；[X 工程预审](docs/X-PREFLIGHT.md)把风险整理成优先反问；[Y 按需调度](docs/Y-ACCEPTANCE.md)可按目标安排复核，显示复用、延期和待补证据。默认全量，不自动放行。

S-01～S-08 已接入「设计工具 → 仿真记录 / 模型库」。可用 ngspice 运行受控网表，并核对输入变化。未安装引擎时标记为未验证。仿真结果不代替实测。

T-01～T-17 已接入源码和 Windows 工作台。见 [T 系列使用说明](docs/T-CABA.md)和[外部验收记录](docs/T-EXTERNAL.md)。原生 EDA、FreeCAD 和 ngspice 已在隔离副本上复核，板厂与实物验收尚未通过。

[改动编号规则](docs/CHANGES.md) · [按时间查看新旧编号对照](docs/CHANGES.md#历史对照表) · [Q 系列工程自动化与离线回放](docs/Q-AUTOMATION.md)

| 日期 | 提交 | 源码版更新 |
|---|---|---|
| 2026-12-18 | [`a69d570`](https://github.com/Oarf203/Reda/commit/a69d5708b8e14c28251a9b82f00534a812ec88e3) | 发布 [INV48-CN R10 预研主板](projects/INV48-CN/R10/README.md)、控制模型和复核记录。53 个网络均已连通，整机安全尚未验证，禁止投板、上电或并网。 |
| 2026-12-18 | [`6a9dbae`](https://github.com/Oarf203/Reda/commit/6a9dbae63c66622a75fb17c1b0f0979cd0997ba4) | **O** · 可在嘉立创 EDA 中[自动绘制多页原理图](docs/SCHEMATIC.md)。保存并重新打开工程后，逐项核对引脚接线和 PCB 焊盘。 |
| 2026-12-17 | [`cc88bd9`](https://github.com/Oarf203/Reda/commit/cc88bd9134c18542ef0552c05171d1f518acb911) | **J–N** · 把工具分派、模型通信和回执存储拆成独立模块，新增代理和硬件技能的[离线回归检查](docs/ARCHITECTURE.md)。 |
| 2026-12-16 | [`0c5bb51`](https://github.com/Oarf203/Reda/commit/0c5bb51544f886c85c9d5dff7fc97e622b0b05d2) | **I** · [比较 PCB 布局布线方案](docs/PCB-DESIGN.md)时，可查看未连通的网络数、走线总长和过孔数。选定方案后，可在工程副本上运行原生 DRC。 |
| 2026-12-15 | [`a288a69`](https://github.com/Oarf203/Reda/commit/a288a69224363e567226d7aa80b8c4272a801bf4) | **E–H** · [工程视图](docs/ENGINEERING-VIEW.md)按项目和工序保留图页与选区。支持用嘉立创 EDA 打开临时副本、对比两块板的器件差异和检查模块复用条件。 |

## 验证与开发

在仓库根目录运行下列命令。离线评测使用脚本化模型和真实工具回执。真实供应商、EDA 编辑器和实物性能需要分别验证。

```powershell
python -B -X utf8 -m scripts.agent_eval
python -B -X utf8 -m scripts.agent_eval --skills
python -B -X utf8 scripts/isolated_regression.py --all
```

[源码导航](docs/FILES.md) · [架构与回归](docs/ARCHITECTURE.md) · [Agent 优化提案](docs/AGENT-ROADMAP.md) · [技术设计](docs/DESIGN.md) · [实施记录](docs/IMPLEMENTATION.md) · [开发路线](docs/ROADMAP.md)

## 许可证

Reda 自有代码使用 [MIT](LICENSE)。随附的 [Archify 核心及第三方组件](third_party/archify/README.md) 保留各自的许可证与声明。
