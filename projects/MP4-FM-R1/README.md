# MP4-FM-R1 · 四层视频播放器与 FM 收音机

**研发样机 R1，尚无实物。** 在 Reda 的 13 道工序中，前 11 道完成同版文件核验。首件的 28 项实物记录均未测，正式复盘受阻。试制待评审，禁止直接下单或投产。

[离线查板](docs/board.html) · [五页原理图](docs/MP4-FM-R1-schematic.pdf) · [可编辑工程](board/board.eprj3) · [制造资料说明](fab/README.md) · [播放器](software/README.md) · [过程与问题记录](engineering-log.md)

![MP4-FM-R1 顶面，来自同版光绘、阻焊、钻孔和丝印](docs/PCB-GTL.png)

## 先看板，再对图

本地打开 [board.html](docs/board.html)，按位号、焊盘或网络定位，切换铜层、放大并跳转原理图。先试 J1.2 的 V5、U2.2 的 FMIN 和 J3.4 的左声道。坐标为顶视、左下角原点、单位 mm。**底面图从焊接面观察，左右镜像，读数仍为顶视坐标。** 这些点是已有焊盘，未预留专用测试点。

| 铜层 | 设计用途 | 独立图 |
|---|---|---|
| L1 · 1 | 顶面 67 件，射频、I²S、SPI 和模拟主路径，270 段线 | [GTL](docs/PCB-GTL.png) |
| L2 · 15 | 连续地参考平面 | [G1](docs/PCB-G1.png) |
| L3 · 16 | V33 与 V30 分区，另有 4 段 V5 供电线 | [G2](docs/PCB-G2.png) |
| L4 · 2 | 辅助信号、部分控制和右声道，35 段线 | [GBL](docs/PCB-GBL.png) |

设计外形 98 × 76 mm，四层 FR-4，标称板厚 1.6 mm。请复制完整的 [board/](board/) 再用嘉立创 EDA 专业版打开 [board.eprj3](board/board.eprj3)。正式布线板是 [PCB1.epcb2](board/pcb/PCB1.epcb2)，SHA-256 为 `f812ed204a47679ff6df155b38e1baef8637039bdb1211325df3547054e976b0`。原生联测使用 4.1.128。

Reda v1.9.0 的「设计工具 → 工程索引」中，请选 **4 层 · 309 段 · board/pcb/PCB1.epcb2**。同名的 2 层、0 段文件是原理图同步板。[engineering/G-9ba5b73babb742d9/](engineering/G-9ba5b73babb742d9/) 保存 P5 原理图基线，其中 PCB 仅完成器件同步。保留这份基线供历史评审回读。最终 board 工程的内嵌封装另有丝印和钢网修订，原理图的引脚、符号与接线记录相同。

## 样机怎么用

- 核心为 Raspberry Pi Zero 2 W，另焊**朝下**的 2×20 公针接 J1，配 32 GB microSD。J1 的 1 脚在顶视左下。整机只从核心板电源口接一组 5 V / 2.5 A 电源。详见 [装配与关键器件](verification/components.md) 和 [另备件](fab/externals.csv)。
- 本地 MP4 采用 640 × 360、24 fps 的 H.264 Baseline 与 AAC-LC 双声道。2 英寸 ST7789 屏按原比例显示 320 × 180，屏幕上下各留 30 行。I²S 音频送 PCM5102A。FM 用 RDA5807M，外接天线，87.5–108.0 MHz，100 kHz 一步。
- 先静音，再按屏幕提示手拨 S1 到 DAC 或 FM，按 PLAY 确认。MODE 换源，PREV / NEXT 换文件或调台。S1 没有位置回读。J3 是 3.5 mm 立体声线路输出，只接每声道至少 10 kΩ 的有源设备，不能直推耳机或无源喇叭。

[软件安装和四种收音干扰对照](software/README.md) · [5 秒测试片](media/markers-5s.mp4) · [十分钟解码](verification/host-decode.json) · [电脑计时播放](verification/host-10min.json)

![电脑预演，真实解码与状态机，按键、接收芯片和屏幕为模拟](docs/playback.png)

## 这次跑到了哪里

以模拟用户身份通过 Reda 桌面同源接口实际调用已配置的 deepseek-flash。模型参与提问、调研、变更、查库、原理图绘制和工序复核。模拟工程人员负责取舍、核对手册、独立接线意图复查、坐标和路径设计，用几何脚本形成布局布线，并复查原生文件。文档中的“用户答复”和 8 份签认均指本次研发演练。

