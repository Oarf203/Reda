# T-15 三维装配复核

## 离线入口

在公开仓库根目录运行，Python 标准库即可。全程不打开工程或模型文件，无网络请求。

```powershell
python -B -c "import json; from reda.pcb import assembly; p=assembly.example(); print(json.dumps(dict(input=p, result=assembly.evaluate(p)), indent=2))"
python -B -m unittest discover -s tests -p test_t_assembly.py -v
```

`assembly.example()` 返回可修改的合成输入。桌面调用 `assembly.evaluate(params)`，输出可直接序列化为 JSON。所有结果均为 `authorized=False`。输入中的状态、签认、覆盖率不能增加可信度。旧版 `reda.mechanical.v1` 可以直接筛查，缺高时仍按 1 mm 显示，并报告缺证。

| 字段 | 解释 |
|---|---|
| `status` | `INVALID` 输入无效，`BLOCKED` 检出风险，`UNVERIFIED` 缺证或预算不足，`SCREENED` 仅表示所给范围筛查未发现问题。均不签发装配通过 |
| `issues` | `code`、`ref`、可选 `other` 定位到器件和障碍物。`risk` 与 `unknown` 分列。包络冲突需复核实体 |
| `coverage` | `real / total` 只统计本次加载成功的 STEP 器件，另列 `real_refs` 和 `placeholders`。离线纯 JSON 路径恒为 0 个真实模型。障碍物单独建模，不计入分母 |
| `snapshot`、`input_sha256` | 板快照及全部输入的规范 JSON 摘要。保存输入和报告即可重放。变更型号、位置、版本、公差等必须重算 |
| `envelopes`、`cost` | 世界坐标名义及最坏包络，静态配对、排除、候选、实体复核和扫掠次数。实体模式另记读取次数及字节数 |

## 尺寸与输入约定

- 所有尺寸为 mm，板底 Z=0，板顶 Z=`thickness`。`outline` 是首尾相同的简单闭合 XY 折线。板框有效性由上游保证。板边复核保守地包含凹口。允许悬挑的接口需要人工判读。
- `parts[].origin` 为板坐标 XY。局部几何先减 `model.origin`，底面绕 Y 轴翻转 180°，随后绕板 Z 轴逆时针旋转 `rotation_deg`，最后平移至安装面。顶面 `side=top, mirror=false`，底面 `side=bottom, mirror=true`。无模型的局部原点为 [0,0,0]。
- `envelope` 为局部 [xmin,ymin,zmin,xmax,ymax,zmax]。旧 `box` 为板坐标 [左,下,右,上]，只做占位。`height_limits` 分顶底面，均从安装面向外量。器件和障碍物的 `tolerance` 为非负单侧余量，需含尺寸和位置误差。离线沿每轴保守扩张，实体距离按两件径向余量之和复核。恰好接触按零侵入处理，数值容差 1e-8 mm。
- `pins.first/second` 为局部两脚中心 XYZ。`expected_xy`、`expected_pitch` 和 `tolerance` 应独立取自 PCB 和封装图。`board_drawing` 给出独立板厚、`mounts` 列表 [x,y,直径] 和容差。安装孔按中心与直径一一匹配。预留孔、宏预览开孔均不能证明原板已实际钻孔。板体侵入含通孔引脚，需结合实孔复核。
- `connector=true` 时提供 `port`。局部 `plug` 为插合位置的插头包络，`travel` 为局部拔出向量，`opening` 为板坐标系允许的插合空间，`tolerance` 额外计入接口误差。沿全程连续求三个坐标轴重叠时间区间的交集，反向插入走同一路径。用 `obstacles` 的唯一位号、世界坐标六值 `box` 和公差描述螺钉、线束、壳壁等。未建模的障碍不会自动推断。
- 总计上限为 96 个器件及障碍、1024 个板框点、100 个孔、14 层 JSON。默认及最大 `pair_budget=5000` 包括静态与扫掠配对，`solid_budget=64`。超限报告缺证或拒绝输入，禁止以部分结果放行。

## 真实 STEP 和 FreeCAD 交换

