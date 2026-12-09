# 写路径打通：CLI + Source API 实测记录（2026-12-08）

> 目标：验证"官方 Skill + lceda-pro CLI"能真的写进一个 `.eprj3` 工程。
> 结论：**能**。已经用 Source API 在一个新建的文件夹工程里写出导线和网络标签，并
> 落盘成 `.esch2`（77 KB）。下面是从零到落盘的完整序列与踩到的坑。

## 环境

| 项 | 值 |
|---|---|
| Skill | `github.com/easyeda/easyeda-cli-skill`（Apache-2.0），装到 `~/.dsh/skills/easyeda-cli` |
| 检测结果 | `lceda-pro` **4.1.126.e878aa07**，`D:/JLC/lceda-pro/lceda-pro.exe`，在 PATH 上 |
| 模式 | `HALF_OFFLINE` |
| 工程 | `$env:USERPROFILE/Documents/LCEDA-Pro/projects/BREATH-555`（`format: folder`） |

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
   再扩到整块板（目标 40+ 器件，ERC 0）。

判据：**器件落盘后 `getAllSchematicsInfo` 能读出 BOM 数量的器件**，再谈 ERC。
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