# Q 系列工程自动化

## 使用入口

在 Reda 中打开项目的「动态 → 工程状态与证据复核」，选择预研、工程或制造，点击「重新核对」。面板按当前项目显示编号列出执行、验证、审批和证据状态。展开工序可查看缺失文件、发生变化的文件和前置阻断项。面板读取已初始化项目的工序记录，不改写历史签认。

| 检查范围 | 读法 |
|---|---|
| 预研 | 标出可在独立副本上探索的工序。原有写入审批仍生效。 |
| 工程 | 根据当前工序顺序、模板、共享输入、交付物摘要和已有签认，找出下一项需要核对的工序。 |
| 制造 | 不跳过任何前置缺项。试制审查与首件记录、生产审查分开显示。缺实测时不能通过生产审查。 |

三种范围只影响复核视图。表中的 PASS 限于指定检查。例如，已核对一份 DRC 报告仅说明该报告符合检查要求。文件摘要只能发现登记后的变化，单凭摘要无法证明首次提交的报告来自目标板。试制和生产最多显示待人工审查，任何范围都不会自动签认、生成制造文件或上电。

停用内置工序会留下明确提示，生产审查保持阻断。首件验证若被停用或移到试制必需工序之前，试制审查也会阻断。保留首件工序并标记为跳过时，若此前的必需项均已通过，可以进入试制人工审查，不能据此进入生产审查。

## 主代理工具

- `engineering_progress(mode?)` 提供 `research`、`engineering`、`manufacturing` 三种复核范围。回执包含版本摘要、下一检查项、未通过的工序和首件状态。使用 `evidence_read` 读取完整记录。重新派工前应再次核对，旧回执仅供追溯。
- `delegate_parallel(tasks, batch?)` 可对 2–4 个工序发起只读派工。建议调用前指定批次，例如 `r10-check-01`。若第二项繁忙，逐项回执为 `queued`、`failed`、`not_attempted`。用原批次和完整任务重试，已有任务返回 `existing` 及原任务 ID。原任务失败时，检查原因后通过任务面板显式重试。同一批次不能更换目录、登记输入或任务内容。省略批次时系统生成新批次。
- `task_plan` 按依赖顺序串行执行最多 16 个只读分析步骤。`after` 可引用稍后声明的步骤，缺失依赖和循环依赖会被拒绝。`next` 是所有就绪候选，`next_step` 是续跑时将执行的一步。`waiting` 列出前置缺项。遇到失败需重规划，重规划保留已完成前缀和累计次数。工程写入不会通过此入口重放。
- `engineering_sweep` 和 `engineering_compare` 可以单独调用，也可作为计划步骤。`params` 使用下例对象的 JSON 字符串。检查输入来自调用者，结果只适用于这些输入。

### 计算各工况下的损耗预算

```json
{
  "formula": "p/eta-p",
  "bounds": {"p": [1, 48], "eta": [0.5, 1]},
  "cases": {"nominal": {"p": 48, "eta": 0.88}, "ideal": {"p": 48, "eta": 1}}
}
```

结果约为 6.55 W 和 0 W。单次最多 16 个参数、32 组工况，只解释一个受限数值表达式。不会执行任意 Python、JavaScript、C 或系统命令。

### 在硬性约束内比较候选

```json
{
  "criteria": {
    "cost": {"min": 0, "max": 100, "weight": 1, "prefer": "min"},
    "ports": {"min": 2, "max": 4, "weight": 0, "prefer": "max"}
  },
  "options": {
    "A": {"cost": 5, "ports": 1},
    "B": {"cost": 9, "ports": 2},
    "C": {"cost": 7}
  }
}
```

只有 B 参与排名。A 的端口数量不足，C 缺少端口数据。权重为零的指标仍需满足上、下限。通过筛选后按各指标在给定区间内的位置归一化，按偏好方向加权评分。分数相同按名称排序。全部不合格时返回 BLOCKED。

### 按任务使用备用模型

在「模型设置 → 编辑」中指定备用配置和使用方式。默认仍为主模型不可用时回退。可改为后台只读任务优先使用备用模型，或让器件、电气、制造及首件审查优先使用。任务路由要求两个配置的接口协议、数据范围、窗口、工具模式、批量读取、单价和执行预算相同。探测请求只使用指定配置。每次实际请求仍经过原有授权，收到部分响应后不自动重发。

