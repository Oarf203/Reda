# 电路拓扑

在工程索引中选定一块 PCB。留空查看识别出的支路，输入 `D3`、`U2.3` 或 `RAMP` 查看引脚、同网器件和支路判断。展开判断可核对每个网络的引脚。工序代理通过 `board_query` 读取同一份结果，多板时用 `board_file` 指定板文件。

输入 `U1.2 -> GND` 查询两端是否同网，或能否沿两端电阻找到最短路径。箭头只表示查询顺序。已识别的电源和地只能作为端点，避免把共地的不同信号串起来。路径不穿越电容、半导体或芯片内部。未找到路径时不能断言断路。

## 离线分析

```powershell
python -m reda.engine check topology --netlist projects/BREATH-555-R3/checks/offline/pins.enet.json --query "U1.2 -> GND"
python -m reda.engine check topology --netlist projects/BREATH-555-R3/checks/offline/pins.enet.json --query D3
```

省略 `--query` 返回整板概览。退出码 `0` 表示已完成查询，`2` 表示输入或路径无法确认。示例网表仅有位号和连线，缺少型号的芯片不会被认定为 555。完整 ENET 可提供 `Manufacturer Part`、`FootprintName` 和引脚名称。

## 判断范围

- 同一逻辑引脚的多个焊盘按网名去重，网络冲突时停止该板的拓扑推断。空网络不参与连通分析。每块板独立分析。
- 按 R、C 位号识别两端无源器件。供电与地之间的电容标为旁路或储能候选。电源名支持 BAT、USB、VBAT、VCC、3V3 等常见写法，自定义名称可能漏判。
- 识别部分 555 自激接法、TP4056 的 PROG 接地电阻、TLV9002 跟随器、LED 串联和运放反馈。555 规则要求 RESET 直接接供电。LED 极性优先采用 ENET 的 A/K 等标记，缺少标记时仅对已支持的 KT-0805 系列采用 1 阳极、2 阴极的约定。
- BREATH-555 原版的 D3 由 555 输出经电阻驱动，预期亮灭切换。R3 的定时节点经过缓冲和电阻网络进入另一运放，D3 位于反馈支路，符合渐变驱动结构。缺少必要连接或极性依据时只展示能确认的局部关系。

## 参数计算与供电检查

需要从厂商 PDF 增加规则时，参见[本地手册提取与复核](datasheet.md)。复核后可以把 `manuals` 列表放入现有拓扑配置，供命令行和工程索引共用。

分压网络支持无分支串联臂和来自已识别运放的驱动。输出给出空载分压比，已知电源范围时还给出输出电压、电流和总功耗。上下拉、RC 高低通按连接关系给出候选。RC 截止频率采用理想源与空载模型。555 周期按典型阈值计算，定时电阻串接点有额外引脚时暂停估算。

读入器件 `Value`，支持 `4k7`、`10kΩ`、`100nF`、`10µF` 等。`inputs_si` 中电阻单位为 Ω，电容单位为 F。缺值或无法解析时给出 `pending`。配置仅可补缺，已有值冲突时拒绝计算。

在 PCB 文件旁放置同名配置，例如 `PCB1.epcb2` 对应 `PCB1.topology.json`。导入工程时一起复制，新增或修改配置会使原工程快照失效。现有工程可直接在已导入的 PCB 副本旁配置。以下示例中的 `DEMO-01` 是虚构料号。

```json
{
  "source": "示例板设计输入 v1",
  "rails_v": {"BAT": [3.0, 4.2]},
  "values": {"C1": "10uF"},
  "datasheets": {
    "DEMO-01": {"positive":"8", "negative":"4", "supply_v":[2,5], "source":"示例手册 §1"}
  }
}
```

`rails_v` 按本板实际网络名给出对参考地的电压上下限。常见地网默认 0 V，其他电压不从网名猜测。按正端最小值减负端最大值、正端最大值减负端最小值核对整个区间。自定义规则按完整型号匹配，必须注明出处，不能覆盖内置规则。内置规则来自 TI 手册 SLFS043K §4、§5.3 和 SBOS833R §6、§7.3，限已支持的八脚 TLC555 和 TLV9002 型号。当前检查供电脚和推荐电压，未覆盖所有引脚限制、温度、绝对最大额定值或芯片工作状态。

```powershell
python -m reda.engine check topology --netlist projects/BREATH-555-R3/checks/actual.json --profile projects/BREATH-555-R3/checks/offline/r3.topology.json --strict
```

上例需本地有 R3 导出的网表。配置取自 R3 设计说明。预期 U2 的 TLC555QDRG4 低于推荐供电下限，严格检查返回 `1`。按理想阈值算出的周期不能证明该器件会正常振荡。

默认 `status` 表示查询状态，供电结果看 `constraints` 和 `constraint_status`。`--strict` 使退出码跟随供电检查，`0` 为所查规则符合，`1` 为存在异常，`2` 为未核实或无适用规则。指定查询时仅检查相关芯片，整板审核请省略 `--query`。实际波形、亮度、铜箔连通性和整板安全仍需另行验证。
