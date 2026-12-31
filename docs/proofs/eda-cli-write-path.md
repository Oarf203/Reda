> **历史资料**。以下记录保留早期实验条件。当前样板请查阅 [BREATH-555 R3 验收记录](验收报告.md)和[配套制造文件](../../projects/BREATH-555-R3/fab/)。

# 写路径打通：CLI + Source API 实测记录（2026-12-08）

> 目标：验证"官方 Skill + lceda-pro CLI"能真的写进一个 `.eprj3` 工程。
> 结论：**能**。已经用 Source API 在一个新建的文件夹工程里写出导线和网络标签，并
> 落盘成 `.esch2`（77 KB）。下面是从零到落盘的完整序列与踩到的坑。

## 环境

| 项 | 值 |
|---|---|
| Skill | `github.com/easyeda/easyeda-cli-skill`（Apache-2.0），装到 `~/.dsh/skills/easyeda-cli` |
| 检测结果 | `lceda-pro` **4.1.126.e878aa07**，已加入 `PATH` |
| 模式 | `HALF_OFFLINE` |
| 工程 | `<旧工程目录>`（`format: folder`） |

## 已验证的写序列（按顺序，全部 `ok:true`）

```
open --path <…/BREATH-555.eprj3> --headless true      → sessionId（573 ms）
poll getCurrentProjectInfo() 直到非 null               → 第 2–4 秒拿到工程 uuid
createSchematic("555呼吸灯")                            → 返回 undefined，但确实建了
createPcb("555呼吸灯")                                 → 同上
createSchematicPage(schematicUuid)                     → 图页 uuid 6903f5c8d612cacd
sch_SourcePrimitiveWire.add({projectId, schematicName, pageName,
                             line: [[0,0],[100,0]], net: "VCC_555"})
                                                       → { primitiveId: 6c870d0c32ef121a, net: "VCC_555" }
sch_SourcePrimitiveAttribute.addNetLabel({…, net, x, y})
                                                       → { primitiveId: 41e45d281b7537e8 }
sch_SourceDocument.waitForPersistReady({projectId})    → { waitedMs: 595, pendingDocs: [] }
sch_SourceDocument.getPersistState({projectId})        → { isFolder: true, pendingManifest: false }
```

## 落盘产物

```
BREATH-555.eprj3                      3.0 KB  工程清单（JSON：name/boards[]/format:"folder"）
sch/Schematic1/P1.esch2              77.1 KB  原理图日志文档（含刚写的导线 + 网络标签）
pcb/PCB1.epcb2                        0.3 KB
panel/Panel1.epan2                    0.3 KB
sch/Schematic1/Schematic1.ecfg        0.3 KB  原理图配置
```

**这条对我们的层 0 解析器是好消息**：`.esch2` 就是文档里说的"一行一条日志"格式，
77 KB 里装的是刚写的图元，可以离线解析，不需要开编辑器。

## 踩到的五个坑（都已复现）

| # | 现象 | 原因 / 解法 |
|---|---|---|
| 1 | `open --path <工程目录>` → `INVALID_ARGS: unsupported file type` | `--path` 要传 **`.eprj3` 文件**，不是文件夹 |
| 2 | `SYNTAX_ERROR: await is only valid in async functions` | `--code-file` 的代码是**异步函数体**；里面的箭头函数要自己加 `async` |
| 3 | `createSchematic` / `createPcb` 返回 `undefined`，但文件确实建出来了 | 返回值不可靠：**必须回读** `getAllSchematicsInfo` / `getAllPcbsInfo` 按名字取 uuid |
| 4 | 多出一个 `Schematic1_1` | 上一坑的后果：脚本以为没建成功又建了一次。写脚本必须先查后建 |
| 5 | `waitForReady()` 在刚 open 后立刻返回 `false` | 工程树异步构建；**轮询 `getCurrentProjectInfo()`** 比等 `waitForReady` 可靠（实测 2–4 秒） |

另外两条环境性事实（与 CLI 无关，但影响脚本写法）：

- **会话会随命令结束被回收**：`open` 之后在下一条命令里 `invoke` 会 `SESSION_NOT_FOUND`。
  要么 open → invoke → close 写在**同一次调用**里，要么让用户自己开窗口（`origin:"user"`）。
- **PowerShell 抓不到它的 stdout**：用 `Start-Process -Wait -RedirectStandardOutput`。

## 下一步

写路径通了，但"555 呼吸灯板"还差最硬的一步：**放器件**。
`sch_SourcePrimitiveComponent.add` 需要 `libraryUuid` + `name` + 坐标 + 位号，
所以接下来要查：

1. `doc api --class-name LIB_LibrariesList`（有哪些库：系统库 / 工程库 / 个人库）；
2. 器件检索接口（`lib_Device` 相关，17 个命中）——按名称或立创商城编号找器件；
3. 拿到器件后，先放 3–5 个（555、电阻、LED、USB-C、TP4056）验证放置 + 位号，
   再扩到整块板（目标 40+ 器件，DRC 0）。

