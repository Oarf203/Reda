# T 系列外部验收｜2026-12-20

**结论：已完成本机具备条件的原生软件复验。两块样板均未通过制造验收。** 本轮不改原工程，不投板、不上电、不并网。详见[脱敏回执摘要](../../proofs/T-external.json)和[复跑脚本](../../../scripts/acceptance/t_external.py)。摘要用于定位和复查，不能导入充当签认。

> **复核旧版**　回执中 `source_sha256` 记录的 10 个文件均与 [v0.2.0 源码](https://github.com/Oarf203/Reda/tree/v0.2.0) 逐字节一致。[原验收脚本](https://github.com/Oarf203/Reda/blob/v0.2.0/scripts/t_external.py)和[原铺铜脚本](https://github.com/Oarf203/Reda/blob/v0.2.0/scripts/t_repour.js)按当时的路径查找。主线现用[验收脚本](../../../scripts/acceptance/t_external.py)和[铺铜脚本](../../../scripts/acceptance/t_repour.js)，见[迁移表](../AM-paths.csv)。

基线为公开版 `4606bc8` 加未发布的 T 系列工作区。Windows，系统 Python 3.14.2，嘉立创 EDA 专业版 4.1.128，FreeCAD 26.3.0 / Python 3.13.18 / OCCT 8.0.2，ngspice 47。本轮使用公开样例、本机原生工具及临时工程，未取得板厂审单、供应商报价或新增实测。料库调用可能查询厂商服务，不代表全程断网。

## 软件验证

| 项目 | 实际结果 |
|---|---|
| Python 回归 | 加入四端分支回归后，全量复跑 620 项，系统 Python 下 615 通过、5 跳过、0 失败。跳过的四项 LCEDA 测试在原生环境单独串行通过，FreeCAD 内核测试用其配套 Python 通过。原理图相关 40 项通过；T 系列 103 项，系统 Python 102 通过、1 项由 FreeCAD 补测。各组有重叠，不累加。 |
| 画布及工作台 | 真实 R3 副本打开、选中、跨图定位 C1、刷新及 3D 预览接口通过。WebView2 与编辑器联动，读取真实像素，注入空帧后重试、回到离线视图通过。3D 窗口可打开不等于模型已认证。 |
| 工程副本 | R1 移动、格式校验、恢复；临时替换 R3 电阻并重排原理图，核对原生导出与两次恢复。原工程内容摘要不变。联合检查仍报告原有 ERC 警告。 |
| FreeCAD | 装配套件 19/19。真实 Part 内核导出并重新导入 STEP，放入两个重叠的 4 mm 测试方体，检出 `SOLID_COLLISION`，未授权放行。仓库无对应实板的器件与外壳 STEP。 |
| ngspice | TLC555 固定模板 10 周期，周期 0.72887131 ms，与公式相差约 1.11%；逆变器 `@demo` 末周期 LC 有效值 11.9996 V，Python 为 11.99968673 V，差 0.000723%，低于模板阈值 0.05%。前者不是 R3 实际定时网络，后者不是 INV48-CN 整机实测。 |
| 静态检查 | 架构 184 模块、823 依赖边；UI 状态隔离、适配器异步函数体语法及 Git 差异空白检查通过。 |

摘要的 `source_sha256` 对应本次提交的源码。原生验收后，`reda/pcb/copper.py` 仅删去文件末尾一个多余的换行符；`source_formatting` 保留验收时的原始摘要。两版 Python 语法树及节点位置一致。格式调整后仅复跑离线检查，未重跑原生验收。

首次独立 PCB DRC 在工程握手时超时，不计为检查通过。现只对只读工程查询超时做有界等待（32 秒），不重试 DRC 操作、忽略身份错误或变更原生检查结果。四项原生测试复跑耗时 104.65 秒。原画布回归脚本的开关会被隔离脚本重置，现改为显式传入 `--native-canvas`，默认离线运行不启用。

## T-08 / T-09：从原理图到空 PCB

- 双页分压器：真实库 C269742，4 件、3 网、8 脚、8 焊盘。关闭、重开、原生 DRC、独立 ENET 和空板同步均通过，旧签认未获放行。
- 同页四端分压器：保持同一份 8 脚意图，把双页分压器的两个实例排在一页。第一次落盘时 MID 自动网名遮挡器件，候选被拒。增加等长路径的居中主干方案后原生复跑 46.2 秒：4 个锁定位置未变，MID 形成一个连通分量、两个分支点，重开后零交叉，原生 DRC、逐脚网表和 PCB 同步均通过。
- INV48-CN：首次原生运行发现 R19、C7 等未对齐网格。修正自动布局和走线拐点，保留锁定位置和原生引脚偏移，不过滤编辑器警告。再跑时四页图的 RTN 标签在落盘后相互遮挡，候选被拒；按既有预算改用七页短线标签，重开及 PCB 同步通过，含第一次候选共耗时 207.5 秒。
- 四端主干调整后，最终版再次独立重绘（249.42 秒），仍按规则拦截四页版并通过七页版。75 件、53 网、255 脚（32 个显式未接）、285 个焊盘，网表与独立的 [engineering-intent.json](../../../projects/INV48-CN/engineering-intent.json) 一致。读回 223 个可见标签，未证明比旧版容易阅读。**这是重新生成的空板同步结果，下面的 R10 已布线 PCB 是另一份输入，不能互相借用 DRC 或签认。**

## T-10 / T-13 / T-14 / T-16：实板文件复验

分别以 [R3 独立意图](../../../projects/BREATH-555-R3/checks/offline/intent.json) 和 INV48-CN 独立意图核对导出网表。DRC 绑定报告摘要、工程快照、PCB 文件摘要及文档 ID。重铺只在新建的 R3 副本执行，核实后关闭，再新开副本做只读联合检查。原始回执在新版本被拒绝；重铺前后器件位置、焊盘映射、网络、走线与过孔等比较一致。

| 输入 | 逐脚差异 | 原生 ERC / PCB DRC | 本地 DFM（双层、1 oz 假设） | 铜几何 |
|---|---:|---|---|---|
| BREATH-555-R3 原版 | 0 / 104 | 7 条警告 / 0 违规 | 4 处失败、97 条提示 | 107 焊盘、17 孔、2 层填充；缺证 |
| R3 重铺后 | 0 / 104 | 7 条警告 / 0 违规 | 同上 | 填充已重读；未证回流与成品孔 |
| INV48-CN R10 route-06 | 0 / 255 | 0 / 0 | 已建模项目无违规 | 285 焊盘、176 孔（含 83 个过孔），无实际填充，5 项冲突 |

两个板级命令均按设计返回非零：R3 含重铺 67.49 秒，route-06 为 27.60 秒。它们完成了检查，**没有通过全部条件**。本地工艺预检采用仓库 2026-12-17 的能力表，不是板厂签字或订单参数。

### R3：需先解决的两项设计问题

1. [原生 BOM](../../../projects/BREATH-555-R3/fab/R3-bom.tsv) 的 U2 为 TLC555QDRG4。按仓库 TI SLFS043K §5.3 的 Q 级规则，推荐 5–15 V；网表 U2.8 接 BAT，U2.1 接 GND，设计范围 3.0–4.2 V。严格拓扑检查退出 1。不能用系列最低电压、仿真波形或历史草表证明可用。下一步核对满足全部供电、温度与封装要求的完整订货号，再复验。
2. J1.17 的四处铜环最小约 0.0998 mm，低于本地表 0.18 mm 的通孔环宽门槛。应按实际金属化槽、铜厚和板厂能力复核；这不是厂商已拒单。另有 6 条网格警告和 1 条库属性警告，涉及 C2、C3、C5、C7 等。

修正了 J1 封装中两个非金属化孔的漏读。与 [Gerber 包](../../../projects/BREATH-555-R3/fab/R3-gerber.zip) 的钻孔文件对照，两个设计孔径约 0.8 mm，中心分别为 (11.308, 25.654)、(2.40802, 25.654) mm。实际成品孔公差仍未知。重铺读回 GND 两层面积约 2,763,308 和 3,630,384 mil²；面积不证明电气连通。

### INV48-CN：DRC 与局部几何结论不同

扣除钻孔后，AL、DPA 和 KILL 上四个短线图元不剩铜，V33 上一段走线分成两块。五处均与同名过孔相交，详见摘要中 `trace:15/111/256/263/643` 的层、坐标与关联孔。**这不等于五处实物断路**。需核对环形铜与相邻线段的连续性，缺少参考域、回流或工艺证据不能自动放行。

## 复跑

在公开仓库根目录的独立 PowerShell 中运行。原生测试会打开临时会话，勿并行或在运行中手动切换其文档。按需执行；板级脚本输出证据目录，保留副本供核对。

```powershell
python -B scripts/isolated_regression.py
$env:PYTHONPATH = "$pwd\tests;$pwd"
$env:REDA_EDA_SMOKE = '1'
$env:REDA_CANVAS_SMOKE = '1'
python -B -m unittest -v test_hardware_ir.Hardware.test_lceda_copy test_pcb.PCB.test_real_drc test_design.Design.test_native_joint test_canvas.NativeCanvas.test_native
python -B scripts/check-native.py
python -B -m scripts.acceptance.t_external junction
python -B -m scripts.acceptance.t_external redraw
python -B -m scripts.acceptance.t_external r3
python -B -m scripts.acceptance.t_external route-06
python -B -m reda.engine check topology --netlist projects/BREATH-555-R3/checks/actual.json --profile projects/BREATH-555-R3/checks/offline/r3.topology.json --strict
```

工作台使用本地编译的调试程序，模型服务为本地测试服务，只有画布切换至真实编辑器：

```powershell
$env:REDA_PYTHON = (Get-Command python).Source
$env:REDA_CANVAS_DESKTOP = '1'
node tests/desktop/test-workbench.mjs shell/target/debug/reda-shell.exe
```

FreeCAD Windows 发行版需自带匹配的 Python。另开终端并将 `FREECAD_HOME` 指向安装根目录：

```powershell
$fc = $env:FREECAD_HOME
$env:Path = "$fc\bin;$env:Path"
$env:PYTHONPATH = "$fc\bin;$fc\lib;$pwd\tests;$pwd"
& "$fc\bin\python.exe" -B -m unittest -v test_t_assembly
```

## 未取得的证据

仅按已有资料判定。真实有效报价、逐料手册及封装签认、板厂与装配厂同版工艺确认、实板 STEP 和外壳、首件记录、校准及原始波形、独立读图盲评尚缺。R3 旧记录明确未测；INV48-CN 两份实测矩阵共 45 行均未验证。未完成跨工程族盲测与同覆盖总成本对照，不报告节约比例，也不据此授权任何制造操作。
