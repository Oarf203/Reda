# T 系列｜先决定下一步查什么

这套工具回答两个不同的问题：**证据支持什么？现在允许做什么？** 例如，同一个元件报价最低，但封装图与库焊盘脚距不同，就先换封装或换候选，不花预算为该组合跑布线。没有原厂图时保留未知。报价、手册声明、几何预检、原生 DRC、首件签认和实测不是同一件事。

## 从桌面开始

在 Windows v0.2.0 或源码版中打开项目，选择右侧 **动态 → 任务 → 待决定**。项目页和工序页看到的是同一项目级分析，不是给工序代理增加权限。先看「当前工程」的缺失文件、变更、阻断和受影响工序。其余页可载入合成示例，按「只读分析」计算。示例不自动套用到当前工程。编辑器里的输入和答复是临时草稿；切换项目或重新载入面板前请自行保存需要的内容。

| 入口 | 先做什么 | 不代替什么 |
|---|---|---|
| 许愿与参考 | 输入需求，回答最关键的 1–3 个问题，或选「以后决定」。检索候选设计后，可点「复核本地资料」核对当前项目或已缓存材料。 | 自动外发、确认正式规格、授予复用权 |
| 证据与预算 | 改示例中的判据、工况、证据和增量成本。先看硬阻断、根因，再看下一步建议与停止原因。 | 代替人审批，或把置信度当作合格率 |
| [器件与订单](T-PARTS.md) | 核对完整料号、手册原文页、工况、引脚和装配工艺，再比较整单实付、交期、换料和余料。 | 真实性背书、自动换料、采购 |
| [原理图](T-SCHEMATIC.md) | 在既有原生绘图流程使用 design.json 的 schematic 提示。冻结独立引脚意图，核对多端连线、标签和重开后的回读。 | 用排版评分替代网表或人工读图盲评 |
| [层叠与布线](T-STRATEGY.md) | 比较候选层叠和两种引擎的旧顺序与局部优先顺序。预览回到基线只重算，不修改原板。 | 未提供的厂商规则、原生阻抗、温升与时序验证 |
| [铺铜、回流与孔](T-COPPER.md) | 核对已回读的分层填充、回流与隔离，查看违规对象、坐标和孔工艺证据。 | 自动重铺、自动跨域缝合、DFM 签认 |
| [3D 与装配](T-ASSEMBLY.md) | 检查方位、限高、最坏公差与插拔；使用受信任的离线 FreeCAD 适配器复核实体。 | 将占位盒计作真实模型 |
| 扫参试验 | 给 x、y 网格、受限公式、上限、精算预算和误差容限。逐点看反例和未算点。 | 用采样外推连续区间或实物阈值 |

工作台直接输入各模块示例的 JSON 对象，不带 mode。原生 PCB 工程用原来的 `pcb_plan` 或 `hardware_pcb_plan`，在 options 中给 strategy；不传该字段仍走原规划。应用副本走原审批流程，不能用示例的回执替代它。T-08、T-09 在既有原理图流程中，没有独立生成按钮。

## 主代理与 Python

主代理工具 `engineering_decide` 只接受一个 `params` JSON 对象字符串。UI 通过标准输入传递同样的参数，避免把手册、报价和需求写入进程命令行。沿用项目安全策略；分析不会自行联网，参考索引和代理回执仍由原有服务保存。原始回执可用 `evidence_read` 按编号续读。UI 输入最多 512 KiB，代理参数限 64000 字符；结果限 2 MiB，超限需拆分。

```python
from reda.caba import evaluate

wish = dict(mode="wish", text="做一块 Type-C 供电的呼吸灯，单板 10 元以内，尽量小。")
first = evaluate(wish)
print([q["question"] for q in first["questions"]])
second = evaluate(dict(wish, answers={"runtime":"只接线", "pricing":"仅元件，10 块",
                                      "board_mm":"以后决定", "input_v":"5000mV"}))
print(second["unknown"], second["queries"])

for mode in ("decision","parts","strategy","copper","assembly","study"):
    args = evaluate({"mode":mode, "example":True})["example"]
    report = evaluate(dict(args, mode=mode))
    print(mode, report["status"], report["authorized"])
```

