# 离线输入与反例

[返回首页](../README.md) · [完整工程](../projects/README.md) · [逐文件说明](../docs/FILES.md#文档与样例)

这里的文件用于单独运行某个检查或重现一种边界条件。需要原生工程和同版制造附件时，请从[项目目录](../projects/README.md)选择具体版次。

| 输入 | 用途 | 核对入口 |
|---|---|---|
| [breath555](breath555/) | 104 脚网表、意图、拓扑和两份 DRC 报告 | [首页三条离线命令](../README.md#先跑一个离线案例)，退出码依次为 0、0、1 |
| [buck-boost-ports](buck-boost-ports/) | 电源模块、端口连接和评审输入 | [系统接口反例](../tests/analysis/test_q_system.py) |
| [native-divider](native-divider/) · [图页样本](schematic-v1.esch2) | 分压原理图生成输入、逐脚意图和独立原生数据流样本 | [工程服务](../tests/eda/test_g_design.py) · [图页检查](../tests/eda/test_schematic.py) |
| [mp4-fm](mp4-fm/) | AJ 四层候选约束，和 R1 的同步空板配对 | [候选生成与复核](../docs/versions/AJ-AUTOBOARD.md) |
| [inverter48](inverter48/) | 低压分析输入与测量空表 | [逆变器分析](../docs/INVERTER.md) |
| [inverter48-cn](inverter48-cn/README.md) | 隔离升压项目的需求、判据、设计依据与测试矩阵 | [INV48-CN 预研快照](../projects/INV48-CN/README.md) |

逆变器的两个 JSON 需求与验收文件在示例和预研工程中各自保存，以便独立复现。请保留各自目录结构。输入样本和离线通过记录均不提供投板或上电授权。
