# G-01 至 G-13 工程工具

`reda.hardware_ir.service.execute(project, operation, params)` 提供 H-05 调度和 H-06 复验入口。也可以用 `python -B -m reda.hardware_ir --help` 查看操作。要求已经初始化的 Reda 项目。以下示例用工作台「导入副本」产生的 `engineering/board/board.eprj3`，路径和位号按实际工程替换。

```powershell
$p = 'projects/demo'
$src = 'engineering/board/board.eprj3'
$ir = python -B -m reda.hardware_ir inspect_hardware --project $p --source $src | ConvertFrom-Json
$ir.baseline
$ir.components.R1
python -B -m reda.hardware_ir analyze_modules --project $p --source $src
```

## G-01 至 G-02 统一工程模型

`inspect_hardware` 返回 `reda.hardware.v1`。支持单板嘉立创专业版文件夹工程，或只读的 `.enet.json`、`actual.json`。按相对文件名和 SHA-256 计算 `snapshot`。每次读取都重新检查文件清单。目录中只允许工程、配置、JSON、CSV、TSV 和 PDF，拒绝链接和隐藏资源。

`components` 保存器件、引脚和坐标。`nets` 表示焊盘分网，`geometry` 记录走线及过孔，`links` 表示原理图与 PCB 的实例对应关系。`branches` 是拓扑推断和标称值。`rails` 和 `constraints` 来自供电配置及已有器件检查器。同名 `.topology.json` 可引用已复核的同目录手册。原理图图形检查不能确认引脚导通。

如附有独立导出网表，会对照 PCB 核对每个位号的引脚。支持一个文件名含 BOM 的 CSV 或 TSV，列名可用 `Designator,MPN,Value,Package`。缺少采购表时从器件派生 BOM，并在基线记录缺口。

## G-03 至 G-05 模块库

[AP 跨项目复用](../versions/AP-MODULES.md)支持本项目选区、固定共享包和已核验的参考来源。手动组合、自动匹配和参数预览使用同一版本解析入口。桌面表单可直接填写本项目 `checks/` 下的 JSON 报告路径，由本机读取状态、快照和文件摘要。参考草稿独立保存，登记前不会进入自动组合。

`analyze_modules` 按已识别支路返回器件集合、公式及依据。`extract_module` 可指定多个位号提取片段。`save_module` 以内容摘要在当前项目的独立索引中保存版本。`search_modules` 接受 `query`，`get_module` 接受 `key`。`save_module` 和 `extract_module` 共用以下参数形式。

```json
{
  "source": "engineering/board/board.eprj3",
  "snapshot": "替换为工程摘要",
  "refs": ["R1","R2"],
  "name": "分压采样",
  "ports": {
    "VIN": {"type":"power","direction":"in","voltage":[3,5],"ma":1},
    "MID": {"type":"analog","direction":"out","voltage":[1,1.7],"ma":0.01}
  },
  "license":"unknown",
  "records":[],
  "rules":{"exclusive":[]}
}
```

电压单位 V，输入 `ma` 为最大负载，输出 `ma` 为可用电流。每个外部网络均应明确声明。验证记录需有 `snapshot`、`status` 和指向项目内 JSON 报告的相对路径 `evidence`。状态允许 `PASS`、`FAIL`、`UNVERIFIED`。用于组合的通过记录还要提供报告原始字节的 `sha256`。请将报告置于工程快照目录外，例如 `checks/divider.json`。

组合时重新读取报告，核对 `snapshot`、按字典序排列的位号数组 `refs`、完整 `ports`、`status` 和非空的 `test`、`result` 字符串。文件须在 1 MiB 以内。缺少可复核报告、文件变化或存在孤立模块时返回 `UNVERIFIED`。摘要能检查文件是否变化，实测过程及来源仍需人工复核。`rules.exclusive` 声明不可共享的资源，其余使用条件作为记录存储。

