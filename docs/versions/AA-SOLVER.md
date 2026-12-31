# AA 分级求解与独立复核

[试算](#先试一轮不改原板) · [选择求解档位](#aa-0105--求解契约) · [等价条件](#aa-0614--检索和等价) · [局部求解](#aa-1524--局部求解) · [保护对象](#aa-2531--实验调度与保护) · [复现实验](#aa-32--复现与验收)

本页记录 AA 专题的离线求解、候选副本与保护条件。核对某个结果时，先确认输入快照、选择的档位和独立回放记录。需要从四层同步空板生成新候选时，请查阅 AJ 专题。

2026-12-22 · 从 v0.4.0 起提供，可选。编号详见 [改动表](../CHANGES.md)。

## 先试一轮，不改原板

1. 工作台打开 PCB 分析。在「求解档位」选择自动、轻量、标准或完整，再点「重新计算」。留在「按当前规则」且规则里不填 `solver` 即为旧路径。
2. 查看原板、候选、复核、线长与过孔边界。展开“保护对象与独立回放”“拓扑参考与语义建议”“冲突与下一步验证计划”。已通过的是声明范围内的离线模型，不等于原生 DRC、实测或生产放行。
3. 仅在确认后生成独立候选副本；写入前重跑同一来源、快照和选项，读回后再次核对。原板不被替换；要撤销，重新打开原板。中断后不要重放结果未对账的写操作。没有逐搜索节点的持久化断点。
4. 不用工程文件时，在决策中心「层叠与布线」运行示例，再点「分级求解预览」。返回基线只预览恢复，不写文件。

命令行合成例：

```powershell
python -B -X utf8 -c "from reda import caba; from reda.pcb import strategy; x=strategy.example(); x['options']['solver']={'mode':'standard','near':[['J1','C1']]}; r=caba.evaluate(dict(x,mode='strategy')); print(r['solver']['status'],r['solver']['bounds'],r['solver']['next']['sequence'])"
```

在已有 PCB 选项中合并以下字段。示例位号只适用于上述合成板。默认保留原有 strategy、电气约束和布线预算，不把假想工艺写回基板。

```json
{
  "solver": {
    "mode": "standard",
    "objective": "balanced",
    "candidates": 8,
    "rounds": 3,
    "experiments": 6,
    "constraints": {"layers": 2, "input_v": 5},
    "cases": [{
      "id": "example-01",
      "parts": {
        "J8": {"role": "connector", "pins": {"1": "S"}},
        "C9": {"role": "bypass", "pins": {"1": "S"}}
      },
      "constraints": {"layers": 2, "input_v": [4,6]},
      "groups": [["J8","C9"]],
      "near": [["J8","C9"]]
    }],
    "proposals": [
      {"kind": "propose_functional_grouping", "refs": ["J1","C1"]},
      {"kind": "suggest_relative_placement_constraint", "refs": ["J1","C1"]},
      {"kind": "suggest_routing_strategy", "nets": ["ADC"]}
    ]
  }
}
```

## AA-01～05 · 求解契约

- [Portfolio](../../reda/pcb/solver.py) 每次预览创建，使用本轮快照。自动档考虑焊盘数、密度、活动器件、关键网、层数、差分及约束数量。轻量、标准、完整的候选上限为 3/8/16，额外协商轮数上限 1/3/5；轻量默认不启用拥塞协商。实际还受原有 iterations、工艺试算、总搜索步、取消和提前停止限制。
- `budget` 是 options 下的搜索步数；Y 的 `adaptive.budget.steps` 可以再收紧。求解器的 `experiments` 是后续计划的独立成本单位，设 0 仅出待办。可选 `time_ms` 在试算、布局和路由之间检查，不抢占运行中的原子操作，不中断必要复核。不要当作硬实时保证。
- 默认目标 balanced 依次看失败、开路、未知、过孔、线长、加权包围盒半周长和编辑量。也可设 length、vias 或 changes。硬性失败不以成本抵消。
- [注册表](../../reda/pcb/solver_registry.py) 内置 A*、通道与协商路径。显式 `adapter` 仅限同一可信宿主上下文用 `bind(name, propose)` 绑定的离线适配器。输入为独立几何及规则副本，输出限定为 snapshot、status、spent、steps，操作只允许走线或加孔。不得从用户 JSON 导入模块、运行命令或赋予工具授权。外部进程的隔离、超时由宿主执行；本轮仅在内存测试适配器，不捆绑商业或第三方求解器。
- [边界](../../reda/pcb/solver_evidence.py) 的长度以 mil 计，固定铜是所选编辑模型的条件下界；无缺证且独立回放合格的候选才给对应上界。HPWL 不是通用下界。FEASIBLE 仅指候选满足离线检查，UNKNOWN、TIMEOUT 都不是不可行证明。外部 OPTIMAL 和 INFEASIBLE 只是回执，不能自动升级为整板结论。验证差异为 CHECK_FAILED，非法契约在入口拒绝。

## AA-06～14 · 检索和等价

[本机案例](../../reda/references/topology.py) 是显式内存对象，不扫描项目目录。

输入先核对已声明的工况范围和类别，再按拓扑、角色相似度排序。局部连接、角色、引脚和网络类型须匹配，不能唯一映射时拒绝。双方均无条件时只可给结构建议。只把分组和相对关系作为软偏好，保留命中、拒绝原因及来源。无自动收集、模型训练或付费请求。模型建议按 [白名单](../../reda/generation/catalog.py) 核对，不能填坐标、网表或自报证据。未声明角色的通用器件不应视为已识别功能。

`exchangeable` 是显式许可的互不重叠位号组，不是等价证明。

还需原生器件、几何、姿态、引脚和约束证据。缺证保持原标签；镜像、换层、极性反转不在许可内。[等价签名](../../reda/pcb/equivalence.py) 保留位移、约束及路由输入顺序差异。路由后只合并相同操作路径且已有合格代表的等价摆放，不能从一次失败剪掉其他候选。完整档最多四个线程并行计算独立分区签名，非分区独立放行。

## AA-15～24 · 局部求解

[分层布局](../../reda/pcb/hierarchical.py) 先冻结结构件、通孔、锁定和原有布线，再按功能关系切窗口。

有限位置集合内联合合法化；日志里的局部精确解不代表连续域或整板最优。通道、重叠和拥塞都是估算；后续轮次接收失败网络反馈。

[协商布线](../../reda/pcb/negotiation.py) 使用多端树及干线接入、通道估算、历史代价和局部撤销；保护差分原子性和关键网络优先级，只重排本轮新增的走线。

已有铜只允许按原接口指定 reroute。没有直接运行 FLUTE、PathFinder、CP-SAT 或 MILP。可通过布尔字段 placement、negotiation、symmetry 单独关闭新策略。移除 solver 可整体回退。

## AA-25～31 · 实验调度与保护

[多步调度](../../reda/caba/horizon.py) 按硬阻断、可覆盖判据和成本给出下一项与条件序列，显示裁剪标志。

共享根因组不是已证最小冲突集；收益为覆盖区间，不是成功概率。通过 schedule 的 history 参数传入同快照回执和失效事件；该接口不自行授权、写工程或持久化。Z 的只读建议与 PCB 复核均已接入。改变输入需重新生成计划，不能把旧通过带入。

[独立复核](../../reda/pcb/assurance.py) 检查锁定、机械、规则、操作、摆放、焊盘铜形、引脚网络、其他铜及整板审计。

解析数据无实际钻径、未经原生重铺或缺物理模型时仍待验。可审阅候选不代表设计完成。ERC、DRC、DFM、装配、回流、热、仿真、实测分别列入后续任务。

## AA-32 · 复现与验收

```powershell
python -B -X utf8 scripts/isolated_regression.py --all
python -B -X utf8 scripts/isolated_regression.py --desktop
python -B -X utf8 scripts/check_architecture.py
python -B -X utf8 -m scripts.acceptance.aa_acceptance
python -B -X utf8 -m scripts.acceptance.aa_faults
python -B -X utf8 -m scripts.acceptance.rvp02
python -B -X utf8 -m scripts.acceptance.y_benchmark --repeat 30
node tests/ui/test-understanding.mjs
```

- 本机全仓：1,220 项，1,215 通过，5 跳过；工具 40/40、工程 20/20。桌面 Python 144 项中 141 通过、3 跳过；决策脚本 33/33、工程理解脚本 9/9；调试壳通过新增标准档预览、保护回放、候选文件回读及原板字节不变检查。
- [E01～E12](../../scripts/acceptance/aa_faults.py) 共 12 项离线行为检查通过。E01 用 [RVP-02](RVP-02.md) 五页四层合成数据；E02～E12 分别用独立夹具检查引脚、去耦、参考面、缺装配模型、受限置换、局部修复、超时、焊盘、过期证据、实测区分及中断对账。不是在一块实体板上完成的 12 项实测。RVP-02 另有 F01～F12 补充注错，12 项检测符合预期。
- [六组对照](../../scripts/acceptance/aa_acceptance.py)：24 组不同障碍高度及步数预算，加旁路、多端、通道争用共 27 个合成输入。每组同一搜索步上限，不等于等墙钟时间。A 原策略、B 分层、C 加检索、D 加对称开关均有 16 个输入产生候选，搜索 9,936 步；E 加协商为 17 个、17,075 步；F 加按需比较及实验建议为 17 个、17,317 步。原 14 个障碍可行样例全部保留。F 不足以说明总体更快。
- 独立对称小例穷举 4 种排列，离线判据相同，1 个布局代表。27 个一般输入中实际对称剪枝为 0；不能把布局代表减少 75% 外推成运行加速。
- Y 的 30 对交替计时中，8 组判定一致，但比较路径的热预览中位仅改善约 8.6%，局部编辑慢约 8.4%，全局换版 P95 回退超过 5%。未达到 [Y 性能门槛](y/Y-ACCEPTANCE.md)，保留全量默认，不调低门槛。
- 未验：真实外部求解器、原生 EDA 联合验收、生产工艺、STEP 实体装配、SI/PI、热与首件实测。新版本不因合成实验通过而开放生产。
