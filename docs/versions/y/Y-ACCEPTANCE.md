# Y 系列：按需调度、增量计算和分级求解

2026-12-21 · **v0.3.0，按模块选择使用。未通过默认启用的性能门槛，全量仍为默认。**

[文献核查](Y-REFERENCES.md) · [基线与反例](Y-PROPOSAL.md) · [逐项实施条件](Y-PLAN.md) · [编号登记](../../CHANGES.md)

## 使用

桌面「动态 → 任务 → 待决定 → 工程预审」载入示例。先选「查阻断 + 影子调度」，再试「按需调度」；查看执行明细、剩余事项、反问和完整回执。要重新核对全部所给领域，取消焦点，选「完整验收 + 全量」，清除步数限制。**全量指当前输入所覆盖的义务，不代表已有整机签认。**

通过 `engineering_decide` 调用时，下面是可直接复用的只读输入。桌面「预审请求 JSON」也可省略 `mode`。

```json
{
  "mode": "knowledge",
  "snapshot": "example-A",
  "design": {
    "text": "电池供电的计时电路",
    "requirements": {"battery_v": [3, 4.2]},
    "parts": [{
      "ref": "U2", "mpn": "TLC555QDRG4",
      "supply": {"topology": "direct", "source": "示例 ENET"},
      "datasheet": {"mpn": "TLC555QDRG4", "revision": "SLFS043K",
                    "recommended_v": [5, 15], "source": "TI SLFS043K §5.3"}
    }]
  },
  "review": [12, 37, 55],
  "adaptive": {"goal": "blocker", "policy": "adaptive",
               "budget": {"steps": 1, "external_calls": 0, "money": 0}}
}
```

把 `supply` 删除，检查是否反问直连还是稳压。若已稳压，使用 `{"topology":"regulated","output_v":[5,5.1],"source":"示例稳压输出范围"}`，不要把入口电压复制为芯片供电电压。多条相互矛盾的来源用数组提供，不选取其中有利的一条。这里的来源是示例声明，不自动升级为受信证据。

### Y-01～04、Y-15：读回执与恢复

- `goal`：`blocker` 查可复核反例，`feasible` 找经复核的局部候选，`compare` 比较方案，`acceptance` 核对全部适用义务。不是每个分析器都有搜索空间；纯预审的候选仍须主动转交给决策中心。
- `policy`：`full` 全量，`shadow` 同预算对照、只记录拟跳过项，`adaptive` 按需。在预审中，`focus` 可为 `design/power/production/experience`，仅按需策略实际限定领域；完整验收禁止指定。未传调度对象保持原入口；显式对象省略字段时默认 `compare + full`。
- `budget.steps` 计可选工作：预审每领域一步、试布为原搜索单位、扫参为新核对工况、装配与铜为各自几何检查单位。必需的快照、保护与显式判据不因零步数而消失；不能将步数换算成毫秒。旧 `max_cost` 只管建议档位。离线分析实际外部调用与费用为零，填正值也不会联网或授予权限。会话预算另由 V 的 `decision.budget.limits` 管理，含 `external_calls`、`money` 和 `compute`，不自动继承预审预算。
- `scheduling.tasks` 是所声明的强制项、条件项及领域任务；`findings` 是已得到的发现，二者不等长。`stats.subtask_hits` 是纯计算子项命中数，不能与领域数相加。`pending`、`skipped`、`shadow_missed` 分别表示待核、明确不适用和影子策略可能错过的反例/冲突。缺资料保留未知，不能由 `changed` 或 `complete:true` 免检。
- 预审从未延期、非条件性发现中按 12 项翻页，`offset` 从 0 开始，以 `next_offset`、`previous_offset` 和 `page_ids` 为准。原始输入及快照确定 `plan_id`，页码不改变它。仅当前页形成提案草稿；全是人工项时可翻页但不生成动作。变更后从首页重新预审。已有执行通过「最近会话」手动恢复；变版重新确认，待对账执行不自动重做。
- 仅复用同一进程和作用域内通过类型、文件隔离、大小检查的纯数据。切到显式全量或验收重新计算；不存储授权、外部回执或跨工程缓存。未提供快照不开启分项复用。无效输入、删除、条件翻转、来源或工况变化将重新计算相应任务，必要时回退全量。

### 各模块的开关、证据与回退

