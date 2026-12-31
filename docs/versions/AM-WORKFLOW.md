# AM · v1.13.0 设计协作与绘图恢复

[工作台操作](../guides/WORKBENCH.md) · [工程选板](../guides/ENGINEERING-VIEW.md#选择对应工序的板) · [原生绘图](../engineering/SCHEMATIC.md#连线前的器件预检) · [版本规则](../VERSIONING.md) · [改动登记](../CHANGES.md)

本页适用于 [v1.13.0 桌面开发版](../../README.md#启动桌面开发版)。[Windows 下载](../../README.md#windows-单文件版)仍为 v1.12.0。AM-01 至 AM-10 的[目录整理](AM-ORGANIZATION.md)已随 AL 归档。

## 用一句需求开始

> 我想做一块四轴飞控板，用于穿梭机控制。请先给出一套方案，并把需要我确认的假设列出来。

1. 新建项目，在「设计协作方式」选「自主拟案」，核对模型与操作权限，点「开始调研」。已有项目可从项目主代理页进入「协作与授权」。
2. 确定的约束直接回答。对可逆取舍点「请 Reda 拟案」，这些项目仍为待定。供电范围、引脚定义等关键条件需要依据。选择协作方式不会增加授权或预算。
3. 看到分组标记时，答完两组再继续。接着核对调研和需求全文。人工签认由评审人完成，选择模型建议不会自动签认。
4. 生成原理图后，如果后续对话中断，先看「原理图」工序的保存状态。出现「继续核对网表」时，点一次即可检查已保存的版本。看到「网表已登记」后，继续核对器件和封装。
5. 展开「交付文件」，按用途核对板名、路径与摘要。原理图同步板用于核对连接，布局板用于查看位置，布线板用于查看走线。需要判断能否打样时，另查审查、DRC 和制造资料。

## 看到异常时怎么处理

| 看到的情况 | 先做什么 | Reda 如何处理 |
|---|---|---|
| 答了一组问题，又出现下一组 | 查看组号，继续回答或取消整组 | 第一组仅在本机暂存。第二组沿用同一到期时间，旧卡片不能重复提交 |
| 模型读不到输入，或漏填续读版本 | 查看可读文件、缺失项与输入版本 | 仅对本轮同一工序、快照、查询和下一页补全版本。显式错误、条件冲突和写操作不自动更改 |
| 引脚数量、编号、功能或封装不符 | 按位号核对料号、手册与独立连接意图 | 全图试放通过前不写导线。属性检查遇到 `ATTRMATCHCODE` 时返回差异。原有已保存的版本保留 |
| 已保存原理图，模型轮次超时 | 进入原项目的原理图工序，查看能否继续核对 | 以真实回执和文件为准。检查前再核对输入与工程版本。登记不需要模型或重画 |
| 编辑器报告某一步超时、结果未确认 | 先检查编辑器状态，再复核当前工程版本 | 此次尝试不发布，保留已保存版本。停止本轮自动重画。批量查料保留已核实的结果，列出尚待查询的料号 |
| 同一项目出现多张板 | 先看「当前」与工序是否相符，再看「其他工程」 | 根据工序记录、板文件路径和摘要识别用途。遇到冲突或失效时提示手动选择。内部历史和试放目录不参与选板 |
| 已经授权，但仍有审批卡 | 查看动作、代理、范围和到期日 | 「协作与授权」可跳转到审批页核对或撤销。草稿、外发、工程副本分别判断 |

## 实现和反例

| 编号 | 实现 | 核心验收 |
|---|---|---|
| AM-11 | [中断提示](../../reda/model/turn_guidance.py) | [回执验证](../../tests/agent/test_am_recovery.py)排除历史继承、复用、撤销、输入变化和失败记录 |
| AM-12 | [问答](../../reda/model/questions.py) · [续读](../../reda/model/pages.py) | [工具回归](../../tests/agent/test_am_guidance.py)覆盖 5 至 8 题的两组容错、错误游标、文件恢复和读权限。正常提问仍为每次 1 至 4 题 |
| AM-13 | [工程索引](../../reda/core/paths.py) · [工序选板](../../reda/pipeline/board_selection.py) | [选版回归](../../tests/workflow/test_am_board_selection.py)区分同内容不同路径、过期布局、冲突记录和内部副本 |
| AM-14 | [核对入口](../../ui/app.js) · [登记条件](../../reda/schematic/registration.py) | [登记回归](../../tests/eda/test_am_registration.py)和[界面回归](../../tests/ui/test-chat.mjs)覆盖项目切换、旧按钮、工序权限、输入变化和重复登记 |
| AM-15 | [器件核对](../../reda/schematic/device_check.py) · [绘图流程](../../reda/schematic/workflow.py) | [跨页试放](../../tests/eda/test_am_precheck.py)和[适配器](../../tests/ui/test-schematic-adapter.mjs)覆盖后页失败时第一页不连线、属性冲突与完图后的完整 DRC |
| AM-16 | [协作偏好](../../reda/model/assistance.py) · [安全中心](../../ui/workspace/security.js) | [权限回归](../../tests/workspace/test_am_assistance.py)和[新建表单](../../tests/workspace/test_ac_security_ui.py)覆盖旧项目、跨任务设置、待定答复和独立撤销 |
| AM-17 | [端到端回放](../../tests/workflow/test_am_replay.py) · [桌面验收](../../tests/desktop/test-workbench.mjs) | 以临时项目检查上述场景之间的衔接，并核对源码、桌面配置和版本清单 |
| AM-18 | [编辑器调用](../../reda/schematic/native.py) · [超时处理](../../reda/model/orchestrator.py) | [接口与进程超时](../../tests/eda/test_am_native_timeout.py)和[查料批次](../../tests/analysis/test_ac_devices.py)核对失败步骤、旧版保留、会话关闭与部分结果 |

## 隔离验收

在仓库根目录运行。桌面验收需要本机 Windows 开发环境、WebView2 以及已缓存的 Cargo 依赖。

```powershell
python -B scripts/release_version.py --check
python -B scripts/isolated_regression.py test_am_recovery test_am_guidance test_am_board_selection test_am_registration test_am_precheck test_am_assistance test_am_replay test_am_native_timeout
python -B scripts/isolated_regression.py --all
python -B scripts/isolated_regression.py --desktop
python -B scripts/check_architecture.py
python -B scripts/check_repository.py --worktree
```

端到端回放在临时工程内使用模拟模型和编辑器，经过真实的对话暂停、答复、一次性批准和网表登记逻辑。5 个问题分成两组，只发出 2 次模拟模型请求。模拟时钟将绘图完成时间推进到 326.535 秒，超过 300 秒的轮次预算。断言只启动一次绘图，旧批准不可复用，登记前后版本一致，未生成任何人工签认。该时间用于重现中断条件，不能用于推算性能提升。

## 源码验收记录

| 检查范围 | 结果 |
|---|---|
| 上述 8 个 AM 测试模块 | 50 项通过。已计入全量回归 |
| Python 全量 | 共 1,905 项，1,899 项通过，默认跳过 6 项 |
| 工具与参考基准 | 严格模式分别为 40/40、20/20，未发现新增回归。流程性能采样完成 |
| 前端与桌面 | 119 项 JavaScript 测试通过。桌面定向 Python 检查共 144 项，141 项通过、3 项按默认配置跳过。WebView2 实际操作覆盖协作方式、登记同版网表、隐藏历史工程、手动打开同步板 |
| 退出清理 | 短暂文件占用解除后能清理测试目录。持续占用时约 10 秒后报告失败，不掩盖清理错误 |
| 版本与目录 | 引擎、Tauri、Cargo、锁文件和首页源码版本一致。架构、逐文件索引、本地链接及上游文件摘要通过仓库检查 |

各组有重叠，不把分组数相加。全量默认跳过的 6 项中，另在临时副本补跑工程修改与恢复、PCB 原生 DRC 和原理图联动，共 3 项通过。其余 3 项为可见的嘉立创联动画布、需 Rust 和 libclang 的 Archify 原生解析以及需 FreeCAD Part 的实体检查。

## 嘉立创 EDA 后台联测

使用本机嘉立创 EDA 专业版 4.1.128.0、[分压器示例](../../examples/native-divider/design.json)和[独立接线意图](../../examples/native-divider/intent.json)，在系统临时目录运行[原生联测脚本](../../scripts/check-native.py)的副本。只打开本次新建的测试工程。

- 第一次读取器件库超时，未发布工程。确认会话关闭后，分开查询图页、PCB、料号和引脚，均能读取。初次超时的原因尚未确定。AM-18 处理该错误的回执和后续动作。
- 两次独立的后台正例均通过。2 页、4 个器件、3 个网络、8 个引脚、8 个焊盘。试放后属性核对通过，重开工程后完整原理图 DRC 为 0 项，工序网表登记通过。缺少签认或签认绑定旧版本时均不能通过器件评审。
- 在新临时项目中仅把示例料号 `C269742` 的预期封装改成 `0603`。预检报告 R1 实际封装 `0805`，在试放连线前停止。未生成发布目录或当前版本指针。测试结束后相关会话已关闭，临时目录已清理。
- 另用仓库的[呼吸灯 R3 样板](../../projects/BREATH-555-R3/)核对工程副本和恢复。原生 PCB DRC 为 0 项，联动测试的原生网表 104 个引脚一致。该测试的 ERC 仍有 7 条警告，状态为 `UNVERIFIED`。样板目录 50 个原文件的摘要与测试前一致。

本轮未调用真实付费模型，未操作真实飞控工程。可见的嘉立创画布、复杂多页飞控图和实际硬件需分别复验。上面的 DRC 数量仅适用于分压器原理图，电源条件、物料采购和制造许可仍须独立核对。
