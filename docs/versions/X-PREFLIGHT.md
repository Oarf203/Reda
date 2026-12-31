# X 系列 · 工程预审

从「动态 → 任务 → 待决定 · 查证与修复」选择「工程预审」。先点「载入示例 → 只读分析」。也可在「许愿与参考」输入原话，点「带入工程预审」，不需要配置模型。结果是评审问题，不是一份验收证明。

- **先看主要风险和优先反问**。例如启动互锁导致两个模块互等，先核对冷启动供电与默认使能，再考虑继续优化布线。资料不足时最多显示三个优先问题，其余风险在明细中。
- **核对条件和边界**。完整回执的 `topics` 列出关联编号，`skipped` 记录明确不适用的项目条件；未提供某领域的数据不代表已经检查该领域。每条预审卡可查看原因、对象、下一步和已有边界。
- **比较方案**。示例中 A 比 B 便宜但交期更长，二者都保留；更便宜的 C 依赖未解决的高度问题，先补证。没有用一个总分抵消硬约束。
- **转入决策中心**。有适配动作时可手动「带入决策中心 → 只读预览」。只转入本轮至多 12 条非条件满足、未超成本上限的判据草稿及可用动作，不转入结论、豁免、模型调用、审批或板级写入。许愿只带原话，不传答复或报价。动作缺专门输入时仍待补证。原预审清单及未转入项不随会话消失；当前会话完成不代表工程预审通过。详见 [V/W 指南](VW-CABA.md)。

## 从自己的板开始

「使用已导入的测板」填写工程视图中的项目相对路径和完整快照，点「填入测板并替换预审草稿」，确认后再点「只读分析」。也可直接粘贴：

```json
{"board":{"source":"engineering/demo/board.eprj3","snapshot":"替换成工程视图中的完整快照"}}
```

宿主只读 `engineering/`、`candidates/` 下同版工程，重新读取文件清单、BOM、原理图与独立网表的差异、已有供电条件。不会因资料缺失就用历史结论补齐，也不会自动提取未声明的热、阻抗或测试工况。换版后旧快照直接拒绝。仅凭板文件生成的电气邻接关系并不完备，影响范围按全量处理。预审不调用原生 EDA、不创建工程会话或制造文件。

## 只填需要的部分

输入为 JSON 对象，界面可省略 `mode`；宿主入口为 `engineering_decide` 的 `knowledge` 模式，与其他决策模式一样限制输入 512 KiB、输出 2 MiB。以下例子表示一个待确认电源范围：

```json
{
  "design": {
    "text": "做一块电池供电的呼吸灯",
    "requirements": {"input_v": [3.0, 4.2]},
    "references": [
      {"id": "A", "input_v": [5, 12]},
      {"id": "B", "input_v": [2.8, 5]}
    ]
  },
  "review": [4, 51, 55],
  "max_cost": 3
}
```

A 的声明范围不覆盖需求，只否定直接照搬，不能据此断言整个设计无解。B 仅条件相容，仍须核对原文、版本、载荷和外围电路。通过 `design.confirmed` 填入已确认的字段和数值，重新分析；原话与确认内容分开，未识别文字不推定为物理约束。

下表对应随源码分发的可执行示例。可从根目录运行下方命令打印各领域 JSON，按需合并；只有传入的领域会被调度。

```powershell
python -B -X utf8 -c "from reda.knowledge import design,power,production,experience,relations; import json; print(json.dumps(dict(design=design.example(),power=power.example(),production=production.example(),experience=experience.example(),graph=relations.example()),ensure_ascii=False,indent=2))"
```

| 输入与示例 | 如何解释 |
|---|---|
| [design](../../reda/knowledge/design.py) | `text`、`confirmed`、`requirements`、`references` 比较已声明工况；`blocks.depends_on` 只表示启动前置条件，不要把正常反馈误写成依赖环。器件核对完整料号、封装标识、供电、温度与订购量，报价不是实时库存。原理图需独立意图与导出网络；跨页和标签建议不是 ERC。 |
| [power](../../reda/knowledge/power.py) | 坐标和层高用 mm，成品铜厚用 μm。供回路径均提供焊盘、网络和逐段几何，换层用同 XY 的层变化。检查声明的矩形参考面、空洞、回流孔和差分路径几何；不默认 5 mil，不强制分地。串联直流估算不适用于并联铜面，XY 投影代数面积不是电感。 |
| [production](../../reda/knowledge/production.py) | 结温模型为环境温度加损耗乘有效热阻；独立区间上界未必同时可达。区分制造极限与推荐窗口，矩形投影不等于实体碰撞，测试点按指定夹具垂直接近及扫掠范围判断。 |
| [experience](../../reda/knowledge/experience.py) | 按声明的功能块匹配 10 类失效模式；按标签和显式 `as_of` 日期筛选案例。改版前后须同条件、同单位，比较不确定度区间。豁免核对范围、版本、依据及复核记录，不清除任何原始风险。输入的案例和审核人不验真、不自动存入共享库。 |
| [graph](../../reda/knowledge/relations.py) | `edges` 为从输入到依赖对象的有向边，关系可为 electrical、function、power、current、signal、thermal、mechanical、verification。双向影响需写两条边。顶层 `changed` 是变更节点；未知节点或 `complete:false` 退回全量。图只影响优先级，不能豁免检查。 |

