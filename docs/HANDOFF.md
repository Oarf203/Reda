# Reda 开发交接

## 下一步

当前样板为 [BREATH-555 R3](../hardware/BREATH-555-R3/)。优先进行首件验证，再按[对照计划](PLAN.md)独立复刻。

## 工作台历史基线（2026-12-11）

工作台实现已推送 GitHub `main`，提交 `f703b11`。从[首页](../README.md)启动桌面版，从[实施记录](IMPLEMENTATION.md)定位代码。当前模型回复、派单、记忆、变更审批和项目文件管理均有本地入口。

## 可复查的结果

- `python -B -m unittest discover -s tests -v` 通过 16 项回归，包括项目隔离、换代理续聊、在途派单跨段投递、P6 提出修改 P0 和 Git 快照。
- R3 已核对 104 个逻辑引脚和 35 个器件。详见[验收记录](验收报告.md)。
- 早期工程的副本写入测试单独保存在[实施记录](IMPLEMENTATION.md)。

## 待验证

真实模型供应商的整条派工链、干净机器安装、底层和非零角度贴片坐标、实时库存与 P11 首件实测。比赛提交前按[合规检查](合规检查.md)核验公开访问。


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
lceda-pro open --path "hardware/BREATH-555-R3/BREATH-555-R3/BREATH-555-R3.eprj3"

# 原理图 / PCB DRC（无界面）
#   sch_Drc.check(false,false,true)   → [violations]
#   pcb_Drc.checkDetailed()           → { state, totalCount, violations[] }

# 复现网表核对
python -B hardware/BREATH-555-R3/review.py
```
