# Reda 逐文件说明

路径以仓库根目录为起点。桌面调用顺序：`ui/app.js` → `shell/src/main.rs` → `reda/engine/dashboard.py` → 对话、工序、文件或版本服务。排查模型调用时，从 `conversations.py` 的代理选择开始，再看 `orchestrator.py` 的工具分派和 `providers.py` 的请求。

## E1 执行引擎

`reda/model/native.py` 生成工具参数声明，校验调用名称、ID 和参数。`tests/test_native.py` 验证流式拼接、连续调用、费用与时间预算、重复调用拦截和回执编码。

## 安全中心

`ui/security.js` 管理全局、项目和当前代理的策略、审批和最近 100 条操作记录。`reda/core/security.py` 在用户配置目录的 `security.sqlite3` 保存策略、审批指纹与操作摘要。`tests/test_security.py` 验证授权、外发范围、撤权和停止。

审批通过后重新执行原操作。单次审批绑定具体请求指纹，任务授权限同一后台任务的重试链，项目授权限当前代理和请求资源。停止按钮或窗口内 Ctrl+Alt+Esc 使旧任务授权失效；安全中心可恢复。已发出的网络请求无法撤回。策略变更可能中断其他在途调用。

模型配置可选仅问题、工序上下文或完整历史范围。仅问题模式不执行工具。工序模式含当前证据、角色、技能及工具返回值，不含历史问答和旧交接。请勿把凭据或机密数据写入问题、记忆或工程证据。权限控制仅覆盖应用已接入的入口，不是操作系统沙箱。

## 工作台操作与数据

- 选择项目主代理或某道工序，点击「技能库」。搜索指令或新建技能，勾选后保存到当前代理，每个代理最多四项。自建指令在本机共享，删除会使它在所有项目失效。内置技能可停用。
- 「插件库」按当前代理列出已登记的内置工具，取消勾选后保存即可停用。后台分析仍受只读限制。此处不加载外部可执行插件。
- 项目或自定义工序的「选项」中可删除，确认后在左下角「回收站」恢复。原目录及名称保留，删除不释放磁盘空间。内置工序不参与删除。
- 默认用户配置目录为 `~/.reda`，可用 `REDA_CONFIG_HOME` 更改。`providers.json` 保存供应商及密钥变量名；`project-model-scheme.json` 保存新项目方案；`skills.json` 保存自建技能；`lessons.sqlite3` 保存跨项目经验。
- 项目内 `.pipeline/` 保存运行状态：`P*.json` 为工序状态，`catalog.sqlite3` 为自定义工序和归档标志，`archived.json` 标记移入回收站的项目，`extensions.json` 记录各代理的技能与插件开关，`conversations.sqlite3` 保存对话、代理、任务与记忆，`shared.sqlite3` 保存版本化需求与变更，`ledger.jsonl` 是决定台账，`version-policy.sqlite3` 和 `versions.git` 保存版本策略和本地快照。迁移项目时应连同隐藏目录一起备份。

## 仓库与发布

| 文件 | 用途 |
|---|---|
| `.gitignore` | 排除本地工程、运行数据、配置与构建缓存。 |
| `LICENSE` | 项目 MIT 授权条款。 |
| `README.md` | 用户入口、运行依赖和离线案例。 |
| `scripts/PortableLauncher.cs` | 按内置包哈希释放运行时并启动桌面程序。 |
| `scripts/build-portable.py` | 校验嵌入式 Python，打包源码、工序模板和桌面程序。 |
| `scripts/m0-recycle-test.ps1` | 连续启动并关闭窗口，验证引擎就绪和子进程退出。 |
| `shell/.gitignore` | 忽略 Rust 构建和生成目录。 |
| `shell/Cargo.toml` | 声明 Rust 包、依赖和构建特性。 |
| `shell/Cargo.lock` | 锁定 Rust 依赖的具体版本。 |
| `shell/build.rs` | 调用 Tauri 构建辅助程序。 |
| `shell/icons/icon.ico` | Windows 程序图标。 |
| `shell/src/main.rs` | 窗口启动、Python 子进程调用、流式消息通道。 |
| `shell/tauri.conf.json` | 应用标识、窗口与前端资源路径。 |

