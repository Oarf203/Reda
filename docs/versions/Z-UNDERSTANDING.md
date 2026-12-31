# Z 系列工程理解与验收

工程理解用于从本机同版资料提取对象、定位差异和安排复核。先核对来源与坐标，再看引脚和网络，最后看功能推断。**整个报告始终为 `authorized=false`、`release=false`**。局部检查的 `pass` 只适用于该检查覆盖的输入，不能替代设计意图确认、ERC、原生 DRC、制造复查或实测。

下列 32 项按源码标注的范围和现有用例拆分。模块只标出一组编号时，组内按可单独复查的行为编排。编号用于[改动登记](../CHANGES.md#新增改动记录)，与报告内临时主张编号 `z1`、`z2` 等无关。

## 从哪里开始

- **桌面**　在 Windows 点击「工程理解」→「选择同版资料…」，按 Ctrl 多选。默认按原理图解读，照片请切换为「PCB 照片」。检索词留空时 PDF 走矢量解析，输入检索词时只选一份 PDF 作手册，可同时选设计文件。先选观察来源，再选图页或层，按位号、引脚或网络筛选。
- **命令行**　在仓库根目录运行以下 PowerShell 示例。变量均指向使用者已选的本地文件或目录，各行独立使用。首次可加 `--summary` 看诊断，查对象或差异时去掉该选项。

```powershell
python -B -m reda.understanding $board $netlist --summary
python -B -m reda.understanding $board $bom $placement $camZip
python -B -m reda.understanding $drawing --budget 0
python -B -m reda.understanding $image --ocr --region 20 10 200 100
python -B -m reda.understanding $image --mode pcb
python -B -m reda.understanding $image --sina $proposals
python -B -m reda.understanding $board --manual $pdf --query "pin assignment" --checks $table
```

[命令入口](../../reda/understanding/__main__.py)把 JSON 写到标准输出。退出码 0 表示完成诊断，可能仍为 `BLOCKED`。入口捕获的输入或依赖错误返回 2 和 `UNVERIFIED`。部分解析器会自行返回 `unknown`，也要检查 `issues`。摘要仅保留 `status / authorized / release / sources / snapshot / stats / issues`。

- **Python 接入**　[service.analyze](../../reda/understanding/service.py) 接收路径序列，其他参数均用关键字。以下函数对已选文件执行两次只读分析，演示如何保留同一调用方的会话。命令行和桌面入口另有宿主权限检查。

```python
from reda.understanding import service
from reda.understanding.governance import Session

def review_twice(paths):
    files = list(paths)
    session = Session()
    first = service.analyze(files, budget=0, session=session)
    second = service.analyze(files, budget=6, session=session)
    return first["snapshot"], second["stats"], second["comparisons"]
```

`service.analyze(paths, *, manual=None, query='', region=None, mode='schematic', ocr=False, budget=6, session=None, visual=None, sina=None, checks=None)` 中 `manual`、`sina`、`checks` 接收文件路径，`visual` 接收复排函数。桌面选项只覆盖模式、OCR 和检索词。

## 怎样读报告

1. 在 `sources` 查 `id / kind / name / sha256 / bytes`。一次 1–16 项，含手册、核对表和离线候选包，合计最多 192 MiB。普通文件清点上限为 100 MiB，各读取器另有限额。重复摘要被拒绝，分析前后清单变化会使本轮作废。`snapshot` 指纹绑定来源清单，不单独标识选区、预算或检索词，复查时要另记参数。
2. 找 `primary` 中的来源 ID。原生资料和 ENET 排在矢量、栅格及离线候选之前。组内依次优先有走线、有引脚、有器件的资料，同条件沿用输入顺序。顶层 `parts / pins / tracks / vias / segments` 来自主资料。`.enet` 或 `.enet.json` 按 `components` 和 `pinInfoMap` 转为器件与引脚。没有主设计但有制造资料时，顶层可取其 BOM。手册和机械清单不参与主设计排序。
3. 按 ID 查 `observations`，每份副设计只与主设计比较，见 `comparisons`。制造对照和手册另看 `manufacturing` 与 `manual`。图像有线段并重建时，原始引脚在 `pin_candidates`，重建结果在 `pins`。无绑定、无覆盖或未识别都不能解释为对象不存在。
4. 先看 `issues`、`claims` 和 `conflicts`，再看 `semantic` 和 `experiments`。`BLOCKED` 表示存在阻断，`REVIEW_ONLY` 也只供复核。`supported` 可能仅表示提取到了对象，须连同 `method` 和 `sources` 阅读。功能推断、图像候选和手册命中都需独立证据。

## 逐项使用与验证

下文模块默认位于 [reda/understanding](../../reda/understanding/)。单列的 `reda.pcb` 和 `reda.checks` 接口需另行调用。**已测**仅指本次运行的断言，反引号内的用例短名可直接作 `unittest -k` 过滤词。**待验**给出复查条件，不计为通过。

## 原生资料、物理几何与制造

[原生入口](../../reda/understanding/native.py) `native.read(path)` 的 `extracted / partial / unknown` 表示提取范围。PCB 用顶视 mm，X 向右、Y 向上、逆时针为正。原理图保留源坐标，用 `page` 和 `point` 定位，不能直接叠到板上 `x / y`。

### Z-01 嘉立创档案与独立文档

把 `.epro`、`.epro2` 或独立的 `.epru / .epcb / .esch / .epcb2 / .esch2` 交给 `native.read`。旧数组与新记录流分别解读，板存在时以 PCB 为器件来源，图页导线另存 `segments`。独立文件不借同名邻件补库，普通通孔以外的层跨度可能缺失。

**已测**　`epro_old_array`、`epro2_full_stream` 核对库中料号、底面焊盘锚点、线宽和坐标换算，零长段仍可追溯且有诊断。

### Z-02 目录工程与版本隔离

选择 `.eprj3` 清单文件。[native_io](../../reda/understanding/native_io.py) 限定目录范围，读取相关 `pcb / sch` 子树中的 `.epcb2 / .esch2 / .ecfg`。查 `dependencies` 和 `pages`，重新分析时还要考虑依赖增删。拒绝链接、多清单和无法唯一确定的板。

**已测**　`folder_dependencies` 中同文档删除后重建的线段取新值，无关目录未入清单。`folder_ambiguity` 中多板或冲突清单返回空对象及诊断。

### Z-03 KiCad 单板与单页

分别读取 `.kicad_pcb` 和 `.kicad_sch`。板坐标反转 Y，区分 `top / bottom / both / innerN`。单页从内嵌符号定义定位引脚，保留显式线、点和标签。未还原板上弧线和铜区，也不递归展开子图或隐式电源网。

**已测**　`pcb_both_sides`、`schematic_scopes` 检查通孔、内层、旋转后引脚、局部与全局标签。含未覆盖对象时核对 `partial` 和 `issues`。

### Z-04 封装坐标与底面变换

调用 [reda.pcb.coordinates.transform](../../reda/pcb/coordinates.py)，传含 `unit`（mil 或 mm）、`placement`（`x/y/angle/layerId`）、`points` 的字典。`coordinate_profile` 指定 `source`、`bottom_flip`（x 或 y）和 `polygon_frame`（pad 或 footprint）。底面先镜像再旋转平移，输出 mm。无配置时保留兼容行为并查 `limits`，不猜镜像轴。

**已测**　`mm_placement`、`legacy_is_preserved` 覆盖斜角与单位换算。贴片表用 `native_angle_deg`，底面翻转局部 Y 时装配 `pose.rotation_deg` 会另加 180° 并取模。

### Z-05 焊盘几何与装配位姿

用 `reda.pcb.geometry.extract(path, ir, coordinate_profile=...)` 建板，按 `pad_id` 查实际焊盘。`ibom.physical` 输出 mm，内部几何和 DFM 报点可为 mil，按各自单位对照 `mechanical.payload`。工程理解直接选 STEP/STP/DXF 只清点部分实体类型，无法据此判碰撞或净空。

**已测**　`two_sides_angles`、`service_drills` 用不对称焊盘检查双面四个直角、异形铜面锚点与质心、槽孔、丝印及装配坐标。**待验**　机械文件清点未在本轮单独执行。

### Z-06 物料与贴片对照

将 CSV、TSV 或 XLSX 与同版原生板选入，查 `manufacturing.parts / purchases / placements / issues`。表格按列语义读位号、封装、面别和角度，比较 Ref 原点，不拿 Mid 代替，也不自动拟合偏移。供应商编号、备注不能补作已确认的制造商料号。

**已测**　`displaced_ref` 将 Ref X 挪动 1 mm 且 Mid 不变，仍报告位号和偏差。`no_native_is_not` 确认缺原生器件时仍可读 BOM，结果为 `unverified`。

### Z-07 双面制造与飞针证据

主入口选制造 ZIP、表格和原生板，只有原生主来源提供制造对照用的器件与引脚。单独调用 [fabrication.audit(paths, parts, pins)](../../reda/understanding/fabrication.py) 也能传受支持的散件，最多 32 个文件。查 GTL、GBL、GKO、Excellon 及 `FlyingProbeTesting.json` 的闪绘、孔位与引脚匹配。仅覆盖受支持的绘图和锚点，不从铜区反推连通。

**已测**　`consistent_board_multi_pad` 验证同脚多焊盘、`checks.pins` 和 `checks.cam` 的匹配计数。`removed_bottom` 删除底铜时报告缺 GBL，不能因其他文件齐全而放行。

### Z-08 间距规则与覆铜缓存

[reda.pcb.spacing.evaluate](../../reda/pcb/spacing.py) 接收 `rules / selectors / spacing_profile / layer / a / b`，非均匀 SAFE 下三角表需明确来源与零基索引。看 `evidence.cell`、`limit_mm` 和 `unknown`。`reda.pcb.fill_cache.inspect_fill({"pourFill": items})` 诊断单组，整板另查 `fill_evidence`。缓存仅供预检，仍需原生重铺复验。

**已测**　`explicit_pair_indices` 检查同一单元格在指定网和层才收紧。`same_net_partial_cache` 检查一组残缺时同网完整组也不参与连通预检，`connectivity_proof` 仍为假。

## 矢量原理图与拓扑

### Z-09 矢量图页与文字

用 [vector.read(path)](../../reda/understanding/vector.py) 读取 PDF 或 SVG，查 `pages / texts / primitives`。页号从字符串 `"1"` 起，X 向右、Y 向下。PDF 用旋转后 MediaBox 左上角和用户单位，SVG 用根 viewBox。PDF 限 12 MiB，依赖 pdfminer.six 和可用的隔离解释器，冻结环境不走此解析器。SVG 限 4 MiB。扫描图像不会自动转 OCR。

**已测**　`rotation_two_pages` 检查合成 PDF 两页的旋转和文字。`transform_use` 检查 SVG 本地引用、变换后坐标和文字角度。

### Z-10 矢量图元分类

查 `primitives[].class` 和 `segments`，用 `page` 加 `primitive` 或 `text_id` 追溯原图元。分类依赖页内样式、几何与显式标记，不能把所有可见笔画都当导线。`status=candidates` 仍有 `verified=false`。

**已测**　`geometry_and_scope` 中图框可定位，仅保留两条候选导线。`transform_use` 中隐藏组、不可见线与虚线不混入目标线段。

### Z-11 矢量交点与零长段

查 `branches / crossings / overlaps / zero_length / junctions`。显式连接点与仅凭实心圆推断的点以 `confirmed` 区分。零长段保留在 `segments` 中供回查，不作跨接。提取器本身不聚类网络。

**已测**　`unconfirmed_dot` 检查四臂交叉带未确认圆点时，交给拓扑重建后仍保留两个确定分组。

### Z-12 矢量引脚与标签绑定

按页看 `parts / pins / labels / ports / unbound`。有效身份需位号和非空脚号，保留前导零。显示名可为空，非唯一定位和未绑定文字需看 `issues` 或 `unbound`。没有明确作用域的标签不能凭同名跨页连接。

**已测**　`pin_number_conflicts` 排除同脚异位的冲突项并保留有编号、无显示名的引脚。`geometry_and_scope` 区分层次端口、全局标签及未知作用域。

### Z-13 标量连通与分区边界

调用 [topology.reconstruct(data)](../../reda/understanding/topology.py)，传带 `page` 的 `segments(a,b)`、`junctions(point)`、`labels`、`pins`。坐标精确匹配，普通 T 接相连，无明确点的四向交叉只延续无歧义共线方向。`bounds.lower` 给确定分区，`upper` 假定候选全接通，后者不保证可实现。看 `nets / candidates`，非法或超限时 `bounds=null`。

**已测**　`crossings_split` 中两线拆成二至四段仍给 `min_nets=1 / max_nets=2`，交点脚网名未知。加明确点及标签后归为一网。

### Z-14 跨页作用域与总线

在 `labels` 提供 `text / point / scope`。`local` 限页，`global` 可跨页，`port` 或 `hierarchical` 需两端 `target_page` 互指。`unknown` 不作确定连接。`bus=true` 标记主干，范围标签可展开为位成员，缺少分支映射时不能指派单脚。

**已测**　`reciprocal_ports` 核对互指端口及本页标签，`bus_bits` 检查位成员和主干不混成同一标量网。

### Z-15 逐引脚网表差异

用 `topology.compare(expected, actual)` 传两份 `{ref, pin, net}` 列表。键保留大小写及前导零。只有 `net=""` 且 `nc=true` 才表示明确未接。服务比较前以 `service.logical` 折叠相同分配，冲突保留。`merges / splits` 只用两侧均已知的公共脚，纯改名仍记差异。

**已测**　`split_merge_extra` 中对照 `differences` 与 `difference_count`，应同时见两处网名不符、一个缺脚、一个多脚，并分别列出拆网与合网。

### Z-16 原理图结构诊断

另用 [reda.checks.schematic.audit](../../reda/checks/schematic.py) 检查原生图页字节，默认 `mode="strict"`。`mode="tolerant"` 尽可能保留有效记录并继续定位坏记录。读 `issues[].code / object / line`，结构检查不验证完整网表或 ERC。

**已测**　`keep_empty_attributes` 同时报空网名、零长线、标签离线及非法坐标，保留有效行计数，报告为 `fail`。

## 功能、电源与本机手册

### Z-17 功能模块候选

用 [semantics.analyze(parts, pins, tracks)](../../reda/understanding/semantics.py) 或读 `semantic.blocks`。按同一位号的引脚名和网名组合匹配 USB、I²C、SPI、调试、串口、晶振等模式，也有射频端口和采样分压启发式。只用有位号和网络的引脚，不由候选改写引脚事实。

**待验**　检查同一器件的 SDA、SCL 分属两网时有 I²C 候选，缺一角色时不据此推断。核对 `refs / nets / rules` 及 `status=unknown`。界面合成回执只覆盖候选展示。

### Z-18 电源域线索

按 `semantic.domains[].net` 查看匹配电源命名或输入输出脚的网络、关联位号与 `question`。`basis=pin_or_label` 只记录依据，网名中的数字不能作为工作电压，也未判定实际供电方向或裕量。

**待验**　对照带开关后缀的电源网与同电压无后缀网，核对名称和位号集合分别保留。没有可追踪引脚网络时查 `semantic.issues`。

### Z-19 供电转换候选

查 `semantic.transitions` 中的 `ref / inputs / outputs / requires`。输入和输出脚名对应的网集合均非空且不相交才提出转换。料号或值可提示 LDO，SW、FB 可提示开关稳压，否则保留宽泛类别。不可把器件两端直接并网。

**已测**　`read_and_cache_isolation` 在合成 ENET 中识别 LDO，改网后不保留旧网。**待验**　其他转换类别、实际使能状态和工作范围。

### Z-20 差分路径与长度差

按 `+/-` 或 `_P/_N` 后缀查 `semantic.pairs`。`semantics.trace` 要求两端精确对应两个焊盘，路径同层、无分支、环路、孤段、重复段、弧或换层。两网均有长度且恰有两个共同位号才算 `length_delta_mm`。`delay_ps` 留空，未测延迟、回流或阻抗。

**已测**　`path_local_increment` 中两条等长线先得 0，单侧增加焊盘后变为 `null`，另一侧复用一次，结果与无缓存计算一致。

### Z-21 手册页与区域检索

用 `--manual $pdf --query $term` 或 [manual.search(path, query)](../../reda/understanding/manual.py)。需要本地 pdfplumber，手册 1–400 页，词长最多 240 字符。按词项重合排序，默认取 5 页，API 可设 `limit=1..10`。看 `manual.hits` 的 `page / matched / text / captions / regions`，带摘要回到原页查证。扫描页可能无文字命中。

**待验**　用已知页码的本地 PDF 核对命中页、摘要及区域，未命中时检查 `issues`。本轮只测了界面合成命中显示，未运行手册实搜。

### Z-22 本地视觉复排

在手册检索命令追加 `--colqwen $weights`，或把 `manual.colqwen(directory)` 作为 `visual` 参数。依赖本机 ColQwen2 safetensors、colpali-engine 和 torch，只加载本地文件。最多对词法排序前 24 页候选做视觉复排，可包含零词项重合页。`visual_rank` 不证明内容正确。

**待验**　有本机权重时对照启用前后的命中页和排名。超过 24 页应提示范围，分数个数不符或非有限值应报错。`stats.visual_rerank_requested` 仅记录请求。

### Z-23 人工转录表核对

以 `--checks $table` 提供 JSON。服务要求主资料中 `ref` 唯一且 `page` 已命中。`manual.compare(part, pins, expected, digest)` 再校验 `sha256`、非空 `revision` 与相同完整 `mpn`。`pins` 是脚号到功能名的映射。封装按名字比较，`width_mm / length_mm / supply_v / temperature_c` 用有序区间，实际范围须落在转录范围内。

**已测**　`manual_only_transcription` 覆盖脚名一致、封装冲突、区间包含和越界、缺温度为未知、摘要错拒绝。只核对人工表，未验证转录真实性或 PDF 到核对表的端到端流程。

### Z-24 复核主题与约束意图

从 `semantic.review` 找 [工程清单](../../reda/knowledge/rules.py) 主题，区分 `advice` 和 `unknown`。`semantic.intents` 按模块列出 `refs / constraints_ref` 和 `derive_constraints`，供人工复核。服务仅为前 128 个模块逐条生成主张，更多候选另提示。

**已测**　`read_and_cache_isolation` 核对电源示例包含清单第 33 项。**待验**　逐条对照意图与模块的规则编号、`authorized=false` 及超过 128 项时的提示。

## 栅格图片与离线候选

### Z-25 栅格质量与局部复查

用 [raster.read(path, region=...)](../../reda/understanding/raster.py) 或 `--region x0 y0 x1 y1` 选唯一图片。Pillow 读取单页 PNG、JPEG、BMP，最多 16 MiB、800 万像素、单边 8192。左上为原点，不应用 EXIF 旋转，右下边界不含。选区不超过 200 万像素时按 2 倍复查，输出仍为原图像素。`quality` 提示对比度、边缘和倾斜，不自动纠偏。

**已测**　`quality_detects` 核对旋转、模糊提示。`regions_preserve` 核对裁剪后端点坐标及 `gaps`，不跨缺口补线。局部未见不能删除整图对象。

### Z-26 离线 SINA 候选导入

对唯一图片加 `--sina $proposals`，或调用 `raster.adapt_sina(path, payload, enabled=True, region=...)`。按 [raster_sina](../../reda/understanding/raster_sina.py) 提供 `image_sha256` 和组件、引脚、线段、点或标签。局部包的 `region` 必须一致，区域相对像素显式设 `coordinates="region"`。默认禁用，不运行模型，不向本地识图结果回填。

**已测**　`offline_sina` 和 `sina_rejects` 检查坐标回映、标签作用域降为未知、`evidence=vlm_proposal_unverified`，以及错摘要、越界或非法字段时无部分候选。

### Z-27 栅格原理图与本地 OCR

默认 `--mode schematic`，查水平与垂直线、矩形或平行板符号、引脚及 `crossings`。用交叉项的 `region` 复查。`--ocr` 仅用 Pillow 内置字体和有限字符集匹配，默认关闭。空位号和空脚号不可用来合并引脚，识别到标签也不确定其作用域。

**已测**　`no_dot_dot` 区分无点、有点和 T 接。`local_ocr_and_pin` 对照开关前后文字、位号、值及两脚编号，局部仅见文字时不补器件。

### Z-28 PCB 照片定位

用 `--mode pcb` 或 `raster.read(path, mode="pcb")`，在对应来源的 `locations` 读 `kind / point`，可选文字定位。颜色与形状只能提示原图位置，不能确定板面、极性、物理尺寸或网络。

**已测**　`pcb_only_proposes` 核对孔与器件中心、局部复查坐标和板、焊盘类别。照片模式的器件表、线段、脚和连接点为空。

## 多源对照、复核与验收

### Z-29 多源比对与参考标定

用 `service.analyze([board, netlist, drawing])`，按 `comparisons[].sources` 回查位号缺多、两侧均提供的料号和封装、`pin_map`。有图线才尝试 [sources.alignment](../../reda/understanding/sources.py)，限单页、非退化、等比例缩放、轴翻转和平移。原生主来源与图形副来源唯一且全量匹配时才附 `overlay`。同设计标定不能计入盲测。

**已测**　`mismatch_kept_separate` 检查错网和合网保留在差异与各自来源。`no_leakage_from_same_design` 检查异网交叉仅在旁证中标为 `do_not_join`，`independent=false`，原观察线段不添网名。

### Z-30 主张、预算与会话复用

[governance.Review](../../reda/understanding/governance.py) 将主张交给 `reda.caba.conflicts`。按根因的阻断性、影响与成本排序，`--budget` 取 0–100 整数，默认 6，仅决定 `suggested / deferred`。`reda.generation.catalog.observation` 只描述复查动作。显式复用 `Session` 可缓存读取、拓扑和分网路径的副本，默认限 16 MiB、256 项，不缓存授权。

**已测**　`mismatch_kept_separate` 验证零预算仍报硬冲突，建议全部延期。`actions_not_design_operations` 拒绝候选自升和将观察当设计操作。`read_and_cache_isolation`、`change_during_read` 检查副本隔离、改网失效、读取中变更作废。

### Z-31 桌面选档与交叉定位

[dashboard](../../reda/engine/dashboard.py) 以 `dashboard('understand', '', '', options_json)` 调用 [桌面入口](../../reda/understanding/desktop.py)。仅接收 `mode / ocr / query`，取消返回 `cancelled=true`。主来源的器件、引脚、走线、图线从顶层取。用[界面](../../ui/engineering/understanding.js)切换原理图、PCB、功能与电源、证据与手册、矛盾与待验。示意图定位点只绘前 2000 个。

**已测**　`permissions_and_host_selection` 模拟路径拒绝、取消和选档。`tests/ui/test-understanding.mjs` 覆盖来源隔离、切页高亮、照片定位、待验提示及截断后检索。**待验**　真实 Windows 对话框、桌面整机及打包版。

### Z-32 独立标注与盲测计分

调用 [scripts/acceptance/z_acceptance.py](../../scripts/acceptance/z_acceptance.py)，在仓库根运行 `python -B -m scripts.acceptance.z_acceptance` 可做自建 ENET 冒烟。传 `$manifest` 时，JSON 的 `cases` 为 1–5000 项，每项含清单目录内相对 `input` 与独立 `expected`，可选 `mode / ocr`。标注至少选 `refs / modules / segments / pins` 之一。图线按同页同坐标端点比较，不配准。引脚参照须非空、唯一且明确。

**已测**　`blind_scoring_abstention` 调用 `smoke()` 跑一个自建样本，并验证全部缺答时 `abstention=1`、`recall=0`、`exact=false`。**待验**　独立样本集精度与性能。报告含精确率、召回率、F1、引脚覆盖与拆并、耗时 P95 和 Python 主进程分配峰值，峰值不含子进程、GPU 或系统总内存。

## 本次定向验证

| 复查范围 | 本地用例与入口 |
|---|---|
| 原生档案和目录 | [档案与依赖](../../tests/understanding/test_z_native.py)、[KiCad](../../tests/understanding/test_z_native_kicad.py) |
| 物理与制造 | [坐标与装配](../../tests/understanding/test_z_geometry.py)、[表格与制造包](../../tests/understanding/test_z_fabrication.py)、[间距与覆铜](../../tests/understanding/test_z_geometry_evidence.py) |
| 矢量和拓扑 | [SVG](../../tests/understanding/test_z_vector.py)、[PDF](../../tests/understanding/test_z_vector_pdf.py)、[连通与网表](../../tests/understanding/test_z_topology.py)、[图页结构](../../tests/understanding/test_z_topo_schematic.py) |
| 栅格与离线候选 | [图片、OCR 与 SINA](../../tests/understanding/test_z_raster.py) |
| 跨来源与接入 | [分析服务、手册转录、权限与计分](../../tests/understanding/test_z_understanding.py)、[界面脚本](../../tests/ui/test-understanding.mjs) |

2026-12-22 在仓库根目录执行以下命令。Python 选中 43 个用例，43 个通过，无跳过。Node 使用内存合成回执，9 个用例通过，无跳过。测试名过滤词按或匹配，`Understanding.` 选中该测试类。只复查一项时，可只保留对应的 `-k` 及其过滤词。

```powershell
python -B -m unittest discover -s tests -p 'test_z_*.py' -v `
  -k 'epro2_full_stream' -k 'epro_old_array' -k 'folder_dependencies' -k 'folder_ambiguity' `
  -k 'pcb_both_sides' -k 'schematic_scopes' -k 'mm_placement' -k 'two_sides_angles' `
  -k 'service_drills' -k 'legacy_is_preserved' -k 'displaced_ref' -k 'consistent_board_multi_pad' `
  -k 'no_native_is_not' -k 'removed_bottom' -k 'explicit_pair_indices' -k 'same_net_partial_cache' `
  -k 'transform_use' -k 'rotation_two_pages' -k 'geometry_and_scope' -k 'unconfirmed_dot' `
  -k 'pin_number_conflicts' -k 'crossings_split' -k 'reciprocal_ports' -k 'bus_bits' `
  -k 'split_merge_extra' -k 'keep_empty_attributes' -k 'quality_detects' -k 'regions_preserve' `
  -k 'offline_sina' -k 'sina_rejects' -k 'no_dot_dot' -k 'local_ocr_and_pin' `
  -k 'pcb_only_proposes' -k 'Understanding.'
node tests/ui/test-understanding.mjs
```

以上结果仅覆盖本地合成输入、函数断言和模拟界面。未运行全量回归，也未用外部工程、真实手册、模型权重或生产制造数据做验收。
