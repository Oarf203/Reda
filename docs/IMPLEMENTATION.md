# Reda 实施计划（2026-12-11 起）

> 依据：[DESIGN.md](DESIGN.md)（13 工序）· [decisions/0001](decisions/0001-desktop-shell.md)（产品形态）·
> [PLAN.md](PLAN.md)（赛程）· [验收报告.md](验收报告.md)（BREATH-555 实跑实证）
> 状态：立项通过，**开始正式开发**。

---

## 0. 技术栈（沿用 ADR 0001，不改）

```
Tauri 2 壳（Rust，自写 ~1k 行）      窗口 / 文件选择 / 进程管理 / 打包
  └─ Python sidecar（引擎）           ops / checks / pipeline / model
        └─ lceda-pro CLI（子进程）     open / invoke / doc / format validate
HTML + JS（3 屏）                     工程 / 工序 / 报告
```

| 层 | 选型 | 理由 |
|---|---|---|
| 壳 | **Tauri 2**（Rust） | 3–8 MB，比 Electron 轻一个量级；本机已有 Rust 工具链 |
| 引擎 | **Python 3.11+**，标准库优先，`pytest` 做测试 | 判据/状态机/CLI 驱动迭代最快；评审能 `pip install` 复现 |
| UI | 原生 HTML/CSS/JS（不用框架） | 3 个页面，引框架是负债 |
| 存储 | 文件（`.pipeline/state.json` + `ledger.jsonl`） | 可 diff、可进 Git、评审能直接看 |
| 与 EDA 的接口 | `lceda-pro` CLI（子进程） | 官方唯一稳定面；MCP 模式作为可选加速 |
| 协议 | MIT | 赛事要求开源，MIT 最省心 |

**明确不引入**：数据库、Web 框架、ORM、前端构建链、LLM SDK（模型调用走一个薄 `model.py`）。

---

## 1. 要解决什么（痛点 → 判据）

| 痛点 | 表现（本次实跑里真出现过） | Reda 的对应 |
|---|---|---|
| 许愿不可验收 | "做个呼吸灯" → 画到布线才发现电池 3.7 V、选的 NE555 要 4.5 V | **P0 验收表** + **P2 工作点判据**（器件电压范围必须覆盖电源） |
| 跳步 | 原理图没定就摆封装；PCB 还没建就想导入 | **状态机**：前置未 `passed` 不得开工 |
| 眼睛判据 | "看着挺整齐"；AI 自己也说"布局有点散" | **检查器**：去耦距离 ≤3 mm、电源回路长度、间距 ≥ 规则值 |
| DRC 假绿 | DRC 0 违规，但 VBUS 上没有输入电容 | **P8 ≠ P11**：DRC 只保证规则，**首件验证**才保证能用 |
| 改版无记录 | 补了 C4/C5、改了 R3，为什么改只有聊天记录 | **台账**：选型/豁免/改版三类决定带理由入 `ledger.jsonl` |
| 结构错 | 原理图挂 `Board1`、PCB 挂 `Board1_1`，导入静默失败 | **P5/P6 结构判据**：同板校验、导入前后器件数比对 |
| 顺序错 | 先布线后加宽 → 25 条间距违规 | **P7 判据**：线宽在布线前算好并落 `calc/current.csv` |
| 查不到就编 | 库存 API 不可达 | **三态**：`pass` / `fail` / **`unverified`**；不允许静默写成 pass |

---

## 2. 里程碑（每步带判据，做完才下一步）

### M0 · 壳骨架（0.5–1 天）

- Tauri 起窗口；按钮拉起 `python -m reda.engine --ping`，窗口显示 `{"ok": true}`；
- 关窗回收子进程。
- **判据**：连续开关 10 次，任务管理器 **0 个残留 python.exe**。

> 先做这个是因为进程管理一旦出错，后面每加一个功能都要返工（ADR 0001 的原话）。

### M1 · 只读解析器 + 两个检查器（2–3 天，可离线、可 CI）

- `.eprj3` 只读解析：器件清单、网络表、位号坐标（按 `docs/easyeda-format.md` 的 `||` 行格式）；
- 检查器 1 **P4-netlist**：网表与 `spec` 意图比对（本次 `netcheck.py` 已验证可行：68 脚 0 不一致）；
- 检查器 2 **P8-drc**：吃 `pcb_Drc.checkDetailed()` 的 JSON，判 `totalCount == 0`；
- **判据**：`pytest` 全绿；两条检查器各有**必然失败的反例**（改错网表 → 红；塞一条违规 → 红）。

### M2 · CLI 驱动层（2 天）

- `driver.py`：`open` / `invoke` / `doc api` / `format validate` 四个动作 + 超时 + 信封解析；
- 每次写操作前后**比对产物哈希**（`ok:true` 不算成功）；
- **判据**：对 BREATH-555 跑一遍"读器件数 → 改一个坐标 → 读回"，前后哈希不同且数值相符。

### M3 · 工序状态机 + 台账（2 天）

- `steps/P0..P12.json` 模板 + `projects/<p>/.pipeline/state.json` 实例；
- 状态流转（pending/running/checking/passed/failed/blocked）+ 跳级拦截；
- `ledger.jsonl` 三类决定；`waiver` 必须挂规则号 + 理由 + 责任人。
- **判据**：`reda run P6` 在 P5 未通过时返回 `blocked`；豁免不写理由则拒绝。

### M4 · 三屏 UI（3 天）

- 工程（选目录/看状态）· 工序（13 张卡，红绿黄三态）· 报告（判据表 + 证据链接）；
- **判据**：从 UI 点"跑 P8"，报告页出现检查器输出，且能点开证据文件。

### M5 · 三个案例 + 视频（5 天）

| 案例 | 内容 | 判据 |
|---|---|---|
| 基线板 | BREATH-555（已有全套证据） | 13 工序状态与 `docs/验收报告.md` 一致 |
| 许愿板 | 一句新许愿 → P0–P5 | 检查器先红后绿的过程可录屏 |
| 改版板 | 修一个真实问题（如蓝灯亮度） | 台账里能 diff 出"为什么改" |

---

## 3. 目录结构（实现时遵守）

```
reda/
  engine/        CLI 入口（--ping / run <step> / check <id> / report）
  ops/           driver.py（EDA CLI 封装）  parse_eprj3.py（只读解析）
  checks/        每个检查器一个模块 + JSON 契约
  pipeline/      状态机、台账、豁免
  model/         模型调用薄封装（DeepSeek / 其它）
steps/P*.json    13 张工序卡（模板）
ui/              3 屏静态页面
shell/           Tauri 2（Rust）
tests/           pytest：检查器正例/反例
```

---

## 4. 三条工程纪律（写进 CI）

1. **检查器必须能红**：新检查器提交时附一个 `tests/fixtures/*-fail` 用例；
2. **写操作必须验产物**：`ok:true` 只表示代码跑了（本次实跑踩过）；
3. **不确定就标 `unverified`**：库存、GUI-only 步骤、未实测项，一律三态，不许默认通过。

---

## 5. 与既有文档的关系

- `docs/DESIGN.md`：**为什么这么做**（13 工序的判据长什么样）
- `docs/methods/`：**怎么做**（布局/布线等工程方法）
- `docs/proofs/`：**做过了什么**（每次实跑的命令与返回）
- 本文：**接下来按什么顺序做**
