# Reda（许愿机）· 嘉立创 EDA 硬件开发 Agent

**源码版 v1.12.0（AL）** · [Windows v1.10.0 下载](#windows-单文件版) · [离线案例](#先跑一个离线案例) · [启动源码](#启动桌面开发版) · [文档导航](docs/README.md)

Reda 是一款面向硬件开发者的 Windows 桌面工作台。默认的 13 道工序串起调研、需求、选型、原理图、PCB 和首件复核。你可以在同一窗口查看图纸、追踪设计变更，并检查每份报告对应的工程版本。

| 想做什么 | 从这里开始 |
|---|---|
| 体验软件 | [工作台操作](docs/guides/WORKBENCH.md) · [离线学硬件](docs/versions/AL-LEARNING.md) · [查看图纸](docs/guides/ENGINEERING-VIEW.md) |
| 复核样板 | [PCB 工程与版次](projects/README.md) · [通用测试输入](examples/README.md) · [工序与文件对照](steps/README.md) |
| 阅读源码 | [引擎](reda/README.md) · [界面](ui/README.md) · [测试分组](tests/README.md) · [逐文件说明](docs/FILES.md) |
| 追溯变化 | [版本与验收](docs/versions/README.md) · [改动编号](docs/CHANGES.md) · [旧路径对照](docs/versions/AM-paths.csv) |

**源码版可以边看图边学硬件。** 从「学习」进入[硬件学堂](docs/versions/AL-LEARNING.md)，在工程视图选中器件后点「学一学」，或从候选 PCB 的[交付核对](docs/versions/AK-TRACE.md)读懂 DRC 与 CAM。下方 v1.10.0 Windows 下载不含这些源码版入口。

只想试电路实验时，下载源码并保留整个 `ui/` 目录，双击 [ui/learn.html](ui/learn.html)。调节 LED 的限流电阻、拖动去耦电容、练习判断网络和封装方向。无需配置模型或连接 EDA。实际工程的认网练习需在桌面版选中器件。

[![工作台中的 C12 认网练习和去耦示意图](docs/proofs/screenshots/al-learning.png)](docs/versions/AL-LEARNING.md)

> 我想做一块呼吸灯板，用单节锂电池供电，支持 USB-C 充电。

新建项目后点「开始调研」。P1 分析可行性，P2 汇总需要你决定的问题并整理规格。在「核对调研和需求」里对照两份全文，一次签认。详见[工作台操作](docs/guides/WORKBENCH.md)和[主代理指南](docs/guides/AGENT.md)。

## Windows 单文件版

**[下载 Reda.exe · v1.10.0 · Windows x64 · 89.0 MiB](https://github.com/Oarf203/Reda/releases/download/v1.10.0/Reda.exe)** · [四层板审查包](https://github.com/Oarf203/Reda/releases/download/v1.10.0/MP4-FM-AJ-review.zip) · [SHA-256 校验文件](https://github.com/Oarf203/Reda/releases/download/v1.10.0/SHA256SUMS.txt) · [发布说明](https://github.com/Oarf203/Reda/releases/tag/v1.10.0)

1. 下载 `Reda.exe`。程序未签名，运行前用 PowerShell 执行 `Get-FileHash .\Reda.exe -Algorithm SHA256`，与下方摘要核对。
2. 关闭旧版，双击启动。需要 WebView2 和 .NET Framework，包内含 Python 和 Node.js。首次运行会解包到 `%LOCALAPPDATA%\Reda\runtime`。项目默认保存在 `%LOCALAPPDATA%\Reda\projects`。
3. 新环境的模型列表为空。使用对话功能前，在「模型设置」添加供应商。操作原生工程需另装带 `lceda-pro` 的嘉立创 EDA 专业版，电路仿真需另装 ngspice，可用 `REDA_NGSPICE` 指定其路径。

```text
d7d0e219d35e736edc09714ff85db43ad00cdc7017e5821df0a9fea15dd14c40  Reda.exe
```

只想看四层板时，单独下载审查包，完整解压后打开 `MP4-FM-AJ/index.html`。查板无需模型或 EDA 编辑器。[AJ 自动生成的候选和 R1 原板](#工程样板)各自有独立的检查记录，均未完成实板验证。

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

用 `cargo build --locked --release --manifest-path shell/Cargo.toml` 可生成 `shell/target/release/reda-shell.exe`。开发版依赖源码和本机 Python，默认读取仓库下的 `projects/`。两个版本均可用 `REDA_PROJECTS` 指定项目目录，用 `REDA_CONFIG_HOME` 隔离配置。项目快照需要 Git，本地图解需要 Node.js。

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

主线已依次纳入 AK、AL 的 21 个提交。[维护记录](docs/versions/AM-ORGANIZATION.md)说明合并边界和目录调整。按[版本索引](docs/versions/README.md)可以从具体功能找到实现、回归和当时的源码快照。

- **v1.12.0 源码版** 精简工序头和对话工具栏，加入[硬件学堂](docs/versions/AL-LEARNING.md)。15 节课覆盖 13 个内置工序，包含 10 个交互实验、5 组案例、30 个术语和 30 道练习。
- **v1.11.0 源码版** 加入[来路侧栏、交付卡与本段目录](docs/versions/AK-TRACE.md)。长对话按 20 轮分页，流式文字按帧合并显示，工具进度即时更新。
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