项目级调用传入可信的 `project=Path(...)`；不要把根目录放入用户 JSON。组件 API 用于离线开发和测试，从桌面或主代理发起的操作由各自的入口执行权限检查。所有模式返回 `authorized=false`。无证不得进行物理判定。

### T-01、T-02：命题和行动

- `snapshot` 为设计版本。每条 claims 的 id 唯一；target、criterion、condition、unit、assumptions 标识一个离散判据，requires 为依赖，hard 默认真。可提供 scopes 限定证据类型、version 标识判据版本。owner、失效说明等补充描述随判据保存。多个候选不重复增加同一判据的权重。
- 每条 evidence 必须指向一个 claim。给出同版 snapshot、condition、assumptions、version、source、locator、scope 和 direction（support/refute）。可用 upstream 标记转载，expires 限制有效日（UTC）。给定 context 时，证据也必须带同一上下文，例如工具、模型及板厂版本。摘要与声明不证明证据的真实性；枚举的审批和预测记录不能作为物理结论。
- 同一原始来源不投多票；同条件的支持与反驳同时存在时为 conflict。反例只否定对应离散判据。withdrawn 列出撤回编号；撤回上游后，依赖结论失效。重放旧输入可复查旧版本，过期依据按现时重审。上次 revisions 传入 baseline 后能查看变更范围；移除原判据会提示基线改变，不计为进步。比较覆盖率前还要核对 coverage.criteria 和 snapshot 一致。
- coverage.lower 为有支持的判据 ID，upper 为未被否定的 ID。两者均是离散集合，不是连续函数的数学严格界。未决负担为 unknown 与 conflict 的 risk × weight 之和。已经否定的硬性条件仍会阻断，不因未决负担降低而放行。
- actions 的 targets 指向判据。只读动作明确写 access=read；未声明、不可逆或写操作归入 gated。预算 limits 和可选 scales 支持 minutes、money、delay_s、compute、tokens。成本逐项归一后求和。先排硬约束，在同级候选都有概率和依据时按 (概率 × 新覆盖权重 − penalty) / (归一化成本 + ε) 排序，否则优先低成本并显示可能收益范围。已覆盖目标不重复计分。这是滚动启发式，不保证全局最优。
- 每次回执重算。调用者提供已用 state 和预算 budget：attempts、elapsed_s、stagnant 分别约束次数、耗时和连续未增益，spent 记各维开销，signature 与 visited 检测重复，cancelled 和 tool_failed 分开。调度器不执行实验，时间和费用须按真实回执更新。100 次结束仅代表达到限制，即使第 101 次才能找到答案也不写成无解。

### T-03、T-04：反问和扩搜

许愿使用 `mode=wish`。把返回的 replies 作为下次 answers 可按 token 复用没有改变的问题；输入原话有冲突时，答复不能偷偷覆盖原话。答复中的明确电压等仅存于 draft_fields，可用于本地初筛，不会写回验收条目。希望只列问题就不传 local；传 `local=true` 使用已初始化项目及其授权参考根。parts 可给最多 8 个完整订货料号，limit 默认为 4、最大为 8 轮。

同次调用只枚举一次本地资料，复用内容特征。按整机、指定料号、功能和拓扑组织中英文检索词；关键词只用于发现，不是电气证据。未知许可仅限研究，整机证据不足最多进入模块复核。连续两轮没有新增非冲突来源、达到上限或已有整机待审候选时停止。结果仍要核对日期、适用范围和来源。要扩至外部，请在原有「参考检索」中自行核对并授权公开关键词；本面板不接收链接或远程请求。

### T-16：版本门槛与恢复

