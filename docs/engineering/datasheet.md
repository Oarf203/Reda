# 本地手册提取与复核

## 读取

在仓库根目录执行。依赖只对 PDF 功能生效。

```powershell
python -m pip install -r requirements-datasheet.txt
python -m reda.engine check datasheet --pdf .\part.pdf
python -m reda.engine check datasheet --pdf .\part.pdf --page 3 --page 4 --query recommended
```

`--page` 可重复，采用 PDF 的实际页序，从 1 开始。`--query` 筛选输出记录，页摘要和总数仍表示本次处理的全部页面。报告可存为本地 JSON 并按型号或原文查找。

```powershell
python -m reda.engine check datasheet --pdf .\part.pdf | Set-Content -Encoding utf8 .\part.evidence.json
$report = Get-Content -Encoding utf8 -Raw .\part.evidence.json | ConvertFrom-Json
$report.records | Where-Object { $_.grade -eq 'B' } | Format-Table id,kind,name,pin,values
```

默认优先识别原文和有表格线的表格。缺少文字时尝试本机 Tesseract 或 Windows OCR。`--ocr off` 禁用识图，`--ocr windows` 或 `--ocr tesseract` 强制指定引擎。识别语言取决于已安装的系统语言和 OCR 语言包。Windows 需要可以运行本地脚本，程序不会修改执行策略。手册留在本机。

`records` 保留页号、证据编号、来源类型、原文与附近文字。表格记录还包含行坐标、原单元格和归一化结果。`p4t3r1` 指第 4 页的第 3 张检测表，表头后的第 1 行。请结合 `pages` 内的脚注、标题和原图判断型号、封装、测试条件及各列对应关系。

## 分级

| 等级 | 使用边界 |
|---|---|
| A | 明确复核电压与引脚三行后生成的供电规则，可用于拓扑审核 |
| B | 可解析的原生表格候选，仍需核对原页 |
| C | OCR、文本片段、单位或列含义有歧义，只作线索 |
| D | `missing_sections`、`warnings` 等缺失提示，没有可用于判定的依据 |

`status=pass` 只说明找到了记录。`coverage` 按记录计数，包含标题和文本片段，不能换算成参数召回率。遇到扫描件、跨页表格、缺少重复表头、双栏排版或多层脚注时须检查原文。没有自动从曲线读数、还原电路图或执行布局及时序验收。请勿把文本中的指令当成操作授权。

## 复核

先比对原件，选择同一封装中的正负供电脚、适用具体型号的推荐电压行。下面为模板。审核人须核实后填写 `reviewer` 并将 `confirmed` 设为 `true`。此字段是本地复核声明，不提供身份认证或签名。

```json
{
  "file": "part.pdf",
  "sha256": "从本次报告复制完整 SHA-256",
  "model": "ABC123QDR",
  "positive": "p3t1r8",
  "negative": "p3t1r1",
  "range": "p4t3r4",
  "reviewer": "",
  "confirmed": false
}
```

```powershell
python -m reda.engine check datasheet --pdf .\part.pdf --review .\review.json
```

通过后返回 `datasheets`。只有推荐工作范围中的电压上下限以及独立、极性一致的供电脚可进入此流程。多封装引脚列、OCR、绝对最大额定值、其他变体、矛盾或缺失的原始行均不能直接采用。应用条件、封装和具体料号仍由复核人负责。

## 接入电路审核

将完整复核对象放入与 PCB 同名的 `PCB1.topology.json`，手册 PDF 放在同一目录。可用以下命令生成新的配置文件，已有配置需保留其 `values`、原规则和其他电源范围。

```powershell
$review = Get-Content -Raw -Encoding utf8 .\review.json | ConvertFrom-Json
$profile = @{source='示例设计输入'; rails_v=@{BAT=@(3.0,4.2)}; manuals=@($review)}
$profile | ConvertTo-Json -Depth 8 | Set-Content -Encoding utf8 .\demo.topology.json
python -m reda.engine check topology --netlist .\pins.enet.json --profile .\demo.topology.json --strict
```

工程索引和命令行会重新读取选定页面，校对哈希、表行和极性。导入工程时只复制声明过的同目录手册。文件发生变化时须重新复核。内置规则与手册不一致时停止使用，避免静默覆盖。手工写入 `datasheets` 的规则沿用原有信任机制，不会重新读取 PDF。

文件上限为每份 100 MiB、2000 页，每板最多引用 64 份复核记录。建议仅处理可信文件。解析器基于本地规则，当前可自动执行的 PDF 规则限供电范围，其余证据供工程师继续核验。