判据：**器件落盘后 `getAllSchematicsInfo` 能读出 BOM 数量的器件**，再谈 DRC。
## 续：器件库与第一次放置（2026-12-09）

### 库怎么找（关键发现）

| 接口 | 结果 | 耗时 |
|---|---|---|
| `LIB_LibrariesList.getSystemLibraryUuid()` | `0819f05c4eef4c71ace90d822a990e87` | **1 ms** |
| `LIB_LibrariesList.getLibrariesReadyState()` | `ready` | 1 ms |
| `LIB_LibrariesList.getAllLibrariesList()` | `[]`（空数组，但系统库可用） | 153 ms |
| **`LIB_Device.getByLcscIds("C16581")`** | **TP4056-42-ESOP8**，返回 uuid/symbol/footprint/全部属性 | **664 ms** |
| `LIB_Device.search("NE555", …)` | **挂死**：单次调用不返回，整段 invoke 180 s 超时 | — |

结论：**用 C 编号精确查（`getByLcscIds`），不要用模糊 `search`**。
`search` 在 HALF_OFFLINE + 无登录态的 headless 会话里会一直等，等的不是库就绪，而是云端索引。

### 第一次放置真器件

```
sch_SourcePrimitiveComponent.add({
  projectId, schematicName: "Schematic1", pageName: "P1",
  libraryUuid: "0819f05c4eef4c71ace90d822a990e87",
  name: "TP4056-42-ESOP8",   // 用器件名，不要用 uuid
  x: 0, y: 0, designator: "U1"
})  → { primitiveId: "1126dc5428bf408c", designator: "U1" }
```

落盘证据：`sch/Schematic1/P1.esch2` **77.1 KB → 125.6 KB**（+48.5 KB，装进了 ESOP-8 的符号与属性）。

### 现在的瓶颈

不是能力，是**器件清单**：整块 555 呼吸灯要 ~20 个器件，每个都要一个立创 C 编号。
`search` 不通，所以 C 编号要么事先查好（网页/客户端里看），要么改用
`LIB_Device.searchByProperties({ supplierId: "C…" })` 逐条验证。
## 连线完成（2026-12-09）

一次 invoke 做完四件事，**0 错误**：

| 动作 | 结果 |
|---|---|
| 换定时器 NE555 → **TLC555**（C7707） | `remove(withWires)` 删掉旧 U2（连带 1 根线），`add` 新 U2 → `938fb21e140f43e8` |
| 补两个 1k 电阻 R7/R8（充电指示灯限流） | `ec86a485…` / `4484b4d6…` |
| **每个引脚拉 20 单位短线 + 挂网络标签** | **57 根线 / 57 个标签**，全部 `ok` |
| 未用引脚标 no-connect | 7 个（USB-C 的 DN/DP/SBU） |

`sch/Schematic1/P1.esch2`：**517.3 KB → 607.5 KB**。

### 为什么用「短线 + 网络标签」而不是逐段布线

EDA 的连接语义是**同名网络标签即同网**。57 个引脚如果逐段布线，会得到一张谁也不敢看的
蜘蛛网，而且每根线都要避让；用短线 + 标签，读图的人看到的是"这个脚属于 VBAT"，
信息密度高得多。代价是图面不好看（评审时另出截图/PDF 版）。

### 网络表（12 个网络）

```
VBUS_5V   J1(VBUS×4) → U1.4 VCC, U1.8 CE
VBAT      U1.5 BAT → J2.1, U2.8 VCC, U2.4 RESET, R1.1, C3.1, D1.A, D2.A
GND       U1.3/9, U2.1, J1(GND×4+EH), J2.2, R4.2, R5.2, R6.2, C1.2, C2.2, C3.2, D3.K
PROG      U1.2 → R4.1（1.2k → GND，约 1 A 充电）
CHRG_N    U1.7 → R7 → D1.K（红，充电中）
STDBY_N   U1.6 → R8 → D2.K（绿，充满）
DIS_555   U2.7 → R1.2, R2.1
THR_TRIG  U2.6 + U2.2 → R2.2, C1.1
CONT_555  U2.5 → C2.1
OUT_555   U2.3 → R3.1
LED_A     R3.2 → D3.A（蓝，呼吸灯）
CC1/CC2   J1.3 → R5 → GND；J1.11 → R6 → GND（USB-C 5.1k 下拉）
```

### 下一步

1. 跑 DRC（`SCH_SourceDrc` 或编辑器内检查），把 error 修到 0；
2. 导出原理图 PNG/PDF 作截图证据；
3. 导出 BOM，核对 16 个器件的编号与封装。
## 收尾验证（2026-12-09）

### 能拿到的

| 项 | 结果 |
|---|---|
| **BOM** | ✅ 18 个器件，字段：位号 / 型号 / LCSC 编号 / 封装 / datasheet URL；落 `docs/refs/breath555/breath-555-bom.csv` |
| 器件属性全部可读 | `Supplier Part`、`Manufacturer Part`、`Supplier Footprint`、`Datasheet`、`JLCPCB Part Class` |
| 窗口截图 | ✅ 能抓到窗口（`docs/refs/breath555/breath-555-window.png`），但**画布是空的**（见下） |

