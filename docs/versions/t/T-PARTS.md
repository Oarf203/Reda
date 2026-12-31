# T-05 至 T-07 离线选料与整单比较

```python
from reda.hardware_ir import selection

params = selection.example()
report = selection.evaluate(params)
assert report["authorized"] is False
for order in report["scenarios"][0]["orders"]:
    print(order["items"][0]["quote"], order["cash_fen"])
# B 1100
# A 3000
```

示例是固定日期的合成数据，地址使用保留的 .invalid 域名。10 块 × 2 件需 20 件。A 起订 100 件，每件 30 分，付 30 元，余 80 件。B 每件 55 分，付 11 元，省 19 元。A 交期较短，所以两者都在非劣集合内。所有比较只读，不访问网络，不修改工程、采购表或审批状态。

## 接入与结果

`evaluate(params, *, project=None)` 接收 JSON 对象。直接使用 `example()` 获取完整字段和嵌套格式。根字段为 `as_of`、`currency`、`cards`、`bom`、`quotes`、`suppliers`、`scenarios`，可选 `budget`。日期为 YYYY-MM-DD，按调用方提供的基准日闭区间判断，实时使用时应更新基准日。不根据机器时钟改写历史试算。

- `evidence_mode=declared` 仅核对调用方声明的一致性。JSON 中的复核人、摘要、原厂身份和适用性声明无法自行证明真实性。上游应将证据卡和复核来源绑定。
- `evidence_mode=project` 需要传入受信任的 `project` 根目录关键字，并在参数内同时给出项目相对 `source` 和 `snapshot`。指定任一工程字段后缺证即阻断。带工程上下文但未指定工程字段时仍可试算独立示例。JSON 不接受项目根路径。
- `checks[位号][卡编号]` 分列 `manual`、`geometry`、各工艺及可选 `project`。每个冲突或缺证在 `issues` 标明位置、代码和原因。单个候选的 FAIL 或 UNVERIFIED 会将其排除，其他合规候选仍可参与比较。
- 总状态 PASS 仅表示所请求的每个场景都有完整可比较订单。UNVERIFIED 表示证据、报价或输入不足。FAIL 表示已检出阻断性冲突。BUDGET_EXHAUSTED 保留已算订单，清空未完成场景的非劣索引，不声称最优或无解。所有结果均含 `authorized=false`。
- `scenarios[].orders` 按现金支出、最长交期、换料行数、余量排序。`frontier` 是非劣订单的零基索引，相同三目标保留余量最少的一项。交期用最慢供应商天数作为风险代理。`unquoted` 列缺有效报价的位号或缺库存的卡编号。另有 `issues` 区分原因。
- `dependencies.design` 与 `dependencies.pricing` 分开。只改报价时前者稳定，`quote_change` 为成本及排序。函数无持久化缓存，也不调用原理图重画。工程模式另返回 `snapshot`、`catalog`、`project_unknown`，上游复用结果时须一并校验。日期变化还需重新核验手册有效期。

## T-05 物料与手册

卡编号仅用于引用，同一身份共用一张卡。身份由制造商、完整订货料号、后缀和原厂封装代码精确匹配，明确无后缀时填空串。SKU、立创 C 号、符号、库版本、模型可放在卡的 `links` 中作为关联资料。报价、封装图和手册分别核对身份。不能用渠道或封装名称覆盖原厂数据。

手册包含原厂 HTTPS 地址、编号、版次、SHA-256、总页数、可用页、复核人和日期。每个条件需原文页、表格行、料号、标题、等级、上下限表头、单位、脚注和适用性复核。输出 `manual.evidence[字段].url` 定位到原文页，`row` 定位到表格行。绝对最大值、OCR、曲线及共享封装图不作推荐工况。单位沿用 `checks.datasheet.UNITS`，BOM 工况为基准单位的闭区间。

