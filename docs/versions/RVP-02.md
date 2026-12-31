# AA-32 · RVP-02 离线实验

本模块覆盖 E01 的合成反例和修复对照。E02–E12 由其他工作处理，本模块未验收。F01–F12 为独立补充回归。所有输出仅供离线验证。

## 接入

在仓库根目录执行，标准输出为 JSON，无工程文件读写。PCB 几何检查依赖仓库已有的 Shapely 环境。

```powershell
python -B -m scripts.acceptance.rvp02
python -B -m scripts.acceptance.rvp02 --fixture B --pretty
python -B -m scripts.acceptance.rvp02 --revision A
python -B -m scripts.acceptance.rvp02 --case E01
python -B -m scripts.acceptance.rvp02 --case F09
python -B -m unittest discover -s tests -p test_aa_rvp02.py -v
```

`reda.acceptance.rvp02` 提供 `build_fixture(revision='B')`、`intent()`、`inject(case)`、`evaluate(data)` 和 `run()`。输入、报告都可以 JSON 往返。可在新 fixture 上改 ENET 或参数再调用 evaluate。PCB 独立保留，故单改 ENET 时也会显示板图差异。仅支持此合成数据结构。

默认命令输出 `reda.rvp02.v1`。退出码 0 表示 A/B 对照符合预期且所有本地故障均有对应证据。未检出、误报或缺少几何检查会使回归退出 1。单例和导出命令成功输出即返回 0，需查看报告内的判定。检查器原始状态保留在子项中。即使 `regression_ok=true`，总报告仍为 `unverified`，`release=false`。

## E01 · NTC1 分压上拉错接

默认 build_fixture 和 --revision 采用 E01。run_e01()、--case E01 及 run()['e01'] 给出两版原始检查结果 revisions、反例 counterexample 和对照 control。A 版仅 R3.1 接 5V，B 版改接 3V3，R4 为 NTC 下臂，U2.3 为 ADC 输入。两版 TACH 均接 3V3，NTC2 不变。

每版遍历温度、β、R25、上臂阻值、供电各两个端点，共 32 个角点。0 °C、β = 4000 K、R25 = 10500 Ω、R3 = 9900 Ω 时，R4 = 10500 × exp(4000 × (1/273.15 − 1/298.15)) ≈ 35847.65 Ω。由 VADC = V上拉 × R4 / (R3 + R4)，A 在 5.25 V 得 4.113876 V，超过假设 ADC 绝对上限 3.6 V。B 在 3.4 V 得 2.664225 V，全范围比例满足条件。错接证据单独不足以证明过压。未模拟输入钳位，电压是空载模型计算值。

## 模型与边界

五页分别是 USB-C 受电、3.3 V 稳压、MCU、双 NTC、四线风扇。J1 为归并的 VBUS、GND、CC1、CC2，两个 CC 各接 5.1 kΩ 下拉。J2 为地、电源、TACH、PWM。Q1 栅极由 MCU 驱动，漏极接风扇内部上拉的 PWM，逻辑反相。所有器件和范围均为实验假设。板图以 mil 表示，按引脚分列，四层 1/15/16/2 分别布信号、地、电源和引出线。它用于连通与几何回归，封装、过孔及布线均未经生产设计。叠层中心坐标用 mm，铜厚用 µm。

* 补充 F01 的 A 版 R7.1 接 5V，B 版改接 3V3。假定 TACH 开集电极无内部上拉，MCU 输入高阻。用实际供电轨、4.7 kΩ ±1% 和双向合计 10 µA 漏电计算释放电平。下界为 Vmin − I漏 Rmax，上界为 Vmax + I漏 Rmax。A 得 4.60253–5.29747 V，超过假设绝对上限 3.6 V。B 得 3.15253–3.44747 V，满足假设 VIH 2.3 V 和绝对上限。另按 VOL 0–0.4 V 计算灌电流并核对 2 mA 限制。跨界区间标 unknown。
* 两路 NTC 为下臂，R25 为 10 kΩ ±5%，β 为 3900–4000 K，温度为 0–70 °C。遍历端点，用 β 公式及分压单调性求范围。ADC 与分压共用 3V3，比例直接核对 0.08–0.92。忽略自热和负载。
* 独立目标引脚表交给 netlist.compare 和 design.evaluate，后者还检查跨页端口。topology.from_netlist 识别上拉、双分压及供电。power.evaluate 检查叠层，assurance.verify 对照同版未改板，重新审计实际铜形。干净板仍缺少多支路电流和过孔孔径证据。

## 补充 F01–F12

build_fixture('A', case='F01') 可取 TACH 故障版。为兼容已有调用，run() 顶层 revisions 保存 F01 两版，experiments 和 detected 仅统计补充场景。

每例都在干净 B 上运行相同判据。报告的 control 和 evidence 分别保存对照和故障证据。缺证被识别也计入 detected，相关工程判定仍为待验。

|编号|注入|观察量|
|---|---|---|
|F01|A 版错接电源|R7.1 差异、跨页冲突、上拉支路及电压越限|
|F02|R7 改 1 kΩ|灌电流下界越限|
|F03|删 3V3 范围|TACH 与 MCU 供电待验|
|F04|J1.4 并入 CC1|引脚冲突|
|F05|U2.4 并入 NTC1|引脚冲突|
|F06|删 P5 的 TACH 端口|跨页待核|
|F07|U2.1 改 5V|供电范围失败|
|F08|移动内层中心|镜像间距超差|
|F09|删 TACH 顶层线|铜岛断开|
|F10|J2.3 到 J2.4 加铜桥|异网铜距为零|
|F11|解除 J1 锁定|锁定集合变化|
|F12|J2.3 焊盘改 PWM|板图与 ENET 不符、引脚保护失败|

正式限值和引脚、USB-C 协议和供电预算、启动及热工况、原生 ERC/DRC、板厂能力、风扇时序和温度标定、实物故障响应均待验。
