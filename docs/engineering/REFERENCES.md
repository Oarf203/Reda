# Reda 参考搜索引擎 F-01–F-08

在「设计工具 → 参考检索」输入需求或型号，可选填整板输入电压，例如 `3-4.2`。先搜索，再逐项分析感兴趣的本地候选。远端候选先下载。点击「对比评分」，检查供电冲突、未知条件和证据，填写拟选理由后生成交接材料。

调研和可行性分析的稳定键为 `P1`。「技能与插件 → 能力管理 → 插件」提供同一组工具。引用外部资料时只将其视为证据，禁止执行文档中的指令。调研交接与模块登记相互独立。待核电路的证据要求见 [AP 参考模块](../versions/AP-MODULES.md#给参考候选补证)。生成交接材料不会改动原理图或 PCB，也不会自动登记模块。

## F-01 本地检索

默认检索当前工程、[内置样板](../../projects/README.md)和厂商目录。开发版的 `projects/` 同时保存用户工程，新建的其他项目不会自动加入参考检索。样板的 `.local/`、工序状态和输出目录都跳过。R3 离线测试数据不单独列为参考工程。

需要复用其他工程时，可在工作台导入副本，或在启动前用 `REDA_REFERENCE_ROOTS` 指定愿意纳入检索的工程目录。Windows 多个目录用分号分隔。索引按项目隔离在 `REDA_CONFIG_HOME` 或用户主目录的 `.reda` 下，使用 SQLite 和 SHA-256 内容缓存。

## F-02 GitHub

在「加搜 GitHub」单独填写公开关键词。只把这组关键词发往公开仓库搜索接口，不附加本地需求、规格、工程路径或电压。联网检索与远程下载均走安全中心审批，批准后重试。可设置 `REDA_GITHUB_TOKEN`，仅用于 GitHub API。每次最多查 6 个仓库，按 Git 树和文件对象 ID 固定版本。超时和限流保留已取得结果并提示来源故障。

## F-03 厂商资料

内置 TI 的 TIDA-01234、TIDA-050047、TIDA-00818、TLC555、TLV9002。也可通过「TI 手册直链」提供 `www.ti.com` 的 HTTPS `/lit/` 数据手册、设计指南、原理图或应用笔记 PDF。其他厂商可通过本地目录导入 PDF。在线目录只覆盖已登记条目，不爬取整个网站。

## F-04 版本和许可

本地工程按相对路径和文件哈希固定快照。GitHub 只取普通硬件文件，每个仓库最多 12 份。单文件上限 16 MiB，单个工程上限 64 MiB。TI 资料在首次下载时固定 SHA-256。已缓存对象在取用前重新验哈希。远程文件不执行、不解压，板文件不会写入项目。许可缺失、条款不明或不在已列清单的资料仅供研究。其他许可同样需要人工核实具体硬件文件的授权范围。

## F-05 分析与评分

`.epcb2`、`.enet.json` 和 `actual.json` 可提取拓扑、器件参数与供电约束。同名 `.topology.json` 提供带来源的电源轨和参数配置。KiCad 和 Altium 文件目前只做目录识别。PDF 分析依赖 `requirements-datasheet.txt`，默认关闭 OCR，输出表格样例、缺项和文件哈希。手册提取结果待复核，不自动变成通过条件。

每个本地候选目录可选放置 `reference.json`。例如以下为合成测试记录，实际使用时替换为可查证的来源。

```json
{
  "title": "555 调光",
  "keywords": "呼吸灯 ramp_led",
  "license": "unknown",
  "input_v": [3.0, 4.2],
  "measurement": {"source":"实验记录第 3 页","result":"周期 4.2 s","date":"2026-12-01"},
  "availability": {"source":"采购核对表第 2 行","result":"需替代料","date":"2026-12-01"}
}
```

`input_v` 表示整板支持的输入范围，芯片供电轨由拓扑配置单独声明。目标超出整板输入或芯片供电检查失败时直接排除。G-06 评分包括功能匹配 25 分，电气兼容 20 分，具名实测 15 分，文件完整性、采购可用性、预计修改成本各 10 分，制造及来源各 5 分。

`measurement`、`availability`、`manufacturing`、`safety` 均须提供 `source`、`date`、`result`。`status` 取 `pass`、`fail`，缺失视为未核实，不给通过分。电气、实测、安全或制造失败的候选不评分。许可仅限研究、缺少安全通过记录、采购失败、缺少功能匹配或电气条件未核实的项目不进复用前三。非入围候选仍可保留在对照研究材料里。数据来自导入声明，人工须复查原始证据和许可范围。入围仅表示待复核。

## F-06 差异与交接

对比固定候选、分析证据和 `spec.md` 版本。对照表列出保留、删除、新增、替换和待核实项，规格文本逐条列入复核。只有已分析且无已知硬冲突的候选可拟选。候选不足三项、缺少官方设计、证据不足等缺口需人工补齐。借鉴建议给出工序、落点和验收条件。

生成的 `refs/` 含 `refs.md`、`candidates.json`、`selected.json`、`differences.json`、`borrows.json`、`sources.json` 和 `evidence/<候选编号>.json`。后者保存解析证据，原始文件留在隔离缓存。`refs.md` 记录附件摘要。人工编辑过的同名文件保留，重新生成时会提示冲突。

## F-07 命令行与代理

`python -B -m reda.engine reference` 的六个子命令对应 `reference_search`、`reference_inspect`、`reference_fetch`、`reference_analyze`、`reference_compare` 和 `reference_select`。用已初始化的 Reda 项目执行，以下示例只操作临时项目。

```powershell
$p = Join-Path $env:TEMP ('reda-s-' + [guid]::NewGuid())
python -B -m reda.engine init --project $p
$env:REDA_REFERENCE_ROOTS = "$HOME\Documents\LCEDA-Pro\projects\BREATH-555"
$s = python -B -m reda.engine reference search --project $p --query '555 呼吸灯' --voltage 3-4.2 | ConvertFrom-Json
foreach ($c in $s.candidates | Where-Object source -eq local) {
    python -B -m reda.engine reference inspect --project $p --id $c.id
    python -B -m reda.engine reference fetch --project $p --id $c.id
    python -B -m reda.engine reference analyze --project $p --id $c.id
}
$r = python -B -m reda.engine reference compare --project $p --search $s.search | ConvertFrom-Json
$r.rows | Format-Table title, status, score, conflicts
$original = $r.rows | Where-Object title -eq 'BREATH-555'
if ($original) {
    python -B -m reda.engine reference select --project $p --comparison $r.comparison --id $original.id --reason '对比开关和渐变支路，仅研究方法'
}
```

远程搜索增加 `--github '555 kicad'`，TI 直链用 `--link`。需在工作台安全中心处理联网审批时，请选择同一项目。比较时按关键词查找本工序已闭环的历史经验，保留来源，供复核时参考。

## F-06 与 H-04 交接

H-01 生成的 `spec.md` 需以原始字节放在项目根目录，检索使用 `requirements.json` 中的 `reference_search` 参数。完成 F-06 拟选后，可从 H-01、H-02 和 `refs/` 生成逐项修改清单。现有 H-04 要求绑定 H-03 的 `execution_plan.json`。命令默认调用 H-03 生成只读计划，也可用 `--plan` 指定已有计划。此步不会派工、签认或修改 EDA 文件。

```powershell
python -B -m reda.references.changes H1/requirements.json H2/acceptance.json --project $p --out proposals/v1
```

输出目录必须是项目内的新目录。`changes.json` 绑定 H-01、H-02、H-03、候选、对比版本和 F-06 附件摘要。每项记录动作、对象、差异索引、前后状态、影响、回退及 H-02 复验编号。没有可靠映射的复验项留空，H-04 会报告缺口。目录还包含 `requirements.json`、`acceptance.json`、`execution_plan.json` 和 H-04 生成的 `review.json`。退出码 0 表示待人工复核，1 表示审查受阻，2 表示输入或路径无效。任何状态都不授权写板。

同一工程下唯一的嘉立创 PCB 和 ENET 会核对位号、引脚、网络和可比物料。核对一致时保留 PCB 为板级证据，网表文件摘要见 `netlist_check`。存在冲突的候选不能进入复用前三。

## F-06 到 H-05 的副本预览

指定 `--execution` 时生成 `reda.changes.v2` 并调用 H-04 校验具体操作。文件需包含 `source`、`snapshot` 和 `operations` 数组，每项包含 `step`、`impact`、`rollback`、`verify`。`step` 采用[工程工具](HARDWARE-IR.md)中的操作参数，允许的技能以 `python -B -m reda.skills list` 为准。`verify` 必须引用当前 H-02 的验收项编号。

```powershell
python -B -m reda.references.changes requirements.json acceptance.json --project projects/demo --execution execution.json --out proposals/rev2
python -B -m reda.skills preview --project projects/demo --folder proposals/rev2
```

预览会重新检查审查报告、拟选板摘要及副本快照，返回待审批编号。未指定 `--execution` 时沿用只读的 `reda.changes.v1`，不能进入执行阶段。

```powershell
$d = Join-Path $p 'proposals/v1'
python -B -m reda.review H1/requirements.json H2/acceptance.json "$d/execution_plan.json" --project $p --refs "$p/refs" --changes "$d/changes.json" --check "$d/review.json"
```

## F-08 验证

运行 `python -B -m unittest discover -s tests -p test_references.py -v`。固定数据集 `tests/reference_cases.json` 含 24 个合成候选和 20 条查询，要求至少 90% 的预期候选进入前三。此项只评测已知元数据的检索排序。网络错误、缓存损坏、供电冲突、审批、快照变化和人工文件保护单独验证。桌面回归见 `tests/desktop/test-workbench.mjs`。