| 编号 | 入口 | 核验范围和回退 |
|---|---|---|
| Y-05、07 | [参考资料](../../../reda/references/service.py) 的 `design_inputs`，预审 `design.parts` | 对齐完整料号、手册修订、引脚、焊盘、封装、供电。指定 `design.as_of` 时无有效期或过期的阶梯报价不参与选价。数量、包装取整及供货与适配分开重算。没有新抓取厂商数据。 |
| Y-06 | [领域复用](../../../reda/knowledge/relations.py) | 仅同范围的已校验走线标识走类型化投影；任意路径不放开。相同输入校验完整指纹，变更时按走线、叠层、热、制造窗口、装配、探针等分项比较。跨版不用旧结果。 |
| Y-08 | [原生绘图](../../../reda/schematic/reflow.py) 的 `schematic.reflow`；[归档工程](../../../reda/hardware_ir/sheet_reflow.py) 的 `schematic_plan.groups` | 例如 `{"reflow":["R1","R2"],"nets":{"VIN":{"scope":"project"}}}`。跨页网络逐一声明，短且清晰时用实线。原生模式缺可靠定位时可全图重排；归档模式缺独立 ENET、锁定或边界不明时拒绝，不擅自扩大写入。省略局部选项退回旧入口。 |
| Y-09～11 | [策略](../../../reda/pcb/strategy.py) 的顶层 `adaptive` 或已有 `pcb_plan` 的 `options.adaptive` | 同基板、有效规则、几何及操作才共享候选纯审计。移动前后与删线合并影响范围，保留独立回放。差异记入 `differences`，关闭当轮复用，回退全板检查；独立回放不符拒绝候选。改变计划、规则或快照须重新预览，不能复用原计划 ID。 |
| Y-12 | [规则](../../../reda/pcb/rules.py) 的 `net_widths`、`reference_nets`、`fab_limits` 与 `electrical` | 例如 `{"net_widths":{"VCC":16},"reference_nets":["CLK"],"fab_limits":{"min_width_mil":5}}`。供回回路用 `{"kind":"pin_loop","supply":["U1.1","C1.1"],"return_pins":["C1.2","U1.2"],"max_mil":120,"source":"示例约束"}`。几何不足以证明实际孔径、环宽、过孔延迟及热能力。省略新字段沿用原规则。 |
| Y-13 | `copper`、`assembly` 的顶层 `adaptive` | 单孔疑点局部核对。改铜、缺填充或仅有缓存要求同版原生重铺与 DRC；回流、热、绝缘分别待验。装配包络只能筛查疑点，实体复核需求不等于已跑 STEP 碰撞。 |
| Y-14 | [扫参](../../../reda/caba/study.py) 的顶层 `adaptive` | 原 `adaptive:true` 仍表示拟合；使用调度对象时由 `fit:true` 指定。预算不足可用 `scheduling.resume` 作为同进程下次请求的 `resume`，更换目标或进程需从头复核。不把恢复点或归档转交为新实验。R10 仅接受匹配冻结摘要的 `archive` 对象，不读用户路径。 |

## Y-16：本地验证

全仓隔离回归 979 项：通过 974、跳过 5、失败 0。工具基准 40/40，工程基准 20/20，架构依赖检查通过。

专项隔离回归 128/128，前端决策面板 33/33；桌面子集 144 项中通过 141、跳过 3，另通过 UI 状态、离线调试构建和工作台联调。以下为关键用例，测试数不叠加进全仓总数。

| 关注点 | 可独立复跑的用例 |
|---|---|
| 预审、预算和会话 | [调度](../../../tests/decisions/test_y_schedule.py) · [决策面板](../../../tests/ui/test-decisions.mjs) · [桌面工作台](../../../tests/desktop/test-workbench.mjs) |
| 器件与领域复用 | [供电及采购](../../../tests/analysis/test_y_parts.py) · [缓存与失效](../../../tests/decisions/test_y_cache.py) |
| 原理图 | [绘图](../../../tests/eda/test_y_schematic.py) · [归档版](../../../tests/eda/test_y_sheets.py) |
| 布局布线 | [项目快照](../../../tests/pcb/test_y_project.py) · [策略](../../../tests/pcb/test_y_strategy.py) · [逐网约束](../../../tests/pcb/test_y_routing.py) |
| 复核及性能 | [装配与铜](../../../tests/pcb/test_y_assembly.py) · [扫参](../../../tests/decisions/test_y_study.py) · [计时与判定](../../../tests/maintenance/test_y_benchmark.py) |

