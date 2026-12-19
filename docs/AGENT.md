# Reda 主代理 K-01–K-12 使用说明

本文说明当前可用的操作。已复现的限制、改进优先级和验收用例见 [Agent 优化提案](AGENT-ROADMAP.md)。

## 从对话开始

在模型设置里配置模型，并为需要跨工序查阅工程的主代理选择完整数据范围。工序继续使用各自的模型、权限和已登记输入。模型不会随源码安装。没有模型时仍可通过应用层 CLI 调用确定性工作流。

可以先用以下问题检查模型是否真的调用了工具。

> 先用 workflow_plan 规划输出 48 W、效率至少 88% 的逆变器。再用 python_calc 算损耗上限。列出待确认项、回执编号和未验证项，不要修改工程。

核查回执中的工具名、证据编号和数值。总损耗上限约 6.55 W，属于目标推导。需要检查实测记录才能判断实物是否达标。

## K-01–K-04 工具与工作区

- 统一声明见 `reda/model/tool_registry.py`。文本和原生函数调用都校验参数，后台只读限制、插件禁用和安全中心策略仍然生效。
- 主代理可直接调用 workflow_plan、workflow_find、workflow_inverter、workflow_propose、workflow_preview、workflow_apply、workflow_verify、workflow_delivery、workflow_export、workflow_check、workflow_capture、workflow_dispatch 和 workflow_capabilities。除 plan、find 外，参数放在 params 内的 JSON 对象字符串中。例子见下文。
- Hardware IR 命令由服务的签名生成，名字加 hardware_ 前缀。直接 apply 和 restore 不向模型开放。普通元件改动走 H-04 审查及 H-05 单次审批。PCB、原理图、模块组合的专用副本操作仍由对应执行器检查项目授权。
- file_search 搜索文件名与文本，每页最多 5 个匹配。line 为 0 表示文件名。搜索限制为 1500 个文件、4 MiB 文本和 3 秒。limited 或 skipped 非空时不可推断工程中没有匹配。file_read 只读工程内白名单 UTF-8 文本，每文件不超过 256 KiB。禁止隐藏路径、链接和部分敏感文件名。文件名过滤无法识别普通文档里的所有机密，外发前仍需审查。
- draft_edit 使用相对路径保存全文到配置目录的 agent.sqlite3。新建时 expected 填 new，更新时填 draft_read 返回的 sha256。每个路径保留 8 版，draft_restore 用当前摘要回退。草稿不自动覆盖项目输入，不能用来伪造 H-04、H-05 证据。
- python_calc 解释数值表达式与简单赋值，支持 pi、e、sqrt、sin、cos、log、log10、exp、hypot、abs、min 和 max。上限 2048 字符、256 个语法节点。draft_check 只支持 json、calc、stats。没有开放宿主 shell、任意 Python 程序、外部工程脚本或插件脚本。

```json
{"tool":"workflow_inverter","args":{"params":"{\"file\":\"@demo\",\"simulate\":false}"}}
```

## K-05–K-08 执行、恢复、修复与证据

task_plan 接受 steps 数组的 JSON 字符串，限制 1 到 16 步。按依赖顺序串行执行，after 可引用稍后声明的步骤。next_step 表示下一执行步骤，waiting 列出依赖，pause_reason 记录暂停原因。每个子步骤使用真实工具，消耗本轮工具额度。只接受 agent_tasks.PLANNABLE 内的分析命令。独立工序并发使用 delegate_parallel。

```json
{"tool":"task_plan","args":{"steps":"[{\"id\":\"input\",\"tool\":\"file_read\",\"args\":{\"path\":\"spec.md\"}},{\"id\":\"loss\",\"after\":[\"input\"],\"tool\":\"python_calc\",\"args\":{\"code\":\"48/0.88-48\"}}]"}}
```