### 拿不到 / 需要人做的

| 项 | 现象 | 结论 |
|---|---|---|
| **DRC** | `eda.sch_SourceDrc.check(...)` → **`SCH_SourceDrc.check 尚未实现`** | 本版本的 DRC 只能**在客户端里点**（GUI 步骤，按 Skill 规则交给人） |
| **原理图 PNG 导出** | `SCH_ManufactureData.getPngFile(...)` **挂死**（120 s 无返回，headless 与可见窗口都一样） | 不能走 API；改用窗口截图，但必须先让**原理图文档在编辑器里打开**，否则画布是空的 |
| **BOM 官方导出** | `getBomFile("bom.csv","csv")` 立即返回 `undefined` | 官方导出依赖画布/模板，headless 下不可用；改为**从器件属性自己生成**（已成功） |

### 待清理

工程树里现在有两块板：`Board1`（有 Schematic1）和 `Board1_1`（有 PCB1），
是早期"createSchematic/createPcb 返回 undefined 又重试"留下的。要合成一块板。

### 下一步（精确到调用）

1. `dmt_EditorControl.openDocument(<Schematic1 的 uuid>)` → `waitForDocumentReady` → 再截图，
   这样 PNG 里才是真的电路；
2. 让用户在客户端里按「检查」（DRC），或找 `DMT_EditorControl.getCurrentRenderedAreaImage()`
   做"渲染区域"截图；
3. 合板：删 `Board1_1`，把 PCB1 挂到 `Board1`（`DMT_Board.createBoard(schematic, pcb)` 已在别处验证）。
## 原理图渲染成功（2026-12-09，方案 2）

不用人开文档，API 全自动：

```
open --path <…eprj3> --headless false          → session
dmt_EditorControl.openDocument(page.uuid)      → tabId "6903f5c8d612cacd@d73436d8…"
dmt_EditorControl.waitForDocumentReady(page.uuid, 60000) → true
dmt_EditorControl.zoomToAllPrimitives(tabId)   → {left:-83.5, right:1172.5, bottom:-139.3, top:863.3}
dmt_EditorControl.getCurrentRenderedAreaImage(tabId) → Blob(image/png, 253,681 B)
```

产物：[`docs/refs/breath555/breath-555-schematic.png`](../refs/breath555/breath-555-schematic.png)（1794×1432）。

三个关键点：

1. **必须先 `openDocument`**：画布 API（渲染、区域查询、DRC）只对"已打开并激活"的文档有效。
   之前截图是空白，就是因为只开了开始页。
2. **`--headless false`**：渲染需要真实窗口；headless 下 `getPngFile` 会挂死。
3. **`zoomToAllPrimitives` 再截图**：否则只截到视口一角。

### 图上看出来的问题（下一步要修）

- 器件**重叠**：U1（TP4056）与 U2（TLC555）挤在左下角，J1（TYPE-C）与 J2（PH2.0）互相压住；
- 图框（标题栏）在右下，器件压到图框边上；
- 网络标签彼此靠得太近（`VBUS_5V` 一列叠在一起）。

解决：按网格重排器件（`sch_SourcePrimitiveComponent.update` 改 x/y），再重渲染。
## 重排完成（2026-12-09，最终版）

做法：**新建一页 → 4 列 × 5 行网格放 18 个器件 → 重连 → 渲染 → 删旧页**。

```
createSchematicPage(schematic.uuid)          → P4 (0525a7660411b170)
18 × sch_SourcePrimitiveComponent.add(x,y)   → 全部 ok
58 × wire.add + 58 × addNetLabel             → 全部 ok
deleteSchematicPage(旧页)                     → P1/P2/P3 依次删掉
waitForPersistReady                           → ok
openDocument + waitForDocumentReady + zoomToAllPrimitives + getCurrentRenderedAreaImage
```

结果：[`docs/refs/breath555/breath-555-schematic.png`](../refs/breath555/breath-555-schematic.png)（1794×1432，297 KB）。

网格坐标（A4 图框内）：

| 行 | y | 器件（x=140 / 370 / 600 / 830） |
|---|---|---|
| 1 | 740 | U1 TP4056 · U2 TLC555 · J1 TYPE-C · J2 PH2.0 |
| 2 | 610 | R1 10k · R2 100k · R3 1k · R4 1.2k |
| 3 | 480 | R5 5.1k · R6 5.1k · R7 1k · R8 1k |
| 4 | 350 | C1 10µF · C2 100nF · C3 10nF · D1 红 |
| 5 | 220 | D2 绿 · D3 蓝 |

### 教训（写进工序经验）

- **不要用 `update` 挪器件再补线**：桩线和标签还留在旧坐标上，网表会断。
  正确做法是"新建页 → 重放 → 删旧页"，代价是一次 invoke，收益是可重复。
