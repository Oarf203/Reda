# CLI 冒烟记录（2026-12-08）

> 目的：确认立创 EDA 专业版桌面端的 CLI 在本机可用，并摸清它能查什么。
> 结论先说：**可用**，而且比预期深——`doc` 命令族能离线查到 728 个编辑器 API 类型
> 和 199 个设计文件格式类型，我们后面每一道工序都有对应的类型可依。

## 环境

| 项 | 值 |
|---|---|
| 可执行文件 | `D:\JLC\lceda-pro\lceda-pro.exe` |
| 版本 | `JLCEDA Pro 4.1.123.e61f456f` |
| 运行模式 | `HALF_OFFLINE`（`lceda-pro mode query`） |
| 适配器探活 | `doctor` → `ok:true`，endpoint `JLCEDAPro15327e3b`，`connected:false`（当前没有编辑器窗口） |

## 结果

| # | 命令 | 结果 |
|---|---|---|
| 01 | `doctor` | `ok:true`，148 ms，`connected:false` |
| 02 | `mode query` | `HALF_OFFLINE` |
| 03 | `session list` | `[]`（没有打开的编辑器） |
| 04 | `doc --help` | 三个子命令：`api` / `external` / `format` |
| 05 | `doc api surface` | ❌ `eda 命名空间下不存在类型：surface` —— 正确用法是 `doc api`（无参数） |
| 06 | `doc format surface` | ❌ 同上，正确用法是 `doc format` |
| 07 | `doc api --help` | 用法：`--class-name` / `--method-name` / `--search` |
| 08 | `doc api` | ✅ **728 个类型**（`DMT_Board`、`IDMT_PcbItem`…） |
| 09 | `doc format` | ✅ **199 个格式类型**（`TPcbPad`、`TRuleWire`、`TPadNetWire`…） |
| 10 | `doc api --search netlist` | 15 条（`ISCH_SourceNetlistNet`、`ISCH_SourceNetlistNetPin`…） |
| 11 | `doc api --search bom` | 7 条（`IPCB_ManufactureDataBomFilterOption`…） |
| 12 | `doc api --search drc` | 10 条（`IPCB_DrcResult`、`IPCB_DrcViolation`、`ISCH_DrcError`…） |
| 13 | `doc api --search gerber` | 4 条（`PCB_ManufactureData`、`IPCB_ManufactureDataGerberLayerConfig`…） |

## 对设计的三个影响

1. **P8 电气检查有结构化结果可用**：`IPCB_DrcResult` / `IPCB_DrcViolation` 说明 DRC
   结果是带字段的对象，不是一张图——检查器可以直接消费，不必截图判读。
2. **P10 制造包有 API 入口**：`PCB_ManufactureData` 与 Gerber 相关的三个选项类型，
   说明导出是命令式可配置的。
3. **`doc` 是离线的**：不需要打开工程就能查签名，因此"先查再写"这条纪律可以自动化，
   也能进 CI。

## 复现

```powershell
$exe = 'D:\JLC\lceda-pro\lceda-pro.exe'
# 注意：PowerShell 的 & 和 > 抓不到它的 stdout（官方帮助里明说）
Start-Process $exe -ArgumentList 'doctor' -NoNewWindow -Wait -RedirectStandardOutput doctor.json
Start-Process $exe -ArgumentList 'doc','api' -NoNewWindow -Wait -RedirectStandardOutput api.json
Start-Process $exe -ArgumentList 'doc','format' -NoNewWindow -Wait -RedirectStandardOutput format.json
```

## 未验证（需要开一个编辑器窗口）

## 编辑器窗口内验证（同日补测）

打开 `Documents\LCEDA-Pro\example-projects\示例工程_快速入门.eprj2`（官方示例）后：

| 命令 | 结果 |
|---|---|
| `open --path <eprj2>` | ✅ 5.8 s，`sessionId dd00be19…`，`renderId 1`，`headless:false` |
| `doctor` | ✅ **`connected:true`**，`bridgeVersion 4.1.123.e61f456f`，`versionMatch:true`，`resultChannel:true` |
| `session list` | ✅ `alive`，`origin:"cli"`，title `示例工程_快速入门 \| 嘉立创EDA(专业版) - V4.1.123` |
| `functions --session <id>` | ✅ 扩展索引（`eext-common 0.1.32` 等，含 `registerFn` 清单） |
| `invoke --code-file` | ✅ 编辑器里执行 JS，`eda` 命名空间 **119 个成员** |
| `format validate <坏文件>` | ✅ 离线可用，**4 error + 1 warning**，逐条带 code / hint / fileLine |

`invoke` 实测到的命名空间（与工序直接对应）：

```
dmt_Project    openProject / createProject / getCurrentProjectInfo / waitForReady / getReadyState
dmt_Schematic  createSchematicPage / getAllSchematicPagesInfo / getCurrentSchematicPageInfo
dmt_Pcb        createPcb / getAllPcbsInfo / getCurrentPcbInfo
pcb_Drc        check / getCurrentRuleConfigurationName / getNetRules / getRegionRules / createNetClass
pcb_Dfm        getDfmRules / getDfmAvailability / checkDfm
lib_*          lib_Symbol / lib_Footprint / lib_Device / lib_LibrariesList
```

`format validate` 对一份故意写坏的 `.esch2` 给出的判据形态（可直接进检查器）：

```json
"summary": { "error": 4, "warning": 1,
  "byCode": { "DATA_NOT_JSON": 1, "DOCHEAD_NOT_FIRST": 1, "MISSING_ID": 1,
              "UNKNOWN_TYPE": 1, "RAW_NEWLINE_OR_GLUED": 1 } }
```

每条 problem 带 `severity / code / message / hint / fileLine / offset`——这正是
"判据要有证据"想要的东西。

## 对设计的修正

1. **P8 有 `pcb_Drc.check()`**，P9 有 **`pcb_Dfm.checkDfm()`**：这两道工序可以真正自动化，
   不只是"给检查清单"。原计划"只做 P0–P5"应调整为 **P0–P5 为主，P8/P9 提前**。
2. **`waitForReady` 必须在读工程树之前调用**：`open` 之后立刻 `getCurrentProjectInfo()`
   会拿到 `undefined`（实测 `EXECUTION_ERROR: Cannot read properties of undefined`），
   这是"工程树异步构建"导致的，官方接口自带说明。
3. **`invoke` 用 `--code-file`，不要用 `--code`**：`--code` 走命令行长度上限（Windows 约
   32 KB），且 PowerShell 传参会被引号吃掉——实测 `--code` 返回空、`--code-file` 正常。

## 仍未验证

- `format validate` 对**合法** `.eprj3` 源文本的通过结果（需要先有 eprj3 工程）
- `.eprj3` 的**双向同步**（盘上改动自动重载 / 编辑器保存自动落盘）：示例工程是 `.eprj2`
  （SQLite），要验证得先在客户端「另存为工程文件夹」得到 eprj3
- `pcb_Drc.check()` / `pcb_Dfm.checkDfm()` 的**真实输出结构**（要在一块真实 PCB 上跑）

## 环境限制（重要）

本机把 CLI 当子进程启动时，编辑器窗口会在**同一条命令结束时被一并结束**（父进程退出后
子进程被回收）。所以"先 `open`、下一条命令再 `invoke`"跨命令用不了同一个会话：

- 现象：`session list` 为空、`SESSION_NOT_FOUND`、`open` 偶发返回空；
- 办法：**同一次命令里**做完 open → invoke → close；或在自己的终端里手动开编辑器窗口
  （`origin:"user"` 的会话不会随 CLI 退出）。

