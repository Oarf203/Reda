# Reda 文献核查：哪些结论可以进入下一轮决策

研究记录，2026-12-21。基线为 `372760a` 之后、引入 Y 系列之前的 V/W/X 实现。后续实验见[调度方案、反例与复现实验](Y-PROPOSAL.md)。

**结论：先把“要回答的问题”变成可执行的检查范围，再优化单个求解器。** “有没有一个反例”“有没有一个可行候选”“哪个候选更好”“能否制造放行”是四个问题。第一个可能只需要一个工况，最后一个必须核对全部适用的签核义务。不能共用一个停止条件。

## 1. 阅读范围和证据强度

本页对照公开文献、Reda 的[参考检索](../../engineering/REFERENCES.md)、[布局布线记录](../../methods/布局布线方法.md)、[视频笔记](../../refs/pcb/pcb-trace-rules.md)、两个归档工程、V/W/X 与 PCB 实现，以及两个上游项目的研究记录、版本化资料和关键源码。笔记、截图和书目元数据不替代原论文。

- **正文**：读了与判断相关的原文、公式、图表或代码，不表示逐页复现所有实验。**摘要**：只用于界定问题。**书目**：只核实题名、作者或出处，不作为实现正确性或性能依据。下文“建议”均为 Reda 的工程推论。
- 通过 Crossref 核对期刊和会议论文的 DOI 与题名。书目登记只说明出处可查，不能证明具体技术结论。
- 第二轮阅读按决策价值排序：能否跳过没被请求的工作？怎样证明复用安全？何时值得提升求解精度？只有书目的条目不进入本轮默认实现。没有引入外部代码、数据集或供应商工程。

## 2. 三篇直接改变设计取舍的补充文献