`mode=project` 每次重读制造视图、工序文件摘要及审批依赖。可传上次 revision 检测工程漂移。面板「绑定板级 DRC 回执」接受 board 对象：source 为已导入或候选工程的相对路径，snapshot 为该工程快照，drc 为可选的 pcb-reports/摘要.json。原生报告必须同时匹配文件名摘要、文档 ID、PCB 字节摘要与快照。通用 P8 签认不能充当同版原生 DRC。首件签认不直接证明实测，production 保持 BLOCKED。此处只给出复核信息；在「文件 → 版本管理」对既有保存点预览差异、恢复到独立副本并重跑检查，不把旧签认复制过去。

### T-17：INV48-CN 对照

```powershell
python -B -X utf8 -m scripts.acceptance.t_replay
python -B -X utf8 -m unittest discover -s tests -p "test_t_*.py"
python -B -X utf8 -m unittest discover -s tests
python -B scripts/check_architecture.py
node tests/ui/test-ui-state.mjs
```

- R10 原模型完整重算 180 点，并与已保存网格逐点比较。20 V、等效压降 1 V 时有 15 个占空比超限点，其中 3 个额定负载点仍有正的功率余量；0.5 V 对应的 15 点未超限。CCM 的条件边界约为 0.61616 V，不适用于 DCM。不得将点数比例解释成可靠性。
- 结构共享试验独立读取 R9 输入，逐点执行 180 次导通模式检查；只共享同一输入电压和压降下且远离切换点的 CCM 占空比。48 次波形计算、132 次复用，180 个占空比与原模型相同。没有共享峰值、损耗或动态性能。**这是单个量的波形调用计数，不是整机或运行时间降幅。**
- 低秩试验默认关闭。首行首列拟合秩一近似，留出点不进拟合；超差回到直接计算。另测变比 21、22、23 和局部异常，逐组对照 81 个点。仅用近似安排精算顺序，不把经验误差当作证明；未算点保留未知。未降低同覆盖成本，不默认启用。
- 固定参考集 24 个条目、20 个已知关键词问题的重排 Top-5 为 20/20，只说明该离线标签集的结果。不是新项目盲测或整机适用率。30 条呼吸灯说法为组合测试，不代表真实用户分布。

## 2026-12-20 本地验收记录

公开源码基线 `4606bc8`，Windows、Python 3.14.2、Node 24.12，未连接外部模型。本文记录的是本轮工作区，不是既有 Release 的结果。

| 检查 | 结果 |
|---|---|
| 全部 Python 单测 | 616 项，611 通过、5 跳过、0 失败。跳过项为原生画布、原生联合复核、LCEDA 工程副本、真实 DRC 和 FreeCAD STEP 往返 |
| 其中新增 T 系列 | 99 项：决策/检索/复验/扫参 20、器件 17、原理图 12、策略 16、铜与孔 15、装配 19。98 通过，1 项 FreeCAD 跳过 |
| 工作台 | 本地调试程序、临时 WebView2 用户目录及模拟服务。八种决策模式、二次反问、11 元合成订单、回流中断、回到基线、模型覆盖率、原有多项目和副本工作流均通过 |
| 静态检查 | 架构检查无违规；变更的工作台脚本语法与 UI 状态测试通过。EDA 的 native.js 为异步函数体，按适配器上下文检查，未在编辑器内运行 |

重跑桌面集成测试会短暂打开调试窗口。以下命令在 Windows PowerShell、已装本地编译依赖的环境执行，使用临时项目，不启用真实 EDA 联动：

```powershell
cargo build --offline --locked --manifest-path shell/Cargo.toml
$env:REDA_PYTHON = (Get-Command python).Source
$env:REDA_CANVAS_DESKTOP = '0'
node tests/desktop/test-workbench.mjs shell/target/debug/reda-shell.exe
```

## 外部验收与剩余范围

上表为接入原生工具前的基线。此前跳过的五项已在各自的原生运行环境补测，见[外部验收与复跑方法](T-EXTERNAL.md)。工程级 DRC 与网表不能覆盖器件供电、工艺或样机验证。真实报价、板厂审单、整板装配和独立读图盲评仍待取证。未完成跨工程族盲测、无匹配误推荐评估及同覆盖总成本统计，不能据此宣称节约 20%。不投板、不上电、不并网。