- **网格要落在图框内**：第一次用 3 列 × 6 行（y 到 780）把 LED 压到标题栏上；
  改成 4 列 × 5 行（y 220–740）就干净了。图框约 x∈[50,1010]、y∈[0,820]。
## 布局修正 + DRC 尝试（2026-12-09 收尾）

### 布局：上排压出图框，已修

第一版 4 列 × 5 行用 y=740 起步，U1/U2 的符号体越过了顶部图框线。
改为 **y = 650 / 520 / 390 / 260 / 130**（每行比原来低 90），全部落在框内。
出图：[`docs/refs/breath555/breath-555-schematic.png`](../refs/breath555/breath-555-schematic.png)。

### DRC：接口存在，但报 doctype 不支持

| 调用 | 结果 |
|---|---|
| `eda.sch_Drc.check()` | 返回 **`false`**（布尔门禁；文档说 strict 模式下 warning 也算不通过） |
| `eda.sch_Drc.check(false, false, true)` | 抛 `SCH_DrcUtil: doctype(0) not support check sch drc`（耗时 **125 s**） |
| `eda.sch_SourceDrc.check(...)` | `尚未实现` |

签名与语义（`doc api --class-name SCH_Drc --method-name check`）：

```
check(strict: boolean, userInterface: boolean, includeVerboseError: boolean) → boolean | ISCH_DrcError[]
```

- `includeVerboseError=false` 返回布尔门禁；`true` 返回条目数组，按 `type` 分
  `fatalError` / `error` / `warn`；
- **strict=true 时 warning 也算不通过**；典型场景：刻意保留的未连接引脚（`CHECKFLOATPIN`）
  会让布尔门禁为 false，但零 error。

`doctype(0)` 说明它对"原理图图页"这种文档不认，可能要传原理图文档而不是页。这一条还没试通。

### 鼠标控制 DRC 的尝试（失败）

用 `SetCursorPos + mouse_event` 注入点击：

- ✅ 点画布会出选框、点标签页会切换 —— **注入本身有效**；
- ❌ 点顶部菜单栏（文件/编辑/设计/…，试了 y=12/20/29/30/37/45/55 七个偏移）**没有任何反应**；
- 结论：应用顶栏不吃合成点击（大概率是 Electron 原生菜单或非 DOM 命中区），
  **DRC 需要人手点一次**：设计 → 检查。
## 原理图 DRC 结果（2026-12-09，人在客户端里点的）

> 术语更正：在嘉立创 EDA 里，原理图这一关叫 **「检查DRC」**（面板标题、菜单项都是这个），
> **不叫 DRC**。DRC 是通用 EDA 教材里的叫法，我一直沿用它，是我用词不准，不是这个工具的说法。

第一次运行（y=650 那一版布局）：

```
[警告] 网络图元不在原理图格点上。 D1
[警告] 网络图元不在原理图格点上。 D1_K
[警告] 网络图元不在原理图格点上。 VBAT
[警告] 元件的属性与供应商编号不匹配，建议使用器件库标准化：C2($1115)
致命错误：0，错误：0，警告：4，信息：0。
```

第二次运行（重新放置后）：

```
[警告] 元件的属性与供应商编号不匹配，建议使用器件库标准化：C2($1115)
致命错误：0，错误：0，警告：1，信息：0。
```

**两次都是 0 致命 / 0 错误** —— 原理图检查通过；警告从 4 条降到 1 条。

### 逐条核查（用 API 查的）

| 警告 | 核查结论 |
|---|---|
| 栅格 ×3（D1 / D1_K / VBAT） | 第一次属实：18 个器件里只有 D1 的引脚落在 `(830,246)/(870,246)`，246 不是 5 单位（0.05 inch）的整数倍——`KT-0805R` 符号的引脚纵向偏移是 14，而 D1 放在 y=260。重新放置后消失。 |
| 器件标准化 C2($1115) | **不是我们填错**：C2 的属性是 `Supplier Part = C3856063`、`Manufacturer Part = CL21B104KBFXPJE`，与 `getByLcscIds("C3856063")` 返回的名字完全一致。`$1115` 是客户端内部器件 id，这条在说"该元件引用的是旧版库快照"，建议「设计 → 更新工程库」消灭它。 |

### 结论

- **原理图 DRC 通过**（0 错误），可以进 PCB；
- 唯一剩下的警告是 C2 的"旧库快照"提示，处理方式：布局定稿后点一次「更新工程库」。

### API 侧对应关系（供后续自动化）

| 调用 | 结果 |
|---|---|
| `eda.sch_Drc.check()` | 返回布尔门禁（本次 `false`，因为 strict 语义/警告） |
| `eda.sch_Drc.check(false, false, true)` | 抛 `SCH_DrcUtil: doctype(0) not support check sch drc`（耗时 125 s） |
| `eda.sch_SourceDrc.check(...)` | `尚未实现` |

也就是说：**本版本没有可用的"无界面跑 DRC"接口**，这一关只能在客户端里点。
## PCB 侧：DRC 能无界面跑（2026-12-09）