1. 保留原有 `payload`、`accept`、锁定和快照协议。在数据接入层调用 `reda.integrations.freecad.assembly_payload(model, bindings, snapshot, **limits)`。首参为现有导出，`bindings` 按位号补充姿态、局部几何、约束和模型。可选关键字为 `height_limits`、`obstacles`、`board_drawing` 及两个预算。禁止改写坐标、焊盘框和锁定。当前板快照须来自调用方。
2. 在器件行填写完整 `mpn`、`footprint`、`step_version`。对应 `model` 包含 `format="STEP"`、`unit="mm"`、相同的 `mpn` 和 `footprint`、匹配的 `version`、局部三维 `origin` 及小写 64 位 `sha256`。模型字段不接受文件路径。材料身份、版本与摘要的来源仍需人工核实。
3. 由操作者选择可信本地目录，按 `<sha256>.step` 存放自包含毫米制模型。FreeCAD Python 环境须能导入本仓库的 `reda`。调用 `report, shapes = inspect_steps(params, directory)` 或运行 [RedaPCB.FCMacro](../../../scripts/RedaPCB.FCMacro) 打开扩展交换文件。单文件 16 MiB、合计 64 MiB。读取前检查摘要、交换格式和长度单位，临时副本仅包含已校验字节。拒绝缺失、摘要错误、空实体、无效实体及无法确认单位的文件。仅有已加载实体的疑似干涉对执行布尔求交和最短距离检查。失败保留包络告警。
4. 宏中蓝色为 STEP，其余为占位。扩展报告保存在板对象的 `RedaAssembly` 属性及控制台。报告对应导入时刻，移动后必须重新导出复核。同一文档再次运行仍只回传原协议的 XY 移动和禁布矩形，旋转或改变安装面被拒绝。固定件不可移动。

## 独立预期和限制

| 离线构造 | 预期 |
|---|---|
| 底面缺翻转、正确翻转后旋转 90° | `BOTTOM_MIRROR`，校正后 1 脚位于 [10,11] |
| 高 4 mm、限高 3 mm | `OVERHEIGHT` |
| 插头边缘 x=12、开孔左界 12.1 | `PORT_MISALIGNED` |
| 插头从 x=[12,14] 到 [24,26]，螺钉在 [18,19] | 仅中途触发 `INSERTION_BLOCKED` |
| J1 与 U1 间隙 0.15，各自余量 0.1 | `TOLERANCE_INTERFERENCE`，最坏间隙 −0.05 |
| 无 STEP 或占位件自行声明已验证 | `MODEL_MISSING`，示例真实覆盖 0/2 |

示例快照为 `demo-t15-r1`，预期静态配对 3 次，排除 2 对，扫掠 2 次，实体检查 0 次。测试还包括版本变更、缺证、预算和失败复核。适配器替身只检验调用和归类。可选 `NativeSmoke` 在有 FreeCAD 的 Python 中生成两个重叠方体并执行 STEP 往返，缺内核自动跳过。

本地 STEP 筛选只支持受限的 Part 21 子集，未实现通用 STEP 解析、来源认证、内核强制超时或隔离执行。只应导入可信离线模型。引脚与开孔使用提供的标注，未自动从任意实体识别特征。插拔为直线刚体包络，柔性线束变形、转动扫掠、任意壳体实体和完整公差链仍需专项复核。无 FreeCAD 环境仅验证离线行为。

## 本次离线运行记录

下文为最初的系统 Python 测试。随后使用 FreeCAD 自带 Python 完成了 [19 项装配测试及原生 STEP 碰撞复核](T-EXTERNAL.md)。方盒为内核测试件，不是实板模型。

Windows Python 3.14.2，未启动 GUI。定向运行 `test_t_assembly` 及 `test_pcb.PCB` 中的 `test_mechanical_and_stale`、`test_freecad_macro_exchange_without_gui`。共 21 项，20 项通过，1 项因 FreeCAD Part 不可用跳过，unittest 计时 3.180 秒。未运行全套。

初始输入由 `assembly.example()` 重建，完整输入 SHA-256 为 `2a46c70867b2d6cca2613f3c0f0bec3a6952508263ace02d702f6d1507bb98dd`。离线结果为 `BLOCKED`，`authorized=false`，`MODEL_MISSING` 两项、`TOLERANCE_INTERFERENCE` 一项、`INSERTION_BLOCKED` 一项。实际检查次数与上表预期一致。未取得原生 STEP 实测证据。
