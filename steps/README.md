# 工序模板与显示顺序

[返回首页](../README.md) · [工作台操作](../docs/guides/WORKBENCH.md) · [模板定义](../reda/pipeline/templates.py) · [工序编号实现](../reda/pipeline/catalog.py)

界面的 **P0 是项目主代理**。下表按新建项目的默认界面顺序排列。最早的需求模板沿用了存储键 `P0`，新增的调研模板使用 `P1` 并排在需求前。插入、移动或停用工序后，界面编号会变化，文件名和已有回执里的键保持不变。

| 默认界面 | 模板文件 | 主要输入或交接材料 |
|---|---|---|
| P1 调研 | [P1.json](P1.json) | `refs/refs.md`，交给需求工序 |
| P2 需求 | [P0.json](P0.json) | `spec.md` 与调研报告联合核对 |
| P3 架构 | [P2.json](P2.json) | `arch.md` |
| P4 电源 | [P3.json](P3.json) | `power.md` |
| P5 网表 | [P4.json](P4.json) | `schematic.net` 与 `intent.json` 逐脚比对 |
| P6 选料 | [P5.json](P5.json) | `parts.csv` |
| P7 布局 | [P6.json](P6.json) | `placement.json` |
| P8 布线 | [P7.json](P7.json) | `routing.md` |
| P9 设计规则 | [P8.json](P8.json) | `pcb-drc.json` |
| P10 可制造性 | [P9.json](P9.json) | `dfm.md` |
| P11 制造文件 | [P10.json](P10.json) | `fab-manifest.json` |
| P12 首件 | [P11.json](P11.json) | `first-article.md` |
| P13 复盘 | [P12.json](P12.json) | `review.md` |

每个模板的 `requires` 声明依赖，`rule` 声明检查方式。需要签认的工序还要核对项目内的 `reviews/`。示例命令中的 `P4-netlist` 和 `P8-drc` 使用稳定键，见[离线正反例](../README.md#先跑一个离线案例)。

修改模板后可运行 `python -B scripts/isolated_regression.py test_stages test_stage_identity test_pipeline`。课程与工序的对应关系见[硬件学堂](../docs/versions/AL-LEARNING.md)。
