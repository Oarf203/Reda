# PCB 设计与复验

本功能面向单板、文件夹式嘉立创 EDA 专业版工程。使用源码工作台的 Python 执行 `python -m pip install -r requirements-pcb.txt`。几何计算按需加载 Shapely 2。原生 DRC 另需本机的 `lceda-pro`。工程视图、原有工序编号及模型设置保持不变。

## 从预览到复验

1. 在「工程与时间线 → 工程索引」导入工程副本。进入右侧「工程视图 → 分析 → PCB 布局布线」，先看当前路径、快照、原板和完整基线。切换图层，开关新增走线与移动叠加。
2. 展开约束区，按工程实际填写规则。点击「重新计算」。默认固定全部器件，尝试尚无铜线或过孔的多焊盘网络。已有铜线不会被拆除。预览只产生内存候选。
3. 展开各版本查看问题、断网、总线长、过孔数及操作列表。只有无明确违规、无断网、目标全部完成且满足预算的方案才可生成副本。缺失的工程证据仍需复核。
4. 点击「确认并生成候选副本」。系统重新计算计划并核对摘要，保存基线，在临时目录写入、重新建模并独立复验。复验结果与预览不同会阻止发布。通过后在 `candidates/` 生成独立工程，重复同一操作复用未变的候选。
5. 从「恢复记录和变更」记下 `recovery`。点击「打开候选板」，再次进入布局布线面板。若立创仍连接原板，先断开联动，再刷新并选择候选。当前板路径决定实际检查对象。
6. 点击「当前板原生 DRC」。Reda 打开临时查看副本，核对会话路径、文档和器件数量，在结束时销毁所属会话。有效报告保存在 `pcb-reports/`，附工程快照和 PCB 文件 SHA-256，可交给 H6。超时、报告缺项、文件变化都不能作为通过证据。
7. 选择同一项目中的另一板文件进行比较。网络、引脚、BOM、板框、层次或基线不匹配时不推荐优胜版本。需要回退时可直接重新打开原板，或用 `restore` 从备份创建恢复副本。

## 规则

下例假设两个平行 USB 网络的焊盘中心距为 20 mil，另有一条电源网络和一个允许移动的器件。实际使用时需替换网络、位号和数值。除带单位后缀的字段外，尺寸和坐标均用 mil。省略 `clearance` 时，支持的全层默认 SAFE 矩阵会分别提供线间距与其他铜间距。没有可读取的规则时默认 6 mil。显式填入 6 会按统一间距重新评估。工程 TRACK 线宽上下限独立核对。

## D1 至 D5 操作

- `inspect_hardware` 返回 `intent` 和 `evidence`，可追溯 PCB、原理图页、物料、网表和手册摘要。若引脚意图来自 PCB，仍需原生独立导出核对。多单元符号需要共同实例、相同器件和不同单元号。
- 「预览原理图重排」对应 `schematic_plan`。传入 `source`、`snapshot` 和位号分组 `groups`，如 `[["U3","R1"],["U1","U2"]]`。留空数组会按位号排序。确认后 `schematic_apply` 额外核对 `plan_id`，在副本中重新排列原有符号并替换原有导线和网络标签。逐页保留既有器件归属，依据内嵌符号的正交引脚生成带标签短线。跨页按网络名称归组，需立创导出网表确认。不能从无库空工程自动合成任意电路。
- 布线参数 `zones` 以位号指定矩形范围，结合 `movable` 使用。可给同一组器件分配相同区域。例 `{"movable":["R1"],"zones":{"R1":[240,30,340,80]},"fanout":{"J1":[30,0]}}`。扇出偏移按单面器件的各待布引脚应用。差分绕障需 `pair_detour:true`，从中心线向两侧偏移，保留独立的间距和等长检查。
- `reroute:["SIG"]` 请求在候选中拆除所列网络的全部线段和贯穿过孔并重布。它不保留同一网络的局部支路。锁定网络、未完成路径或其他违规会阻止发布。
- 「离线联合检查」对应 `engineering_check`，检查引脚、独立网表、器件工作条件、铜箔几何与回流。可选 `simulation` 例如 `{"r_ohm":1000,"c_f":0.000001,"voltage":5,"time_s":0.001,"min_v":3}`。只计算所给 RC 工况，不能证明整板功能。
- 「立创联合复验」对应 `engineering_native`，额外运行原生 ERC、网表导出比对和 DRC。报告与当前快照及 PCB 摘要绑定。警告、未建模对象或证据不足保留为待核对。所有命令均通过 `python -B -m reda.hardware_ir` 运行。