`compose_modules` 接受 `instances` 对象和 `connections` 数组。例如 `{"instances":{"A":"模块摘要一","B":"模块摘要二"},"connections":[["A.VOUT","B.VIN"]]}`。检查单驱动、接口类型、电压包络、累计负载、资源占用、许可及记录。接口检查通过才输出带实例前缀的逻辑连接和 BOM。暂不支持双向总线时序、实体拼板和组合后的自动布线。

## G-06 八维评分

见[参考设计评分及准入](REFERENCES.md)。`shortlist` 仅保留最多三个具备复核条件的候选。研究参考、复用复核、工程授权各自独立。

## G-07 至 G-12 工程副本

`preview` 和 `apply` 都接受 `source`、`snapshot` 和 `steps`。只允许在 `engineering/` 或 `candidates/` 中的已导入清单上执行 `apply`。`preview` 不落盘。使用下面的 Python 例子时须已确认操作范围。

```python
from reda.hardware_ir.service import execute

project = "projects/demo"
source = "engineering/board/board.eprj3"
ir = execute(project, "inspect_hardware", {"source": source})
args = dict(source=source, snapshot=ir["snapshot"],
            steps=[dict(op="place_components", ref="R1", x=120, y=100)])
preview = execute(project, "preview", args)
receipt = execute(project, "apply", args)
check = execute(project, "verify_design", {
    "source": receipt["source"], "snapshot": receipt["snapshot"]})
```

| 操作 | 参数 | 限制 |
|---|---|---|
| `set_value` | `ref,value` | 阻容标称值，实际采购型号须复核 |
| `replace_component` | `ref,donor` | 同一板内已存在的同类双引脚阻容，封装一致 |
| `edit_schematic` | `file,net,points` | 从单页既有同网导线端点延伸，不能证明目标引脚接通 |
| `sync_pcb` | `pins` 如 `["U1.3"]` | 按独立 ENET 指定已有目标网，已布铜网络拒绝修改 |
| `place_components` | `ref,x,y` | PCB 绝对坐标 mil，检查中心点重叠，仍需间距检查 |
| `route_pcb` | `net,points,width,layer` | 已知网络折线，线宽 mil，顶底层 1 或 2，点列如 `[[0,0],[20,20]]` |
| `normalize_display` | 无 | 显式补齐缺失的 PCB `preferenceConfig` 和 DRC、禁布区、分区 `display`。保留已设置值 |

编辑器按文件记录修改临时副本，拒绝歧义或不支持的记录。发布前后分别检查清单、原件哈希、器件属性、网络与几何。失败时原件保持不变，成功时返回独立副本路径和恢复编号。相同请求复用已校验的回执。`restore` 接受 `recovery`，从校验过的快照生成新的恢复副本。`compare_design` 接受 `source`、`candidate`，返回逐项差异。

## G-13 调度与复验

`verify_format` 接受 `source` 与 `snapshot`，调用本机嘉立创专业版 CLI 只读检查 PCB 格式，返回原始问题清单。格式与电气结论分别记录。`normalize_display` 仅在明确列入操作时执行，修复后须再次检查新版本。

调用方可通过 `--params 文件.json` 或 `--json` 提交参数。直接调用时遵循当前项目安全策略。代理在 `security.session` 内调用写操作时沿用原始身份并检查项目授权。H-04 只读报告不自动授权执行。模型和外部文件不能指定脚本。

`apply` 返回的 `PASS` 限于副本回读，H-06 须凭新副本及摘要调用 `verify_design`。版本变化返回 `BLOCKED`，已知冲突返回 `FAIL`，证据缺失返回 `UNVERIFIED`。命令行通过时退出 0，已知失败退出 1，受阻或未核实退出 2。需要重新导出真实网表、重新执行 ERC、DRC 及相关仿真与首件验证。文件回读不证明实际铜箔导通。

`python -B -m unittest discover -s tests -p test_hardware_ir.py -v` 运行独立样例。设置 `REDA_EDA_SMOKE=1` 时额外复制本地 R3，用安装的嘉立创 CLI 校验副本 PCB 文件格式。
