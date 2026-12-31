# Reda 技能引擎 N-01–N-10

## 先用内置技能

在 Reda 中选中项目主代理或工序，打开「技能与插件 → 能力管理」。在技能页按名称或短名搜索，点「查看」核对正文、附件、依赖、风险和 SHA-256，勾选后点「保存到当前代理」。每个代理最多选择 4 个根技能；插件页可以分别关闭推荐、读取和计算。

试用时建议在主代理启用 `hw-factory` 和 `hw-power`，模型数据范围选择「完整」。给模型发这段话即可检查它有没有实际调用工具。

> 使用 hw-factory 检查需求与验收缺口，再用 hw-power 计算输出 48 W、目标效率 88% 的总损耗上限。给出计算回执和未验证项。只分析，不修改工程。

核对 `skill_read` 和 `skill_run` 回执。公式输出约 6.54545 W，属于设计预算。实物效率需要输入输出实测数据。模型是否选对技能、是否完整读取依赖，需要单独评估。

没有模型时，在仓库根目录用 PowerShell 运行以下命令也能查看技能、运行内置公式和做离线评测。

```powershell
python -B -X utf8 -m reda.skill_engine list
python -B -X utf8 -m reda.skill_engine inspect hw-factory
'{"watts":48,"eta":0.88}' | python -B -X utf8 -m reda.skill_engine calc hw-power scripts/loss.calc -
python -B -X utf8 -m scripts.agent_eval --skills
```

## 设计与执行边界

| 阶段 | 已实现的行为 |
|---|---|
| N-01 格式 | 兼容原有三项内置指令、用户 JSON 及 skills 目录短 JSON。新包使用独立的 SKILL.md 命名空间。 |
| N-02 导入 | 用户指定目录，只读扫描、选择性导入、手动激活。不会自动扫描工程或执行来源脚本。 |
| N-03 版本 | 存储来源目录、相对位置、版本、许可证声明、逐文件摘要、正文摘要与切换历史。许可证声明仍需核查。 |
| N-04 推荐 | 中文双字、英文词、标题、关键词和硬件同义词规则加权，过滤工序与手动限制。保留前五条，问答上下文最多三条。没有嵌入模型依赖。 |
| N-05 读取 | 已激活外部包只查元数据，读取时按摘要校验快照。内置小型技能库在进程内缓存。新技能正文经工具分页返回，不会整包拼入系统提示。 |
| N-06 组合 | 显式依赖按拓扑顺序去重。深度最多 8，合计最多 16。缺失、循环或工序不匹配时无法使用。模型按调用链查询成员，依赖声明本身不执行工程动作。 |
| N-07 计算 | 仅解释 scripts 目录内的 .calc 数值脚本。普通 Shell、Python、Node 附件不执行。技能不能增加工具权限。硬件写入继续走既有 H-04、H-05 审核与授权。 |
| N-08 硬件技能 | 16 项中文方法，另有验收矩阵和损耗公式。各工序只使用本工序工具，主代理负责跨工序协调。 |
| N-09 评测 | 16 个首位匹配、一个跨依赖附件读取、一个数值回执。与真实模型评测分开。 |
| N-10 经验与升级 | 按项目路径、代理、整条链的摘要保留技术结果与人工反馈。升级、停用、回退由用户操作。 |

### 按任务选择技能

需求还不明确时，先用 `hw-clarify` 列出会改变设计的关键问题。规格确定后，用 `hw-plan` 拆分工序，用 `hw-acceptance` 定义验收条件。需要一次组织这几项工作时，可直接选 `hw-factory`。

