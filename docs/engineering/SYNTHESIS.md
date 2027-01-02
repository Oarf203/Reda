# L-01–L-04 从工程参考到逻辑候选

## 工作台

在 [AP 源码版](../versions/AP-MODULES.md)中，直接打开「设计工具 → 模块库」即可从同一工作区导入已共享版本、复核参考电路、执行保存过的双项目计划。下面的项目内流程仍可用。

1. 在「参考检索」输入料号、支路名称或关键词。已解析的电路可以点击「搜相似电路」。本地工程首次读取 PCB 和 ENET，后续按候选版本复用索引。GitHub 需先按原流程获批下载并分析，TI 文档沿用原检索流程。
2. 复核许可和证据后，将所需的不同工程作为独立副本导入同一项目。在「工程视图 → 分析 → 对比与复用 → 模块库与自动组合」展开「从当前板提取模块」。框内填位号或点击器件，填写名称、许可、端口与报告。报告格式见[模块工具](HARDWARE-IR.md)。同一项目内可以混合不同版本、不同工程的模块。跨 Reda 项目对比不会自动复制报告。
3. 在「分析 → BOM」点「核对物料与替代料」。可选的项目报价文件见下文。
4. 按功能位置输入模块名称关键词。例如第一个输入「电源」，第二个输入「传感器」。点击「比较组合方案」，展开每轮结果查看模块编号、连接、拒绝原因与得分。检查接法、证据和报价后，可点击「保存候选网表」。存在多个同类输出时，先人工确认接法，精确指定接线请用下述 fixed 参数。
5. P1 代理的 module_preview 可按逗号分隔的模块名称预览，最多尝试 12 次。代理无此候选的发布工具。验收记录与工程签认仍按现有流程办理。

### 检索排序

内容索引包含型号、标称、封装、器件类别、已识别支路。在 reference_search 中传 similar 为已索引候选 ID。对每个网络取器件类别和脚号的无序集合，按重复次数计算网络特征的交并比，跨多板取最高值。相似度达到 0.5 的非关键词命中也可出现。按相似度、关键词命中数、实测通过声明排序。相似只用于发现线索，原八维评分与准入继续独立执行。实测声明来自 reference.json，不能代替原始测试报告。

## 物料表

在当前 Reda 项目的 parts/catalog.json 中按准确料号登记。以下仅为格式示例，库存与价格没有联网更新。

```json
{
  "EXAMPLE-01": {
    "package": "HDR2",
    "pins": {"1":"V","2":"GND"},
    "source": "示例询价单第 1 行",
    "date": "2026-01-01",
    "stock": 20,
    "fen": 50,
    "alternatives": ["EXAMPLE-02"]
  }
}
```

报价以人民币分为单位，按一套 BOM 累计。同型号需有足够库存。阻容需填 value 并换算为 SI 标称值。涉及芯片供电范围还需 supply_v 和 manual，结合原工程工作电压。替代料需单独登记，逐项比较封装、引脚、已知值和供电条件。未覆盖额定功率、精度、时序或所有温度条件，人工核实后才能换料。

## 可重复的命令行操作

先使用[工程工具](HARDWARE-IR.md)的 save_module 建立本项目模块。来源可为导入的 .eprj3 或独立 ENET。每个输入必须连到另一个模块的输出，地回路也要显式声明。供电端口类型用 power，地用 ground。未声明的外部网络、来源变更、缺失报告和未确认授权都会阻止发布。保留内部网络的原始模块前缀，输出网络吸收所连接的输入网络。

```python
from reda.hardware_ir.service import execute

project = "projects/demo"
params = dict(slots={"P":"电源","S":"传感器"}, budget=24,
              fixed={"S.VIN":"P.VOUT","S.GND":"P.GND"}, max_fen=1000)
matches = execute(project, "match_modules", {k:v for k,v in params.items() if k!="max_fen"})
plan = execute(project, "synthesis_plan", params)
print(plan["missing"], plan["attempts"])
if plan["candidate"]:
    print(plan["candidate"]["verification"], plan["plan_id"])
```

每个位置也可直接传有序的模块摘要数组。支持 2 至 12 个位置，每个位置最多 12 个备选，合计最多 128 个端口。fixed 可省略。budget 为 1 至 100 次尝试，默认 24 次。max_fen 可省略，设定后缺少报价的方案不能入选。未设成本上限时允许逻辑候选带采购缺口，已知物料冲突和库存不足会淘汰候选。

按可用输出数从少到多、负载从大到小试接，跳过会超出输出总电流的分支。若所有接线均不满足条件，保留一份失败接线解释原因。单组接线搜索另限 8,192 次分支检查。达到预算、候选截断或接线搜索超限时，`search_limited` 提醒只比较了部分组合。错误可归属某个位置时优先更换该位置，保留其他模块。相同组合不重复展开，同类失败记录 repeat_of。通过逻辑核验得 60 分，最小输出电流余量占 20 分，采购核对通过占 20 分。同分优先已知且较低的总价，再按尝试顺序。仅在已尝试范围内择优。缺失模块列入 missing，需补充设计和证据。

人工核对后，以相同 params 和已审阅的 plan_id 调用 synthesis_publish。重新生成的方案摘要必须一致。文件保存在 candidates/design-摘要 下，包含 design.enet.json、design.topology.json、bom.json 和 review.json。回退时重新选择原工程即可。任何已有同名候选发生变化都不会被覆盖。

**PASS 仅覆盖声明接口、网表、物料映射及已知供电检查。** 检查器重新读取 ENET，对照各来源引脚和接线表，重新运行供电规则和支路计算。候选没有新绘制的原理图和 PCB，整板基线仍可能是 UNVERIFIED。未执行原生 ERC、DRC、仿真或实物验证。

运行 `python -B scripts/isolated_regression.py test_synthesis test_references`。呼吸灯测试从 projects/BREATH-555-R3/checks/offline/pins.enet.json 提取 J2 和 C3，配合合成网表验证重编号与电源网络。示例中所有额定值和报告仅作测试输入。