## 界面

| 文件 | 用途 |
|---|---|
| `ui/index.html` | 三栏页面骨架、弹窗和资源加载顺序。 |
| `ui/app.js` | 项目树、对话、模型配置、任务、证据与变更。 |
| `ui/library.js` | 技能搜索与新建、插件开关、删除确认及回收站。 |
| `ui/library.css` | 管理窗口列表、操作栏及窄栏适配。 |
| `ui/versions.js` | 版本保留方式、历史预览、差异与恢复。 |
| `ui/style.css` | 基础布局、表单、工序状态与模型卡片。 |
| `ui/glass.css` | 默认玻璃主题、三栏尺寸和响应式样式。 |
| `ui/pixel.css` | 像素主题的控件、纹理和色彩覆盖。 |

## 引擎与工程

| 文件 | 用途 |
|---|---|
| `reda/core/jsonio.py` | 严格读取 JSON、拒绝重复键并原子写回。 |
| `reda/core/locks.py` | 跨进程工程写锁和任务存活锁。 |
| `reda/engine/__main__.py` | `python -m reda.engine` 命令行入口。 |
| `reda/engine/dashboard.py` | 桌面动作分派、项目范围校验和启动对账。 |
| `reda/engine/files.py` | 文件栏目录跳转、预览及内部目录过滤。 |
| `reda/engine/recycle.py` | 标记删除、列出回收站和原位恢复。 |
| `reda/engine/versions.py` | 独立 Git 库、保存、比较和恢复到新目录。 |
| `reda/checks/drc.py` | 验证 PCB DRC 状态、计数和违规明细一致性。 |
| `reda/checks/netlist.py` | 逐引脚对照导出网表与设计意图。 |
| `reda/checks/engineering.py` | 供电、功耗、封装、布局和制造包五个检查器。 |
| `reda/ops/board_diff.py` | 比较器件增删、位置和引脚网络。 |
| `reda/ops/driver.py` | 官方 CLI 调用、超时、工程副本和失败恢复。 |
| `reda/ops/move.js` | 在 EDA 编辑器中定位唯一位号并保存坐标修改。 |
| `reda/ops/parse_eprj3.py` | 解析文件夹工程的 PCB 器件、坐标和焊盘网络。 |

## 代理与工序

| 文件 | 用途 |
|---|---|
| `reda/model/conversations.py` | 按项目、工序读写问答，组装记忆、角色和用量。 |
| `reda/model/jobs.py` | 后台只读任务排队、执行、取消、重试与恢复。 |
| `reda/model/library.py` | 管理共享技能、注入选中指令和代理工具偏好。 |
| `reda/model/orchestrator.py` | 解析模型动作，协调派单、只读限制和回执。 |
| `reda/model/providers.py` | 配置供应商，向兼容接口提交对话请求。 |
| `reda/model/recall.py` | 相关性检索、长上下文预算和历史分页。 |
| `reda/model/schemes.py` | 保存模型方案，创建项目时应用各工序模型。 |
| `reda/model/segments.py` | 对话分段、检查点、交接与跨段派单。 |
| `reda/model/stage_tools.py` | 按工序登记工具，校验权限并执行。 |
| `reda/model/streaming.py` | 解码流式响应及输入、缓存 token 统计。 |
| `reda/pipeline/catalog.py` | 固定存储键与可变显示编号、插入及归档顺序。 |
| `reda/pipeline/dashboard.py` | 旧版桌面命令兼容入口。 |
| `reda/pipeline/lessons.py` | 从已闭环变更保存和检索跨项目经验。 |
| `reda/pipeline/rules.py` | 解释验收规则、复核人工签认和哈希。 |
| `reda/pipeline/shared.py` | 共享记录、版本引用、变更申请和影响传播。 |
| `reda/pipeline/stages.py` | 初始化工序、检查前置、更新状态与中断恢复。 |