| 显示工序 | 本次结果 | 可核对资料 |
|---|---|---|
| P1–P4 | 调研交接，需求与调研联合签认，架构和电源退改后模拟签认 | [调研](refs/refs.md) · [规格](spec.md) · [架构](arch.md) · [电源](power.md) |
| P5–P6 | 原理图重开，5 页 ERC 为零。217 脚中 202 个连网、15 个明确留空，46 个网络。物料模拟签认 | [独立意图](engineering-intent.json) · [分组接线](connections.txt) · [原生报告](engineering/G-9ba5b73babb742d9/report.json) · [备料表](verification/purchase-plan.csv) |
| P7–P9 | 布局、布线模拟签认。21 对去耦均在 3 mm 内，309 段线、159 个过孔、5 个铺铜区。原生重开 DRC 为零 | [布局](placement.json) · [布线](routing.md) · [逐网长度](verification/routes.csv) · [DRC](pcb-drc.json) |
| P10–P11 | 可制造性和 13 份制造附件模拟签认，30 个料号、62 件贴片、5 件插件。从光绘重建未发现断网、短接或无归属铜 | [DFM](dfm.md) · [清单](fab-manifest.json) · [Gerber](fab/MP4-FM-R1-Gerber.zip) · [BOM](fab/BOM.csv) · [坐标](fab/CPL.csv) · [几何结果](fab/copper-check.json) |
| P12–P13 | 模型读完正文并尝试核验。首件明确未实测，复盘受阻，两处均未签认 | [首件规程](first-article.md) · [实测空表](verification/bench-template.csv) · [核算办法](verification/README.md) · [复盘草案](review.md) |

[逐项问题、原因与修法](engineering-log.md) · [65 份桌面回执统计](verification/model-runs.md) · [逐轮脱敏记录](verification/model-runs.json) · [最终进度](verification/engineering-progress.json) · [Reda 改动说明](../../docs/AI-MP4-FM.md)

## 首件前仍有三项关键风险

1. **工艺与装配。** 最小环宽为 0.1500 mm，若板厂下限也是 0.15 mm，设计无额外余量。钻带中 159 个过孔已包含在 218 个金属化孔内，禁止重复加工。先核板厂能力、叠层、插件方向、孔径和空间。
2. **供电与收音。** U3 的屏与 DAC 支路若比预算多 50 mA，沿用原估算条件将再升温约 23.1 °C，超过预计余量。测支路电流和温升，再核反灌、晶振起振、FM 电平、背光和刷屏干扰。[无源网络仿真](simulation/README.md) 仅用于估算线路和天线支路，收台能力待测。
3. **实显与同步。** 十分钟文件解码出 14,400 帧、28,800,000 个立体声采样帧和 600 组标记。用电脑真实时钟、模拟声卡及 32 MHz SPI 运行 600.0005 秒，无跳帧或欠载。模拟帧传完相对时间戳的最大偏差为 29.2292 ms。实机须用实际屏幕和 J3 同步测量，目标实显至少 15 fps、连续 600 秒最大绝对音画偏差不超过 100 ms。

## 从源码副本离线复核

在 Reda 仓库根目录和独立 Python 环境内执行。依赖安装需要本地包或联网，装好后下列复核不需模型、编辑器或私有的 `.pipeline`。本次使用 CPython 3.14、Shapely 2.2.0、pypdfium2 5.15.2、Pillow 13.0.0，播放另用 PyAV 19.1.0 和 NumPy 2.2.6。

```powershell
python -m pip install -r projects/MP4-FM-R1/checks/requirements.txt
python -B -X utf8 projects/MP4-FM-R1/checks/verify_project.py
python -B -X utf8 projects/MP4-FM-R1/checks/render_layers.py
python -B -X utf8 projects/MP4-FM-R1/checks/test_snapshot.py
python -B -X utf8 projects/MP4-FM-R1/checks/test_bench_metrics.py
```

- 第一项复核依据 [文件摘要](verification/files.sha256) 和同版记录核对图纸、布线、实际光绘、签认、模型及预验结果。预期为 `stages_passed=11`、`sample=UNVERIFIED`、`production=BLOCKED`、`authorized=false`。退出码 0 表示快照一致。以 Git 标签中的清单为基准，清单本身不提供数字签名。
- [反例测试](checks/test_snapshot.py) 只在内存和临时目录工作，分别改变 PCB、正文、制造附件、签认和回执，并反向核对走线。即使重新计算外层清单，也应能检出与原签认或模型回执不一致的改动。
- [逐网复核](checks/check_routes.py) 对照四层光绘、孔位和 IPC 网属，输出各层线段中心线长度。长度不含焊盘、铜面、孔壁和外接线。图层重绘默认只比较 RGBA 像素，可加 `--output` 和一个尚不存在的目录另存四张图。不同栅格库版本可能产生边缘像素差异。
- 十分钟样片保留在本机 `media/MP4-FM-R1-10min.mp4`，不占 Git 历史。新检出只有短片，不影响离线复核。按 [软件说明](software/README.md) 可重建长片，建议另取文件名。复核器会比对同名长片的原始字节摘要，编码器和字体不同可能使重建文件与本机记录不同。
- 工序显示编号与内部键分开。P1 用 P1，P2 用 P0，P3 至 P13 分别用 P2 至 P12。Git 中只含脱敏快照，本机 Reda 活项目另有对话与时间线。勿在原快照上直接重存工程、回填测量或覆盖签认。首次实测请按机号另存，复审发生变化的交付物。