| Reda 技能 | 对应方法（Skills for Real Engineers 1.3.2） | 用途 |
|---|---|---|
| hw-clarify | grill-me | 优先澄清改变方案的问题 |
| hw-spec | to-spec | 需求、单位、工况与验收编号 |
| hw-plan | to-tickets | 工序依赖、证据和回退点 |
| hw-research | research | 参考设计、许可证与手册依据 |
| hw-topology | domain-modeling | 模块、端口和网表路径建模 |
| hw-prototype | prototype | 最小原型与仿真反例 |
| hw-implement | implement-spec | 预览、授权、改副本和回读 |
| hw-acceptance | tdd | 越界反例与验收矩阵 |
| hw-diagnose | diagnosing-bugs | 故障假设与证伪 |
| hw-review | code-review | 独立复核和阻断项 |
| hw-repair | loop-me | 有预算的修复与回归 |
| hw-handoff | handoff | 多模型交接与版本复核 |
| hw-retro | retro | 实测纠正与经验草案 |
| hw-factory | software-factory | 澄清、规格、工序规划、验收组合 |
| hw-power | Reda | 按输出功率和目标效率计算损耗上限 |
| hw-delivery | Reda | 核对制造文件、复验记录和未签认项 |

查看[全部技能定义](../../reda/skill_engine/hardware)。表中的方法名称用于注明来源。技能的执行范围由 Reda 的工具权限和审批策略决定。

## 导入、切换与回退

建议从包含 LICENSE 和 package.json 的技能库根目录扫描。以下示例假设库中有名为 `tdd` 的技能。先核对扫描结果和许可证，再导入并激活。激活后，各项目可以查看技能简介。只有在对应代理中勾选后，模型才能读取正文。请在启用前确认哪些内容允许发送给模型。

```powershell
$source = Read-Host '请输入技能库根目录'
python -B -X utf8 -m reda.skill_engine scan $source
$batch = python -B -X utf8 -m reda.skill_engine import $source tdd | ConvertFrom-Json
python -B -X utf8 -m reda.skill_engine activate $batch.items[0].digest
python -B -X utf8 -m reda.skill_engine versions tdd
python -B -X utf8 -m reda.skill_engine inspect tdd
```

省略技能名会导入全部快照。导入多个技能时先激活依赖；换版后按新摘要重新激活，旧选择失效，回到相同摘要时恢复有效。技能 ID 包含根技能和全部依赖的摘要。

`scan` 和 `import` 逐项报告问题（`errors`），单个坏包不阻塞其余有效包。导入前可用 `inspect --digest` 查看任一已保存版本的正文、附件、风险提示和需要人工确认的指令式文本。

```powershell
python -B -X utf8 -m reda.skill_engine rollback tdd
python -B -X utf8 -m reda.skill_engine rollback tdd --digest <摘要>
python -B -X utf8 -m reda.skill_engine deactivate tdd
python -B -X utf8 -m reda.skill_engine uninstall tdd <摘要>
python -B -X utf8 -m reda.skill_engine diff tdd <旧摘要> <新摘要>
python -B -X utf8 -m reda.skill_engine test tdd --digest <摘要>
python -B -X utf8 -m reda.skill_engine updates $source
```

`rollback` 回到最近一次真实激活前的版本，首次激活后回退会变为未激活。`deactivate` 保留快照，被其他激活技能依赖时拒绝停用。`uninstall` 只删除未激活且未被依赖链引用的版本。`diff` 比较元数据、附件增删和正文差异；`test` 运行 `tests/cases.json` 数值自测；`updates` 将目录与已导入快照比较，给出 `new`、`same` 或 `update`。内置硬件技能随源码更新。

桌面端「能力管理」分为技能、插件、预设和记录四页：

- 技能页统一列出内置指令、自建指令、文件扩展和技能包，支持搜索、预览、风险提示、自测、删除自建指令、选择性导入和失效版本迁移；已导入技能包保留全部快照，可激活、对比、回退或卸载。
- 插件页按只读、写入、检查、流程分组显示工具说明，保存时可把开关复制到其他代理。
- 预设页保存当前代理的能力组合，可应用到其他代理或设为新项目的全局默认值；默认值按工序模板保存，新建或恢复工序时自动注入，可点「恢复模板默认」重置。
- 记录页汇总当前项目和各版本的调用、反馈与标记版本，并显示项目级和全局管理变更。