## 工序模板

文件名使用稳定存储键。界面 P0 是项目主代理，下列显示编号指初始顺序，插入后会顺延。

| 文件 | 用途 |
|---|---|
| `steps/P0.json` | P1 需求规格与签认。 |
| `steps/P1.json` | P2 参考资料与对标复核。 |
| `steps/P2.json` | P3 架构选型复核。 |
| `steps/P3.json` | P4 电源树复核。 |
| `steps/P4.json` | P5 原理图网表与意图比对。 |
| `steps/P5.json` | P6 器件清单与封装签认。 |
| `steps/P6.json` | P7 布局复核和去耦距离上限。 |
| `steps/P7.json` | P8 布线结果复核。 |
| `steps/P8.json` | P9 PCB 设计规则检查。 |
| `steps/P9.json` | P10 可制造性签认。 |
| `steps/P10.json` | P11 制造文件清单复核。 |
| `steps/P11.json` | P12 首件测试记录签认。 |
| `steps/P12.json` | P13 复盘报告签认。 |

## 回归测试

| 文件 | 验证对象 |
|---|---|
| `tests/test_agent_routing.py` | 模型继承与代理切换后的对话归属。 |
| `tests/test_background_process.py` | 子进程执行期间主对话追问与换段。 |
| `tests/test_board_versions.py` | 模拟写入失败、误改网络和 Git 恢复。 |
| `tests/test_conversations.py` | 记忆隔离、历史重放和跨进程续聊。 |
| `tests/test_drc_cli.py` | DRC 正例、违规和损坏输入。 |
| `tests/test_engineering.py` | 五项专业检查的三态及跨工序拒绝。 |
| `tests/test_jobs.py` | 后台取消、重试和只读边界。 |
| `tests/test_library.py` | 技能注入、插件停用、删除恢复和记忆保留。 |
| `tests/test_netlist_cli.py` | 网表接错、漏脚、多脚与文件读取失败。 |
| `tests/test_pipeline.py` | 模板共享、项目隔离与前置检查。 |
| `tests/test_project_dispatch.py` | 主代理派工和实际 DRC 回执。 |
| `tests/test_project_inspect.py` | PCB 读取范围、格式错误与只读行为。 |
| `tests/test_recall.py` | 长回执预算、变更理由和历史追溯。 |
| `tests/test_recovery.py` | 跨进程互斥和崩溃恢复。 |
| `tests/test_segments.py` | 归档、换段与迟到回执。 |
| `tests/test_shared_rework.py` | 需求返工与跨项目经验复用。 |
| `tests/test_stage_identity.py` | 插入后派工映射和过期任务拒绝。 |
| `tests/test_versions.py` | 中文文件版本、删除和保留模式。 |

## 文档与样例