## 整机接口、换件与候选料

先用主代理工具 `hardware_inspect_hardware` 读取项目内的工程清单或 ENET 网表，固定 `source` 和 `snapshot`。下面两个只读工具也可加入 `task_plan`。模型调用时将参数对象序列化为 `params` 字符串，完整回执通过 `evidence_read` 读取。

### 追溯驱动与接收端

`hardware_system_check` 接收 `source`、`snapshot` 和 `system`。例如声明采样器驱动控制器的一个输入。下面仅为合成测试值。

```json
{
  "required": ["采样", "控制"],
  "modules": {"采样": ["U4"], "控制": ["U2"]},
  "links": {
    "SENSE": {
      "kind": "signal",
      "driver": "U4.1",
      "voltage": [0, 3],
      "loads": {"U2.2": [0, 3.3]},
      "basis": "合成测试 v1，非器件实测"
    }
  }
}
```

驱动方向和电压限值由调用者声明。系统从工程回读料号、引脚和实际网络，列出未纳入本条声明的同网引脚 `other_pins`。电源域使用 `kind: "power"`。缺必需模块、找不到引脚、错网或超出接收端区间返回 FAIL。缺限值时用 `null`，缺来源或限值返回 UNVERIFIED。通过只覆盖声明范围，不验证引用文字的真实性、电流容量、时序、铜箔或硬件性能。

向 `hardware_engineering_check` 或原生联合检查传同一 `system`，结果会进入 `checks.system` 并参与总判定。不传时保留原有检查范围。独立检查与联合检查均不产生放行授权。

### 比较两个版本

对同一声明另传 `candidate`、`candidate_snapshot` 和 [reviews 依赖表](../../examples/buck-boost-ports/reviews.json)。位号用 `refs`，网络用 `nets`，上游复核项用 `after`。工序存储键 `stage_key` 和证据说明 `evidence` 仅用于定位，不会改写工序或历史签认。

两版共用同一份声明。网络摘要包括相连器件，所以更换驱动器但保留网络名称仍会触发复核。上游变化沿依赖传递，有待复核项时即使候选接口本身通过，比较结果也为 UNVERIFIED。UNCHANGED 仅指已声明依赖未变化，不能代替复验。未登记的依赖不自动推断。

### 筛选单个位号的候选料

`hardware_screen_parts` 接收 `source`、`snapshot`、`ref` 与 1–20 个不重复的候选料号 `candidates`。供电检查使用项目电源范围和候选料的正负供电脚，按极限组合计算压差。还需提供以下材料。

- 项目内 `parts/catalog.json` 的本地报价、库存、封装、引脚功能、手册标识与供电区间。
- 工程目录内配套的 `.topology.json`、`manuals` 复核记录和原 PDF。按已确认的表格行重新提取推荐工作条件。回执含 PDF 文件摘要、页码、表格行号和复核人。

缺已复核手册、引脚功能或工况的候选不能入选。超限、封装不符或报价表与已复核范围冲突的候选会被排除。全部不合格时返回 BLOCKED。此工具适用于具有明确供电脚的器件，不检查开关管安全工作区、热降额等其他条件，不执行采购或替换。

命令行使用相同的参数对象，保存为 JSON 后通过 `--params` 传入，项目须已初始化。

```powershell
python -B -X utf8 -m reda.hardware_ir system_check --project ".\projects\demo" --params ".\接口参数.json"
python -B -X utf8 -m reda.hardware_ir screen_parts --project ".\projects\demo" --params ".\选料参数.json"
```

## 参数化阻容模块

在已有工程的 `hardware_save_module` 参数中设置 `rules.parameters`。对应的模块验证报告须在顶层保存相同的 `parameters` 对象，并按现有流程登记报告摘要、工程版本、接口、测试内容和结论。下例是参数对象，使用前需核对实际位号及封装。

```json
{
  "bounds": {"bottom": [1, 10], "ratio": [1, 4]},
  "values": {
    "R1": {"formula": "bottom*ratio", "unit": "k"},
    "R2": {"formula": "bottom", "unit": "k"}
  }
}
```