设置、预设和变更记录保存在用户配置目录的 `skill-defaults.json`、`capability-presets.json` 和 `skill-engine.sqlite3`；项目内管理变更追加到 `.pipeline/library-audit.jsonl`。

## 编写和调用

包目录与 name 一致，使用小写英文、数字和短横线。支持受限的 YAML 前置元数据，包括普通标量、带引号的字符串、折叠或保留换行文本、逗号分隔或短横线列表。metadata 作为附加文本读取。复杂 YAML、别名、标签和重复顶层键不支持。单文件 128 KiB，每包最多 80 个文件、512 KiB，每次扫描最多 128 包。链接、特殊文件和嵌套包拒绝导入。

```markdown
---
name: supply-check
description: 根据电源工况核对损耗裕量
version: 1.0.0
license: MIT
tags: 功耗,损耗预算
stages: P3,P8
depends: hw-power
disable-model-invocation: true
---
读取 hw-power 的损耗计算规则，按相同边界比较各项损耗并列出未验证项。
```

stages 使用内部工序键或工序模板标签，P0 为需求规格，P3 为电源树，P8 为电气检查；自定义工序按所选模板的标签匹配（例如通用评审模板的 review）。主代理键是 project。界面显示编号会随自定义工序增删和移动变化。设置手动标记或 agents/openai.yaml 中禁止隐式调用时，需要用户在当前代理直接以 `/supply-check ` 开始提问。依赖中任一技能仅手动时，整个组合也需要用户显式调用根技能。后台任务和模型派工不能代替该操作。

- `skill_discover(query)` 返回匹配结果与启用状态。包的 id 是调用时使用的短名。
- `skill_read(skill, member?, file?, offset?)` 默认读正文。member 取 chain 中的技能名，file 为 @files 时列可读附件。按 next_offset 续读到空值。
- `skill_run(skill, file, params, member?)` 接受 JSON 数值对象字符串。脚本首行是参数名到上下界的对象，其余是数值表达式。仅允许有限数值、简单赋值和白名单数学函数，最多 16 个参数、2048 字符和 256 个语法节点。
- 权限和工具可用范围由原有安全中心、模型数据范围、插件开关和每轮预算控制。关闭读取与关闭计算是两个独立选项。

## 记录与复验

「能力管理 → 技能 → 技能调用记录与反馈」显示当前项目和代理最近 100 次技能读取和计算。技术 PASS 表示该次读取或计算完成；人工评价另记为有帮助、需改进、有错误。记录库为配置目录的 `skill-engine.sqlite3`，选择仍在项目 `.pipeline/extensions.json`。反馈不会训练模型、改写技能或提升权限；推荐排序只把反馈作为小幅权重，并说明匹配原因。`keywords` 元数据参与推荐和搜索。

```powershell
python -B -X utf8 -m reda.skill_engine report .\projects\示例 --actor project
python -B -X utf8 -m reda.skill_engine feedback .\projects\示例 调用编号 needs_work '增加低输入电压反例'
python -B -X utf8 -m reda.skill_engine summary .\projects\示例 --actor project
python -B -X utf8 -m reda.skill_engine export .\projects\示例 --actor project --csv --out .\skill-runs.csv
python -B -X utf8 -m reda.skill_engine prune --days 90 --keep 5000
python -B -X utf8 -m reda.skill_engine audit --limit 100
python -B -X utf8 scripts/isolated_regression.py test_skill_engine test_library test_agent_eval
```

`summary` 汇总调用与反馈，并把错误反馈明显多于有效评价的版本标为 `flagged`。`export` 可导出为 CSV；`prune` 按天数和保留条数清理旧记录并写入审计日志；`audit` 查看全局管理变更。

`python -B -X utf8 -m scripts.agent_eval --skills` 在临时配置中运行脚本化调用，核对真实工具回执。显式增加 `--live --project 项目路径` 才会使用已配置的模型，可能产生费用，仍受联网授权约束。无模型时实时评测为 BLOCKED。用例合格不代表实物或任何正式工程已通过验收。
