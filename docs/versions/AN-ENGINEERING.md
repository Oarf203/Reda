# AN · v1.14.0 工程核验与工具效率

[首页](../../README.md) · [工作台操作](../guides/WORKBENCH.md#复算分压并核对阻容) · [改动编号](../CHANGES.md) · [上一版](AM-WORKFLOW.md)

本页适用于 **v1.14.0 源码版**。公开的 [Windows 单文件版](../../README.md#windows-单文件版)仍为 v1.12.0。AN 在双通道 ADC 分压样例上检验了三个独立问题。给定条件是否满足、实际选用的阻容是否正确、图纸与导出文件是否一致，分别有各自的结果。三项均通过后，实物和制造仍须另行核验。

## 复算双通道分压

在调研工序中要求使用 `engineering_sweep` 的 `divider` 模型，传入下面的参数。工具参数 `params` 是对这个对象做一次 JSON 序列化得到的字符串。两路只共享 VDD 和 GND，负载从输出接到 GND，电容并在下臂两端。

```json
{
  "model": "divider",
  "source": "ADC-DUO-33 v1",
  "rail": "VDD",
  "ground": "GND",
  "supply_v": [3.135, 3.465],
  "limits": {"error_pct": 2.5, "settling_us": 1000, "current_ma": 3},
  "channels": {
    "A": {
      "target": "1/3",
      "upper": ["R1", "2kΩ", 1],
      "lower": ["R2", "1kΩ", 1],
      "cap": ["C1", "100nF", 10],
      "effective_nf": [80, 120],
      "load_ohm": [100000, null]
    },
    "B": {
      "target": "2/3",
      "upper": ["R3", "1kΩ", 1],
      "lower": ["R4", "2kΩ", 1],
      "cap": ["C2", "100nF", 10],
      "effective_nf": [80, 120],
      "load_ohm": [100000, null]
    }
  }
}
```

在仓库根目录用 PowerShell 执行以下命令即可离线复算本页示例。完整结果的 `worst` 保留极值对应的各轴取值。聊天回执和调研稿另列最大绝对偏差所在的通道、上下臂实值和负载。

```powershell
python -B -X utf8 -c "from pathlib import Path; import json; from reda.checks.study import sweep; text=Path('docs/versions/AN-ENGINEERING.md').read_text(encoding='utf8'); data=json.JSONDecoder().raw_decode(text[text.index('{'):])[0]; print(json.dumps(sweep(data),ensure_ascii=False,indent=2))"
```

每只器件的三项输入依次是位号、带单位的标称值、公差百分数。每路目标用精确分数字符串。负载下限为 100 kΩ，上限 `null` 表示开路。例中 80–120 nF 是独立给定的有效范围。实际项目需要用偏压、温度和老化数据支持这个范围，不能仅靠 100 nF ±10% 推出。

| 核对项 | 端点复算 | 限值 |
|---|---|---|
| A 路相对 1/3 的误差 | −1.980133% 至 +1.337793% | 绝对值 ≤ 2.5% |
| B 路相对 2/3 的误差 | −1.328838% 至 +0.664452% | 绝对值 ≤ 2.5% |
| 两路中最慢的 1% 建立时间 | 372.097751 µs | 严格小于 1,000 µs |
| 两路合计最大静态电流 | 2.352457 mA | ≤ 3 mA |

参考电压 2 个端点，每路各取上臂、下臂、有效电容和负载的两个端点，共 2 × 16 × 16 = **512 个工况，超限 0 个**。A 路最小比值发生在 R1 为 2,020 Ω、R2 为 990 Ω、负载为 100 kΩ 时。与独立节点电流计算的六个极值逐项比较，以表中单位计算的最大绝对差小于 6 × 10⁻¹⁴。

补充对照用固定随机种子 18093 生成 45 组一至三路输入，分别把下臂与负载先并联再与上臂串联。共 65,720 个端点，逐组对照超限数量和极值，4 组满足限制，41 组至少一个工况超限。此项属于离线数值检查。

**等号如何处理。** 误差和总静态电流允许等于限值。按输入的十进制数和目标分数计算，先将每路电导和电源电压分别通分，再用整数比较总电流。建立时间采用对数计算，等于限值时仍判为超限。以两只 1 kΩ ±1% 的电阻空载等分为例，最坏误差恰好为 ±1%，限值 1% 时通过。若某一路电流为 1/3 mA，限值写成 0.3333333333333333 mA，这一路就已超限。显示时的舍入不影响判定。

另用固定种子 270109 生成 72 组一至三路电路，按串并联等效电阻独立计算。对最大误差和电流分别取最近的浮点数及其前后相邻值作限值。432 次比较累计覆盖 198,072 个端点工况，超限数和最大电流均与独立计算吻合。

模型支持 1 至 3 个独立输出，固定端点只计一次。负载电导为 g，开路时取零。上臂 U、下臂 D、有效电容 C 均换算为 SI 单位，输出比为 `k = 1 / (1 + U/D + U·g)`。用 `k/target − 1` 计算相对误差，用 `ln(100)·C / (1/U + 1/D + g)` 计算从零开始的一阶响应达到 1% 的时间。各路 `V·k·(1/D + g)` 相加得总静态电流。该模型未覆盖共臂串链、额外支路、非理想参考源、充电峰值、ADC 采样保持、漏电或通道切换。

## 从报告到原生图

1. **写入可复算段。** 用调研的 `publish_record` 保存 `REFS`。在 `value` 里独占一行写 `@divider ` 加上压成单行的原参数 JSON，另在 `evidence` 写明依据。系统生成计算段和输入摘要。读取时复算，超限、输入不全或计算段损坏会阻断自动交接。无法解析的 JSON 会被拒绝。普通历史报告仍按原流程处理。程序只核验结构化段，正文判断和资料真实性由人复核。
2. **核对交接。** 成功保存后，程序按本次文件摘要、有效工序和权限核对工作台状态。默认交给 P2「需求确认」，显示编号随项目目录变化。两份文档须一起签认，后续修改任何一份都使同版签认失效。问题卡把「0805 通孔」等用语标出来，保留原选项与答复编号。
3. **按位号准备设计。** `prepare_design` 的完整写法和 `query_ids` 加 `sheets` 简表都支持顶层 `requirements`，例如 `{"R1":{"value":"2kΩ","tolerance_pct":1}}`。有分压段时还会核对上下臂、电容与输出网络的实际连接，并保存 `divider_revision`。本地要求不可放宽调研约束。旧项目缺少独立要求时仍可复核连线，阻容项显示未核验。
4. **核对库与导出。** 原生图连线前校验器件身份、引脚、标称值和公差。重开后回读 ENET 的物料和电气属性，复核引脚、原理图 DRC、图面、BOM 与同步板焊盘。已知冲突会阻断相应步骤。缺属性时列为未核验，不从型号编码猜值。只有已识别的两端阻容、连接器或测试点时才可标记芯片供电检查不适用，未知器件和缺手册的芯片继续提示。
5. **查异常。** 同轮同批的查料详情按料号、页偏移与摘要复用，仍需读取许可。跨批冲突、缺页和过期结果不能作为已读齐的候选。查料回执的 `outcome` 区分完整、部分和整批超时。打开、就绪、查询、关闭分别计时，库搜索和几何提取包含在查询时间内。就绪受 30 秒上限和整批截止时间共同限制，原生请求或进程超时后停批，未执行的条目单列。

## 实现与回归

| 编号 | 代码 | 重点复验 |
|---|---|---|
| AN-01 | [分压工况](../../reda/checks/divider.py) · [报告复算](../../reda/pipeline/divider_report.py) | [精确目标、超限与篡改](../../tests/analysis/test_an_divider.py) |
| AN-02 | [按位号核对](../../reda/components/passives.py) · [ENET](../../reda/schematic/audit.py) | [正确与错误选料、缺属性](../../tests/eda/test_an_passives.py) |
| AN-03 | [受限计算](../../reda/core/expression.py) · [纠错提示](../../reda/model/turn_guidance.py) | [格式、定义域、资源上限和超额批次](../../tests/agent/test_an_recovery.py) |
| AN-04 | [查料详情](../../reda/model/part_queries.py) | [分页、复用、撤权和冲突](../../tests/agent/test_an_recovery.py) |
| AN-05 | [编辑器会话](../../reda/schematic/native.py) · [原生适配器](../../reda/schematic/native.js) | [超时与清理](../../tests/analysis/test_ac_devices.py) · [批次边界](../../tests/analysis/test_ad_parts.py) |
| AN-06 | [布线与标签](../../reda/schematic/layout.py) | [Source 与 Canvas 对照](../../tests/eda/test_an_labels.py) |
| AN-07 | [交接回执](../../reda/model/reference_turn.py) · [供电适用性](../../reda/checks/topology.py) | [报告与同版签认](../../tests/workflow/test_an_handoff.py) · [问题卡](../../tests/ui/test-chat.mjs) |
| AN-08 | [版本规则](../VERSIONING.md) · [隔离入口](../../scripts/isolated_regression.py) | [从调研到设计草稿](../../tests/workflow/test_an_handoff.py) · [桌面端](../../tests/desktop/test-workbench.mjs) |
| AN-09 | [十进制标称值](../../reda/checks/electrical.py) · [限值比较](../../reda/checks/divider.py) | [公差等号、相邻限值与循环小数](../../tests/analysis/test_an_divider.py) |

## 隔离验收

```powershell
python -B scripts/release_version.py --check
python -B scripts/isolated_regression.py test_release_version test_af_build_info
python -B scripts/isolated_regression.py test_an_divider test_an_passives test_an_recovery test_ac_devices test_ad_parts test_an_labels test_an_handoff
python -B -X utf8 scripts/isolated_regression.py --all
python -B -X utf8 scripts/isolated_regression.py --desktop
python -B -X utf8 scripts/check_architecture.py
python -B -X utf8 scripts/check_repository.py --worktree
git diff --check
```

| 核对范围 | 结果 |
|---|---|
| AN 定向测试 | 前述 7 个测试模块共 68 项通过，已计入全量 |
| 全量 Python | 共 1,979 项，1,973 项通过，6 项按环境跳过 |
| 严格基准 | 工具 40/40、参考 20/20。流程采样已执行，耗时受并行负载影响 |
| 桌面 | JavaScript 137 项通过。桌面定向 Python 147 项中 144 项通过、3 项跳过。离线构建和 WebView2 交互通过，开发版标识为 v1.14.0 |
| 源码与目录 | 换版与构建信息 9 项通过。架构检查、逐文件索引、链接、上游摘要和差异空白检查通过 |
| 副本验收 | 基于 AM 源码提交 `de2fd4c` 的独立副本，逐字节核对 65 份变更和反向恢复。副本内 84 项覆盖版本、AN 回放与实时进度 |

隔离环境有 6 项跳过。4 项为须单独启用的嘉立创 EDA 测试，另 2 项分别涉及 Archify 原生 Rust 与 libclang 以及 FreeCAD Part。桌面定向的 3 项跳过与其中的嘉立创 EDA 用例重合。下文的原生联测单独统计。

仓库脚本 `check_repository.py --worktree` 识别了 1,182 条带链接的逐文件说明和 427 条上游记录。另从 Markdown 第一列提取路径，并将链接目标解析到仓库根目录，核实 1,609 个文件各有一条登记。外部旧版预检脚本只识别裸反引号路径，对这一格式会报 0 条，未将该检查记为通过。

**离线回放。** 固定本地模型响应，经过实际调研写入审批、交接和设计写入审批。用项目第 30、33 轮的存档条目各还原出 0/4 命中、1 项超时、3 项跳过。第 36 轮为 4/4 命中，八份历史详情的摘要逐条一致。按原请求顺序重放后，实际读取四次，另四次复用回执。首次四条详情正文和元数据共 4,063 字节，四条复用结果共 1,589 字节，按 UTF-8 序列化结果对象计数，未计模型上下文。两个正确设计通过，两种错值写法和一次虚报标称值均被拦截。原来未绑定电气要求的两份图仍可做 L3 连线复核。连续同类计算错误会收到针对性提示，重复失败参数会被阻止，先前成功的回执保留。超额批次整批不执行，最多给一次修正机会。

**边界交接。** 三个临时项目分别调整误差、总电流和建立时间上限。每个项目先保存满足要求的条件，再用共享记录变更把限值收紧到不满足，最后恢复原限值。调研工序和 `check_handoff` 均先允许交接，随后阻断，恢复后再允许交接。三个项目均未自动签认。

**原生联测。** 2027-01-01 在 Windows 上用独立嘉立创 EDA 工位和既有逐脚意图复验。仅为绘图试验跳过前四个工序，未生成真实签认。

- 两个新会话各查到 4/4 个料号，总耗时约 25.9 秒、24.8 秒，就绪耗时约 8.4 秒、11.9 秒。此前超时的根因仍未确定。
- 原样输入和补入六只阻容要求的样板均首次绘图通过。带要求的样板共 7 个器件、4 个网络、16 个引脚、16 个焊盘，原理图 DRC 为 0。Source 模式预判的 17 处标签与重开结果一致。冲突只涉及 A 网，其他网络的线段、标签和所有引脚位置保持不变。BOM 与两份历史图逐字节一致。
- 单独把 R1、R4 改选为 C17520 并在设计中自报 2 kΩ。库中实值为 2.2 kΩ ±1%，器件预检指出两个位号并拦截，未发布原生工程。结束时活动会话为 0。

以上结果不能估计稳定提速或模型用量降幅。本轮未重新调用付费模型。仍缺独立采购表、实际偏压和温度下的有效容值证据、样板实测与制造审批。同步板只核对焊盘连接，未验收 PCB 布局布线或板级 DRC。