| 原文与定位 | 可迁移的机制 | Reda 必须另行解决的条件 |
|---|---|---|
| Hammer 等，[Adapton，PLDI 2014](https://matthewhammer.org/adapton/adapton-pldi2014.pdf)，正文第 2、8–10 页 | 输入变化先标记依赖可能失效；外部真正请求结果时才沿依赖求值。记录实际读取的输入，而不是预设所有可能的边。 | 计算依赖图和电气连接图不是同一个图。电路有反馈、共享地与循环，不能直接当成无环计算图。依赖维护本身也消耗内存和时间。 |
| Mokhov、Mitchell、Peyton Jones，[Build Systems à la Carte，ICFP 2018](https://www.microsoft.com/en-us/research/wp-content/uploads/2018/03/build-systems.pdf)，§4、正文第 14 页验证轨迹 | 分开决定“先运行谁”和“是否需要重算”。记录任务读取的依赖指纹；重新计算后若输出等价，可停止向使用该输出的下游传播。 | 等价必须针对下游实际读取的字段。数值相同但来源、适用工况或证据等级改变时，几何可不变，证据和报告必须更新。 |
| Schulte、Stuckey，[Efficient Constraint Propagation Engines，TOPLAS 2008](https://www.gecode.org/papers/SchulteStuckey_TOPLAS_2008.pdf)，正文第 32 页分阶段传播示例 | 按事件唤醒不同阶段，廉价阶段有时已能决定较贵的阶段无须运行。 | 各阶段必须声明能回答哪个问题。估算只能筛选或排序；不能仅因估算好看就跳过必需的独立检查。 |

三个机制互补：需求决定计算范围，依赖决定哪些结果过期，阶段契约决定何时能停。**不需要先引入一个全局重型求解器。**

## 3. 公开研究对 CABA 的适用范围

| 公开来源与查阅深度 | 对 Reda 的意义与边界 |
|---|---|
| 版本空间，书目：[Mitchell 1982](https://doi.org/10.1016/0004-3702%2882%2990040-6)、[Sablon 等 1994](https://doi.org/10.1016/0004-3702%2894%2990090-6)、[Hong 与 Tsang 1997](https://doi.org/10.1109/69.591457) | 不要把按一般性排序的 S/G 集合当作电压、温升的数值上下界。更换器件和改变布线顺序通常不可比。有限候选集、数值包络、证据覆盖分开维护；输入撤销后允许重新开放候选。 |
| [GRASP 原文](https://ics.uci.edu/~dechter/courses/ics-275a/fall-2001/project/grasp.pdf)（[DOI](https://doi.org/10.1109/12.769433)），冲突诊断、非时间顺序回溯；[Rodler 证明](https://arxiv.org/abs/2001.01835v3)（[期刊版](https://doi.org/10.1007/s10462-022-10149-w)），定理 1，正文 | 冲突依赖不保证是最小解释。QuickXplain 在单调谓词和可靠判定器下能找出**按包含关系不可再删**的子集，不保证条数最少。固定背景先检查；超时、缺输入、启发式未布通都不能当作“不一致”。此时只给冲突线索，不学永久禁令。 |
| [Apt 与 Zoeteweij](https://arxiv.org/abs/cs/0607016)（[DOI](https://doi.org/10.1007/s10601-007-9017-9)），正文 §12 与边界一致性讨论 | 论文对象是整数区间和收缩规则。Reda 目前是表达式外包络与有限角点见证，不是通用约束传播器。比如同一个 x∈[0,1]，直接区间计算 x−x 得 [−1,1]，实际恒为零。跨界包络不能单独作反例；相关变量不能随意拆开。 |
| [Chernoff 1959](https://doi.org/10.1214/aoms/1177706205)，书目；[Vershinin 等 NHSHT](https://arxiv.org/abs/2509.11632)，正文式 (8)、引理 1 与定理 1 | 在指定的互斥假设、观测分布、正成本和错误约束下，比较混合策略相对最难区分备择的期望 KL 与期望成本之比，不是把各动作单次比值取平均。Reda 的多个判据可同时为真，历史样本有选择偏差。当前只能说“预计能解除哪些阻断”，不能称严格 EIG，更不能把论文仿真的节省比例移植到 Reda。 |
| [NS-Place](https://arxiv.org/abs/2210.14259)（[会议版](https://doi.org/10.1109/ASP-DAC52403.2022.9712480)），正文算法、表 III | 先让网络在布局上更易分开，再做局部合法化；用 14 块板和实际试布指标评估。先试成本低的网络重叠、焊盘逃逸和局部密度指标，再看它们能否预测 Reda 的试布失败。不能单看 HPWL，也不能以单项代理分数淘汰唯一可布候选。 |
| [TimberWolf](https://doi.org/10.1109/JSSC.1985.1052337)、[含障碍的 sequence-pair](https://doi.org/10.1145/267665.267675)，书目 | 仅作后续局部布局的备选方向。必须先验证固定器件、旋转许可、禁布区、已有走线和结构边界的表示是否完整；不能直接替换现有布局器。 |
| [PathFinder](https://doi.org/10.1145/201310.201328)、[FLUTE](https://doi.org/10.1109/TCAD.2007.907068)、[Albrecht 多商品流](https://doi.org/10.1109/43.920691)、[Tang 等综述](https://doi.org/10.1109/ACCESS.2020.2986138)，书目 | 三个不同瓶颈：反复争用、多端网络拓扑、全局通道容量。只有日志分别显示这些瓶颈时才进入下一轮精读和对照。不能把 FPGA 资源图、无障碍直角树或松弛模型直接当 PCB 可制造路线或带约束的严格下界。 |
| [因子图](https://doi.org/10.1109/18.910572)、[随机网络演算](https://doi.org/10.1145/1151659.1159929)、[SMT 时序精化](https://doi.org/10.1109/MEMCOD.2007.371227)、[统计眼图](https://doi.org/10.1109/ACCESS.2023.3336568)，书目 | 留作专项研究。没有联合分布就不对重复引用叠加置信度；没有到达/服务模型就不推时延界；有限时域不能声称覆盖全部状态；眼图估计不能当实测。 |
| [Fei、Minzer、Wang TR26-179](https://arxiv.org/abs/2610.12378)，摘要；[Khot 综述](https://doi.org/10.1109/CCC.2010.19)，书目 | 近似困难性不等于逻辑不可判定，也不表明当前板子一定难。忙碌海狸、博弈难度、张量嵌入均不作预算、停止或放行依据。 |
| [MARGO: Multi-Agent RTL-to-GDSII Orchestration](https://doi.org/10.1109/SMACD70206.2026.11647758)，书目 | 该研究面向 RTL 到 GDSII 的编排，不能作为 Reda 已实现 PCB 自动闭环的验证证据。 |

代码对照：[冲突根与失效传播](../../../reda/caba/conflicts.py)、[包络与角点](../../../reda/caba/boundaries.py)、[历史成本排序](../../../reda/caba/planner.py)、[找反例与完整扫描](../../../reda/caba/study.py)。现在能做的与论文中更强的性质要分开命名。

## 4. 读参考项目本身，也追它们引用的材料

### easyeda-agent

- [v1.27.0 受限联合搜索源码](https://github.com/zhoushoujianwork/easyeda-agent/blob/v1.27.0/pkg/pcbsolve/solve.go)：检查请求、限制候选和总状态，记录搜索是否耗尽、是否完整。Check 重新绑定基板和请求。值得借鉴的是**候选通过与搜索完整分开记录**，不是照搬 1–3 的配额。
- [有限参照测试](https://github.com/zhoushoujianwork/easyeda-agent/blob/main/pkg/pcbsolve/finite_oracle_test.go)与[原理图自动连接](https://github.com/zhoushoujianwork/easyeda-agent/blob/main/internal/app/cmd_sch_autoconnect_run.go)：小模型穷举用于测试；已接目标网的引脚无需再规划，异网冲突不能静默覆盖。不能推断任意板可完整枚举。
- 从[布局求解研究记录](https://github.com/zhoushoujianwork/easyeda-agent/blob/main/docs/pcb-layout-solver-research.md)追到 NS-Place、[Cypress](https://www.csl.cornell.edu/~zhiruz/pdfs/cypress-ispd2025.pdf)、[OpenROAD 全局布局](https://openroad.readthedocs.io/en/latest/main/openroad/gpl/README.html)与 [TI SLLA414A §3.4–3.5、§4.2](https://www.ti.com/lit/an/slla414a/slla414a.pdf)。前两者分别启发可布性评价、固定关键件后处理其余器件；OpenROAD 默认用 RUDY 估计拥塞，可改用更贵的 FastRoute；[全局布线接口](https://openroad.readthedocs.io/en/latest/main/openroad/grt/README.html)也区分增量更新与全局运行。芯片的布线资源模型不能直接当成 PCB 验收规则。TI 的具体接口指导也反驳“高速一律走内层”的写法。应先看参考面连续性和接口要求。

### kicad-tools

- [v0.30.0 布线指南](https://github.com/2AMLogic/kicad-tools/blob/v0.30.0/docs/guides/routing.md)明确要求跨区域网络有同网边界铜才能局部接续；保留铜仍受自身网络类别净距约束。自动分区在该版指南中列为计划。对 Reda 的启发是：**先证明边界条件齐全，再缩小范围**。
- [布局锚点审计](https://github.com/2AMLogic/kicad-tools/blob/main/docs/placement-pad-anchoring-audit.md)区分中心、真实焊盘以及试布评价。审计时的库接口不等于 CLI 主流程已启用；不能从估计值变化推断真实布线改善。[编排源码](https://github.com/2AMLogic/kicad-tools/blob/main/src/kicad_tools/router/orchestrator.py)中的策略选择也不等于所有路径都有同一严格复验。
- [项目的 OmniLayout 研究笔记](https://github.com/2AMLogic/kicad-tools/blob/main/docs/research/omnilayout-recon.md)、[OmniLayout v2 §4、附录 B.2](https://arxiv.org/html/2607.03261v2) 和 [OmniRouting v1](https://arxiv.org/html/2608.04434v1)：分别记录能否解析、几何是否合法、网络是否连通、必要焊盘是否接通。无输出、超时、解析失败都不能从分母中消失。只借评测设计，不导入样板或假设可再分发。

版本化链接用于定位；main 链接为查阅时的线索。若以后移植，先固定提交、逐文件审计许可和依赖。本次仅比较设计，不将上游测试当作 Reda 的通过记录。

## 5. 真实工程比算法名更能限定适用范围

| 案例 | 原始资料与观察 | 对检查和失效范围的要求 |
|---|---|---|
| BREATH-555-R3 | [BOM 第 14 行](../../../projects/BREATH-555-R3/fab/R3-bom.tsv#L14)、[实际网表](../../../projects/BREATH-555-R3/checks/actual.json#L297)、[TI SLFS043K §5.3 和订购表](https://www.ti.com/lit/ds/symlink/tlc555.pdf)：U2 为 TLC555QDRG4，BAT 3.0–4.2 V 不在 Q 级推荐的 5–15 V 内。 | 最低成本动作是核实完整料号、引脚和供电域。否定“推荐工况覆盖”，不是断言一定无法启动。不得用同系列首页宽范围、仿真或 DRC 消掉冲突。 |
| INV48-CN | [需求](../../../projects/INV48-CN/spec.md)和[原检索记录](../../../projects/INV48-CN/refs/refs.md)。[TIDUAY6E](https://www.ti.com/lit/ug/tiduay6e/tiduay6e.pdf) 第 44 页表 8 的 50.339 W、约 91.96% 是该参考功率级特定工况；第 45 页图 45 正文写 ADC，标题、图注写 SDFM。 | 功率接近不意味着 20–30 V 输入、48 W 整机、整流负载也满足效率要求。采样方式标“来源内部冲突”，只冻结依赖该描述的结论，不污染独立的表 8。 |
| 相似但不能直接复用 | [TIDUB21D](https://www.ti.com/lit/ug/tidub21d/tidub21d.pdf) 是并网模式；[TIDM-SOLAR-DCDC](https://www.ti.com/tool/TIDM-SOLAR-DCDC) 输入 200–300 V；原检索未能打开的 [Microchip AN1279 Rev. B](https://ww1.microchip.com/downloads/aemDocuments/documents/OTH/ApplicationNotes/ApplicationNotes/01279B.pdf) 本次可查，见第 2、38、69–73 页。 | 电流失真和电压失真不能互换。AN1279 的 1 kVA、34–45 V 系统只借测试组织方式；不能把其阻性满载数据当作本项目实测。原检索历史不改写。 |
| 本地布局布线复盘 | [方法记录](../../methods/布局布线方法.md#14-机器能帮到哪一步)曾记 HPWL 下降约 45% 但器件挤到一侧；事后加宽、移动已接线器件也曾引入净距或连通问题。 | 历史观察不是现版本基准。线宽、回流、锁定和制造能力必须在求解前进入约束；移动必须考虑旧位置和新位置。 |

给证据记录增加的最少语义是：来源及修订、表/图/行定位、原文摘要指纹、适用对象和工况、单位与量词、依赖、核实状态。一条事实变化只使读取它的判据过期。未核实的旧版事实不能自动升级为新板签核。