```json
{
  "width": 6, "clearance": 6, "grid": 10, "via": 24, "drill": 12,
  "iterations": 3, "budget": 20000, "signal_layers": [1, 2],
  "movable": ["R1"], "fixed": ["J1"], "route": [],
  "classes": {"VBUS": "power"}, "current_ma": {"VBUS": 300},
  "max_drop_mv": 50, "return_radius": 100,
  "pairs": [["USB_DP", "USB_DM"]], "gap": 14, "groups": [], "tolerance": 5,
  "planes": {}, "keepouts": [],
  "er": 4.2, "height": 5, "copper": 1.4, "target": 50, "diff_target": 100,
  "thickness_mm": 1.6, "heights_mm": {"J1": 3.2}, "mounts_mm": [], "case_margin_mm": 2
}
```

| 字段 | 语义和限制 |
|---|---|
| `movable`、`fixed` | 依据焊盘外包框、障碍和邻接距离做局部平移。锁定、通孔、已有走线的器件不可移动。需另核对实物外形。 |
| `route`、`signal_layers` | 空列表分别表示所有可尝试网络和可用顶底层。内层需明确提供层号，且已启用、未锁定、物理顺序明确并为信号层。使用八方向网格搜索与贯穿过孔，过孔核对全部铜层。 |
| `pairs`、`gap` | 网名仅提供候选。显式声明后，同层、等距且引脚已对齐的差分线成对生成，受阻时整对放弃。间距为铜边距离。尚不支持耦合转弯和差分过孔优化。 |
| `groups`、`tolerance` | 例如 `[["D0","D1"]]`。在新直线段上尝试 45° 梯形补长。偏斜只对单层、无分支、焊盘中心间的双端路径计算。时延为近似值。 |
| `planes`、`keepouts` | 前者按走线层声明可用参考区域，如 `{"1":[[0,0,400,220]]}`。后者是全层禁布矩形列表。各矩形为左、下、右、上。参考区域须有外部依据，未声明时高速回流证据不足。 |
| `current_ma`、`max_drop_mv` | 按 20 °C 铜电阻率估算单路径直流压降，不包含过孔、平面扩散、温升与动态负载。 |
| `target`、`diff_target` | 目标阻抗用 Ω。按外层微带近似估算，并比较 2、4、6、8 层的信号层 S、地层 G 和电源层 P 分配。不会修改物理层叠。 |
| `iterations`、`budget` | 最多 6 轮、100000 搜索预算、每版 64 项操作。按违规、断网、证据缺口、过孔、总线长和加权半周长排序。重复候选不重复计分。 |

## FreeCAD

在面板导出 `mechanical/*.json`。用 FreeCAD 运行仓库的 [RedaPCB.FCMacro](../scripts/RedaPCB.FCMacro)，选择导出文件。板框、厚度、安装孔、占位器件和外壳预览均使用 mm。`mounts_mm` 每项为中心 X、中心 Y 和直径，布线时预留其外包矩形，PCB 中不会自动钻孔。器件外形来自焊盘外包框，橙色表示缺少高度并暂用 1 mm。

在同一 FreeCAD 文档内仅平移允许移动的器件。可增加名称以 `Keepout` 开头的实体，回传时取 XY 外包框。再次运行宏，选择新文件，粘贴输出到「FreeCAD 回传」后重新计算。仅接受 `reda.mechanical.changes.v1`、mm 和匹配的快照。旋转、改高和删除器件都不在本次交换范围内。外壳预览需要实际机械模型和尺寸复验。

## 命令行和证据

```powershell
$project = 'projects/demo'
$source = 'engineering/board/board.eprj3'
$ir = python -B -m reda.hardware_ir inspect_hardware --project $project --source $source | ConvertFrom-Json
$argsJson = @{source=$source; snapshot=$ir.snapshot; options=@{iterations=2}} | ConvertTo-Json -Compress
$plan = python -B -m reda.hardware_ir pcb_plan --project $project --json $argsJson | ConvertFrom-Json
$plan.blockers
$plan.versions
$plan.steps
```

也可用 `--params` 传入 JSON 文件。`pcb_apply` 需同一组参数和 `plan_id`（取自 `$plan.id`）。`pcb_compare` 另传 `other`，其中含另一版的 `source` 和 `snapshot`。`pcb_export` 使用规划参数。`pcb_drc` 只传工程来源和快照。`restore` 只传 `recovery`。工序代理的 `pcb_quality` 只读，不能发布候选。

`PASS` 仅覆盖对应检查范围。`FAIL` 表示有明确违规，`UNVERIFIED` 表示证据不足，`BLOCKED` 表示前置条件不满足。副本写入回执中的 `write_status` 和质量状态分开。所有操作均保留 `authorized=false`，不会批准制造。

支持平面多边形焊盘、底面镜像、闭合折线与圆弧板框、内部开孔和禁布区。覆铜缓存单独解析面积，未用于证明连通。含覆铜、未建模图元、非全层过孔或工程基线错误时禁止自动重布。自动布局布线上限为 500 个器件和 2500 个焊盘。高速整板、板厂阻抗、完整 SI/PI、装配干涉与实物功能仍需专项验证。
