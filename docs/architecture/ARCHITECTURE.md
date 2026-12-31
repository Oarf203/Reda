# Reda 模块边界与回归检查 J-01–J-10

Reda 继续使用 Python 模块化单体和 Tauri 桌面壳。旧的模型、工序、技能包、项目数据库和 Hardware IR 文件格式保持兼容。使用者可以继续从工作台打开原来的项目。

## 一次请求如何执行

1. 桌面端按项目和工序的稳定标识保存草稿和运行状态。`ui/chat/chat.js` 即时显示本轮问题并启动流式请求，支持跨段翻阅与搜索；`ui/state.js` 按运行实例过滤迟到的事件。切换标签只切换显示范围。新建项目时 `model/project_security.py` 校验并写入可选的安全预授权。
2. `model/conversations.py` 装配记忆、权限范围和工程快照。`model/activation.py` 按问题生成本轮工具菜单与短期资源租约；`model/assertions.py` 隔离模型正文与本地回执。`model/orchestrator.py` 驱动推理循环，启动工具前核对可用范围、预算、重复调用和调用编号。
3. `model/providers.py` 保留原入口。配置校验、备用路由、协议编解码、请求传输和冷却分别由专门模块负责。用量不完整时不能推断整轮费用。
4. `model/dispatch.py` 分派主代理和工序工具，遵守停用项、审批与只读限制。只有已声明可重试且被本地检查器归类为临时读失败的操作，才能在预算内再试一次。工程写入不得自动重发。`model/continuations.py` 保存审批后可继续的单条断点，领取一次后失效，不重放已成功步骤。
5. `hardware_ir/facts.py` 将文件摘要、基线、变更和复验绑定到同一快照。工程副本仍须经执行器回读，H-04 审查、H-05 单次授权和 H-06 复验分别生效。快照变化会使依赖它的回执失效。`model/scheduler.py` 为多工序只读分析维护项目内 DAG，`pipeline/shared_drafts.py` 只从生效共享记录生成未签核草稿。
6. `model/receipts.py` 输出回执并压缩旧记录。桌面端显示工具进度、任务状态、交付草稿和工程证据。模型回复和工具参数不进入全局进度通知。`references/hub.py` 与 `schematic/draft.py` 分别提供联合检索/器件核对和 L0/L1 草图，均不授予放行。

## 维护入口

| 阶段 | 修改位置 | 需要保护的边界 |
|---|---|---|
| J-01 公共契约 | `core/contracts/`、`core/config.py`、`core/preferences.py`、`core/paths.py` | 旧摘要算法和序列化不变。设置目录随请求解析 |
| J-02 工具声明 | `core/contracts/operations.py`、`model/tool_registry.py`、`application/capabilities.py` | 工具参数、代理范围、数据范围和权限分别核对。新增硬件处理器必须有对应权限。禁止向模型开放任意补丁和恢复操作 |
| J-03 代理运行 | `model/budget.py`、`model/dispatch.py`、`model/receipts.py` | 子任务和重试共享本轮额度。并发读取保留调用顺序 |
| J-04 模型接入 | `model/profiles.py`、`model/routing.py`、`model/transport.py`、`model/health.py` | 备用模型须保持数据范围、工具模式与单价，禁止重发部分响应 |
| J-05 技能引擎 | `skill_engine/` 下的清单、扫描、依赖、存储、版本和运行模块 | 不依赖模型包。外部附件只作数据，计算走受限数值解释器 |
| J-06 硬件工程 | `hardware_ir/document.py`、`layout.py`、`facts.py`、`edit.py` | 区分未知、失败和快照过期。候选发布前后检查源工程与回读结果 |
| J-07 外部工具 | `integrations/` | 立创会话先验证副本路径。FreeCAD 只交换版本绑定的毫米制数据。ngspice 使用模板。项目版本走独立 Git 索引 |
| J-08 存储 | `core/database.py`、`model/thread_store.py`、`model/job_inputs.py` | 连接不跨项目复用。旧表由各业务模块初始化。事务异常回滚，关闭连接。后台输入绑定当前任务 |
| J-09 工作台 | `ui/state.js`、`providers.js`、`chat.js`、`tool-progress.js`、`timeline.js`、`drawing-surface.js`、`decisions.js`、`understanding.js`、`gateway.js` | 保留脚本加载顺序和现有工作台入口。多项目并行时仅更新对应运行实例 |
| AC-01–17 工作流 | `model/activation.py`、`assertions.py`、`continuations.py`、`project_security.py`、`scheduler.py`、`pipeline/shared_drafts.py`、`references/hub.py`、`part_evidence.py`、`schematic/draft.py` | 工具菜单和草稿不授予权限；续跑只覆盖执行前被拦下的单条调用；共享草稿不冒充签核；L0/L1 草图不是原生工程或验收证据 |
| J-10 性能和回归 | `scripts/check_architecture.py`、`tests/maintenance/test_structure.py`、`tests/ui/test-ui-state.mjs` | 最多缓存 256 组技能元数据分词，不缓存问题、授权、启用状态或验证结论。符号排序先建立位号索引 |