### 项目约束、经验和预算

[66 项评审主题](../../reda/knowledge/rules.py)保留原清单编号，分强制、条件、目标、经验、验证、决策六类。它们不是 66 条无条件 DRC 规则。`review:[...] ` 用于点名人工审查，经验只给建议。显式 `checks` 是项目自行提供的数值判据，不自动采用经验阈值。例如：

```json
{
  "snapshot":"R1",
  "facts":{"has_case":true},
  "checks":[{
    "id":"height","rule":20,"subject":"U1","when":{"has_case":true},
    "unit":"mm","allowed":[0,10],"source":"机壳图 2",
    "kind":"enclosure",
    "measurement":{"snapshot":"R1","unit":"mm","interval":[9,12],"source":"封装公差表 1"}
  }]
}
```

- `when` 中的布尔条件明确不匹配时不启用；缺少时先反问。未提供快照、来源或单位不一致时保留未知。填写来源标识并不能证明资料可信。
- `enclosure` 是保守包络，9～12 与 0～10 重叠应保留未决。仅当整个区间落在限值之外才判模型反例。`operating_range` 表示必须全覆盖的工作范围，包含越界工况即可反驳。上、下限之一可为 null。
- `comparison.objectives` 指定同口径指标及单位，均按越小越好比较。`options` 给出 id、source、values 和可选前置卡编号 `requires`，如 `["check.height"]`。不自动换汇、归一化或核验报价。未列入前置判据的风险仍保留在整份报告。
- `max_cost` 限定下一步建议的成本档位 0–6，0 只列风险，不表示计算时间或实际付款。优先处理阻断、模型反例、冲突和高风险，同级考虑影响范围和成本；没有可靠样本不编造信息增益。只缓存同进程内同项目、同版本、输入完全相同的有限纯计算，最多 32 项。桌面重启 Python 进程后不会跨进程命中。

## 验收与限制

```powershell
python -B -X utf8 scripts/isolated_regression.py discover -s tests -p "test_x_*.py"
node --test tests/ui/test-decisions.mjs
python -B -X utf8 -m scripts.acceptance.x_acceptance --repeat 5
python -B -X utf8 -m scripts.acceptance.vw_acceptance --repeat 5
```

[X 回放](../../scripts/acceptance/x_acceptance.py)沿用 [V/W 归档核对](VW-ACCEPTANCE.md)并核对 R10 模型与输出摘要。R3 的 U2 供电不覆盖手册推荐范围。R10 原生 DRC 为零，稳态模型仍存在占空比超限的样本；采样误差包络跨限值则保留待查。绝缘、热与整机复核未签认。两个回放均应阻断，不把仿真当实测。

X-20 的另一项改动是推迟加载 V/W 纯预览不需要的工程编辑、验证和资料检索模块。2026-12-21 同机各执行一轮 `scripts.acceptance.vw_acceptance --repeat 5`，下表只计两次 V/W 版本在新 Python 进程的首次离线预览和后续五次中位数，单位 ms。两轮均保持基准判据覆盖，未错误放行。

| 归档 | 改前首次 / 暖 | 改后首次 / 暖 |
|---|---:|---:|
| R3 | 190.64 / 0.84 | 57.69 / 0.69 |
| R10 route-06 | 197.47 / 1.06 | 54.97 / 0.81 |

这不是 X 预审对旧 T 工具的提速比；V/W 首次预览仍慢于 T 的固定待办。未衡量人工、返工、实测、生产成本或整体节省目标。当前 X 只做预审，不含通用电磁场、热流体仿真、自动签核、自动采购或投板。

### 2026-12-21 本机预览包复核

以下为 X 阶段的历史记录。当前 [Windows 单文件版](../../README.md#windows-单文件版)已包含 V、W、X、Y，联调结果见 [v0.3.0 验收记录](y/Y-ACCEPTANCE.md)。

- 运行 `scripts/isolated_regression.py --all`：851 项中 846 通过、5 跳过；含 68 项 X 测试。工具基准 40/40，工程行为基准 20/20。架构检查、21 项决策面板测试及 UI 流隔离测试通过。本轮不计入先前版本的外部设备测试。
- `dist/Reda-X.exe` 是本地预览包，不覆盖旧版。与 V/W 一样，构建机的 OpenCV 对 NumPy 有不同版本要求；打包依赖安装在独立临时目录中，未更新系统安装。包 SHA-256：`9799fa1500edf74138a03758a3affd6fd80eb79622b5e4c72294a83d1a12c575`。
- 桌面脚本使用临时项目与本机回环测试服务。第一次测试缺少导入测板用的 `REDA_PYTHON`，指定本机解释器后重新完整执行通过。覆盖工程预审、转入 V/W 草稿、暂停继续、PCB 副本回读与原工作台。复跑命令：

```powershell
$env:REDA_PYTHON=(Get-Command python.exe -CommandType Application | Select-Object -First 1).Source
node tests/desktop/test-workbench.mjs dist/Reda-X.exe
```
