# Reda 开发交接

## 当前交接 · v1.16.0 源码

- [AP 操作和验收](../versions/AP-MODULES.md)覆盖选区、复用计划、固定模块包、参考检索和待核区。先跑[模块定向回归](../../tests/README.md#在仓库根目录运行)。
- 已经导入的共享包按目标项目本地副本复核。双项目计划在保存候选前重查两个项目。参考登记始终核对缓存、原对比、规格、补充材料和端口报告。三者对来源变化的处理不同。
- 公开 Windows 版仍为 AL。物理摆放、原生图纸合并、真实器件选用和制造放行继续分别核验。

## v1.15.0 源码

- [AO 使用与验收](../versions/AO-SELECTION.md)记录门控选型、问题卡、修订和无依赖收尾。先跑[定向回放](../../tests/README.md#在仓库根目录运行)，再核对提案与文件、工具额度和恢复边界。
- 复算只解释给定输入。串联触点与成品控制器分开核对，举例的价格和候选不能充当商品证据。对话中的依据勘误不代表正文已修改，收尾也不会产生签认。

## v1.14.0 源码

- [AN 使用与验收](../versions/AN-ENGINEERING.md)记录独立分压、库与 ENET、分步查料、隐式标签和交接复核。先运行[调研到设计回放](../../tests/workflow/test_an_handoff.py)，再复验错误选料与分页权限。
- 本轮工具回放使用本地固定输入。原生复验另用隔离工程，保留无签认、硬件未核验和制造阻断。公开 Windows 程序仍为 AL。

## v1.13.0 源码

- [AM 操作与验收](../versions/AM-WORKFLOW.md)覆盖协作方式、分组答复、续读、超时、同版登记和选板。先跑[隔离回放](../../tests/workflow/test_am_replay.py)，再按验收页运行全量和桌面测试。
- 协作偏好与权限分开保存。绘图预检用隔离工程，网表登记复核已保存文件。涉及原生编辑器和真实模型的复验要单列环境、用量和失败证据。
- [Windows 下载](../../README.md#windows-单文件版)仍指向 AL，换版本身不会打包或发布。

## v1.12.0 工作台与硬件学堂

- 先查[版本索引](../versions/README.md)和[路径迁移表](../versions/AM-paths.csv)。按[测试目录](../../tests/README.md)复验，旧测试短名仍可传给隔离入口。
- 未暂存的文件移动可在根目录用 `python -B -X utf8 scripts/check_repository.py --worktree` 核对。去掉 `--worktree` 则按 Git 索引检查。已归档的工程与上游文件须按各自清单核对。
- [AL 工作台与硬件学堂](../versions/AL-LEARNING.md)涵盖 15 课、工序推荐、器件认网、候选交付入口和本机错题记录。用浏览器直接打开本地 [ui/learn.html](../../ui/learn.html) 即可检查课程。要在工程里选中器件并认网，请启动 [Windows 单文件版](../../README.md#windows-单文件版)或开发版。
- 执行 `node --test tests/ui/test-learning.mjs tests/ui/test-chat.mjs` 检查课程、公式、进度、焊盘筛选和交付入口。桌面回归见[架构说明](ARCHITECTURE.md#本地验证)。课程键与题目顺序关联已存进度，调整题序时需要同步考虑旧进度。
- 使用测试工作区时分别设置 `REDA_CONFIG_HOME`、`REDA_PROJECTS` 和 `WEBVIEW2_USER_DATA_FOLDER`。项目迁移后交付索引按目录变化，需重新核对原记录。学习演示不需要真实模型或原生绘图。

## v1.11.0 源码与历史回查

- [AK 来路侧栏与交付卡](../versions/AK-TRACE.md)覆盖长对话分页、跨工序追溯、版本核对和流式刷新。[工作台操作](../guides/WORKBENCH.md#从回复回查交付)列出入口。
- 执行 `python -B -X utf8 scripts/acceptance/ak_acceptance.py` 核对千轮读取与翻页。提供 AJ 原始 ZIP 时可额外核对真实板文件和报告。测试只写临时项目。
- 在 [v1.12.0 发行版](https://github.com/Oarf203/Reda/releases/tag/v1.12.0)中可以直接从交付卡回查来源。要重跑千轮回归，请使用同版源码和临时项目。

## 独立工程样板

- 从[仓库首页](../../README.md)运行网表和 DRC 正反例。开发环境与测试入口见[架构与回归](ARCHITECTURE.md)，打包与目录约定见[版本说明](../VERSIONING.md#打包与清理)。
- [MP4-FM-R1](../AI-MP4-FM.md)保存原始工程与 13 道工序记录。[AJ 四层候选](../versions/AJ-AUTOBOARD.md)使用同一同步空板，提供独立的审查包和离线复核命令。请勿将两份工程的光绘、检查结果或签认混用。
- [呼吸灯 R3](../../projects/BREATH-555-R3/)先复核[供电与铜环问题](../versions/t/T-EXTERNAL.md)，再评估首件验证。[INV48-CN](../../projects/INV48-CN/README.md)仅用于预研。所有样板均未授权生产。

以下记录保留早期工作台和当时的 CLI 实验条件。当前验证范围以对应版本的发布记录为准。

## 工作台历史基线（2026-12-11）

[旧记录](../HISTORY.md#旧提交号对照)中的 `2ed4118` 对应主线 [`f2341b0`](https://github.com/Oarf203/Reda/commit/f2341b0134b71111332940947c51a4c3480fa089)，包含多代理工作台、工序验收和项目版本管理。启动方式见[首页](../../README.md)，模块分工见[实施记录](../archive/IMPLEMENTATION.md)。

### 当时可复查的结果

- `python -B -m unittest discover -s tests -v` 通过 16 项回归，包括项目隔离、换代理续聊、在途派单跨段投递、P6 提出修改 P0 和 Git 快照。
- R3 已核对 104 个逻辑引脚和 35 个器件。详见[验收记录](../../projects/BREATH-555-R3/docs/验收报告.md)。
- 早期工程的副本写入测试单独保存在[实施记录](../archive/IMPLEMENTATION.md)。

### 当时待验证

真实模型供应商的整条派工链、干净机器安装、底层和非零角度贴片坐标、实时库存与 P11 首件实测。比赛提交前按[合规检查](../archive/合规检查.md)核验公开访问。


---

## 早期 CLI 实验记录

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
lceda-pro open --path "projects/BREATH-555-R3/BREATH-555-R3/BREATH-555-R3.eprj3"

# 原理图 / PCB DRC（无界面）
#   sch_Drc.check(false,false,true)   → [violations]
#   pcb_Drc.checkDetailed()           → { state, totalCount, violations[] }

# 复现网表核对
python -B projects/BREATH-555-R3/review.py
```