## AK 历史与交付查询

工作台用 `thread` 的分页选项读取当前段，原有模型上下文和恢复入口仍使用完整会话。`turn_history.py` 管理只读分页、历史标签与项目识别，`turn_evidence.py` 在写入端登记引用并识别交付，`turn_trace.py` 用原记录复核直接关联。`engine/delivery_review.py` 接受轮次和步骤，按需重查当前工程文件与报告。历史浏览不返回可执行的审批卡。

界面先加载 `turn-deliveries.js`、`turn-inspector.js` 和 `chat-history.js`，再加载 `chat.js`。文字刷新由 `state.js` 按运行对象调度。参见[绑定规则、接口和验收](../versions/AK-TRACE.md)。

## AL 离线硬件学堂

桌面入口 `ui/index.html` 与本地入口 `ui/learn.html` 共用课程、实验、图形和阅读器。先加载 `hardware-lessons.js`、`hardware-labs.js`、`hardware-figures.js`，再加载 `learning.js`。课程目录按稳定工序键推荐。进度只写 `reda.learning.v1`，保存课程 ID 和每题状态。独立页面的内容安全策略限制资源来源。

`app.js` 管理工序推荐与空工作区，`workbench.js` 恢复学习页签，`palette.js` 处理命令入口。`canvas.js` 在用户单选并点击时，从现有画布模型提取器件摘要和有上限的焊盘练习。`turn-deliveries.js` 只传入候选课的入口信息。课程层不持有工程写入、模型请求或签认接口。参见[数据边界和验收](../versions/AL-LEARNING.md#数据与工程边界)。

## 本地验证

在仓库根目录执行。桌面交互测试需要 Windows、Node.js 22+、WebView2 和本地 Rust 构建依赖。先运行 `cargo fetch --locked --manifest-path shell/Cargo.toml` 准备依赖。`--desktop` 检查工作台脚本和四层板交互，按锁文件离线构建调试版，再用隔离配置运行桌面测试。

```powershell
python -B -X utf8 scripts/check_architecture.py
python -B -X utf8 scripts/isolated_regression.py test_structure
node tests/ui/test-ui-state.mjs
node --test tests/ui/test-learning.mjs tests/ui/test-chat.mjs
python -B -X utf8 -m scripts.agent_eval
python -B -X utf8 -m scripts.agent_eval --skills
python -B -X utf8 scripts/isolated_regression.py --all
$env:REDA_CANVAS_DESKTOP='0'
python -B -X utf8 scripts/isolated_regression.py --desktop
```

架构检查扫描包内显式导入，检查顶层依赖环、直接双向依赖、模型层反向依赖和 SQLite 连接入口。函数内的多跳调用环和动态导入仍需结合运行测试检查。测试覆盖冷启动、拒绝关闭路径不符的原生会话、项目隔离、只读数据库、元数据缓存失效和预算缺失。

离线回归使用临时项目和测试模型。它不能证明实际供应商可用、原生 EDA 可执行、实物性能达标或制造放行。参见[逐文件说明](../FILES.md)、[工程视图](../guides/ENGINEERING-VIEW.md)、[技能引擎](../guides/SKILL-ENGINE.md)和[已有架构回归](ARCHITECTURE-BASELINE.md)。
