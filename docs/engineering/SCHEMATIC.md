# O-01–O-14 从设计要求到嘉立创原理图

在 Reda 开发版选中「原理图」工序。准备好真实器件设计和独立的引脚意图后，点击「原生绘图」会打开嘉立创临时窗口并从新工程开始绘制。也可以让主代理依次派工，选择后台绘图或可见画布。新工程导入的是一张空 PCB，仍需后续布局、布线及实物测试。

## 工序分工

| 默认界面编号 | 工序工具 | 输入、产物和返回条件 |
| --- | --- | --- |
| P2 参考与对标 | `find_device` | 用立创 C 号或公开关键词查询本机 EDA 器件库。只传检索词。返回原生能力缺口、实际型号、符号外框、引脚及封装信息。 |
| P3 架构选型 | `record_intent` | 按架构与手册独立编写物理引脚意图。写入 `engineering-intent.json`。没有该文件时可使用旧项目的 `intent.json`，不得直接用导出结果反推答案。 |
| P4 电源树 | `prepare_design` | 生成 `design.json`，选择候选，展开模块，给出页面规划。原理图工序也可据反馈修改这个输入。 |
| P5 原理图 | `draw_native`、`check_netlist` | `mode=source` 走后台，`mode=canvas` 打开真实画布。成功后调用检查器登记版本。工程视图的「跟随绘图」可以跟随当前项目的阶段和画布截图。 |
| P6 器件封装 | `audit_native`、`check_review` | 对照原理图、ENET、物料和焊盘。工程内的 `parts.csv` 需单独签认，签认同时绑定 BOM 文件哈希与工程版本。 |
| P7 至 P9 | 工程视图与已有 PCB 工具 | 选择输出的 PCB，继续在候选副本上做布局与走线。原理图通过只表明规定的连接和器件检查通过。 |

工序按内部键授权，自定义工序改变显示编号时按工序名称操作。旧的 `generate_schematic` 仍可生成逻辑草案，标注为 `logical_draft`，不能凭一份已签物料表直接进入布局。已有工程和原生绘图的输入文件各自保留。

## O-01–O-14 的执行路径

- O-01 在 `pipeline/stages.py` 区分草案、工程图和签认版本。O-02 至 O-05 通过 `schematic/native.js` 和 `components` 检查本机接口、检索真实物料、校验物理引脚和候选参数。
- O-06 至 O-09 在 `hardware_ir/expansion.py` 和 `schematic/layout.py` 展开层次模块，按连接强度和模块划分图页，用实际几何放置器件。读取放置后的坐标，优先尝试正交直连和折线，存在障碍时用同名网络引出。保留小数坐标。
- O-10 至 O-11 在 `schematic/native.py` 和 `ui/engineering/canvas.js` 管理原生会话。空白文档仍使用本地工程格式，符号、器件和导线由 EDA 创建。可见模式按图页和批次回传画面。完成后用户可以在原有工程视图切换图页和 PCB 并双向定位。
- O-12 至 O-13 在 `schematic/workflow.py` 和 `schematic/audit.py` 重新打开工程，导出网表，检查 DRC，导入空 PCB，并回读实体焊盘。图面碰撞、结构或接线差异最多尝试两版，第二版扩大间距、减小图页容量并使用网络标签。第二次尝试只在第一版用时不超过 180 秒时启动。该重试不会调用模型。原理错误仍需工序代理修正后再生成。模型的费用和次数受原有运行预算约束。
- O-14 在 `tests/eda/test_g_design.py` 做离线回归，在 `scripts/check-native.py` 做真实 EDA 集成检查。仅运行实机脚本时才会启动 EDA。

## 输入与证据

[分压器设计](../../examples/native-divider/design.json)和[独立连接意图](../../examples/native-divider/intent.json)是一组完整输入。工具的 `data` 参数是 JSON 字符串。器件 `pins` 使用物理引脚编号到功能名的映射，`nets` 使用相同编号对应网络名，空字符串表示明确不连接。缺少引脚、引脚功能互换、悬空网络和未知模块均禁止出图。

`candidates` 可给物料对象或引用顶层 `offers`。每个候选应提供 `code`、`mpn`、`package`、`pins`、`source`。用 `limits` 给出同单位的闭区间，`ratings` 提供有出处的数值。可用 `min_stock` 和 `max_fen` 按已有库存和单价记录筛选。没有数据时相应约束无法通过。价格、库存和额定参数依赖上游录入，程序不会把库检索成功当成实时库存或手册合格证据。

`modules` 是带来源与许可的模块模板。实例用 `ports` 映射外部网络，用 `refs` 指定全局位号。内部网络按实例隔离。也可用单独的 `composition` 对象引用已经在 Reda 登记的模块，提供 `instances`、`connections`、`refs` 和 `offers`，后两者按「实例名.原位号」绑定。此路径先执行模块库的接口、供电、许可和验证记录检查。

每次成功生成产生独立的 `engineering/G-…` 文件夹，其中包括原生工程、图页、PCB、`report.json`、`physical-ir.json`、`actual.json` 和 `parts.csv`。`native-schematic.json` 登记当前版本及输入、工程文件的 SHA-256。重新生成需将当前版本摘要传入 `previous`。编辑设计或意图文件时使用各自的文件摘要。图纸改动需要重新导出验证。失败的尝试留在隔离目录，不供下游选板。

P6 保留原有人工签认，`reviews/P5.json` 中的 `reviewer`、`approved`、`artifact_sha256` 和 `native_revision` 分别对应复核人、同意标志、当前工程内 BOM 的哈希和 `audit_native` 返回的工程摘要。不要用测试签认替代真实审查。

## 回归

在仓库根目录运行以下命令。

```powershell
python -B -X utf8 -m unittest discover -s tests -p test_g_design.py
python -B -X utf8 scripts/check-native.py
python -B -X utf8 scripts/check-native.py --canvas
```

实机脚本在 `tmp` 创建测试项目，跳过前四道预研签认，按工具入口录入固定测试数据，不调用云模型。脚本还检查缺失签认和旧版本签认不能放行。工程示例只用于验证接口、文件、原理图和 PCB 网络映射。

## 使用边界

复杂多单元符号、异形焊盘和特殊引脚若不能逐项核实，会停在复核阶段。图面检查覆盖器件几何、引脚、线段和标签结构，仍需人工检查文字排版。缺少电源验证、实际工况、安规、实测或生产资料的工程不具备制造授权。工程副本同步不会修改既有已布线板。