1. 用 `hardware_module_plan` 传入模块 `key` 和 `values`，例如 `{"bottom":3,"ratio":2}`。预览中 R1 为 6 kΩ，R2 为 3 kΩ。电阻单位支持 R、k、M，电容支持 pF、nF、uF、mF。仅允许有界数值表达式。
2. 核对变化文件和位号。经授权后，将相同的 `key`、`values` 和预览返回的 `plan_id` 交给 `hardware_module_apply`。副本生成前重新检查来源、许可、接口和验证记录。原理图与 PCB 实例须能唯一匹配。
3. 新副本沿用原有连接与封装，修改标称值并同步已有网表、BOM。原料号不会自动替换。回读成功仅说明副本修改符合预览，采购、ERC、DRC、仿真和实物均须重新核对。第二组输入 `{"bottom":4,"ratio":3}` 应独立生成 12 kΩ 和 4 kΩ 的副本。

## 电气布局与双引擎布线

在桌面「PCB 布局布线」的布线引擎下拉框中选择「对比 A* 与正交通道」，点击「重新计算」。切换引擎或修改规则会清空旧预览。展开「布线约束和 FreeCAD 回传」查看电气规则示例。主代理调用 `hardware_pcb_plan` 时可把以下对象作为 `options`，示例尺寸单位为 mil，须按实际板框、位号、网络和规则来源替换。

```json
{
  "engines": ["astar", "channel"],
  "budget": 20000,
  "movable": ["C1"],
  "electrical": [
    {"kind": "isolation", "area": [160, 75, 215, 125], "source": "示例分区 A"},
    {"kind": "loop", "refs": ["C1", "U1"], "max_mil": 140, "source": "示例回路 B"},
    {"kind": "sense", "net": "SENSE", "max_mil": 200, "source": "示例采样 C"}
  ]
}
```

- 隔离区按矩形和净距避让，检查可解析铜箔及器件焊盘包围框。回路按所列器件中心顺序闭合计算周长。采样网络按解析走线总长检查，断开、缺线或含过孔的采样路径不入选。这些是几何近似，不能证明真实回流路径、爬电距离或安规符合性。
- 默认使用 A* 网格搜索。正交通道引擎在起终点共同可用的单层枚举直角与绕障路径，不换层。两者复用相同的布局、成对走线、间距及连通检查。双引擎以相同基线独立试算，均分总搜索额度，不是按秒计时。无完整连接或违反硬约束的方案不能入选。
- 离线优选只决定推荐复核的副本。若需分别复验两种方案，单独选择各引擎生成预览，确认后生成各自的副本，并分别执行原生 DRC。调用 `hardware_pcb_compare` 时可另传 `drc_reports`，以 `before`、`after` 指向各自的 `pcb-reports/…json`。提供时核对报告摘要、工程快照、板文件摘要和 PCB 文档标识，失败板不参与优选。未提供时只比较离线几何。保存的报告无法单凭哈希证明首次来源，比较结果始终不授予制造许可。

## 分层复验与 MCU 主机模型

`hardware_engineering_check` 在原有 `source`、`snapshot` 上可加 `"inverter":{"file":"study.json","measurements":"bench.json"}`。两份文件放在项目内、被检查工程目录外。`study.json` 使用 [逆变器配置](../INVERTER.md)，其中的 `source` 和 `snapshot` 必须与本次复验相同。未采集实测时省略 `measurements`。报告将独立网表、ERC、DRC、参数、工况扫描（`stress`）、实测记录（`bench`）分列。仿真和实测关联同一个配置及控制代码版本；输入变化需重验。离线检查不会启动原生 EDA，也不从几何结果推断 ERC 或 DRC 通过。

在 [合成示例](../../examples/inverter48/demo.json) 的副本增加以下 `mcu` 对象，可通过 `workflow_inverter` 单独试算。示例数值只用于回归，不代表已为某颗芯片选定配置。

```json
{
  "mcu": {
    "target": "host-80MHz", "clock_hz": 80000000, "period_ticks": 4000,
    "dead_ticks": 24, "adc_tick": 10, "adc_ticks": 32, "guard_ticks": 4,
    "break_ticks": 40, "max_trip_ns": 500, "latched": true
  }
}
```