结论先说：**原理图的 DRC 只能人点，PCB 的 DRC 可以无界面跑。**

```
open --path <…eprj3> --headless true
dmt_EditorControl.openDocument(pcb.uuid)          → 6.8 s
dmt_EditorControl.waitForDocumentReady(...)       → true
pcb_Drc.check()                                   → true        (5.4 s)
pcb_Drc.checkDetailed()                           → { state:"passed", totalCount:0, failedItems:0, violations:[] }
pcb_Drc.getDrcResult()                            → 同上
pcb_Drc.getCurrentRuleConfigurationName()          → "JLCPCB Capability(Two Layers Board)"
```

- 默认规则就是**两层板**（和我们 60×40 两层板的计划一致）；
- 导入变更也通了：`pcb_Document.importChanges(undefined, true)` —— **第二个参数 `force=true` 才会跳过确认弹窗**（不传就卡在弹窗上，240 s 超时，这是我第一次失败的原因）；
- 导入后 `pcb/PCB1.epcb2`：**0.3 KB → 30.8 KB**。

### 但这个 "passed" 暂时不能当证据

- `pcb_Document.zoomToBoardOutline()` 返回 **false** → **板框还不存在**；
- 没有板框、器件也没落位时，DRC 是空转，`totalCount:0` 说明不了问题。

### 两个 API 踩坑

| 调用 | 现象 |
|---|---|
| `pcb_PrimitiveComponent.getAll()` | 刚 `openDocument` 完立刻调会抛 `Cannot read properties of null (reading 'map')`——**要等文档真正就绪**（多等几秒重试） |
| `pcb_Document.getPrimitivesInRegion({minX,…})` | 抛 `o is not iterable`，参数形状不是我以为的矩形对象 |

### 下一步（顺序已定）

1. 建板框：`PCB_PrimitivePolyline.create`（`polyType: "BOARD_OUTLINE"`，**60 mm = 2362 mil、40 mm = 1575 mil**）；
2. 再 `importChanges(undefined, true)`，确认器件落位（`PCB_PrimitiveComponent.getAll()` 等就绪后计数）；
3. 布局（`PCB_Document.autoLayout` 或手工坐标）→ 布线（`autoRouting` 有 900 s 上限，用 `startAutoRouting` 任务模型）；
4. **再跑 `pcb_Drc.checkDetailed()`**，这次才有意义；目标 `totalCount:0`。
## PCB：板框 + 布局（2026-12-10）

### 结构问题先解决

之前导入失败的真因：**原理图挂在 Board1，PCB 挂在 Board1_1，不在同一块板下**。
客户端弹窗原话：「原理图和PCB需要在同一个板子下才能使用此功能」。

```
dmt_Pcb.createPcb("Board1")  → ff19d2ccb0bd1b45（parentBoardName = Board1）
pcb_Document.importChanges(undefined, true) → true
pcb_PrimitiveComponent.getAll() → 18 个器件
PCB1.epcb2: 30.8 KB → 393.9 KB
```

现在工程树只剩一块板：`Board1 → Schematic1(P5) + PCB1`。

### 板框（API 建，不是手画）

`PCB_PrimitivePolyline.create` 的文档写的是 `options.polygon`，但**运行时不认**（一直报
`Cannot read properties of undefined (reading 'getSource')`）。看函数源码才发现是**位置参数**：

```
async create(t, n, i, r, s)   // net, layer, polygon, lineWidth, primitiveLock
```

正确写法：

```js
const poly = eda.pcb_MathPolygon.createPolygon([0,0,"L",W,0,"L",W,H,"L",0,H,"L",0,0]);
eda.pcb_PrimitivePolyline.create("", 11, poly)   // 11 = EPCB_LayerId.BOARD_OUTLINE
// → { primitiveType:"Polyline", layer:11, lineWidth:10, primitiveId:"3c6fe4dc6782b776" }
```

板框 = **60×40 mm = 2362.2 × 1574.8 mil**，左下角在原点。

多边形源数组是**扁平命令式**（`[x,y,'L',x,y,...,'L',x0,y0]`），且用 **SVG 坐标（Y 向下）**。

### 布局

`PCB_PrimitiveComponent.modify(id, {x,y,rotation})` 也是位置参数。18 个器件按功能摆进板内：

| 区域 | 器件 |
|---|---|
| 左侧（USB-C 入口） | J1 (200,800)、R5/R6 5.1k 下拉 |
| 中左（充电） | U1 TP4056 (650,1050)、C1 10µF、R4 1.2k PROG |
| 左下（指示灯） | D1 红 / D2 绿 + R7/R8 1k |
| 中部（振荡） | U2 TLC555 (1350,1050)、R1 10k、R2 100k、C2 100nF、C3 10nF |
| 右侧（输出+电池） | R3 1k、D3 蓝、J2 电池座 (2050,1100) |

结果：**moved=18, errors=0, save=true**（8:51 落盘）。

### 没跑完的两件（环境不稳，不是代码问题）

