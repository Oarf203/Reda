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

- `connected:true` 之后的 `invoke` / `functions` / `external`
- `format validate` 对真实 `.eprj3` 源文本的校验
- `open --path` 的双向同步（盘上改动是否自动重载）
