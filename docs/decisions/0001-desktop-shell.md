# ADR 0001：Reda 的产品形态与桌面壳

- **状态**：已定（2026-12-08）；**2026-12-11 起进入实施**（立项通过，按 B-00 先做壳骨架，见 [IMPLEMENTATION.md](../archive/IMPLEMENTATION.md)）
- **相关**：[DESIGN.md](../architecture/DESIGN.md) · [PLAN.md](../archive/PLAN.md) · [合规检查.md](../archive/合规检查.md)

## 背景

三条已定的事实叠在一起，逼出这个决策：

1. 赛事要求作品"能按提交说明体验、测试或验证"，且**网页版不能替代桌面客户端**（这条针对 EDA 客户端，但也说明评审期待形态）；
2. **Python** 引擎统一实现检查规则、工序状态机和 CLI 驱动，桌面端与命令行可以共用同一套逻辑。
3. 规则要求"赛事期间新立项开发、不接受已有项目"，所以 Reda 在参赛仓库独立实现桌面壳。

## 决策

**产品 = 桌面 app（Tauri 2 壳）+ Python 引擎（sidecar）+ HTML UI；CLI 是内核，app 是它的一个前端。**

```
Tauri 壳（Rust，自己写 ~1k 行）   窗口 / 文件选择 / 进程管理 / 打包
  └─ Python sidecar（我们的引擎）   ops / checks / pipeline / model
        └─ lceda-pro CLI（子进程）  open / invoke / doc / format validate
HTML + JS（4–5 屏）                工程 / 工序 / 报告
```

## 备选与否决理由

| 方案 | 否决理由 |
|---|---|
| **PySide6 / PyQt** | 纯 Python 出原型最快，但打包 200 MB+、UI 观感弱；"可体验"是评分项，观感有成本 |
| **Electron + Python** | 150 MB+，两套运行时，收益只是 Web 生态 |
| **本地 Web（FastAPI + 浏览器）** | 不是桌面 app；评审打开浏览器和打开一个 app 是两种观感 |
| **只做 CLI** | 合规则（CLI 是官方给的形态），但"agent 做桌面 app"是产品决定，CLI 单独不够 |

## 后果

**正面**

- 三条入口同时成立：`reda check P3`（CLI）、双击 app（桌面）、`pytest`（CI）；
- 体积小（3–8 MB），不像 PySide6 那样背一个 Python 发行版；
- UI 用 HTML/JS，迭代最快；壳的代码量小，风险集中在一个文件；
- 与 EDA CLI 共用同一套 JSON 信封，引擎里只需一个 `driver.py`。

**负面**

- 多一套 Rust 工具链要维护（本机已有）；
- sidecar 进程管理有真实故障面：引擎崩了、端口占了、退出不干净——需要"壳负责拉起与回收"的明确规则；
- 打包与签名要额外时间（Windows 下至少一次冷机验证）。

## 实施时机与第一步

**前置**：立项审核通过（规则要求"立项通过后再正式开发"）。

通过后的第一件事不是写 13 道工序，而是**壳的最小可运行骨架**：

1. `cargo new` 一个 Tauri 2 壳，起窗口，写一个按钮；
2. 按钮拉起 `python -m reda.engine --ping`，把 `{"ok":true}` 显示在窗口上；
3. 关窗时确保子进程被回收（不残留 python.exe）；
4. 判据：**连续开关 10 次，任务管理器里 0 个残留 python 进程**。

这一条过了，再往里填 op 和检查器——否则后面每加一个功能都要重做一次进程管理。

## 边界

- 工位、记忆和审批机制在本仓库独立实现；
- 壳自己写，不用任何现成 agent 桌面模板；
- UI 第一版只做 3 屏（工程 / 工序 / 报告），13 道工序不做 13 个页面。
