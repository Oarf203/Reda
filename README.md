# Reda · 许愿机（立创 EDA 许愿式硬件开发 Agent）

> 把"我想要一块能……的板"拆成 **13 道有判据的工序**，每道工序出门必须带一份可复查的证据。

立创 EDA 专业版的 AI Agent 参赛作品（《AI 驱动硬件开发工具生态热身赛》，AI Agent 赛道）。
设计说明见 [`docs/DESIGN.md`](docs/DESIGN.md)，执行计划见 [`docs/PLAN.md`](docs/PLAN.md)。

## 它解决什么

硬件开发最常见的起点是一句许愿："我想要一块能测 0–30 V、2 A 的电子负载。"
这句话里没有可验收的约束——电压范围、精度、散热、接口、成本都空着。

本项目的做法不是让模型直接画板，而是把许愿拆成 13 道工序：

```
许愿受理 → 找参考 → 架构选型 → 电源树 → 原理图 → 器件与封装
        → 布局 → 布线 → 电气检查 → 可制造性 → 制造包 → 首件验证 → 复盘
```

每道工序都是一张"工位卡"：写明这一步交什么、判据是什么、上一步产物在哪；
**判据只认检查器**（模型不能自评通过），**工序不能跳级**，**决策必须落台账**。

## 现在能跑什么

> 开发中。当前状态见 [`docs/PLAN.md`](docs/PLAN.md) 的时间线；下面这张表每周更新。

**2026-12-10 更新**：用一块真实小板（BREATH-555：锂电 + Type-C 充电 + 555 呼吸灯）
**人工 + CLI 完整走了一遍 13 道工序**，全流程证据见 [`docs/验收报告.md`](docs/验收报告.md)。
结论：流程与判据成立（原理图 DRC 0 错误、PCB DRC 0 违规、网表 0 不一致、制造文件三件齐）；
Reda 自己的自动化代码尚未实现（立项审核中）。

| 工序 | 当前能力 | 证据 |
|---|---|---|
| P0 许愿受理 → 规格 | 人工 | 验收报告 §2 |
| P1 参考与对标 | 人工（读教程/视频并抄判据） | `docs/refs/` |
| P2 架构与选型 | 人工 + 库检索（NE555 → TLC555 纠错） | 验收报告 §6 |
| P3 电源树 | 人工（线宽按 IPC-2221 选，未做压降书） | — |
| P4 原理图 | **CLI 已验证**：建页/放件/连线/网络标签/渲染 | `docs/refs/breath-555-schematic-v2.png` |
| P5 器件与封装 | **CLI 已验证**：15 个立创编号在库可解析 | `docs/fab/breath555-bom.tsv` |
| P6 布局 | **CLI 已验证**：模块化分区 + 板框缩放；机器初解用 HPWL 退火 | `docs/methods/布局布线方法.md` |
| P7 布线 | **CLI 已验证**：作业式自动布线 + `rules.clearance` | 同上 |
| P8 电气检查 | **CLI 已验证**：原理图 DRC 与 PCB DRC 均可无界面取结果 | `docs/proofs/eda-cli-write-path.md` |
| P9 可制造性 | CLI 规则集 `JLCPCB Capability(Two Layers Board)` | — |
| P10 制造包 | **CLI 已验证**：Gerber / BOM / 坐标三件齐 | `docs/fab/` |
| P11 首件验证 | 未做（无实物） | — |
| P12 复盘 | 报告 + 方法手册 + 坑清单 | `docs/proofs/`、`docs/methods/` |

## 怎么用（占位，随实现更新）

```bash
# 1. 确认立创 EDA 桌面端与 CLI（≥ 4.1.70）
lceda-pro doctor

# 2. 打开一个 .eprj3 工程（双向同步：盘上改动自动重载）
lceda-pro open --path "D:/projects/demo/demo.eprj3"

# 3. 跑某道工序的检查
python -m reda.check P3 --project D:/projects/demo
```

## 依赖

- 立创 EDA 专业版桌面端 **≥ 4.1.70**（CLI 内置，网页版不行）
- Python 3.11+ / Node 20+（实现细节见后续提交）
- 一个模型 API Key（`REDA_API_KEY`，**不要提交到仓库**）

## 许可证

[MIT](LICENSE)。第三方参考工程不进入本仓库（见 `.gitignore` 的 `refs/`），
只以"优点 → 落到哪道工序 → 怎么验收"的形式引用结论。
