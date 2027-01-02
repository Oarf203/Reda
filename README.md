# Reda（许愿机）· 嘉立创 EDA 硬件开发工作台

**源码版 v1.16.0（AP）** · **[Windows v1.12.0 下载](#windows-单文件版)** · [离线案例](#先跑一个离线案例) · [启动源码](#启动桌面开发版) · [AP 源码说明](docs/versions/AP-MODULES.md) · [文档导航](docs/README.md)

Reda 把需求讨论、原理图、PCB 和交付检查放在同一个 Windows 工作台里。你可以让 AI 按 13 道工序协助设计，在图上查看焊盘连接，也可以从一份报告回到生成它的那次对话，确认它对应哪一版板子。

**第一次使用可以先试 LED 限流。** 打开 `Reda.exe`，在空工作区点「试试 LED 限流」。把电源从 3.3 V 调到 5 V，观察电流变化，再调整电阻。这个实验无需账号、模型密钥或 EDA 编辑器。

| 想做什么 | 从这里开始 |
|---|---|
| 体验软件 | [工作台操作](docs/guides/WORKBENCH.md) · [离线学硬件](docs/versions/AL-LEARNING.md) · [查看图纸](docs/guides/ENGINEERING-VIEW.md) |
| 复核样板 | [PCB 工程与版次](projects/README.md) · [通用测试输入](examples/README.md) · [工序与文件对照](steps/README.md) |
| 阅读源码 | [引擎](reda/README.md) · [界面](ui/README.md) · [测试分组](tests/README.md) · [逐文件说明](docs/FILES.md) |
| 追溯变化 | [版本与验收](docs/versions/README.md) · [改动编号](docs/CHANGES.md) · [旧路径对照](docs/versions/AM-paths.csv) |

## v1.16.0 源码版

打开「设计工具 → 模块库」，还没有 PCB 的新项目也可以使用。老项目可在「工程视图 → 对比与复用」框选器件，填写端口、许可和接口报告，核对后共享给同一工作区的其他项目。

例如电源只能提供 5 mA，传感器需要 20 mA，工作台会列出缺口。可以从这里跳到参考检索，先查本地。需要外查时，另填公开关键词并核对授权。已分析的参考电路可放入待核区，确认许可并通过核验后才进入项目模块库。

[复用操作与验收](docs/versions/AP-MODULES.md)说明如何导入固定版本、补齐验证依据，以及将双项目复用计划保存为独立逻辑候选。原始项目和板文件保持不变。

## v1.15.0 源码版

在[桌面开发版](#启动桌面开发版)里试一句「衣柜太黑，想开门就亮、关上就灭。我不会焊，也不想打孔。」新手引导会先确认想装成品还是学接线、门怎么开，以及人站着不动时是否要一直亮。

- **核对建议**　查看门开和门关两种状态、供电范围与清单合计。缺少型号依据时，先核实说明书、量尺寸和试摆位置。
- **核对修改**　在「共享需求与变更」里查看原记录、基版、正文和依据各自的差异。采纳后核对当前导出。没有下游复核时可本地收尾，人工签认单独进行。
- **核对进度**　对话显示实际工具余额。中断后按提示用指定记录、版本和偏移续读。

[选型示例与验收记录](docs/versions/AO-SELECTION.md)列出适用范围和已知限制。Windows 下载仍为 v1.12.0。

## v1.14.0 源码版

在[桌面开发版](#启动桌面开发版)中做带负载的独立分压电路，先让调研工序复算误差、总电流和建立时间，再按位号核对实选阻容。设计写着 2 kΩ、器件库实际为 2.2 kΩ 时，Reda 会指出受影响的位号并停止原生绘图。

- **看计算依据。** [双通道示例](docs/versions/AN-ENGINEERING.md#复算双通道分压)演示怎样写入可复算的调研段。工况超限或计算段与输入不一致时，报告保留为草稿。
- **看查料进度。** 同一轮、同一页详情可复用。出现超时，先看编辑器是否就绪、哪些料号已取得、哪些尚未查询。
- **看交接状态。** 保存后按当前报告核对交接。调研稿和需求文档仍由用户同版签认。阻容标称值通过后，还要核实有效容值、实际负载和实测条件。

[AN 操作与验收](docs/versions/AN-ENGINEERING.md)列出了适用电路、反例和原生复验范围。Windows 下载仍为 v1.12.0。

## v1.13.0 源码版

想让 Reda 先拿出一套方案，在[桌面开发版](#启动桌面开发版)新建项目时选「自主拟案」。遇到暂时拿不准的取舍，可以点「请 Reda 拟案」。Reda 会把这项记为待定。项目主页的「协作与授权」可以调整提问方式，查看已有授权。

- **接着上次画好的图做。** 若绘图已完成，后续对话超时，在「原理图」点「继续核对网表」。核对通过会显示「网表已登记」。如果编辑器本身超时，Reda 会提示是哪一步并停止本轮。输入或图纸已变化时先复核。
- **看清正在用哪张板。** 在「交付文件」中区分原理图同步板、布局板和布线板。当前工序没有唯一对应版本时，可以手动选择。
- **提前定位器件问题。** 连线前核对整图的试放器件和属性，遇到引脚或封装差异，先按位号检查选型。

这些功能见 [AM 操作与验收](docs/versions/AM-WORKFLOW.md)。下方的 Windows 下载仍为 v1.12.0。协作方式不增加权限，云端请求、工程副本和人工签认按各自流程办理。

## v1.12.0 可以做什么

- **跟着图纸学硬件。** 在工程视图选中器件，点「学一学」。当已载入的焊盘能区分至少两个网络时，可以练习认网，答对后点「回图核对」返回原焊盘。也可以按 Ctrl+K 搜索「硬件学堂」，从 15 节课、10 个交互实验和 30 道练习中选一项。
- **核对一份交付物。** 在回复下方点「查看来路」，回查需求、工具回执和关联问答。再点交付卡上的「核对本版」，检查报告和当前文件能否对应。长对话可通过「本段目录」按问题翻页。
- **按板卡查资料。** [PCB 工程目录](projects/README.md)按设计和版次分开存放图纸、检查记录与制造附件。[通用示例](examples/README.md)提供小型测试输入。源码版新建的本机工程默认由 Git 忽略。

使用源码时，保留整个 `ui/` 目录，双击本地 [ui/learn.html](ui/learn.html) 就能用浏览器练习。结合自己板卡的认网题需要在桌面工作台中打开工程。

[![工作台中的 C12 认网练习和去耦示意图](docs/proofs/screenshots/al-learning.png)](docs/versions/AL-LEARNING.md)

### 从一句需求开始设计

> 我想做一块呼吸灯板，用单节锂电池供电，支持 USB-C 充电。

配置模型后，新建项目并点「开始调研」。P1 分析可行性，P2 汇总需要你决定的问题并整理规格。在「核对调研和需求」里对照两份全文，一次签认。后续操作见[工作台指南](docs/guides/WORKBENCH.md)和[主代理指南](docs/guides/AGENT.md)。

## Windows 单文件版

**[下载 Reda.exe · v1.12.0 · Windows x64 · 89.1 MiB](https://github.com/Oarf203/Reda/releases/download/v1.12.0/Reda.exe)** · [SHA-256 校验表](https://github.com/Oarf203/Reda/releases/download/v1.12.0/SHA256SUMS.txt) · [发布说明](https://github.com/Oarf203/Reda/releases/tag/v1.12.0)

需要 Windows x64、WebView2 和 .NET Framework。程序内置 Python 3.13.9 和 Node.js 24.12.0。

1. 升级前关闭旧版，备份项目与配置。默认项目目录为 `%LOCALAPPDATA%\Reda\projects`，用户配置位于 `%USERPROFILE%\.reda`。自定义位置见[本地数据说明](docs/FILES.md#本地数据位置)。
2. 程序未签名。在下载目录打开 PowerShell，运行 `Get-FileHash .\Reda.exe -Algorithm SHA256`，确认结果与下方一致。
3. 双击 `Reda.exe`。程序首次运行时会解包到 `%LOCALAPPDATA%\Reda\runtime`。新环境的模型列表为空。使用 AI 对话前，请在「模型设置」里添加供应商。离线学堂可直接使用。

```text
e21c278d68cfc44e32b64a3d261fa09d2b7d11006b8809589717920f3c27e97e  Reda.exe
```

操作原生工程需另装带 `lceda-pro` 的嘉立创 EDA 专业版。电路仿真需另装 ngspice，可用 `REDA_NGSPICE` 指定路径。项目快照功能需要 Git。

**只想看四层 PCB？** 下载 [AJ 四层板审查包](https://github.com/Oarf203/Reda/releases/download/v1.10.0/MP4-FM-AJ-review.zip)，用 [v1.10.0 校验表](https://github.com/Oarf203/Reda/releases/download/v1.10.0/SHA256SUMS.txt)里的 ZIP 记录核对。完整解压后打开 `MP4-FM-AJ/index.html`，无需模型或 EDA 编辑器。[AJ 候选和 R1 原板](#工程样板)分别保留自己的检查记录，均未完成实板验证。

在「工作区设置 → 壁纸」切换外观。下图来自 BREATH-555-R3 示例，点击可查看大图。

| 液态玻璃 | 像素风格 | 方舟风格 |
|---|---|---|
| [![液态玻璃：交互式装配图](docs/proofs/screenshots/wall-glass.png)](docs/proofs/screenshots/wall-glass.png) | [![像素风格：物料清单与原理图定位](docs/proofs/screenshots/wall-pixel.png)](docs/proofs/screenshots/wall-pixel.png) | [![方舟风格：PCB 布局布线](docs/proofs/screenshots/wall-ark.png)](docs/proofs/screenshots/wall-ark.png) |
| 交互式装配图 | 物料清单与原理图定位 | PCB 布局布线 |

## 先跑一个离线案例

用呼吸灯样例核对引脚接线，再对比两份 PCB 设计规则检查报告。在仓库根目录用 Python 3.11 或更高版本运行以下命令，无需模型密钥或 EDA 编辑器。

```powershell
python -B -X utf8 -m reda.engine check P4-netlist --netlist projects/BREATH-555-R3/checks/offline/pins.enet.json --intent projects/BREATH-555-R3/checks/offline/intent.json
python -B -X utf8 -m reda.engine check P8-drc --report projects/BREATH-555-R3/checks/offline/pcb-drc-pass.json
python -B -X utf8 -m reda.engine check P8-drc --report projects/BREATH-555-R3/checks/offline/pcb-drc-fail.json
```

| 检查 | 预期结果 | 退出码 |
|---|---|---|
| BREATH-555 R3 网表 | 104 个逻辑引脚与接线意图一致 | `0` |
| R3 PCB 设计规则检查（DRC） | 0 项违规 | `0` |
| 旧版 PCB 反例 | 检出 1 项违规，板框与开槽区域间距不足 | `1` |

**第三条命令应返回 `1`**，表示检查器识别出了报告中的已知问题。返回 `2` 表示输入无法验证。

命令中的 `P4` 和 `P8` 是固定工序标识，默认对应界面上的 P5 和 P9。插入自定义工序后，请按界面上的当前编号派工。

## 工程样板

从[PCB 工程目录](projects/README.md)选择板卡和版次。每个工程的需求、图纸、检查输入、制造资料和历史版本都放在自己的目录内。Reda 的[引擎](reda/)、[界面](ui/)、[通用示例](examples/README.md)和[软件文档](docs/README.md)单独维护。请在副本上修改设计，保留原件用于复核。

### MP4-FM-R1 四层播放器与调频收音机

[项目与离线复核](projects/MP4-FM-R1/README.md) · [分层查板](projects/MP4-FM-R1/docs/board.html) · [五页原理图](projects/MP4-FM-R1/docs/MP4-FM-R1-schematic.pdf) · [问题记录](projects/MP4-FM-R1/engineering-log.md)

两份设计都来自 98 × 76 mm 的 MP4 / FM 工程，包含 67 个器件、217 个焊盘和 46 个网络。请按用途选择对应资料。

| 版本 | 从哪里看 | 可复核内容 |
|---|---|---|
| [AJ 自动布局布线候选](projects/MP4-FM-AJ/README.md) | 解压[审查包](https://github.com/Oarf203/Reda/releases/download/v1.10.0/MP4-FM-AJ-review.zip)后打开 `MP4-FM-AJ/index.html` | **321 段**、119 个过孔。切换四层铜箔、按网查看走线，对照[求解与原生复验记录](docs/versions/AJ-AUTOBOARD.md)。 |
| [R1 原始项目](https://github.com/Oarf203/Reda/releases/download/v1.9.0/MP4-FM-R1.zip) | 解压后打开 `projects/MP4-FM-R1/docs/board.html` | **309 段**，由工程人员完成布局和布线。附五页原理图、播放器源码与 13 道工序记录。校验方式见[样例说明](docs/AI-MP4-FM.md#windows-单文件版与样例包)。 |

请勿混用两块板的制造资料。工程索引中的 `2 层 · 0 段` 是生成 AJ 候选使用的[同步空板](projects/MP4-FM-R1/engineering/G-9ba5b73babb742d9/)。

R1 前 11 道工序完成同版核验，其中 8 份为模拟评审。电脑完成了十分钟计时播放，屏幕、声卡和收音读回为模拟。**首件未测，正式复盘受阻，未授权生产。**

### BREATH-555 R3 单节锂电呼吸灯

[下载完整工程包](projects/BREATH-555-R3/archive/BREATH-555-R3.zip) · [工程与接线](projects/BREATH-555-R3/) · [制造文件](projects/BREATH-555-R3/fab/) · [验收记录](projects/BREATH-555-R3/docs/验收报告.md)

TLC555 产生缓慢变化的定时电压，TLV9002 缓冲该信号并调节红色 LED 电流。按标称值计算，一个呼吸周期约 **4.23 秒**。Type-C 接口提供 5 V 输入，TP4056 的充电电流设计目标约 200 mA。需另配带保护板的单节 4.2 V 锂电池包和 10 kΩ NTC 探头。

![BREATH-555 R3 电路板](projects/BREATH-555-R3/fab/R3-board.png)

**首件评审版，暂不投板或上电。** 35 个器件、104 个逻辑引脚，网表与预期接线一致，PCB DRC 为零违规。但 U2 的供电低于该料号推荐下限，J1 的四处铜环未通过本地工艺预检，原理图仍有 7 条警告。见[外部验收记录](docs/versions/t/T-EXTERNAL.md)。呼吸效果、温升、充电终止和温度保护未实测，J2、J3 同型插座还有误插风险。

本版用嘉立创 EDA 专业版 CLI 和专用脚本完成改版。Reda 用这些文件做离线复核，独立完成全流程设计的验证仍在[计划](docs/archive/PLAN.md)中。

### INV48-CN 48 W 离网逆变器

[项目说明](projects/INV48-CN/README.md) · [R10 审查记录](projects/INV48-CN/R10/README.md) · [工程快照核验脚本](projects/INV48-CN/verify_snapshot.py)

R10 预研主板的 53 个网络已连通，原生 PCB DRC 为零违规。物料尚未签认，首件和整机安全未经验证。**禁止据此投板、上电或并网。** 运行 `python -B projects/INV48-CN/verify_snapshot.py` 可核对已发布的工程文件及报告摘要。

## 启动桌面开发版

Windows 需要 Python 3.11+、Rust/Cargo、MSVC C++ 构建工具和 WebView2。在仓库根目录运行以下命令。需要 PCB 几何计算和 PDF 读取时，先用 `python -m pip install -r requirements-pcb.txt -r requirements-datasheet.txt` 安装依赖。

```powershell
cargo run --locked --manifest-path shell/Cargo.toml
```

用 `cargo build --locked --release --manifest-path shell/Cargo.toml` 可生成 `shell/target/release/reda-shell.exe`。开发版依赖源码和本机 Python，默认读取仓库下的 `projects/`。两个版本均可用 `REDA_PROJECTS` 指定项目目录，用 `REDA_CONFIG_HOME` 隔离配置。项目快照需要 Git，在开发版中使用本地图解还需安装 Node.js。

## 源码目录

| 目录 | 主要内容 |
|---|---|
| [reda/](reda/README.md) · [steps/](steps/README.md) | Python 引擎、代理、EDA 工具和工序模板。 |
| [ui/](ui/README.md) · [shell/](shell/) | 工作台前端和 Rust / Tauri 桌面程序。 |
| [examples/](examples/README.md) | Reda 通用教学输入和检查反例。 |
| [projects/](projects/README.md) | 按板卡与版次独立存放的 PCB 工程、约束、检查记录和附件。 |
| [scripts/](scripts/README.md) · [tests/](tests/README.md) | 构建、离线回放、版本检查和回归测试。 |
| [docs/](docs/README.md) · [third_party/](third_party/archify/README.md) | 使用与设计文档、第三方组件及许可说明。 |

本地 `dist/` 放发布附件，`tmp/` 放临时工作文件。两者都不进入 Git。详见[本地数据位置](docs/FILES.md#本地数据位置)和[构建与清理说明](docs/VERSIONING.md#打包与清理)。

## 近期更新

- **[v1.16.0 · 源码](docs/versions/AP-MODULES.md)** 共享固定版本模块，复核参考电路，按组合缺口检索并生成逻辑候选。
- **[v1.15.0 · 源码](docs/versions/AO-SELECTION.md)** 核对新手选型、清单金额与提案差异，显示工具余额，支持无依赖变更本地收尾。
- **[v1.14.0 · 源码](docs/versions/AN-ENGINEERING.md)** 增加独立分压复算与阻容核对，改进查料、工具纠错、绘图标签与调研交接。
- **[v1.13.0 · 源码](docs/versions/AM-WORKFLOW.md)** 增加协作偏好、分组问答和器件预检。绘图中断后可以核对已保存版本，工程视图按工序选择板文件。
- **[v1.12.0 · Windows 与源码](https://github.com/Oarf203/Reda/releases/tag/v1.12.0)** 加入[硬件学堂](docs/versions/AL-LEARNING.md)，精简工序栏和对话工具栏。Windows 版同时收录交付追溯功能。旧工程路径见[迁移表](docs/versions/AM-paths.csv)。
- **v1.11.0 · 源码** 加入[来路侧栏、交付卡与本段目录](docs/versions/AK-TRACE.md)。长对话按 20 轮分页，流式文字按帧合并显示，工具进度即时更新。
- **v1.10.0** 支持[从同步空板生成四层候选](docs/versions/AJ-AUTOBOARD.md)。按[工程约束](projects/MP4-FM-AJ/board-constraints.json)比较方案，重开副本后核对原生 DRC、网表与光绘。MP4 / FM 样例的 46 个网络全部连通。单独的 MOSI 断线实验仅重布该网，保留其他 45 网。
- **v1.9.0** 加入[四层 MP4 / FM 原始项目](docs/AI-MP4-FM.md)，可核对 BOM、布线、DRC 和制造附件是否属于同一版工程。

[早期版本](docs/HISTORY.md) · [逐项改动](docs/CHANGES.md) · [版本规划](docs/VERSIONING.md)

## 验证与开发

从仓库根目录运行。文件移动尚未暂存时，第一条命令加 `--worktree`。离线评测使用脚本化模型与本地工具，真实供应商、原生编辑器和实物性能需分别验证。

```powershell
python -B -X utf8 scripts/check_repository.py
python -B -X utf8 scripts/release_version.py --check
python -B -X utf8 scripts/check_architecture.py
python -B -X utf8 scripts/isolated_regression.py --ui
python -B -X utf8 -m scripts.agent_eval
python -B -X utf8 -m scripts.agent_eval --skills
python -B -X utf8 scripts/isolated_regression.py --all
```

[逐文件索引](docs/FILES.md) · [架构与桌面回归](docs/architecture/ARCHITECTURE.md) · [开发交接](docs/architecture/HANDOFF.md) · [技术设计](docs/architecture/DESIGN.md) · [开发路线](docs/ROADMAP.md)

## 许可证

Reda 自有代码使用 [MIT](LICENSE)。随附的 [Archify 核心及第三方组件](third_party/archify/README.md) 保留各自的许可证与声明。
