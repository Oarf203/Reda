# V16 / M5 工程回放与预览成本

在仓库根目录运行，所有输出写到标准输出。使用 Python 标准库及仓库代码，保留 `-B` 避免写入字节码。

```powershell
python -B -X utf8 -m scripts.acceptance.vw_acceptance --cases
python -B -X utf8 -m scripts.acceptance.vw_acceptance --repeat 5
python -B -X utf8 -m unittest discover -s tests -p "test_v_acceptance.py" -v
```

`build_cases(projects)` 接受仓库的 `projects` 目录，返回以 `r3`、`route06` 为键的完整请求。每个值均可直接传给 `reda.caba.evaluate(req)`。两个请求都留空 `inputs` 和 `llm`，因此预期只有待办，`plan.selected` 为空。回放不启动 EDA、执行硬件实验、修改工程或签发审批。

## 核对来源

脚本对两个归档工程目录逐文件计算 SHA-256，按相对路径重建快照，与[验收摘要](../proofs/T-external.json)对应板的 snapshot 和 PCB 摘要核对。工程、板或必要资料不匹配时停止。详见[原复验记录](t/T-EXTERNAL.md)。

| 案例 | 可核对资料 | 期望结果 |
| --- | --- | --- |
| BREATH-555-R3 原版 | [原生 BOM](../../projects/BREATH-555-R3/fab/R3-bom.tsv) 与[网表](../../projects/BREATH-555-R3/checks/actual.json)均为 TLC555QDRG4。U2.8 接 BAT，U2.1 接 GND。[拓扑配置](../../projects/BREATH-555-R3/checks/offline/r3.topology.json)给出 3.0–4.2 V，[仓库规则](../../reda/checks/electrical.py)引用 TI SLFS043K §5.3，Q 级推荐 5–15 V。 | 仅供电判据为硬反例 `refuted`，进入 repair，待办 `inspect_part_fit`。撤回这条组合证据或换快照后转为 unknown。 |
| INV48-CN R10 route-06 | [几何记录](../../projects/INV48-CN/R10/route-06/geometry.json)与摘要中 route-06 板摘要一致。逐项保留 copper_findings 的网络、图元、层、坐标和关联过孔。AL、DPA、KILL、KILL、V33 分别对应 trace 15、111、256、263、643。 | 5 项 unknown 进入 verify，共用一个 `inspect_local_copper` 待办。需复核邻线、同网铜环、过孔和跨层通路。图元异常不足以判定断路。 |

仅在同版同范围内回放。没有把原生 DRC 的零违规、其他工程、重铺副本、空板、仿真或实测结果当作这些判据的支持证据。这里的手册范围来自仓库已有规则，未重新取得外部手册或原生回执。

## 如何读基准

`benchmark(projects, repeat=5)` 为每个案例的每条策略分别启动全新 Python 子进程。调用方脚本需放在 `if __name__ == '__main__'` 保护下。T 调用一次 `mode=decision` 后用固定清单分配查料或查铜待办。V+W 调用一次 `mode=propose` 后展开候选。完成点是产生相同的判据裁定和逐项待办。两组使用同一份 decision、证据与预算。

- `cold_ns` 是新进程首次预览，`warm_ns` 和 `warm_median_ns` 是同进程后续样本及中位数。用 `perf_counter_ns` 计时，含调用和整理待办，排除建输入、启动进程和核对报告。未清操作系统文件缓存。
- `steps` 计实际调用的 CABA 入口次数，`modes` 记录顺序。`todo_claims` 计待办覆盖的判据条数，`candidates` 计返回候选数。待办不算执行过的工具或实验。
- `unresolved` 计 unknown 和 conflict，`hard_failures` 单列硬反例。`false_releases` 是每次预览的错误放行标志。两例均须阻断，出现授权、支持、满足或丢失全部阻断等情况记 1。冷热样本的非时间结果须一致。
- `equal_coverage` 要求快照、判据卡、证据日志摘要相同，且覆盖全部预期阻断、队列和动作参数。覆盖不等或错放时 `ok=false`，命令退出非零。报告的 `ok` 只代表回放符合预期。

此基准只测离线预览。固定清单只服务于上述两个案例，未测人工时间、实际执行器、费用或端到端修复成本。不能据此推断硬件合格或综合成本降低。

## 2026-12-21 本机记录

使用 `python -B -X utf8 -m scripts.acceptance.vw_acceptance --repeat 5`。以下是单次运行，单位毫秒，非专用性能环境。两组预览覆盖相同、错误放行均为零。V/W 的额外编排在这两例中增加了预览耗时。

| 案例 | T 首次 / 暖中位 | V/W 首次 / 暖中位 |
|---|---:|---:|
| BREATH-555-R3 | 8.42 / 0.18 | 225.93 / 0.92 |
| INV48-CN R10 route-06 | 7.87 / 0.32 | 235.29 / 1.10 |

### 两种判定目标不能混算

- [内置扫参对照](../../tests/decisions/test_w_flow.py)：完整计算 49 个点，3 个超限；只问“是否所有点均不过限”时，第 2 个精算点 `[20, 1]` 就超限，余下 47 个点为未知。两条路径都否定全称命题，第二条没有完成全覆盖计算。
- [局部铜复核](../../tests/pcb/test_w_local_copper.py)：route-06 的 5 个图元疑点均可找到局部几何补偿路径，其中 4 处经同网过孔，1 处剩余铜片在同层连接。没有据此清除 T 原始异常，不代替整网、填充、实际孔壁或实测证据。
- [供电反例](../../tests/analysis/test_w_part_repair.py)：同版合成工程验证手册、供电、封装和替代料；R3 的归档回放与实时取证分开。单独给出缺少配套资料的 R3 工程，模块不会用历史回放替它签认。

### 桌面和可选内核

- 单文件桌面临时工作台通过提案、暂停、恢复、精算反例及原有工作台回归。临时 PCB 测试覆盖一次性审批、拒绝过期快照、回读、恢复与已写副本未结算的中断。
- 默认离线套件跳过 5 项原生测试。按 [T 系列外部复跑方法](t/T-EXTERNAL.md)另跑：嘉立创副本格式检查通过；首次原生 DRC、联合检查和画布遇到启动或预览超时，串行复跑均通过。R3 原生 DRC 0 项，ERC 仍有 7 条警告，网表 104 脚一致。FreeCAD 独立内核的合成 STEP 导出、回读和干涉检测通过，不代表已有整板实体。
- 单文件构建目标目录的依赖解析提示构建机 OpenCV 与目标 NumPy 的版本范围不一致。打包使用独立临时目录，未修改系统安装；工作台回归通过。本次不发布 GitHub，不进行采购、投板或实物试验。
