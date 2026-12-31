# T-10～T-12 层叠、布局和局部布线

## 离线入口

在公开仓库根目录、已安装 PCB 几何依赖的 Python 环境执行以下命令。示例的厂商、报价、日期、几何和约束均为合成数据。

```powershell
python -B -X utf8 -c "import json; from reda.pcb import strategy; print(json.dumps(strategy.evaluate(strategy.example()),ensure_ascii=False,indent=2))"
python -B -X utf8 -m unittest discover -s tests -p test_t_strategy.py
```

桌面端调用 `strategy.evaluate(params)`，`strategy.example()` 返回可编辑的输入字典。接口仅收 JSON 数据，无工程路径或授权参数，不访问网络、不写盘。返回 `authorized=false`。总体状态为 `UNVERIFIED`、`BLOCKED`、`BUDGET_EXHAUSTED` 或依赖缺失时的 `TOOL_ERROR`。局部几何 `result.status=PASS` 只覆盖当前解析模型。请分开展示 `gaps`、`tradeoffs`、`processes`、`placement`、`engines` 和 `recheck`。

工程流沿用 `pcb_plan`，在现有 `options` 增加 `strategy: {}` 即可启用。策略细节在 `report.strategy`，操作、版本、各引擎预算和原板基线仍在原字段。省略该选项沿用原规划。只有原工程实际层上的候选可进入已有 `pcb_apply` 授权、计划摘要校验、副本写入和回读复核。工艺试布永远不改物理层叠。旧 `stackup.alternatives` 是启发式提示，不是板厂能力证据。

## 输入与单位

- `board` 使用 mil，`outline`、`cutouts[]`、`keepouts[]` 为矩形 [左, 下, 右, 上]。层按物理顺序提供，默认 [1, 2]。器件 `parts` 为位号到 [x, y] 的映射，`locked` 和 `locked_nets` 分别列出固定位号和锁定网络。
- `pads[]` 逐项提供 ref、pin、net、center、size、layers，采用绝对中心、矩形宽高、单层或贯穿全部铜层。已有 `traces[]` 提供 net、layer、points、width，`vias[]` 提供 net、center、diameter。纯数据模式最多 128 个器件、512 个焊盘。真实工程仍用原生解析器。
- `options` 沿用 [PCB 设计规则](../../engineering/PCB-DESIGN.md)。`mounts_mm` 使用毫米。已有 `loop`、`sense`、`isolation` 继续生效。`bypass` 需两个 refs，比较器件中心距。`timing` 需 net，比较无过孔连通走线总长。二者都需 source、max_mil，缺走线或超过上限均不能选中。失败位置在 `baseline.electrical[].locations` 和独立接口的 `placement.violations`。
- `options.strategy.roles` 为位号到角色的映射。connector、switch、heatsink、mount、enclosure 固定。critical、driver、sense、bypass 依次优先。passive 和 heat_source 可通过原有 zones 分区。已有铜线、通孔、原生锁定或 fixed 器件不移动。安装孔预留、隔离和机械禁布区对所有层生效。局部候选优先满足电气约束，再比较邻接距离和可用通道，尝试邻位及已腾空的位置。编辑器禁止重复移动和坐标重叠，不能直接对调两个已占用的中心。
- `region` 可将新布局与布线限制在单个矩形。使用 route 指定目标网，reroute 仍以整网为单位，拆除会越界或网络有锁时阻断。保持原板不变，预览回退时将返回的 `rollback` 合并到同一基线的 `options.strategy` 后重算，得到零操作、零搜索开销的原板。已发布副本沿用原 recovery 恢复流程。

## 工艺与试布

`options.strategy.as_of` 是调用方明确指定的评估日，日期均用 YYYY-MM-DD。最多 8 个 `processes`，每项须有唯一 id。下表给出进入试布所需证据。调用方负责提供同一订量、同一交付范围的报价和真实能力来源。

| 字段 | 用途 |
|---|---|
| fab, assembly, revision, valid_from, valid_until | 板厂、装配厂、合并快照版本与有效区间 |
| price, currency, lead_days, quote_until | 同口径总价、币种、交期和报价截止日 |
| layers, stack, dielectric, copper_um, impedance, finish, mask, panel | 2～16 层，S/G/P 分别为信号、参考和电源。其余为介质、铜厚、阻抗工艺说明、表面、阻焊和拼板 |
| min_width_mil, min_gap_mil, min_drill_mil, min_ring_mil, max_aspect | 与设计线宽、间距、孔径、环宽和厚径比逐项比较，返回 margins |
| escape, reference, outline, loops, thermal, isolation, assembly_fit | 预审证据布尔值。false 淘汰，缺失或非布尔值保留未知。可另给 planes，按走线层核对已声明的高速参考区域 |

每项快照有摘要。过期、缺证、已有孔径未知、差分阻抗和换层证据不足都不选优。异币种不直接比价。通过初筛后在克隆板上以等额 A* 搜索试布，保留外层 1、2，假设新增内层从 3 递增。仅比较经解析复核的候选，按报价、交期、过孔、线长和层数排序。示例 A 为 11 元双层板，B 为 30 元四层板，C 虽仅 7 元但有参考缺口。报价不改变原板工艺或授权。

## 计算预算与复核边界

默认比较旧顺序和局部优先顺序各自的 A*、通道引擎。也可通过 engines 指定子集。试布与引擎对照共享原 budget，按运行数等分，余数不消费。搜索扩展和通道尝试是预算单位，另有限制迭代、操作、输入规模、重复候选和安全中止检查。预算耗尽仅说明此次试布未完成。没有墙钟耗时或性能收益承诺。

局部顺序优先扇出、关键回路与电流、差分、敏感采样，最后普通信号。失败网不留残线。全板检查先排除断网、短路、禁布、参考缺口和已声明的时序长度违规。比较余量 `margin_mil` 用移动器件包络与相邻包络、板边和禁布区，以及改线到板边和禁布区的最小距离减净距，不能替代铜间距检查。

增量复核基于新旧铜几何邻接、差分和等长组、地与高速回流依赖取闭包。只在同一轮同一规则下复用未变分区，重算受影响整网与全板电气约束。依赖覆盖全板或几何不能分区时改做全量。逐项对比状态、故障、断网、未知项、网络指标、组与电气约束，任何差异拒绝候选。

此处只验证解析铜和几何近似。矩形包络、预留孔、布线长度、供应方声明不能证明实际装配、实体钻孔、阻抗、时延、温升及覆铜连通。原生 EDA、DRC、DFM、机械和实测分别复验。