时钟为分频后的计数时钟，周期按完整载波计。主机逐相核对两桥臂最早开关沿，采样窗口需在载波起点和最早开关沿之间留出保护时间。每个载波在触发时刻取一次理想瞬时电压，按基波周期计算反馈有效值 `feedback_v`；`rms_v` 仍按连续波形积分。关断检查按声明的延迟与锁存方式核算，不模拟真实中断或驱动器。时序不符时 `mcu_host` 失败、扫描受阻。主机通过也不改变目标板固件验证状态。

## 漏同步引脚的受限修复

1. 对 H-05 候选运行 `python -m reda.verification first.json --project . --folder proposal --propose --out initial`。仅同一器件漏同步且其余基线一致时，才生成最多追加四个引脚的修复清单。
2. 对 `initial/repair` 重新预览并取得单次审批，用 H-05 从原快照生成**另一个副本**，保存新回执 `second.json`。旧授权不可复用。
3. 运行 `python -m reda.verification second.json --project . --folder initial/repair --previous first.json --previous-folder proposal --out rechecked`。可加 `--drc 新副本报告.json`。主代理 `workflow_verify` 对应参数为 `previous` 和 `previous_folder`。复验会重新核对两次执行记录、原快照、恢复点和修复清单，不接受手填的旧结论。

每轮只允许一次修复。重复故障停止；出现新违规，`repair.selected` 指回原快照和恢复点，不覆盖或删除任何工程。即使返回 `rechecked`，也只表示漏同步项已排除，其他证据仍可能是 `UNVERIFIED`。CLI 退出码 1 表示有失败项，2 表示证据不足或被阻断，详见 JSON。

## 离线验证

在仓库根目录运行以下命令，不依赖真实模型密钥或 EDA。

```powershell
python -B -X utf8 scripts/isolated_regression.py test_q_progress test_q_analysis test_q_system test_q_layout test_design test_inverter test_verification
python -B -X utf8 -m scripts.acceptance.q_replay
python -B -X utf8 projects/INV48-CN/verify_snapshot.py
```

回放读取 BREATH-555 R3 的独立接线意图和导出网表。临时工程只启用网表、DRC 两项文件检查，替换报告后必须识别旧结论失效。`test_q_progress` 另用本地 Git 快照在临时副本中改错 U3.1，再恢复到新副本，核对原工程和签认没有改变。

INV48-CN R10 使用已保存的仿真结果、PCB 和报告。按每管 0.45 的占空比假设复核 180 组数据，`duty_failures` 列出 15 组越限工况的原始下标、输入电压、压降、负载、电容、导通模式和占空比。历史派工数来自 R10 保存的 5 条派工和对应记录，不代表本次发起了模型请求。未采集的成本、外部干预次数和修复率为 `null`。回放中的 PASS 仅表示测试预期符合，实物未验证、制造受阻。

[双向 Buck-Boost 接口样例](../../examples/buck-boost-ports/system.json) 使用[合成网表](../../examples/buck-boost-ports/board.enet.json)。回放检查采样路径、移除辅助电源、采样端超限与 Q1 换件。它没有完整功率电路、动态仿真或 PCB，不能据此制造。

## 实施顺序与缺口

1. **执行基础**（Q-19、Q-01、Q-05、Q-03、Q-20、Q-18、Q-16）。已接入项目复核视图和任务依赖。后续补齐跨工程版本的持久事件记录、独立试制审批、现场恢复及完整回退演练。
2. **自主执行**（Q-02、Q-04、Q-21、Q-23、Q-14）。已接入只读批次补派、数值工况扫描、可选模型路由和单轮引脚修复复验。后续验证跨进程断连、EDA 写入对账和预算持久化。
3. **整机设计**（Q-06、Q-07、Q-10、Q-09、Q-08、Q-22）。已支持声明式接口检查、选择性复核、供电手册筛选、阻容参数化和数值比较。后续补充跨板路径、自动重新选料和更多器件工况。
4. **专业工程**（Q-11、Q-12、Q-13、Q-15、Q-14）。已有电气布局约束、双引擎离线试算、同版分层复验与主机采样反馈。后续验证真实双候选的原生 DRC、目标板固件与实测时序。
5. **持续迭代**（Q-16、Q-17、Q-18、Q-24）。补充项目历史回放、实测指标和技能发布审查。双向 Buck-Boost 只覆盖合成接口。由 Reda 从需求独立生成完整工程仍待端到端验证。