| 文件 | 用途 |
|---|---|
| `docs/FILES.md` | 本索引。 |
| `docs/DESIGN.md` | 工序设计、权限与验收目标。 |
| `docs/HANDOFF.md` | 开发接手信息与待验证问题。 |
| `docs/IMPLEMENTATION.md` | 桌面技术栈和 M0–M5 实施记录。 |
| `docs/PLAN.md` | 参赛计划和基线对照安排。 |
| `docs/ROADMAP.md` | R1–R7 优化路线与检查输入示例。 |
| `docs/decisions/0001-desktop-shell.md` | Tauri 和 Python 组合的选型理由。 |
| `docs/合规检查.md` | 赛事规则与交付前核验清单。 |
| `docs/报名表文案.md` | 参赛项目简介。 |
| `hardware/BREATH-555-R3/` | 当前 R3 工程、制造文件、复核脚本与检查记录。 |
| `hardware/BREATH-555-R3.zip` | 可独立下载的首件评审包。 |
| `docs/验收报告.md` | 样板实跑与软件复验结果。 |
| `docs/methods/布局布线方法.md` | 布局、布线经验和复核流程。 |
| `examples/breath555/intent.json` | 独立接线意图。 |
| `examples/breath555/pins.enet.json` | 从样板导出网表提取的引脚记录。 |
| `examples/breath555/pcb-drc-fail.json` | 旧版单条间距违规反例。 |
| `examples/breath555/pcb-drc-pass.json` | 零违规正例。 |
| `docs/fab/breath555-bom.tsv` | R3 物料清单。 |
| `docs/fab/breath555-gerber.zip` | R3 制造图层归档。 |
| `docs/fab/breath555-pnp.xlsx` | R3 贴片坐标表。 |
| `docs/proofs/backup-placement-check.json` | 备份版逐件坐标差异与哈希。 |
| `docs/proofs/backup-placement-check.xlsx` | 与早期备份同版的官方贴片表。 |
| `docs/proofs/cli-smoke.md` | 官方 CLI 能力探测记录。 |
| `docs/proofs/eda-cli-write-path.md` | 原理图和 PCB 写入验证。 |
| `docs/proofs/netlist-and-bom-check.md` | 网表、物料与设计复核过程。 |
| `docs/proofs/m4-report.png` | 早期报告界面截图。 |
| `docs/proofs/r6-workspace.png` | 三栏工作台原型截图。 |
| `docs/proofs/wall-glass.png` | 玻璃主题预览。 |
| `docs/proofs/wall-pixel.png` | 像素主题预览。 |
| `docs/proofs/workspace-tree.png` | 左侧工序树的原型截图。 |

## 参考资料

| 文件 | 用途 |
|---|---|
| `docs/refs/arturo-blender.md` | 外部工具集成方法对照。 |
| `docs/refs/breath-555-bom.csv` | 历史实验物料草表。 |
| `docs/refs/breath-555-bom.md` | 旧版物料选型与库编号说明。 |
| `docs/refs/breath-555-pcb-freerouting.png` | 外部布线器结果记录。 |
| `docs/refs/breath-555-pcb-hpwl.png` | 线长优化布局参考。 |
| `docs/refs/breath-555-pcb-modular.png` | 分模块布局结果。 |
| `docs/refs/breath-555-pcb-routed.png` | 初版走线结果。 |
| `docs/refs/breath-555-pcb-shrunk.png` | 缩小板框后的布局。 |
| `docs/refs/breath-555-pcb-v2.png` | 修订版 PCB 预览。 |
| `docs/refs/breath-555-pcb-v3.png` | 布局迭代对照。 |
| `docs/refs/breath-555-pcb-wide.png` | 加宽走线的现场记录。 |
| `docs/refs/breath-555-schematic-v2.png` | 改版原理图预览。 |
| `docs/refs/breath-555-schematic.png` | 初版原理图预览。 |
| `docs/refs/breath-555-window.png` | 样板编辑窗口截图。 |
| `docs/refs/gpt6-hardware-design.md` | 硬件设计视频的项目笔记。 |
| `docs/refs/gpt6-hardware-frames1.png` | 视频前组参考帧。 |
| `docs/refs/gpt6-hardware-frames2.png` | 视频后组参考帧。 |
| `docs/refs/lceda-tutorial.md` | 官方教程要点。 |
| `docs/refs/lceda-video-8min.md` | 快速入门视频笔记。 |
| `docs/refs/lceda-video-stills.png` | 入门视频参考帧。 |
| `docs/refs/pcb-layout-rules-v1.png` | 布局规则第一组画面。 |
| `docs/refs/pcb-layout-rules-v2.png` | 布局规则第二组画面。 |
| `docs/refs/pcb-layout-rules.md` | 布局判据整理。 |
| `docs/refs/pcb-trace-rules-frames.png` | 布线规则参考帧。 |
| `docs/refs/pcb-trace-rules.md` | 线宽、载流等布线笔记。 |
