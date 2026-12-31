# V＋W 决策中心使用指南

在 [Windows 单文件版](../../README.md#windows-单文件版)（v0.3.0 起）或[桌面开发版](../../README.md#启动桌面开发版)打开项目，进入「动态 → 任务 → 待决定 · 查证与修复」，选择「决策中心 · 查证与修复」。从「当前工程」也可以点「进入决策中心」。V 按证据决定先查什么、先修什么，W 按目标提出候选。两者共用 [T 系列判据和只读工具](t/T-CABA.md)。[改动登记](../CHANGES.md#新增改动记录)中的 V-01～V-16、W-01～W-18 不替代制造验收。

## 先跑一轮离线示例

也可以在许愿、器件、工艺、铺铜、装配或扫参的分析结果中点「带入决策中心」。只带入上次的工具输入，旧结论不转为新证据。快捷写法为 `{"mode":"propose","task":{"mode":"wish","text":"做一个电池供电的呼吸灯"}}`。物理判据、权重和验收工况仍需在详细请求中单独声明。

1. 点「载入示例 → 只读预览」。在「主要矛盾」看判据 `grid`，在「建议下一步」核对离线试验、预算和必验项。此时没有运行扫参，也没有创建账本。
2. 点「保存并开始本轮」。记下本轮编号。可先点「暂停本轮」，从「最近会话 → 打开会话 → 继续本轮」返回。继续不会自动执行下一步。
3. 点一次「执行下一步」。查看「最近回执」和更新后的队列。内置模型在 7 × 7 个离散点中发现超限，`grid` 进入修复队列，仍是硬阻断。要比较修改方案，需准备新的候选和输入。不能据此判断实物或整个连续工况。

在仓库根目录用 PowerShell 运行以下示例即可复现。它沿用[流程测试](../../tests/decisions/test_w_flow.py)的公开入口，只在临时目录建立项目和账本，退出后清理。无需模型、网络或 EDA。

```powershell
@'
import json, os
from pathlib import Path
from tempfile import TemporaryDirectory
from reda.engine.dashboard import dashboard
from reda.pipeline import stages

def send(command, **params):
    return dashboard(command, "demo", "", json.dumps(params))

with TemporaryDirectory() as tmp:
    root = Path(tmp).resolve()
    os.environ.update(REDA_CONFIG_HOME=str(root / "cfg"), REDA_PROJECTS=str(root))
    stages.init(root / "demo")
    body = send("engineering_decide", mode="propose", example=True)["example"]
    req = dict(mode="propose", **body)
    preview = send("engineering_decide", **req)
    print(preview["plan"]["verify"], preview["authorized"])
    assert preview["plan"]["selected"] and not preview["authorized"]
    assert not (root / "demo" / ".pipeline" / "caba.sqlite3").exists()
    run = send("engineering_session", op="start", request=req)
    view = send("engineering_session", op="step", run_id=run["run_id"])
    receipt = view["receipts"][-1]
    print(receipt["outcome"], view["preview"]["plan"]["repair"], view["spent"])
    assert receipt["outcome"] == "refuted"
    assert view["preview"]["review"]["blockers"] == ["grid"]
'@ | python -B -X utf8 -
```

预期先看到 `['grid'] False`，再看到 `refuted ['grid'] {'compute': 49}`。这里的计算量是精算点数。

## 请求与返回

决策中心接受 JSON 对象。界面可省略最外层的 `mode`。向 `engineering_decide` 发送 `{"mode":"propose","example":true}` 可取上例的 `example`，加回 `mode` 再预览。下面是另一份可直接粘贴的需求草稿。

```json
{
  "mode": "propose",
  "decision": {
    "snapshot": "wish-1",
    "claims": [{"id":"supply","target":"LED","criterion":"供电范围已确认","condition":"电池供电"}]
  },
  "goals": [{"kind":"ask_requirement","claim_ids":["supply"],"params":{}}],
  "inputs": {"wish":{"text":"想做一块电池供电的呼吸灯板"}},
  "llm": [],
  "limits": {"parallel":2,"k":3,"top":3,"timeout_ms":500}
}
```

- `decision` 沿用 `decision.evaluate` 的快照、判据、依赖、上下文、基线和预算。用 `goals` 声明目标，不能再传非空 `decision.actions`。预览可分析自填证据。启动会话时移除自填的 `evidence`、`withdrawn`、`state`，不要带密钥、对话、授权或本机绝对路径。每轮至多 64 个判据，请求限 512 KiB。
- 每个目标须有 `kind`、非空且不重复的已知 `claim_ids` 和对象 `params`。建议明确列出目标，板级动作必须显式指定。可选 `llm` 只能重复选择已列目标的动作、判据集合和参数，匹配后标记来源。它不会发起模型调用，不能增加目标、坐标、权限或判定。
- `limits` 示例为默认值，依次限制并行种类数、每类不同候选数、跨类保留总数、整轮生成等待毫秒数。超时和无效项见 `rejected`、`stats`。执行预算另设在 `decision.budget`，例如 `{"limits":{"compute":200},"attempts":4}`。计算量、分钟、费用、等待秒数和 Token 分维度记录。
- 宿主把 `snapshot`、`context_digest`、判据卡 `cards`、`goals`、`llm`、输入名列表 `available` 和 `limits` 交给内置生成器。返回的 `proposals` 每项含 `id`、`plugin`、`intent`、`claim_ids`、单个动作组成的 `actions`、`cost`、`risk`、`assumptions`、`expected_effects`、`constraints_ref`、`suggested_checks`、`rollback_policy` 和 `provenance`。宿主另定权限和独立检查契约 `contract.required`。保留原板的 `baseline` 单列。
- 看 `review.cards` 和 `plan.root_causes` 找根因。未知或冲突进入 `verify`，有反例进入 `repair`，已支持的项不重复检查。先处理影响硬条件的根因，同级历史不足时优先低成本。看 `plan.reasons`、`remaining`、`selected` 和 `stop` 理解选择。无候选、缺证或预算耗尽都不能判定无解。

## 14 个动作怎么填

下表分开列出目标的最小 `params` 和执行时的 `inputs`。空对象只表示目标无需额外标识。工具仍需完整数据，缺输入时可显示待办。T 模式可先用 `{"mode":"study","example":true}` 等取出 `example`，只将其中的参数放入对应输入，内部不要再加 `mode` 或 `example`。除邻近布局外，目录允许的标识字段为 `ref`、`net`、`constraint_ref`、`choice`，不会替代工具数据。

| 目标 kind | 最小 params | inputs 键及所需内容 |
|---|---|---|
| `ask_requirement` | `{}` | `wish` 提供 `text` 原话，返回待确认问题 |
| `derive_constraints` | `{}` | `wish` 提供 `text`，可加 `answers` 形成约束草案 |
| `search_reference` | `{}` | `wish` 提供 `text`，加 `local:true` 才查本地库，否则只准备检索词 |
| `select_topology` | `{}` | `synthesis` 提供已有模块的 `slots`，调用 [synthesis_plan](../engineering/SYNTHESIS.md) |
| `inspect_part_fit` | `{}`，可用 `{"ref":"U2"}` 限定 | `parts` 提供 `as_of`、`currency`、`cards`、`bom`、`scenarios`，工程绑定见[器件复核](t/T-PARTS.md) |
| `plan_schematic` | `{}` | `schematic` 提供同版 `source`、`snapshot`。可显式给 `groups`，省略时尝试自动分组，可用 `grouping` 调整，只做计划 |
| `choose_process` | `{}` | `strategy` 提供 `board` 几何对象，可加 `options`，见[工艺策略](t/T-STRATEGY.md) |
| `place_near` | `{"target":"R1","reference":"J1","constraint_ref":"spacing"}` | `board` 提供同版工程与唯一的有来源距离规则，见下节 |
| `plan_route` | `{"net":"SIG"}` | `board` 提供同版工程和规划选项，仅一个目标网，不移动器件 |
| `inspect_local_copper` | `{}`，可用 `{"net":"V33"}` 限定 | `copper` 提供工程 `source`、`snapshot`，按需补域和规则，或用[合成几何](t/T-COPPER.md)预检 |
| `check_assembly` | `{}` | `assembly` 提供 `snapshot`、`thickness`、闭合 `outline` 和 `parts`，`unit` 设为 `mm`，见[装配筛查](t/T-ASSEMBLY.md) |
| `run_study` | `{}` | `study` 提供 `x`、`y`、`formula`、`limit`，可加 `budget`。显式 `{}` 按原扫参方案执行；`{"choice":"first_counterexample"}` 查到一个超限精算点即停，适用于“所有网格点均合格吗”。从扫参结果带入决策中心默认使用后一策略。 |
| `repair_claim` | `{}` | `repair` 提供 `criteria` 和 `options`。每项指标给出 `min/max/weight/prefer`，只筛选和比较方案 |
| `combine_candidates` | `{}` | `combination` 提供 `groups`，如 `{"groups":{"part":[{"id":"A","cost":{"compute":1}}]}}`，组合后仍待复验 |

选料与查铜还有辅助结果。原始回执可用时，查看 `raw.part_repair` 中的替代料复核和 `raw.local_review` 中的局部通路分析。缺少同版依据时保留缺口，不自动换料或重布。

## 权限和回执

- 证据方向只写给能精确匹配的网格上限、几何连通或完整料号供电判据。查到反例时仍保留其他缺口。原理图分组、预测成本、待确认的需求、几何改善等都是候选或观察，不足以声称整机可靠。
- 默认仅用本项目账本。可在「从另一项目校准方法排序」输入同一工作区的来源项目名，第一次点击开始会在来源项目发起共享申请。需在来源项目安全中心批准「仅一次」，再回目标项目用同一请求开始。仅复制最多 128 条匹配方法的去标识统计，不复制原始观测、设计或权限，外部反例不能直接否决本工程。未完成跨工程族盲测。
- 只有受信内置插件能在工作线程运行。超时丢弃迟到结果，不是对外部插件的操作系统隔离。没有可用检查器时保留缺证。
- 计算单位按工具定义：扫参用精算点数，PCB 用搜索计数。负载不同的两类单位不是秒；其他没有直接计数的提案使用保守预算估计，实际用时另记 `elapsed_s`。

| 宿主命令 | 参数与影响 |
|---|---|
| `engineering_decide` | 只读分析。模型可提议，不能借此保存会话或授权。预览上限 2 MiB。 |
| `engineering_session` | 桌面项目权限。`{"op":"recent"}` 查最近记录，`start` 携带完整 `request` 创建项目内 `.pipeline/caba.sqlite3` 记录。`get`、`pause`、`resume`、`step` 均带 `run_id`。每次 `step` 只执行一项只读检查或生成计划，写入回执并重新排序。 |
| `engineering_apply_candidate` | 单独的副本权限。仅传 `run_id` 和 `plan_id`，后者取最近回执的 `board_plan.id`。不能用会话的 `op=apply` 代替。 |

在「全部回执」核对 `receipt_id`、`execution_id`、`proposal_id`、`snapshot` 和 `raw_digest`。工具状态看 `status`，必验项看 `passed/missing/failures`，检查结论看 `outcome`，实际进入判据的记录看 `evidence`。工具报错或缺输入不能形成反例。单步成本见 `actual_cost`，累计见 `spent`，部分工具按估算量结算。大回执可能只保留摘要，界面显示 `truncated` 时只返回最近一条。

当前自动映射限于严格匹配的网格判据 `study_grid_within_limit`、工程铜连通 `copper_pad_connectivity` 和器件推荐供电 `part_supply_within_recommended`（仅支持方向）。例如网格判据的 `target` 为 `study`，`condition` 是完整的无模式试验参数，快照取该对象摘要。改写成“实物已通过”就不能借用该回执。原理图草案、装配筛查、组合排名和副本回读均不能自动解除硬阻断。预览及会话保持 `authorized:false`、`production:"BLOCKED"`。

## 用自己的板验证同版审批与恢复

1. 安装 `requirements-pcb.txt` 中的依赖。展开「填写已有测板 · 间距或布线」，核对工程视图中的完整快照和项目相对路径，如 `engineering/demo/board.eprj3`。会话受理 `engineering/` 或 `candidates/` 下的 `.eprj3`。使用正斜杠，`decision.snapshot` 与 `inputs.board.snapshot` 必须相同。
2. 输入移动位号、参考位号、最大中心距和规则依据，或选择单个网络。点「填入并替换请求 JSON」会覆盖输入框草稿。板级输入为 `{"source":"engineering/demo/board.eprj3","snapshot":"替换成完整快照","options":{"iterations":1,"budget":400}}`。邻近示例还需在 `options` 内添加 `"electrical":[{"kind":"bypass","refs":["J1","R1"],"source":"synthetic","max_mil":65}]`。这是合成板用例，真实板请填自己的来源与上限。只能移动 R1，不能拆网或移动固定的 J1。
3. 预览、保存并执行一步。对照「原板 → 候选副本 · 预期差异」中的来源、快照、计划号、移动位号、网络、拆线和阻断项。计划无操作、超范围、有阻断或 `can_apply` 不为真时保留原板。先确认剩余次数和预算足以生成副本。
4. 点「申请副本 → 确认申请副本」，可在确认前取消。到「安全中心 → 审批」核对计划并选「仅一次」，返回原会话再点「确认申请副本」。审批本身不执行写入。宿主重算计划，复核来源、快照、参数、上下文、检查契约和差异。遇到变化或过期请重新预览和申请，不能沿用旧审批。
5. 从回执核对 `candidates/` 下的 `source`、新 `snapshot`、`changes`、`invalidated`、`recovery` 和 `native_drc`。源板保持不变。即使会话标为 `applied`，原生 DRC 为 `UNVERIFIED` 时仍需对副本复验。不要沿用原版 ERC、DRC、仿真或实测。
6. 中断后先「刷新会话」。有 `pending` 时点「核对中断结果」，仅对账已有编辑记录和副本快照，不重复生成。无法确定写入结果时保持待对账，切勿重发。只读步骤中断也应先核对支出再重新预览。若需恢复设计，使用[工程模型的 restore](../engineering/HARDWARE-IR.md) 和回执中的 `recovery` 另建恢复副本，保留原记录。

## 验收命令

在仓库根目录执行。先跑流程测试，再检查每组实际发现的测试数和跳过项。缺少 Shapely 会跳过部分板级测试。Node 测试覆盖面板交互，仍需在桌面核对真实工程与审批。

```powershell
python -B -X utf8 -m unittest discover -s tests -p "test_w_flow.py" -v
python -B -X utf8 -m unittest discover -s tests -p "test_t_*.py"
python -B -X utf8 -m unittest discover -s tests -p "test_v_*.py"
python -B -X utf8 -m unittest discover -s tests -p "test_w_*.py"
node --test tests/ui/test-decisions.mjs
python -B -X utf8 -m unittest discover -s tests
```

工程回放可用 `python -B -X utf8 -m scripts.acceptance.vw_acceptance --cases` 查看输入，用 `python -B -X utf8 -m scripts.acceptance.vw_acceptance --repeat 5` 比较预览。R3 的 U2 供电反例进入修复，先筛料。R10 route-06 的五处图元异常进入查证，需核对铜环、邻线、同网过孔与跨层通路，不能直接算作五处断路。数据来源和成本口径见[专项验收说明](VW-ACCEPTANCE.md)，同版外部复验见 [T 系列记录](t/T-EXTERNAL.md)。离线预览耗时不能证明端到端成本下降或制造合格。