| 用途 | 必填工况和补充证据 |
| --- | --- |
| ic | supply_v |
| power | voltage_v、current_a、loss_w、junction_c，以及已复核工作区 soa_reviewed |
| capacitor | bias_v、temperature_c、capacitance_f |
| resistor | resistance_ohm、power_w、temperature_c |
| connector | current_a、voltage_v、temperature_c，以及匹配的 direction |

工程模式使用独立子目录的 .eprj3、同版 PCB、ENET、项目物料表和手册。整单须覆盖工程所有位号，每行 `per_board=1`。卡内 `manual.file` 是工程清单所在目录下的相对 PDF 文件名。重新提取指定页并核对摘要、行、完整型号、表头和限值。IC 还复用 `parts.screen_rows` 及项目已复核的供电脚、实际电压和原文行。其他用途复用目录封装与引脚兼容性。工程缺独立 BOM、原理图等情况另见 `project_unknown`。仅有系列名的 PDF 会保守待核验。

## T-06 尺寸与装配

- `geometry.body` 为实体长宽高和各自的对称公差，按上界与 `max_body_mm` 比较。引脚 `leads`、原厂建议焊盘 `land`、BOM 行的实际焊盘 `actual` 分开保存。实体和焊盘允许不同长度。尺寸匹配使用显式 `tolerance_mm`。
- 每个图案先减 `origin`，按底视图与镜像标志翻转 X，再逆时针旋转 `rotation` 度并统一为 mm。支持直角倍数，1 mil 为 0.0254 mm。按 `pin1` 和唯一脚号比较位置、间距、跨距、形状、尺寸、极性、散热网络与定位柱。孔槽用 `hole=[宽,高]`，无孔为 [0,0]，等长为圆孔，长短轴不同为槽。
- 工程模式从 FOOTPRINT/PAD、PAD_NET 及独立 ENET 回读，使用器件局部坐标，板上旋转和底层放置不改变库内几何。BOM 行另给 `origin_mil`、`rotation`、`pin1`、`roles` 脚号映射，实际尺寸取自原生记录。未支持的异形、分层、偏心、同脚多焊盘及任意角度待复核。
- `assembly[工艺]` 逐项输入焊盘、阻焊、锡膏、钢网、散热孔及可达性的已复核结论、来源和复核人。pass 为明确满足，conflict 为冲突，其余待复核。不自动改库。仅检查给定公差和矩形包围范围，未进行三维碰撞、钢网仿真或原生 DFM。

## T-07 订单与预算

每个 BOM 行指定 `current`、`candidates`、单板用量和整单备损件数。场景可分别为 hand、small_batch、production，指定板数、可选交期上限和合格板数。制板、钢网、贴装、其他四项费用都须显式填入，确认无费用可填 0。合格板数未知时 `per_good_fen` 为 null。

按完整身份汇总板数 × 单板用量 + 备损，再按 MOQ 和包装倍数向上取整。每条报价的 `tiers` 为严格递增的 [数量起点, 全量单价分]。遍历各阶梯首个可购包装数，检查库存，允许多买以降低支出。只支持人民币整数分、每种料选择一条报价、不拆单、不跨币种。供应商运费按整单收取一次，未税货款在供应商内合并后按 `tax_bps` 万分率四舍五入，运费和固定费用按已含税计算。换料数按变更 MPN 的 BOM 行计。

最多 64 张卡、64 行、160 个行候选、128 条报价、每报价 32 个阶梯、三个工艺场景、16 组额外 PDF 回读。搜索共用最多 4096 次扩展，每次候选组合和每张完整订单各计一次。只在当前输入集合内比较。分支耗尽时应调整预算或缩小候选池重新试算。

## 离线回归

在独立仓库根目录用 PowerShell 执行以下命令。

```powershell
$env:PYTHONUTF8='1'
$env:PYTHONPATH=(Join-Path (Get-Location) 'tests')
python -B -m unittest test_t_parts test_q_system.Selection test_datasheet
```

测试包括原生格式合成工程，工程联测使用受控 PDF 提取记录。独立手册测试在已安装 pdfplumber 时使用微型 PDF。未运行 GUI、真实采购、原生 EDA 验收或实物验证。
