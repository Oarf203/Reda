# T-08、T-09 原生原理图

[外部验收](T-EXTERNAL.md)已补测真实重开和 PCB 同步。非锁定符号在检测间距前对齐 10 单位网格，保持锁定坐标和原生引脚偏移。四端同页分压器采用居中主干，落盘读回两个分支点。INV48-CN 的四页候选在落盘复核发现自动网名遮挡，已验证七页回退，不代表盲评通过。

`prepare_design` 和 `draw_native` 共用语义分页。绘图仍走原生适配器、独立意图、关工程重开、ENET、DRC、空板导入和落盘审计。没有另设评测入口。原有工序键和制造放行条件不变。

## 可选输入

在 `design.json` 顶层增加 `schematic`。下例可用于 `examples/native-divider`。位号和网络名采用展开后的全局名称。

```json
{
  "schematic": {
    "symbols": {
      "R1": {"role":"input","locked":true,"x":150,"y":980},
      "R2": {"role":"feedback","anchor":"R1"}
    },
    "nets": {
      "MID": {"kind":"feedback","scope":"project"},
      "GND": {"kind":"ground","domain":"GND"}
    }
  }
}
```

- 角色可选 `input/core/output/feedback/decoupling/control`。锁定坐标使用原生编辑器单位，保持小数。未锁定坐标作为原稿位置优先尝试。关联器件必须同组且有共同网络。锁定冲突会停止。
- 网络类别可选 `signal/feedback/control/power/ground/bus/differential`。作用域支持 `auto/page/project`。可用 `drivers` 指明输出物理脚列表。方向未知时标为 `unknown`。域名只作说明，隔离域必须在设计和独立意图中使用不同的实际网名，例如 `ISO_GND` 和 `AGND`。不会生成能合并不同域的全局地符号。
- 未指定时根据模块、功能脚、网名和位号启发式分类。主通路按驱动顺序排列，优先让反馈在主器件下方、去耦在上方。邻位交换比较主通路逆序和局部网跨度。布线使用放置后读回的实际引脚，优先短正交路径，候选代价为长度加每折点 40 个编辑器单位。近距多端网尝试分段主干，分支共用显式顶点。远端、跨页、电源和地保留实际网名标签。画布模式关闭后用独立后台会话补标签和未接标记。
- 总线位序和差分极性使用原网名，以自然顺序处理和列出，不自动展开、重命名、调换引脚或镜像符号。未建立安全翻转和电源符号库证据，当前使用原方向与可见网络标签。跨页方向和页码在报告中显示，画面上使用同名标签。

## 证据与失败处理

绘图前对照独立的 `engineering-intent.json` 或旧版 `intent.json`，冻结哈希、网络逐脚集合和显式空字符串未接脚。预检和重开后的落盘检查分别建立线段邻接图。后者从 `.esch2` 内嵌符号重新定位物理脚，核对页 UUID、层级、跨页开关、锁定坐标、未接标记、标签和各个连通分量。拒绝漏脚、错误网名、无标签的分离分量、未分段交点、异网接触、重叠线、穿件和估算的标签遮挡。重开 ENET 另核对精确网名、脚号、功能、物料和空脚。重新审计要求落盘复算结果与报告一致。缺少新证据的旧报告不能直接通过这项审计，原文件保留。

`report.json` 的 `planned` 和 `drawing.readback` 分别列出规划和磁盘读回指标。`drawing` 还包含 `frozen`、`ports`、`support`、`backward`、`moved`、`page_jumps` 及 `blind_review`。人工盲评仍为 `PENDING`。可用同一独立意图筛除错网版本，再隐藏版本标识对比主通路、反馈回路、去耦归属、文字及跨页查找。不能以标签减少替代盲评。

规划上限为 8192 个引脚、32 页，每页 768 脚、2048 段、2048 个可见标签。每个局部树最多 8 脚。沿用原有两次候选预算，首次每页最多 20 件，重试最多 12 件并扩大间距、回退到短线标签。标签估算按左下对齐、字宽 6、高 9，不能覆盖所有编辑器字体、位号与型号的真实字形。坐标锁定只约束本次生成，不修改编辑器锁属性。

## 离线回归

在公开仓库根目录执行以下定向测试，不调用 EDA 或联网。

```powershell
python -B -X utf8 -m unittest discover -s tests -p test_t_schematic.py
python -B -X utf8 -m unittest discover -s tests -p test_g_design.py
python -B -X utf8 -m unittest discover -s tests -p "test_schematic*.py"
```

固定样本取自 `projects/INV48-CN/engineering/G-e166b84aefe64698` 的库几何和旧图，独立参考为项目根的 `engineering-intent.json`。测试涵盖 75 件、255 个物理脚的两种规划及旧图标签拥挤反例。还在临时目录重读合成图页并注入断线，模拟画布关闭、补标签、重开以及错误 ENET 拦截。离线结果不代表新图在真实编辑器中已通过重开、DRC 或 PCB 同步。