| 项 | 现象 |
|---|---|
| PCB DRC | `waitForDocumentReady` 时真时假；一旦 false，`pcb_Drc.checkDetailed()` 报「扩展 API 不可用…没有相关订阅」。**就绪时是能跑的**（早先实测 `state:"passed"`）。 |
| 布线 | 未开始 |

### 两条操作经验（已踩）

1. **`open` 返回后必须立刻 `invoke`**：中间 sleep 10–15 秒，会话会消失（`SESSION_NOT_FOUND` / `closed-externally`）。
2. **invoke 里的等待循环要算进预算**：我几次 `REQUEST_TIMEOUT` 都是自己的 `for` 循环（5×20 s）把 200 s 预算吃满，不是接口卡住。
## PCB 布线 + DRC 清零（2026-12-10）

### 结果

```
clearRouting()              → true
startAutoRouting()          → job "autoroute-2"
getAutoJobStatus(jobId)     → running 10% → 24% → … → 96% → completed 100%（约 16 s）
pcb_Drc.checkDetailed()     → { state:"passed", totalCount:0 }
```

**PCB DRC：0 违规。** 出图：[`docs/refs/breath555/breath-555-pcb-routed.png`](../refs/breath555/breath-555-pcb-routed.png)

### 过程（含一次走错）

1. 自动布线第一次跑完，剩 **1 条** Safe Spacing：`Board Outline` vs `Slot Region`
   —— 那是 USB-C 座子在板边的槽位，离板边太近；
2. 我把 J1 从 x=200 挪到 300（+2.54 mm），**没有重布线就直接跑 DRC** →
   违规从 1 条**涨到 52 条**（全部是 `Track vs SMD Pad`，间距 0.598 mm < 要求值）。
   **教训：器件一挪，旧走线就成了垃圾，必须 `clearRouting()` 再重布。**
3. `clearRouting()` → `startAutoRouting()` → 完成 → **0 违规**。

### 关键经验

| 事项 | 结论 |
|---|---|
| 会话存活 | CLI `open` 的会话会随进程消失；**用 `session list` 找到 `status:alive` 的那个 sessionId 复用**，可以连续 invoke（本次全程用 `daff28d5…`） |
| 就绪判定 | `getDocumentReadyState(uuid)` 返回 `notLoaded` / `ready`，比 `waitForDocumentReady` 可靠；**ready 之前调用画布 API 会报「没有相关订阅」** |
| 布线 | 作业模型比阻塞式 `autoRouting` 好：能看进度、能取消、不受 900 s 硬上限 |
| DRC 结构 | `{ state, totalCount, failedItems, violations[] }`；每条含 `ruleName`/`errorType`/`layerIds`/`position`/`obj1Type`/`obj2Type`/`minDistance`/`clearance` |
## 布局返工（2026-12-10，v2/v3）

### v1 的问题（用户指出）

自动布线跑完 DRC 虽然 0 违规，但看图就知道不行：
器件挤在板中央一小块、J1/J2 埋在板内、旋转随意（C2/C3 180°、D1/D2 90°、D3 270°），
走线互相绕。

### 试过 autoLayout，结果更差

`startAutoLayout()` 一秒就完成，但把 18 个器件全塞进 ~1100×1100 mil 的区域，
还随意旋转。**自动布局对这张板没用**。

### v2：按电路流程手工分区

| 区 | 器件 |
|---|---|
| 左缘 | J1 USB-C |
| 左上 | R5/R6 5.1k（CC 下拉） |
| 中左 | U1 TP4056、C3 10nF（上方）、R4 1.2k（下方） |
| 中下 | D1 红 + R7、D2 绿 + R8 |
| 右中 | U2 TLC555、R1 10k（上）、R2 100k（右） |
| 右下 | C1 10µF、C2 100nF |
| 右缘 | J2 电池座 |
| 右下角 | R3 1k + D3 蓝 |

结果：DRC **0 违规**，走线不再纠缠。

### v3：把电池座挪到下边缘、输出级靠近 U2

`J2 → (900,180)`、`R3/D3 → (1900/2060,480)`，重布后仍 **0 违规**。
出图：[`docs/refs/breath555/breath-555-pcb-v3.png`](../refs/breath555/breath-555-pcb-v3.png)

### 仍不理想的地方（诚实记录）

- 自动布线**爱绕远路**：VBAT 一路沿着板顶走大半圈，右下角还留大片空白；
- 板子 60×40 对 18 个 0805/ESOP-8/SOIC-8 来说偏大，器件散开后走线自然变长；
- 下一步可以：① 缩到 50×30 逼布线紧凑；② 手工按网表分组再摆一版；③ 接受当前（电气无误）。
## 布局优化（HPWL）+ FreeRouting 实测（2026-12-10）

### ① HPWL 模拟退火布局（自己写的）

脚本 `proofs/skill/optimize.js`：读 invoke 导出的焊盘几何，以
**HPWL = Σ(网络包围盒宽 + 高)** 为目标，做 6 万次模拟退火（80% 小步移动、20% 交换位置），
带三类惩罚：出板框、器件重叠、接口不靠边（J1 靠左、J2 靠下）。

