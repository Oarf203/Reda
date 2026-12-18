# Reda · 立创 EDA 许愿式硬件开发 Agent

Reda 是一个 Windows 桌面工作台，把“我想做一块什么板”拆成 13 道有验收依据的工序。一个项目对应一个文件夹、一个主代理对话。展开项目后，每道工序有自己的代理、工具、对话和记忆。

**源码导航**：[逐文件说明与本地数据位置](docs/FILES.md) · [B1–B10 模块边界与回归检查](docs/ARCHITECTURE-B1-B10.md)。

**[工程视图与多项目工作台](docs/ENGINEERING-VIEW.md)**　左侧切换项目和工序，中间对话，右侧查看可缩放的 PCB 或原理图。支持立创 EDA 临时副本联动、器件引用、物料与拓扑检查、双板对比和复用计划。「全部项目」和「全部任务」可管理项目分组、后台任务、模型分配与费用。

[S9 至 S21 工程工具与 H5、H6 接口](docs/HARDWARE-IR.md)覆盖统一工程模型、模块组合、八维参考评分、候选副本编辑、回读及恢复。

**[单相全桥逆变器分析](docs/INVERTER.md)**　在源码版「设计工具 → 设计流程 → 逆变器分析」运行 `@demo`，可查看 48 W 合成示例的损耗预算、SPWM 与数字 PI、负载波形、LC 容差扫描和实测验收缺口。

**[模块库与自动组合](docs/SYNTHESIS.md)**　在源码版打开「工程视图 → 分析 → 对比与复用」，从多个工程提取模块、核对接口和物料，在预算内选择候选并保存经过回读的逻辑网表。

**[G1–G14 原生原理图设计](docs/SCHEMATIC-G1-G14.md)**　原理图工序支持嘉立创真实器件、模块展开、自动分页布局、原生画布绘制、关后重开和 PCB 逐焊盘回读。逻辑草案只供器件预审。

**[INV48-CN 48 W 离网逆变器预研](projects/INV48-CN/README.md)**　包含嘉立创 EDA 主板工程、候选 BOM、布线审查页和控制仿真。R10 主板已布通，整机性能与高压安全仍未验证，禁止据此制造或上电。

**[K1–K10 技能引擎](docs/SKILL-ENGINE-K1-K10.md)**　在「技能与插件 → 技能库」预览和启用 16 个硬件技能，按代理查看反馈。支持本地 SKILL.md 导入、依赖组合、数值计算、离线评测和版本回退。

**[PCB 布局布线与 FreeCAD 协同](docs/PCB-DESIGN.md)**　在源码版安装 `requirements-pcb.txt` 后打开「工程视图 → 分析 → PCB 布局布线」。可预览分层走线、规划叠层、比较候选、在副本上复验并调用立创原生 DRC。已发布的单文件版不含本次新增功能。

**参考检索**　在「设计工具 → 参考检索」搜索本地工程和 TI 目录，可按需加搜 GitHub。支持分析拓扑、排除供电冲突、对比评分和生成待复核的 `refs/refs.md`。详见 [S1 至 S8 使用说明](docs/REFERENCES.md)。

选中主代理或工序即可从「技能与插件」打开技能库和插件库。工序头的「⋯」菜单或右键左栏可将项目或自定义工序移入回收站，在「工作区设置 → 回收站」恢复。「工作区设置 → 安全中心」管理操作策略、云端模型授权和审计记录。Ctrl+K 打开命令面板。

E1 首版：在「模型设置 → 编辑 → 工具调用与执行预算」选择文本 JSON 或原生 Function Calling（单步一个工具）。默认最多调用 12 次工具、运行 300 秒。Token 和费用预算按单个代理的一轮请求统计，在步骤间检查，不能作为供应商账单硬上限。原生调用已用模拟接口验证。

## Windows 单文件版