- task_status 省略 id 时列出最近 10 个计划。进程意外退出后，可用 task_resume 加 id 重新执行中断的分析步。正在执行的任务持有排他锁。每计划最多尝试 24 次。模型调用仍受配置中的每轮工具、时间、Token 和费用限制。计费限制按请求返回的 usage 核算，单次请求有超出预算的可能。
- paused 表示本轮额度用完，blocked 表示遇到错误、证据不足或总尝试次数耗尽。修复前置条件后用 task_plan 携带原 id 和完整新计划保留已完成前缀。已读文件或已完成的草稿摘要失效时建立新计划。completed 只表示分析步骤完成，不授权制造。
- draft_repair 可自动清除最多三处 JSON 末尾逗号，或验证模型给出的 JSON / 数值草稿候选全文。失败保留原版，成功写入后回读复验。硬件问题用 workflow_verify 的 propose 参数请求现有 H-06 修复建议。引脚同步以外的故障可能需要人工定位。任何新硬件候选都要重新预览和授权。
- evidence_search 按关键字检索历史工具结果，evidence_read 传 id 和 offset 分页读取。默认按项目、代理、任务隔离，主对话共享项目主代理的记录。每个范围最多 64 条，每条 2 MiB。历史记录不能代替当前文件复验。工具返回 truncated 时先查 evidence_id。超出存储上限时缩小查询范围。
- 工程交接依赖当前 spec.md、F-06 参考交接和经 H-04 验证的执行清单。workflow_propose 返回 evidence_id，workflow_materialize 按该编号把原始材料保存到新的 agent- 前缀目录，传 folder 给 workflow_preview。核对 request 后调用 workflow_apply。项目权限与 H-05 单次授权分开检查，项目授权尚未生效时可能要重新申请 H-05。禁止自动批准或自动重发未确认的写入。
- workflow_verify 可将 apply 返回的 evidence_id 作为 receipt_id 传入。交付前分别保存 apply、verify 回执，使用 materialize 返回的文件路径作为 receipt、verification_file。交付草案继续由 H-07 复查。授权状态与工程状态以执行器回执为准。

## K-09–K-11 检索、并发与技能

research_search 默认走 Crossref，source 为 brave 时使用环境变量 REDA_BRAVE_API_KEY。只有公开关键词会发给对应检索服务，审批资源显示关键词。返回资料依然属于未核验数据。不会自动追踪链接。现有 P1 参考来源、许可证检查与候选对比流程保持独立。

delegate_parallel 接受 tasks 对象的 JSON 字符串，键为当前 stage_directory 显示的工序编号，值为任务。一次 2 到 4 个不同工序，全项目同时最多 4 个。为每轮派工指定唯一 batch。部分入队时检查 items，保留原 batch 和完整 tasks 重试，只补派缺项。job_result 按 id 查询并分页读取。后台工作进程有独立的临时登记输入快照，总量不超过 32 MiB。PCB 索引和工程仍只读共享，原始输入变化会使证据失效。不会自动合并写入。

用 [engineering_progress](Q-AUTOMATION.md) 复核工程状态、证据与签认缺口。数值工况扫描和硬约束比较可分别使用 engineering_sweep 和 engineering_compare。

整机接口与换件复核使用 hardware_system_check，按项目手册和工况筛选候选料使用 hardware_screen_parts。两者均为只读工具，参数见 [整机接口、换件与候选料](Q-AUTOMATION.md#整机接口换件与候选料)。

用户可在 REDA_CONFIG_HOME 下的 skills 目录安装 UTF-8 JSON 文件，默认目录为 ~/.reda/skills。读取最多 64 个、每个不超过 8 KiB。只接受下面两个字段。skill_discover 合并本地技能、内置技能与确定性硬件技能。未启用时只推荐名称，启用后的指令按文件内容摘要绑定。修改内容后需要重新选择。

```json
{"name":"逆变器损耗复核","body":"分别列出开关、导通和辅助电源损耗，记录测试条件与证据来源。"}
```

## K-12 验证与边界

在仓库根目录运行以下命令。

```powershell
python -B -X utf8 -m scripts.agent_eval
python -B -X utf8 scripts/isolated_regression.py test_agent_runtime test_agent_tasks test_agent_extensions test_agent_eval
python -B -X utf8 scripts/isolated_regression.py --all
```

第一条用脚本化模型提议和实际工具运行四个合成场景，报告 live=false。真实评测必须显式传 --live。将下一条命令的参数替换为已有模型配置名和用于审批的已初始化项目路径。评测仅给模型合成输入及四个工具，可能产生费用。模型调用仍需通过安全中心，报告记录实际供应商和用量。

```powershell
python -B -X utf8 -m scripts.agent_eval --live --profile "<模型配置名>" --project "<审批所属项目目录>"
```

退出码 0 表示通过，1 表示失败，2 表示缺少配置或授权。四个场景只衡量工具选择、调用回执与回答的一致性。没有验证实物效率、负载调整率、原生 EDA 界面或生产可行性。