```
基线 HPWL = 11 766 mil
优化后     =  6 437 mil     （-45.3%）
```

按优化结果重摆 18 个器件 → 内置布线器重布 → **DRC 0 违规**。
出图：[`docs/refs/breath555/breath-555-pcb-hpwl.png`](../refs/breath555/breath-555-pcb-hpwl.png)

**代价**：器件全挤到左三分之一，板子右侧空着（板还是 60×40）。要根治得缩板框。

### ② FreeRouting（开源 Specctra 布线器）跑通了

| 步骤 | 结果 |
|---|---|
| 下载 CLI | `freerouting-cli-2.6.0-windows-x64.zip`（21.3 MB，自带运行时），解压后运行 `freerouting-cli.exe` |
| 导出 DSN | `pcb_ManufactureData.getDsnFile("x.dsn")` → File → base64 → 落盘（清空走线后 10.1 KB） |
| 布线 | `freerouting-cli -de in.dsn -do out.ses -mp 100`，**4.1 秒**完成：46 个网络全部布通，它自己报 0 violation，线长 249.5 mm，1 个过孔 |
| 导入 SES | `pcb_Document.importAutoRouteSesFile(File)` → **true**（14.7 KB SES 成功进板） |

**但 LCEDA 的 DRC 判它不合格**：25 条 `Track vs SMD Pad` 间距违规，
实测间距 0.43–0.50 mm，而本板规则要求 **0.59843 mm**。

试过喂规则文件 `-dr breath555.rules`（按 DSN 里的 `(rule (width 10.05) (clearance 6.03))`
原样抄写），**输出的 SES 与不带规则时逐字节相同（15100 B）** → 规则文件没被采纳，
多半是 DSN 的 `(resolution …)` 单位与 FR 的解释不一致。

**结论**：FreeRouting 这条链**技术上是通的**（DSN→布→SES→导入全绿），
卡在**规则单位对齐**上；要对齐得先搞清 DSN 的 resolution 单位，再写 .rules。

### 当前状态

已经恢复成内置布线器的结果（`autoroute-10`，**DRC 0 违规**，`PCB1.epcb2` 505.2 KB），
FreeRouting 的结果没有留在板上。
## 按模块重摆 + 重布（2026-12-10）

### 布局（模块化，18/18 已落位）

| 模块 | 器件（坐标 mil） |
|---|---|
| ① 输入 | J1(260,1100)、R5(560,1320)、R6(560,1180) |
| ② 充电 | U1(900,1000)、C3(900,1260) 贴电源脚、R4(900,740) |
| ③ 指示 | D1(1150,560)+R7(1330,560)、D2(1150,420)+R8(1330,420)，同向成列 |
| ④ 振荡 | U2(1700,1000)、C1(1700,720) 贴定时脚、R1(1700,1260)、R2(1900,1100)、C2(1900,880) |
| ⑤ 输出 | R3(2000,600)、D3(2160,600) |
| ⑥ 电池 | J2(1250,240) 贴下缘、靠近 U1 的 BAT 侧 |

### 布线参数实测：`engineConfig.rules` 生效，`classes` 不生效

| 试法 | 结果 |
|---|---|
| 默认 `startAutoRouting()` | 4 条 `Track vs Via`（实测 0.5923 mm，要求 0.598 mm，差 6 µm） |
| `engineConfig.rules = {clearance: 24}`（24 mil ≈ 0.61 mm） | ✅ **DRC 0 违规**（布线器确实按 24 mil 让开了） |
| 再叠加 `classes: [{nets:["VBUS_5V","VBAT"], width: 24}]` | ❌ 线宽没变（仍是 7/10/20 mil），且间距规则失效，退回 4 条违规 |
| 换成 `widths: [24,16,10]` | ❌ 同上，仍是 7/10/20 |

**结论**：`engineConfig.rules` 可用；`engineConfig.classes`（网络类）在这个版本里**不生效**，
而且和 `rules` 同时给时会连带把间距规则冲掉 —— 所以**只用 `rules`**。

### 当前线宽分布（179 段）

| 线宽 | 段数 | 说明 |
|---|---|---|
| 7 mil | 46 | 焊盘颈缩（neck），短 |
| 10 mil | 111 | 普通信号 |
| 20 mil | 19 | 电源主干 |

电源网（VBUS_5V + VBAT）52 段里：**20 mil 主干 19 段**、10 mil 12 段、7 mil 21 段（颈缩）。
按 IPC-2221（1 oz、10 °C、外层）：0.5 mm 约 1.6 A，**主干满足 1 A 需求**；
7 mil 的段是进焊盘前的短颈缩，可接受。

出图：[`docs/refs/breath555/breath-555-pcb-modular.png`](../refs/breath555/breath-555-pcb-modular.png)

### 还没做到的