- [归档回放](../../../scripts/acceptance/y_acceptance.py)：R3 的 U2.8 接 BAT，TLC555QDRG4 所需推荐范围 5–15 V，声明工况 3–4.2 V 不满足；未知拓扑不默认直连。R10 第 4 行已有占空比越限，剩余 176 行不计失败总数；全量 180 行共 15 行越限。采样包络跨限和第 12、37、55 项保留未决。两板仍为 **BLOCKED**。4 与 180 指归档判据遍历次数，仍需解析、校验完整归档，不是仿真加速。
- [24 组等预算试布](../../../tests/pcb/test_y_strategy_matrix.py)：保留原有 14 组可行结果及 7 组线长优势；其余不是物理无解证明。去掉工艺比较的普通四路示例只执行一次共享候选审计，另三次复用，最终独立回放仍执行。另有[未参与调优的合成用例](../../../tests/pcb/test_y_holdout.py)：多网、差分、删线、恢复、参考面及局部改板。
- [工作台](../../../tests/desktop/test-workbench.mjs)：Windows 调试版与 v0.3.0 x64 单文件版均通过实际桌面桥调用预审，核对限定领域、零外部预算、13 项分页、第二页草稿及返回本页。单文件版另核对了决策会话暂停与恢复、候选副本回读、全局停止与恢复、本机密钥保存及模拟接口请求。使用临时项目和回环服务，未请求真实模型。
- **未验**：独立陌生实板、原生 EDA 联调和重铺、同版板厂资料、真实 STEP、实测、认证及工程师签核。合成工程、模型网格及历史回执不能替代这些证据。

### 配对性能记录（Windows，Python 3.14.2）

每格为 **全量 / 按需**，时间单位 ms，内存为 KiB。每场景 30 对交替计时，另做 30 对独立的 Python 分配峰值复测。冷启动包含解释器启动和准备输入；其余仅计 `caba.evaluate`。重复同一示例、改变 Q1 结温限值、再换全局快照，不把这些当作不同工程。CPU 计时可出现 0 或约 15.625 ms 的量化台阶，不代表零 CPU。内存为 Python 追踪峰值增量，不是进程 RSS。

| 目标 | 场景 | 墙钟中位 | 墙钟 P95 | CPU 中位 | CPU P95 | 峰值 | 每次命中子项 | 达门槛 |
|---|---|---:|---:|---:|---:|---:|---:|---|
| 比较 | 冷启动 | 455.963 / 426.966 | 550.661 / 511.251 | 390.625 / 328.125 | 468.750 / 406.250 | 3850 / 3850 | 0 / 0 | 是 |
| 比较 | 重复预览 | 4.359 / 5.803 | 7.046 / 7.886 | 0.000 / 0.000 | 15.625 / 15.625 | 151 / 165 | 0 / 20 | 否 |
| 比较 | 局部限值 | 3.711 / 6.794 | 6.953 / 9.004 | 0.000 / 0.000 | 15.625 / 15.625 | 149 / 169 | 0 / 19 | 否 |
| 比较 | 全局换版 | 4.390 / 11.408 | 6.689 / 15.009 | 0.000 / 15.625 | 15.625 / 15.625 | 149 / 184 | 0 / 0 | 否 |
| 验收 | 冷启动 | 340.621 / 361.389 | 485.558 / 439.392 | 242.188 / 281.250 | 421.875 / 390.625 | 3850 / 3850 | 0 / 0 | 是 |
| 验收 | 重复预览 | 2.804 / 3.205 | 6.813 / 5.298 | 0.000 / 0.000 | 15.625 / 15.625 | 151 / 151 | 0 / 0 | 是 |
| 验收 | 局部限值 | 2.648 / 2.684 | 6.661 / 5.688 | 0.000 / 0.000 | 15.625 / 15.625 | 151 / 149 | 0 / 0 | 是 |
| 验收 | 全局换版 | 2.555 / 2.638 | 5.961 / 5.413 | 0.000 / 0.000 | 15.625 / 15.625 | 151 / 149 | 0 / 0 | 是 |

8 组正确性投影一致；计时的 480 次调用中失败 0，外部调用 0，费用 0。验收路径未使用增量复用。**比较路径的热预览和局部编辑没有达到中位耗时下降 20%，全局换版也未满足 P95 回退不超过 5%。** 两轮计时均未满足整体门槛。不同轮次有系统负载差异，不据此宣称跨轮加速。对小输入，序列化、保护校验及按项建键有可观成本。默认入口仍保持原路径；如遇问题，移除新增选项并用相同快照全量复查，既有会话与审批记录不删除。

### 复现命令（仓库根目录）

```powershell
python -B -X utf8 -m scripts.acceptance.vw_acceptance
python -B -X utf8 -m scripts.acceptance.x_acceptance
python -B -X utf8 -m scripts.acceptance.y_acceptance
python -B -X utf8 -m scripts.acceptance.y_benchmark --repeat 30
python -B -X utf8 scripts/isolated_regression.py discover -s tests -p "test_y_*.py"
python -B -X utf8 scripts/check_architecture.py
python -B -X utf8 scripts/isolated_regression.py --all
python -B -X utf8 scripts/isolated_regression.py --desktop
```

单文件版联调（Windows x64，在仓库根目录运行；将下载的 EXE 放到对应路径）：

```powershell
$env:REDA_PYTHON = (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source
node tests/desktop/test-workbench.mjs dist/v0.3.0/Reda.exe
```

基准的 `ok` 检查正确性与失败，`gate_passed` 另行表示性能门槛；程序退出成功不表示已经允许默认启用。
