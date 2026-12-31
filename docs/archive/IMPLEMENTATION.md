# Reda 实施计划（2026-12-11 起）

> 依据：[DESIGN.md](../architecture/DESIGN.md)（13 工序）· [decisions/0001](../decisions/0001-desktop-shell.md)（产品形态）·
> [PLAN.md](PLAN.md)（赛程）· [验收报告.md](../../projects/BREATH-555-R3/docs/验收报告.md)（BREATH-555 实跑实证）
2026-12-11 的工作台基线旧记为 `2ed4118`，主线可查 [`f2341b0`](https://github.com/Oarf203/Reda/commit/f2341b0134b71111332940947c51a4c3480fa089)。当时 B-00–B-04 已可运行，B-05 的同教程复刻、三个额外项目与演示视频仍待交付。

## 0. 当前实现

| 入口 | 职责与存储 |
|---|---|
| [桌面壳](../../shell/) / [界面](../../ui/) | Tauri 2 管理 Python 子进程。左侧项目文件夹展开 13 道工序，中间为主代理或工序对话与报告，右侧浏览项目文件和 Git 快照。 |
| [引擎入口](../../reda/engine/) | CLI 与桌面命令共用 Python 业务逻辑。项目支持仅保留当前文件或手动记录本地 Git 快照。 |
| [工序](../../reda/pipeline/) / [检查器](../../reda/checks/) | 项目 `.pipeline/P*.json` 保存状态和产物引用，`ledger.jsonl` 保存决定。共享记录、依赖版本和变更复核保存在项目 SQLite 数据库。 |
| [代理与记忆](../../reda/model/) | 支持供应商配置、同步派单、受限工具、流式输出及供应商用量。SQLite 持久化对话、工序记忆、交接分段和派单回执。 |
| [EDA 驱动](../../reda/ops/) | 读取文件夹工程，通过官方 CLI 在副本上修改器件位置，保存后独立读回坐标和哈希。 |

## 验证入口

仓库根目录运行 `python -B -m unittest discover -s tests -v`。2026-12-11 本机通过 16 项测试。`cargo build --locked --manifest-path shell/Cargo.toml` 构建桌面开发版。代理调度用例使用模拟模型，样板实证见[验收报告](../../projects/BREATH-555-R3/docs/验收报告.md)。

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

### B-00 · 壳骨架（0.5–1 天）

- Tauri 起窗口；按钮拉起 `python -m reda.engine --ping`，窗口显示 `{"ok": true}`；
- 关窗回收子进程。
- **判据**：连续开关 10 次，任务管理器 **0 个残留 python.exe**。

2026-12-11 已验收。Windows 本机离线构建成功，窗口启动时和点击按钮时共用同一条 ping 调用。`powershell -ExecutionPolicy Bypass -File tests/desktop/m0-recycle-test.ps1` 连续 10 轮收到引擎响应、正常关窗、Python 子进程残留为 0。当前开发版从源码树运行，依赖本机 Python。

### B-01 · 只读解析器 + 两个检查器（2–3 天，可离线、可 CI）

- `.eprj3` 只读解析：器件清单、网络表、位号坐标（按 `docs/easyeda-format.md` 的 `||` 行格式）；
- 检查器 1 **P4-netlist**：网表与 `spec` 意图比对（本次 `netcheck.py` 已验证可行：68 脚 0 不一致）；
- 检查器 2 **P8-drc**：吃 `pcb_Drc.checkDetailed()` 的 JSON，判 `totalCount == 0`；
- **判据**：`pytest` 全绿；两条检查器各有**必然失败的反例**（改错网表 → 红；塞一条违规 → 红）。

### B-02 · CLI 驱动层（2 天）

- `driver.py`：`open` / `invoke` / `doc api` / `format validate` 四个动作 + 超时 + 信封解析；
- 每次写操作前后**比对产物哈希**（`ok:true` 不算成功）；
- **判据**：对 BREATH-555 跑一遍"读器件数 → 改一个坐标 → 读回"，前后哈希不同且数值相符。

2026-12-11 已通过 B-02 写入验收。`python -m reda.engine move-copy --project <工程.eprj3> --ref C1 --x 875 --y 1250` 在全新副本调用官方 CLI，关闭会话后重新读取 PCB。BREATH-555 的 18 个器件中仅 C1 从 (850,1250) 移至 (875,1250) mil。源 PCB SHA-256 为 `3c54f2c27c22fd71a3f7d33a0a19d9f22df4020c0e76b40fb2f49e72a808b5d1`，保存后副本为 `1d48161c377d529a9e4006a27851b751f56cd23dabac9a1d4f1cde7c054ed04b`。官方严格格式校验在移动前后均报告 4 条 `SCHEMA_REQUIRED`，该样板的严格格式校验仍未通过。

### B-03 · 工序实例化 + 状态机 + 台账（3 天）

- **模板 → 实例**：`steps/P0..P12.json`（全局一份）+ `projects/<p>/.pipeline/P*.json`（每项目一份）；
  新建项目时「下拉」整套 13 步，按项目类型标 `skipped`（如只做供电小板跳过 P5/P6），**编号永不重排**；
- **状态机**：pending / running / checking / passed / failed / blocked；前置全 `passed` 才开工；
- **经验与状态分离**：判据挂在模板（改一次所有项目受益），证据挂在实例（只属于该项目）；
- `ledger.jsonl` 三类决定（选型/豁免/改版）；`waiver` 必须挂规则号 + 理由 + 责任人。
- **判据**：
  1. 新建两个项目 → 各自生成 13 个实例，**状态互不影响**（A 的 P6 passed 不会让 B 的 P6 变绿）；
  2. 改一次 P6 模板判据 → 两个项目的 P6 检查行为同时改变；
  3. `reda run P6` 在 P5 未通过时返回 `blocked`；豁免不写理由则拒绝。

2026-12-11 三项 B-03 验收通过。仓库根目录运行 `python -m reda.engine init --project <项目目录>` 初始化 13 步，按需追加 `--skip P5 P6`。`run P6 --project <目录>` 复核前置并执行共享规则，`status --project <目录>` 查看项目状态。P4、P8 调用现有检查器。人工复核工序按对应模板提供产物及 `reviews/P编号.json`，含 `reviewer`、`approved: true` 和 `artifact_sha256`；P6 还从 `placement.json` 读取实测 `max_decoupling_mm`。`decision P6 waiver --project <目录> --rule <规则号> --owner <责任人> --reason <理由>` 追加决定。豁免记录供复查。复跑 `python -m unittest discover -s tests -v`。

### B-04 · 项目工作区、工序与报告（已实现）

- **工程**：左侧**项目文件夹**（切换项目）→ 列出各项目的 `.eprj3` 与工序进度；
- **工序**：按当前项目实例渲染 13 张卡（绿/红/灰=skipped/黄=blocked），点开看判据与证据；
- **报告**：判据表 + 证据文件链接 + 台账；
- **判据**：UI 切项目时工序列表跟着换（实例数据，不是模板）；点"跑 P8"后报告页出现检查器输出且证据可点开。

### B-05 · 同教程复刻与三个额外项目

| 运行 | 工具环境 | 取证范围 | 状态 |
|---|---|---|---|
| BREATH-555 R3 | 嘉立创 EDA 专业版 CLI 与专用改版脚本 | [样板验收记录](../../projects/BREATH-555-R3/docs/验收报告.md) | 已核对 104 个引脚，待实测 |
| BREATH-555 教程复刻 | Reda，在新工程中按同一教程操作 | 同一规格、逐项网表、DRC 与制造文件 | 待运行 |
| 额外项目 1、2、3 | Reda，三个独立项目目录 | 各自需求、模型、人工介入和验收结果 | 待选题并运行 |

教程复刻优先使用同一模型及相同版本的 EDA，记录实际模型 ID、教程版本和工具版本。对照时分别列出人工修正次数、耗时、网表差异、DRC 违规数和制造文件完整性。旧运行缺失的指标标记为“未记录”。三个额外项目分别报告结果，用于评价跨项目适用性。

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

- `docs/architecture/DESIGN.md`：**为什么这么做**（13 工序的判据长什么样）
- `docs/methods/`：**怎么做**（布局/布线等工程方法）
- `docs/proofs/`：**做过了什么**（每次实跑的命令与返回）
- 本文：**接下来按什么顺序做**