**把电源主干统一到 24 mil** 没有做到（classes 不生效）。可选办法：
① 手工画电源线（板子稀疏，2 条网络，工作量大但可控）；
② 走 `PCB_Drc.overwriteNetRules` 的正规规则路径（要先摸规则名）；
③ 接受 20 mil（电气上够 1 A）。
## 缩板框 + 制造文件导出（2026-12-10）

### 板框：60×40 → 50.8×29.2 mm

做法（脚本 `proofs/skill/step80-shrink2.js`）：

1. 先 `clearRouting()`（要挪器件，旧线必废）；
2. 用**焊盘坐标**算内容 bbox = 2083 × 1080 mil；
3. 目标 50×30 mm（1969×1181 mil）→ 等比缩放 **s = 0.849**，按内容左下标定到 (100,100)；
4. 删掉旧板框（`pcb_PrimitivePolyline.delete`），按新尺寸重建（layer 11）；
5. 以 `rules.clearance = 24` 重布 → **DRC 0 违规**。

新板框：**2000 × 1150 mil = 50.8 × 29.2 mm**。
焊盘 bbox：x[79,1875]、y[100,1017] —— 四边都有 79–133 mil 余量，全部在板内。

出图：[`docs/refs/breath555/breath-555-pcb-shrunk.png`](../refs/breath555/breath-555-pcb-shrunk.png)

### 制造文件（三个都导出来了）

| 文件 | 大小 | 说明 |
|---|---|---|
| `breath555-gerber.zip` | 38.4 KB | 15 个成员：GTL/GBL/GTO/GBO/GTS/GBS/GTP/GKO/GDL/GDD + 3 个钻孔文件 + 飞针测试 json + 下单必读 |
| `breath555-bom.tsv` | 2.3 KB | 18 行（**制表符分隔**，扩展名是 csv 但内容是 TSV） |
| `breath555-pnp.xlsx` | 8.4 KB | 18 行贴片坐标，含 Mid X/Y（mm）、Layer、Rotation、Designator |

调用：

```js
pcb_ManufactureData.getGerberFile("x.zip")   → File（zip）
pcb_ManufactureData.getBomFile("x.csv","csv") → File（实际是 TSV）
pcb_ManufactureData.getPickAndPlaceFile("x.csv") → File（实际是 xlsx）
```

**注意**：`getPickAndPlaceFile` 传 `.csv` 也会返回 **xlsx**（zip 头 `PK`），
保存时按 `.xlsx` 存并按 xlsx 解析（openpyxl 读出来 19 行 × 18 列，正常）。

### 现状

| 工序 | 状态 |
|---|---|
| 原理图 | 18 器件、57 网络标签、DRC 0 错误 |
| PCB 布局 | 六模块分区，50.8×29.2 mm |
| 布线 | 自动布线 + 24 mil 间距规则，**DRC 0 违规** |
| 制造包 | **Gerber / BOM / 坐标 全部导出** |
## 原理图 DRC 走 API 成功（2026-12-10，V4.1.128）

之前 `sch_Drc.check()` 拿不到明细（`doctype(0) not support`）。在**最新版 + 页面已 openDocument 且 state=ready**
的条件下重试，**通了**：

```js
dmt_EditorControl.openDocument(page.uuid)            → tab
getDocumentReadyState(page.uuid)                     → "ready"
sch_Document.waitForAllDocsConsistent({timeoutMs:60000})
sch_Drc.check(false, false, false)                   → true      // 门禁：通过
sch_Drc.check(false, false, true)                     → [ 1 条 ]
```

唯一一条违规：

```json
[{ "type": "warn", "rule": "ATTRMATCHCODE",
   "primitives": [
     { "name": "C2($1I15)" }, { "name": "C3($1I20)" }, { "name": "C5($1I23)" } ] }]
```

即 **三颗 100 nF 电容（C2/C3/C5，同一料号 C3856063）的库快照不一致**（ATTRMATCHCODE =
"元件属性与供应商编号不匹配，建议使用器件库标准化"）。**不是电气问题**，清掉的办法是
客户端里「设计 → 更新工程库」（没有开放 API，`DMT_SourceProject` 的方法全部 @alpha 不可查）。

**结论**：原理图 DRC = **0 错误 / 1 警告**；PCB DRC = **0 违规**。

### 顺带记：GUI 点击的实测边界

授权后试了鼠标/键盘驱动客户端，结论明确：

| 操作 | 结果 |
|---|---|
| 点原理图里的 U1 | ✅ 选中（截图 hash 变化）—— 注入本身有效 |
| 点顶部菜单「文件(F)」/「设计(D)」（多种 y 偏移、慢点击） | ❌ 无任何反应 |
| `Alt` / `Alt+Down` | ❌ 菜单不激活（Down 只移动了左侧树的选中项） |
| `WindowFromPoint(869,29)` | 命中子窗口 class=`C`，root=项目窗口 —— 菜单条在 **-webkit-app-region: drag** 区域内，点击被当拖窗口吃掉 |

**所以 DRC 这类操作走 API，不要指望点菜单。**
