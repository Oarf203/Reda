# 通用离线输入与反例

[Reda 首页](../README.md) · [PCB 工程](../projects/README.md) · [逐文件说明](../docs/FILES.md#最小输入和检查反例)

这里保留可独立使用的教学与测试输入。查找指定板卡的约束、网表、物料和检查记录时，请进入对应工程。

| 通用输入 | 用途 | 核对入口 |
|---|---|---|
| [buck-boost-ports](buck-boost-ports/) | 电源模块、端口连接和评审输入 | [系统接口反例](../tests/analysis/test_q_system.py) |
| [native-divider](native-divider/) · [图页样本](schematic-v1.esch2) | 分压原理图、逐脚意图和独立原生数据流样本 | [工程服务](../tests/eda/test_g_design.py) · [图页检查](../tests/eda/test_schematic.py) |
| [inverter48](inverter48/) | 合成低压分析输入与测量空表 | [逆变器分析](../docs/INVERTER.md) |

## 按工程查找

- [BREATH-555-R3 离线输入](../projects/BREATH-555-R3/checks/offline/)与[首页三条命令](../README.md#先跑一个离线案例)配套，预期退出码依次为 0、0、1。
- [MP4-FM-AJ 约束和复核](../projects/MP4-FM-AJ/README.md)使用 [R1 工程](../projects/MP4-FM-R1/README.md)提供的同步空板。
- [INV48-CN 初版需求](../projects/INV48-CN/history/initial-spec/README.md)和[后续预研版](../projects/INV48-CN/README.md)都保存在逆变器工程内。