[下载 Reda.exe（Windows x64，13.3 MiB）](https://github.com/Oarf203/Reda/raw/3a79ee750634ddd2acb8a72ef34f5025d3957263/Reda.exe)

SHA-256：`c9b05d26a0a54616b4dce98cccc5c1f6d035f500dfc11721b48550110eab073c`

双击 `Reda.exe` 启动。Windows x64 需要 WebView2 和 .NET Framework，内置 Python 运行时。首次启动的模型列表为空。通过「模型设置」添加供应商，创建项目时可选统一继承或已保存的自定义模型方案。

「工作区设置 → 壁纸」可切换三套外观。右侧面板提供文件、证据和动态，中央对话草稿按项目和工序分别保留。

| 液态玻璃 | 像素风格 | 方舟风格 |
|---|---|---|
| ![液态玻璃](docs/proofs/wall-glass.png) | ![像素风格](docs/proofs/wall-pixel.png) | ![方舟风格](docs/proofs/wall-ark.png) |

## BREATH-555 R3 单节锂电呼吸灯

[下载完整工程包](hardware/BREATH-555-R3.zip) · [工程与接线](hardware/BREATH-555-R3/) · [制造文件](hardware/BREATH-555-R3/fab/) · [验收记录](docs/验收报告.md)

TLC555 产生缓慢变化的定时电压，TLV9002 缓冲该信号并调节红色 LED 电流。按标称值计算，一个呼吸周期约 **4.23 秒**。Type-C 接口提供 5 V 输入，TP4056 的充电电流设计目标约 200 mA。需另配带保护板的单节 4.2 V 锂电池包和 10 kΩ NTC 探头。

![BREATH-555 R3 电路板](hardware/BREATH-555-R3/fab/R3-board.png)

**首件评审版**。35 个器件、104 个逻辑引脚，网表与预期接线一致，PCB DRC 为零违规。原理图保留 7 条警告。呼吸效果、温升、充电终止和温度保护都还需要实测。J2 电池座与 J3 探头座同型，接线前务必核对极性。

本版用嘉立创 EDA 专业版 CLI 和专用脚本完成改版。Reda 用这些文件做离线复核，独立完成全流程设计的验证仍在[计划](docs/PLAN.md)中。

## 当前能做什么

| 能力 | 在 Reda 中的用法 |
|---|---|
| 项目统筹与工序执行 | P0 主代理支持同步派工与后台只读分析，任务可查看、取消和重试。插入自定义工序后按当前显示编号派工。 |
| 模型接入 | 在供应商卡片中保存和切换 OpenAI Chat Completions 兼容配置。工序可以指定模型或继承项目主代理。支持流式文本和供应商上报的输入 token、缓存命中统计。 |
| 对话与交接 | 每道工序独立续聊，支持压缩、交接开新段和只读归档。历史可检索，跨段派单回执按任务 ID 投递。 |
| 需求变更与经验复用 | 需求和设计结论按版本引用。下游可以提出变更，主代理页面支持采纳或驳回，并跟踪受影响工序的复核。闭环后可保存带条件、例外和证据的经验卡。 |
| EDA 检查与写入 | 读取文件夹格式 `.eprj3` 工程的 PCB 器件、坐标、焊盘和网络。默认 P5 比对接线意图与网表，P9 核对 DRC 报告。官方 CLI 移动器件前保留恢复副本，保存后核对位置和网络差异。 |
| [电路拓扑](docs/topology.md) | 工程索引和工序代理可按位号、引脚或网名查看支路证据，输入 `U1.2 -> GND` 追踪同网或电阻路径。支持离线分析 ENET 网表。 |
| 文件与版本 | 右栏预览项目文件，可跳转到工序目录。每个项目可选择仅保留当前文件，或手动保存本地 Git 快照、查看历史内容。 |

界面默认使用 P1–P13，命令行检查器沿用固定名称。供电、功耗、封装、布局与制造包的只读检查和输入示例见[开发路线](docs/ROADMAP.md)。在 Windows 构建环境执行 `python scripts/build-portable.py` 生成 `dist/Reda.exe`。

## 先跑一个离线案例

在仓库根目录用 Python 3.11+ 执行以下命令，无需模型密钥。

```powershell
python -m reda.engine check P4-netlist --netlist examples/breath555/pins.enet.json --intent examples/breath555/intent.json
python -m reda.engine check P8-drc --report examples/breath555/pcb-drc-pass.json
python -m reda.engine check P8-drc --report examples/breath555/pcb-drc-fail.json
```

第一条核对 R3 的 104 个逻辑引脚。后两条分别返回R3 零违规和旧版保留的单条间距违规反例。检查器以退出码 `0` 表示通过、`1` 表示发现差异或违规、`2` 表示输入无法验证。[样板验收报告](docs/验收报告.md)

## 启动桌面开发版

Windows 需要 Python 3.11+、Rust/Cargo、MSVC C++ 构建工具和 WebView2。以下命令在源码根目录运行。

```powershell
cargo run --locked --manifest-path shell/Cargo.toml
```

在左侧创建项目，再用「模型设置」填写 API 基址、模型 ID 和密钥环境变量名。首次启动的供应商列表为空。保存自己的配置并点击「设为默认」后即可发起模型请求。要实际操作 EDA 工程，需要安装带 `lceda-pro` CLI 的嘉立创 EDA 专业版。项目文件的 Git 快照功能需要本地 Git。

## 验证范围

运行 `python -B -m unittest discover -s tests -v` 可复跑引擎回归。测试覆盖代理路由与工具权限、项目隔离、对话归档、变更回派、检查器和 Git 快照，模型协作用例使用模拟响应。BREATH-555 R3 已通过官方 CLI 生成 Gerber、BOM 和贴片坐标表，首件实物验证仍待完成。[测试](tests/) · [制造文件](hardware/BREATH-555-R3/fab/) · [技术设计](docs/DESIGN.md) · [实施记录](docs/IMPLEMENTATION.md)

## 许可证

[MIT](LICENSE)
