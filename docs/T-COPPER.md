# T-13 / T-14 覆铜、回流与孔工艺只读审查

## 快速调用

[外部验收](T-EXTERNAL.md)另用隔离副本重铺。R3 的 J1 有两个用 MULTI 层无网络实心圆表示的非金属化孔，已按钻孔文件对照验证，标识为 `J1.npth:e75`、`J1.npth:e76`。没有明确层、形状或金属化语义时仍报缺证。走线仅与一处孔相交且被切断或完全扣除时，明细给出孔标识和双方网络，便于复核铜环，不按同名推定导通。

```python
from reda.pcb import copper

case = copper.example()
report = copper.evaluate(case)
assert report["authorized"] is False
assert report["findings"][0]["code"] == "split_reference"
assert report["findings"][0]["at"] == [100, 60]

# 合成对照，补齐第二层的避空后重算整板
from copy import deepcopy
fixed = deepcopy(case)
fixed["fills"][0]["holes"] = []
result = copper.evaluate(dict(fixed, before=case))
assert result["status"] == "PASS"
assert result["before"]["status"] == "FAIL"
```

例中所有尺寸和门限都是合成数据。接口只依赖已有的 Shapely 2 和仓库模块。无需 GUI、网络、原生进程或写权限。

工程调用沿用 `pcb.service.load` 的相对路径及版本约束。调用者提供已选工程根目录、导入副本或候选副本的 source 及对应 snapshot。

```python
result = copper.evaluate(
    dict(source=source, snapshot=snapshot, domains=domains, references=references,
         rules=rules, process=process, connections=connections),
    project=project,
)
```

- 读取现有工程的有效记录及文件清单。复用 geometry 的板框、层序、走线、POUR 到 POURED 映射及 10 mil 单位换算，复用 dfm 的封装变换、孔槽和过孔记录。审查结束再核对文件清单。快照失效、几何覆盖、无效输入或预算耗尽返回 `BLOCKED`。
- 焊盘及其孔按 `位号.引脚:封装焊盘ID` 定位，例如 `J1.1:a`。走线、铜区、过孔按 `trace:0`、`fill:0`、`via:0` 等从 0 编号，限于本快照。换版本须重新核对序号。
- `before` 可传另一份完整输入，前后各自全板重算。两份都用 JSON 或都用同一项目内的工程快照。返回当前判定、`before` 报告和 `recheck="full"`。基线缺证时无法判定复验通过。对照的工程身份与规则可比性由调用者保证。
- 原生 POURED 轮廓仅供本次几何审查，保留原流程的重铺复验限制和未知图元提示。没有原生重铺执行及新鲜度证明时，工程结果不会给出放行结论。输入状态字段无法修改写回权限。

## 纯 JSON 字段

除沿用的 `mounts_mm` 外，坐标、距离和宽度均为 mil。矩形为 `[左, 下, 右, 上]`。面对象使用 `rect` 或 `polygon`，后者为坐标对数组，可带内环数组 `holes`。所有导体和孔使用唯一 `id`。参见 `example()` 与定向测试。

| 字段 | 约定 |
|---|---|
| `outline` / `layers` | 实际板框矩形或面对象，铜层按物理顺序给整数数组，默认 [1, 2] |
| `fills` | 实际填充面数组，每项有 id、net、layer 及面几何。每个独立外环各一项。面积、边界意图和缺失轮廓均不能建立覆铜连接 |
| `pads` / `traces` | 单层焊盘面，或带 points 和 width 的走线，均需 net 和 layer |
| `slots` / `keepouts` / `isolation` | 通槽、禁布、隔离区的矩形或面对象数组。仅实体槽孔切除铜。兼容 electrical 中的 isolation 矩形 |
| `domains` / `object_domains` | 网络到电气域、对象 ID 到域。对象本身的 domain 优先。无域信息不推定共地 |
| `references` | 按信号网指定参考网 net、参考层 layer 或按走线层映射的 layers，例如 `{"CLK":{"net":"GND","layers":{"1":3,"2":4},"return_radius":80}}`。可带 domain、margin。每条走线按完整带宽检查，换参考层时查返回孔 |
| `ties` | 单点器件声明数组，例如 `[{"ref":"NT1","pads":["NT1.1","NT1.2"]}]`。核对器件端点、不同网络、同一对重复连接及铜区路径。不会合并两个域或豁免跨域短路 |
| `holes` | kind 为 pth、plated_slot、via、thermal_via、stitch、npth。圆孔给 center，槽给中心线 ends。drill 为钻孔直径或槽宽，镀孔另给铜环外径 diameter 或焊盘面。vias 数组默认 kind 为 via。NPTH 永不桥接 |
| `process` | 按孔 ID 补充 finished、tolerance、min_finished 和过孔 purpose，可直接在 JSON 孔记录给前三项。成品下限按 finished 减 tolerance 计算。钻刀尺寸不代替成品孔证据 |
| `mounts` | 要求数组，按 center、position_tolerance、kind（默认 npth）、min_finished 匹配唯一实孔。支持原有 mounts_mm 三元组。预留区不能满足安装孔要求 |
| `connections` | 按焊盘 ID 给 mode 为 direct 或 thermal，可指定 layer。热连接还须给 gap、min_width、min_spokes。测量穿过避空环带且宽度合格的独立铜路 |
| `capabilities` | 盘中孔分别需要 fab 与 assembly 的 via_in_pad 为 true 及非空 source。过孔或 process 声明 filled、capped 时，双方也须支持相应工艺。缺任何一方证据均不能通过 |
| `rules` | min_neck、clearance，可选 trace_gap。多焊盘时需 pad_gap，孔需 hole_edge、hole_copper，镀孔需 min_ring。可用 min_finished 按 kind 指定成品孔下限 |
| `budget` | 每版默认 100000，最多 250000。按图元、顶点、邻接等计费，另限制输入规模和嵌套深度。每类最多输出 250 条明细，参见 counts 和 truncated |

## 判定边界

同层同网同域的面交叠或共边形成连接，点触报警。先扣掉孔槽，再按分量建图，完整金属化贯穿孔才允许跨层。以焊盘为锚点检查孤铜和断网。对同网同域同层填充并集向内偏移半个颈宽，检查消失或断裂。填充内环参与回流覆盖。禁布和隔离区单独报告实际侵入。

`findings` 给出违规，`unknown` 列缺证项。可定位时给 subject、other、layer、at、measured、limit。网络摘要在 networks，包含域和焊盘连通组数。任一违规返回 FAIL，仅有缺证返回 UNVERIFIED。PASS 只表示所给几何与声明规则的预检通过。authorized 恒为 false。

不运行实际重铺、原生 DRC 或写回，不判断厂商来源真实性、装配检修三维空间、载流温升或器件内部连接。盲埋孔、异形分层焊盘和未建模的独立原生 HOLE/SLOT 等保留缺证提示。圆弧离散、形态偏移及环带法有近似误差，孤立尖角、局部变窄、复杂热焊盘和换层反焊盘需复核。无实际铺铜时仍会报告可独立判断的孔工艺问题。

离线测试命令为 `python -B -m unittest discover -s tests -p test_t_copper.py -v`。
