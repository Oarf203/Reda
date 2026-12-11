# 交接（Reda）

- 时间：2026-12-11 08:45　分支 `main`　HEAD `f98c505`　提交 41 个
- 状态：**立项通过，正式开发阶段**；工作区干净

---

## 现状

BREATH-555 的**实跑验收全部完成**（原理图 DRC 0 错误、PCB DRC 0 违规、网表 0 不一致、
Gerber/BOM/坐标三件齐）；**Reda 的代码一行还没写**，实施计划已定到 M0–M5。

---

## 已完成（可直接复查）

| 项 | 证据 |
|---|---|
| 13 工序设计 | `docs/DESIGN.md`（29.2 KB） |
| 产品形态 ADR（Tauri + Python + CLI） | `docs/decisions/0001-desktop-shell.md`（已改「实施中」） |
| 实施计划 M0–M5 | `docs/IMPLEMENTATION.md`（7.5 KB） |
| 实跑验收报告 | `docs/验收报告.md`（5.9 KB） |
| 布局布线方法手册 | `docs/methods/布局布线方法.md`（9.4 KB） |
| CLI 全程实证 | `docs/proofs/eda-cli-write-path.md`（31.9 KB） |
| 网表/复核 | `docs/proofs/netlist-and-bom-check.md` |
| 制造文件 | `docs/fab/`（Gerber 39.3 KB / BOM 2.3 KB / 坐标 8.6 KB） |

板子本身：20 器件、50.8×29.2 mm 两层、DRC 0、线宽 7/10/20 mil（电源主干 20 mil）。

---

## 下一步

**先做 M0 壳骨架**：建 `shell/`（Tauri 2）与 `reda/engine/__main__.py --ping`，写
`scripts/m0-recycle-test.ps1` 自动开关窗口 10 次并数 python 残留进程，**0 残留**才算过；
过了把判据写回 `docs/IMPLEMENTATION.md` 的 M0 段。

M0 之后按 IMPLEMENTATION 顺序：M1 只读解析器 + 两个检查器（P4 网表 / P8 DRC），
M2 CLI 驱动层，M3 工序实例化+状态机（**按项目下拉 13 步、可 skipped、编号不重排**），
M4 三屏 UI（顶部项目下拉切换），M5 三个案例 + 视频。

---

## 阻塞

1. **远端推不上去**：本地领先 `origin/main` **34 个提交**（DOVE 通道未恢复，git 协议不通；
   `git push` 需要在能连 GitHub 的环境执行）。仓库目前仍是 Private。
2. **器件库存无法核验**：客户端库无库存字段，`wmsc.lcsc.com` 返回 404、
   JLCPCB 接口需鉴权、`www.lcsc.com` 不可达。只确认 15 个编号在库（14 扩展 + 1 基础）。

---

## 坑（都会让人白干半天）

1. **CLI 会话**：`lceda-pro open` 返回后必须**立刻 invoke**；中间 sleep 10 秒以上会话就死
   （`SESSION_NOT_FOUND`）。用 `session list` 找 `status:alive` 的 id 可连续 invoke。
2. **就绪判定**：`getDocumentReadyState(uuid)` 为 `ready` 才能调画布 API；否则报「没有相关订阅」。
3. **改布局必重布**：挪器件不 `clearRouting()` 直接 DRC → 违规从 1 涨到 52。
4. **布线参数**：`engineConfig.rules`（clearance/width）**生效**；`engineConfig.classes` **不生效**，
   且和 rules 同给会把间距规则冲掉——只用 `rules`。
5. **板框/图元 API 是位置参数**：`pcb_PrimitivePolyline.create(net, layer, polygon, …)`，
   文档写的 `options.polygon` 是错的。
6. **菜单栏点不动**：顶部菜单在 `-webkit-app-region: drag` 区，合成点击无效；
   DRC 等操作走 API（`sch_Drc.check` / `pcb_Drc.checkDetailed`）。
7. **坐标文件是 xlsx**：`getPickAndPlaceFile(".csv")` 返回的其实是 xlsx（zip 头 `PK`）。
8. **BOM 是 TSV**：`getBomFile(".csv")` 返回制表符分隔。

---

## 关键命令

```powershell
# 打开工程（返回 sessionId 后立刻 invoke）
lceda-pro open --path "$env:USERPROFILE/Documents/LCEDA-Pro/projects/BREATH-555/BREATH-555.eprj3"

# 原理图 / PCB DRC（无界面）
#   sch_Drc.check(false,false,true)   → [violations]
#   pcb_Drc.checkDetailed()           → { state, totalCount, violations[] }

# 复现网表核对
python proofs/skill/netcheck.py
```
