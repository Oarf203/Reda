# 打板前验证固件与接线 · Litz 接入提案

**建议先做一件事。** 给定一份工程、一份固件和一条可测的预期，让 Reda 指出哪个引脚的行为与预期不符，并用同一测试复核修复后的副本。第一版只接收用户选定的仿真文件，保留原工程和固件。

本提案面向 Reda v0.4.0（`0e644ad`）。已在 Windows x64 上独立运行 Litz CLI v0.17.0，核对 Litz for EasyEDA v0.8.3 的导出源码。Reda 尚未集成该后端，未在嘉立创 EDA 中安装或运行扩展，也未连接实物。

## 一根线的对照实验

[Litz 官方 blinky 示例](https://github.com/Litz-Sim/litz/tree/v0.17.0/examples/blinky)中，ESP32-C3 的 GPIO8 通过 220 Ω 电阻连接 LED。保持固件、测试条件和器件模型不变，只把电阻的输入端改接 GPIO9，再恢复到 GPIO8。三次均记录串口、LED 断言和数字波形。

| 接线 | 严格结构检查 | 固件测试 | 10 秒仿真窗口内的电阻输入端 |
|---|---|---|---|
| 原始 GPIO8 | 通过 | 6 ms 时已收到启动文本且 LED 亮 | 100 行采样记录，电平交替，周期中位数 200 ms |
| 改接 GPIO9 | 通过 | 收到启动文本，2 s 内未观察到 LED 亮 | 只有初始高阻态 `z`，没有后续跳变 |
| 恢复 GPIO8 | 通过 | 6 ms 时再次满足两项断言 | 波形 CSV 与原始版本逐字节一致 |

以上均为仿真时间。**结构检查无法判断固件打算驱动哪根线。** 串口启动成功也不足以证明 LED 支路工作。示例中的 `expect_state` 在第一次亮灯后即可满足，验证闪烁频率还需要独立观察多个完整周期。高阻态不能按低电平计入占空比。

对这个已知由改线引入的故障，建议 Agent 给出以下报告。

> 固件已启动。预期 GPIO8 驱动 LED，当前 R1 的 1 脚接在 GPIO9，仿真 2 秒内未观察到 LED 点亮。请先核对引脚分配表。若保留当前固件，可在候选副本中把 R1 的 1 脚接回 GPIO8，再复跑亮灯和周期检查。

在真实项目中，若设计意图尚未确认，需同时保留「调整接线」和「调整固件引脚配置」两个选项。一次失败不足以决定修改哪一侧。

## 建议的工作流

| 阶段 | Reda 的职责 | 继续执行的条件 |
|---|---|---|
| 画板前 | 从[工程理解](../versions/Z-UNDERSTANDING.md)取位号、引脚、网络及版本，对照 Litz 板卡和器件映射 | 关键器件有明确模型，电源、复位、时钟和目标信号可追溯。缺项列为未验证 |
| 固件启动 | 在独立目录中核对固件与板卡，先检查连线，再运行有期限的断言 | 区分配置错误、模型不匹配、固件未启动和功能断言失败 |
| 波形诊断 | 比较驱动端、负载端与串口记录，保留探针、时间窗、单位及原始数据 | 样本不足、探针失配或高阻态单列。频率至少观察三个完整周期 |
| 候选修复 | 将故障位置和证据交给[决策中心](../versions/VW-CABA.md)，展示变更前后引脚或固件差异 | 用户确认意图和写入范围后才能生成工程副本。保留原始基线 |
| 打板前 | 固定工况、探针和断言，重跑受影响项并核对工程版本 | 分列固件行为、模拟电路、ERC、PCB DRC 和实测状态。功能仿真不授予制造许可 |

首选演示是 **ESP32-C3 加 LED**，随后增加 I²C 设备无应答、PWM 频率偏差等可注入故障。已有两个样板适合用于验证边界。

- **BREATH-555 R3** 使用 TLC555、TLV9002 和 TP4056。此次 CLI 目录检索可见 `litz-ne555`，未找到这三个精确型号。保留现有 [ngspice 定时与容差分析](../../reda/simulation/__init__.py)，不自动替换器件模型。
- **INV48-CN R10** 目前提供[主机控制模型](../versions/Q-AUTOMATION.md)和[布线评审](../../projects/INV48-CN/R10/README.md)。先确定目标 MCU、定时器、ADC 触发和故障输入模型，再验证固件。实物和高压安全仍未验证，禁止据此投板、上电或并网。

## 接口与兼容性

优先复用现有 [仿真工具](../../reda/core/contracts/operations.py)和[结果目录](../../reda/simulation/report.py)。以下为建议接口，当前 `sim_plan` 和 `sim_run` 仍使用 ngspice。

1. **先读结果。** 在仿真记录中导入 Litz 的测试报告和波形，标明来源为外部导入。扩展的 [CSV 导出](https://github.com/Litz-Sim/litz-easyeda/blob/v0.8.3/src/engine/exports.ts) 使用 `probe,point,time_ns,kind,value`，CLI 则以 `time_ns` 开头，每个探针独占一列。按表头分开解析，保留模拟值与数字态的区别。导入记录不计作 Reda 已重跑。
2. **再接执行。** 为仿真计划增加可选的 `backend=litz`，默认保持 ngspice。只接受结构化板卡映射、固件、探针和断言。在临时目录生成运行输入并限制耗时、数据量和允许的命令。首版不启动编译配方、网络桥或外部插件。
3. **最后做复验。** 记录工程快照、接线图、固件、模型锁文件、引擎版本、测试和探针摘要。变更任一输入后将旧结论标为 `STALE`。有明确功能反例时标为 `FAIL`，兼容性或证据不足时标为 `UNVERIFIED`。只对已验证的断言给出通过结果。

### 实测发现的三个兼容点

| 情况 | 观察 | 接入时的处理 |
|---|---|---|
| 扩展导出配置 | 依照 [v0.8.3 的导出函数](https://github.com/Litz-Sim/litz-easyeda/blob/v0.8.3/src/engine/exports.ts) 构造仅有 `[project]` 的单板配置。固件文件存在，`check` 通过，`test` 提示板卡缺固件 | 在独立副本中改用官方示例的 `[sim].firmware`、对应闪存参数并补充断言，已复测通过。多板配置另验 |
| 模型锁文件 | v0.17.0 示例随附的 `litz.lock` 与同版本 Windows CLI 的板卡、LED、电阻模型摘要均有差异。严格检查通过，测试退出 1，标准输出为空 | 同时读取退出码、标准输出和错误输出。保留原锁，单独报告差异。不得静默更新原工程的锁文件 |
| 采集到时 | 三次 `run` 均在 10 秒仿真上限返回 42，仍有波形文件。改线后的 `test` 因断言超时返回 1 | 将采集结束原因与断言结果分列。42 只标明到达时间上限，不能据此认定通过或失败 |

## 怎样复跑

使用 [Windows x64 CLI v0.17.0](https://github.com/Litz-Sim/litz/releases/tag/v0.17.0) 和同标签的示例。先用含原锁文件的示例副本检查模型差异。为复现表中对照实验，另建空目录，仅复制 `diagram.json`、`litz.toml` 和 `firmware/blinky.bin`，保持文件层级。让首次测试生成独立的锁文件，将它复制给另外两组。保留原始样例不变。

在每组的独立目录中运行下列命令。第二组只将 `diagram.json` 中连接 `r1:1` 的 `esp:GPIO8` 改为 `esp:GPIO9`，第三组将该连接恢复。探针和测试断言始终不变。即使第二组断言失败，仍需运行波形采集。

```powershell
litz --version
litz check . --strict --json
litz test . --json
litz run . --probe drive=esp:GPIO8 --probe load=r1:1 --scope trace.csv
Get-FileHash -Algorithm SHA256 -LiteralPath trace.csv
```

| 本次对照记录 | SHA-256 |
|---|---|
| Windows x64 发布压缩包 | `881974049dd2049aee07370e06822a60ba579cc9e34b18e6e260427ccf08c95a` |
| 三组共用的固件 | `5d5e228d3f48d2d59b3182c8a20848d42388d9a2a4ad51036f0730f24a45688b` |
| 实验生成的模型锁 | `40e13c829e922af320f8451fd448d5be5798bc7adfb37cd7740b2041ec7a21cd` |
| 原始与恢复后的 CSV | `95d27b66872f29b52ba8053fcebfe128a08cc3f346f7c3028b43bdba1f832970` |
| 改接 GPIO9 后的 CSV | `74d6af460e82204cff97290917a9c429ce2b7ee877c62bb94e432db56f7300a0` |

## 扩展开发的选择

- 已支持的 MCU 优先复用板卡模型。只缺外围器件时，先评估 `litz:part` 接口。
- 若必须支持新的 MCU，可按[虚拟芯片指南](https://docs.litzsim.top/#/chips)评估由板卡清单、板载电路和 WebAssembly 组件组成的 `litz:mcu` 模型。
- 新指令集或原生执行后端才涉及 [ISA 核心开发](https://docs.litzsim.top/#/cores)，需实现总线、解码器、执行循环、外设和适配层。第一阶段无需自研内核。

[嘉立创 EDA 扩展广场](https://jlc-ext.com/item/eda_xearyqaps/litz-easyeda) · [扩展源码](https://github.com/Litz-Sim/litz-easyeda/tree/v0.8.3) · [Core 与 CLI](https://github.com/Litz-Sim/litz/tree/v0.17.0) · [CLI 参数和退出码](https://github.com/Litz-Sim/litz/blob/v0.17.0/docs/cli.md) · [官方文档](https://docs.litzsim.top/)
