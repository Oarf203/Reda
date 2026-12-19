# M-01–M-10 单相全桥逆变器

## 在工作台复现

在已初始化项目的「设计工具 → 设计流程 → 需求与验收规划」输入原始需求。

> 采用全桥拓扑 + 单极性SPWM + 数字PI闭环控制，通过优化开关损耗、导通损耗和辅助电源效率，实现48W输出时效率≥88%、负载调整率≤0.2%的逆变器。

H-01 和 H-02 会提取条件并保留原文，规划页给出 54.545 W 额定输入上限及 6.545 W 损耗上限。向下取整显示仅供阅读，比较使用原值。输入范围、输出有效值、频率、负载范围、调整率定义、谐波、隔离和 MCU 等仍需确认。

将流程步骤切换到「逆变器分析」，保留 `@demo` 并运行。切换工况查看末周期输出电压。若已安装 ngspice，可勾选交叉复算。沿用本机 REDA_NGSPICE 配置。输入文件中的指令不会作为程序执行，仿真只用固定模板和数字生成电路。

[样例配置](../examples/inverter48/demo.json)使用 22 和 24 V 直流母线、12 V 有效值、50 Hz、20 kHz 载波、300 ns 死区和 25%、50%、100% 阻性负载。所有器件、热参数和损耗输入都是合成值。V、A、W、Hz、摄氏度为基础单位，其余单位在字段名中标明。百分比用 88、0.2 这样的数值，负载率和调制深度使用 0 至 1 的比例。

## 分析自己的工程

把样例复制到项目下如 studies/inverter.json。逐项核实并替换参数后才能把 example 设为 false。在工作台填入项目相对路径。工具不自动更改需求、工程、BOM 或审批状态。

- **M-02** 用 inspect_hardware 获取 source 和 snapshot，填入配置。支持嘉立创文件夹工程清单或 ENET。没有命名引脚时可在 pin_roles 按位号添加映射，如 `{"Q1":{"1":"G","2":"D","3":"S"}}`。识别共母线、独立中点、独立栅极的双桥臂。Buck、Boost 使用电感和二极管 A/K 关系，反激依赖 P+、P-、S+、S- 绕组标记。同步变换器的能量方向需另行核实。
- **M-03–M-04** devices 需指定工况下的热态导通电阻、开关时间、门极电荷、驱动电平、耐压、电流和热阻。按两管导通、四管每载波均硬开关估算，extra_uj 为单管每周期附加损耗能量，避免和过渡损耗重复。aux_w 为辅助输出负载且不含门极充放电，magnetic_w 含绕组和磁芯损耗。series_ohm 是时域模型等效电阻，损耗表不重复累加。drivers、inductors 按输入参数筛选。没有报价或厂商数据时不联网补值。估算不含完整 SOA、非线性寄生和热耦合。
- **M-05–M-06** 对称计数，死区向上取整，每个基波周期用真有效值更新 PI。kp 单位为调制度/V，ki 单位为调制度/(V·s)。建议增益来自简化的一个采样周期延迟模型，采用母线上限计算，不能替代实机频率响应和阶跃验证。可选 `"pr":{"kp":0.01,"kr":2,"bandwidth_hz":2}` 仅计算预畸变准 PR 系数。
- **M-07** 理想开关和死区续流近似，LC 分段积分。输出有功功率由阻性模型计算。负载调整率定义为同母线下最大与最小稳态有效值之差除以额定有效值。低次 THD 取第 2–15 次，不能用于判断开关纹波。lc_tolerance_pct 指定 L、C 的共同容差百分数，检查最低母线轻、满载的四角。ngspice 重放最高母线满载最后一个周期的桥压，检查独立 LC 解算器偏差是否在额定电压的 0.05% 内，不含晶体管模型和数字控制器的联合求解。
- **M-08** 带 PCB 的工程可以增加 `"layout":{"min_width_mil":25,"max_gate_mil":250,"max_pair_mil":300,"sense_nets":["VS"],"sense_gap_mil":30}`。数值只演示字段，实际需按制造和电气条件设定。给出窄段、桥臂距离、栅极线长、同层采样走线间距的修改建议，需安装 requirements-pcb.txt。仍需验证覆铜、回流、安规、板温和原生 DRC。
- **M-09** 报告的 checks.firmware.code 是 C99 参考核心。PI 状态清零，reda_rms 输入周期电压有效值、母线和故障信号，reda_pwm 每载波返回两组导通窗口和总使能。低侧窗口跨周期，故障锁存。没有芯片寄存器、ADC 标定、硬件保护、上电时序及实机测试，禁止直接用作驱动固件。
- **M-10** 使用[空白记录模板](../examples/inverter48/measurements.template.json)，以报告 revision 绑定配置与控制代码。填入实测仪器、样机、日期、操作员、测量误差和完整工况。只有实际台架记录才填 kind 为 bench。输入功率需含辅助供电，记录输出有功功率、稳态真有效值、THD 及热点温度。按额定点核对效率，按每组母线核对调整率。负载点有功功率容差为目标点的 0.1%。使用功率读数最坏正负误差和两倍电压绝对误差复核边界。缺点、样例或误差跨限均不能判定通过。工具不会采集仪表或验证记录真实性。

## Python 与命令行

在仓库根目录执行。替换为已初始化的本地项目。导出时使用新文件名。

```python
from pathlib import Path
from reda.application import run

project = Path("projects/demo")
r = run(project, "inverter", {"file": "@demo", "simulate": True})
print(r["revision"], r["status"], r["checks"]["spice"])
code = r["checks"]["firmware"]["code"]
if code:
    with Path("inverter_reference.c").open("x", encoding="ascii") as out:
        out.write(code)
```

```bash
python -B -m reda.application --project projects/demo inverter --json '{"file":"@demo","simulate":true}'
python -B scripts/isolated_regression.py test_inverter
```

使用自有配置时，可在参数中增加 measurements，值为项目内实测 JSON 相对路径。核对每个子项的 status、scope 和原因。整机结论保留 UNVERIFIED，存在已知问题时为 FAIL，版本不符会阻断。模型结果不自动进入 H-06/H-07 制造签认。
