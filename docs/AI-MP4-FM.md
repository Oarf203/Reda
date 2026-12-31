# Reda v1.9.0 · 四层 MP4 播放器与 FM 收音机

[样机项目](../projects/MP4-FM-R1/README.md) · [按工序查根因](../projects/MP4-FM-R1/engineering-log.md) · [真实模型记录](../projects/MP4-FM-R1/verification/model-runs.md) · [改动编号](CHANGES.md#新增改动记录)

本轮从 v1.8.8 工作区开始，用模拟用户身份做一块能从 microSD 播放视频、用外接天线接收 FM 的四层载板。使用桌面同源入口和现有 deepseek-flash 配置，分别进入 13 道工序和项目主代理。终端驱动实际引擎调用，关键界面用离线浏览器复核。嘉立创 EDA 专业版 4.1.128 在独立工程中运行。

**已完成到 P11 制造资料的同版核验。** P12、P13 都实际尝试过核验。缺少实机测量，后两道保持未通过。没有生产授权。模型协助调研、提问、改稿、查库、生成原理图和复查。模拟工程人员独立核资料、定布局、逐组安排走线、修改图形并重新检查。

## 工序与签认

默认目录如下。插入或调整工序后以当前目录为准。派工用显示编号，存储与现有接口仍用内部键。

| 显示 | 内部键 | 审查方式 | 本项目的证据 |
|---|---|---|---|
| P1 调研 | P1 | 报告交接 | `refs/refs.md` 与 P2 一并确认 |
| P2 需求 | P0 | 联合签认 | `spec.md` 与调研全文 |
| P3 架构、P4 电源 | P2、P3 | 各自签认 | `arch.md`、`power.md` |
| P5 原理图 | P4 | 自动核验 | `native-schematic.json` 与原生工程 |
| P6 器件封装 | P5 | 同版清单签认 | `engineering/G-9ba5b73babb742d9/parts.csv` |
| P7 布局、P8 布线 | P6、P7 | 各自签认 | `placement.json`、`routing.md` 和布线板 |
| P9 电气检查 | P8 | 自动核验 | `pcb-drc.json` 和同一块板 |
| P10 可制造性、P11 制造包 | P9、P10 | 各自签认 | `dfm.md`、`fab-manifest.json` 及绑定附件 |
| P12 首件、P13 复盘 | P11、P12 | 有实物证据后再核对 | `first-article.md` 未测，`review.md` 受阻 |

**AI-09、14、16、19–22。** 在桌面点「查看全文与签认」核对当前工序正文。代理不能代签，也不应被派去填写 `reviews/` 下的文件。变更相关输入后需重新核对。历史正文的“未签认”和“已通过”均不能覆盖当前状态。在这个样例中，11 道通过含 1 次交接、2 次自动检查和 8 份模拟签认。核对签认时应列 P2、P3、P4、P6、P7、P8、P10、P11，不能将其扩写成连续区间。

**AI-23。** 结束项目演练可以在安全中心逐项撤销临时授权。其他项目仍有效的待答卡和答复缓存保留原到期时刻。撤权仍会使在途操作的旧权限检查失效。全局停止、同项目撤权或过期的问答不会因其他项目的操作恢复。本轮只收回本项目创建时的六项授权。

## 从查料到重开

**AI-01–04、11。** 批量检索可识别 `2*20P` 和 `2×20P`。共享记录正文可写 8000 字，依据限 3000 字。长记录按 `lookup_record` 首次回执的编号、版本和 `next_offset` 续读。对工程文件则用 `read_input` 的本轮续读凭据，核对各页摘要和字节范围。回执的 `page_chars` 是本页字符数，`total_bytes` 是全文字节数，256 KiB 内另有 `total_lines`。压缩回执时优先保留预算内连续的完整分页。仅看到局部页时，须注明查阅范围。

**AI-05–08。** 先让原理图代理获取完整的 `find_devices` 查库回执，再给 `prepare_design` 提供当轮 `query_ids` 和按页分组的 `sheets`。每行写位号、供应商 C 号和网络。下面从[实际接线表](../projects/MP4-FM-R1/connections.txt)摘出三行展示不同针号写法，执行时需要完整电路。

```text
R1 C23140 P_MOSI MOSI
U4 C507268 V5 GND V5 - V30
J3 C5372850 2=GND 3=LINE_R 4=LINE_L
```

- 连续编号可从 1 顺排，空脚写 `-`。J3 没有 1 号脚，须整行写显式针号。图页名称用字母开头的 1 至 16 位字母数字。冲突料号、缺脚、重复位号、已截断的查库详情均不适用。
- 引脚需要独立意图复核。首次 `draw_native` 省略 `previous`，重绘时取当前 `native-schematic.json` 的 SHA-256。原生重开时核对工程内标识与来源库、符号与封装，保留库中的数值表达式和用户自定义属性。
- 图纸同步后的 PCB 可以有全部器件和焊盘，但还没有板框和走线。优先检查当前选中的板文件，避免对着原理图基线评审已布线版本。

## 从布线到制造附件

**AI-10、12、24。** 在「设计工具 → 工程索引」里选 `4 层 · 309 段 · board/pcb/PCB1.epcb2`，输入 `FMIN` 或 `J1.2`。详情中物理铜层顺序为 1 / 15 / 16 / 2。若只看得到启用层，需另核物理叠层。数量只能说明文件中有哪些记录。重写原生文档时保留末尾记录边界，本例曾遇到多一个换行造成末条底层铺铜丢失，而原生 DRC 仍为零。

**AI-13、15、17。** 旧项目可以继续使用原始规则。采用同板复核时，按以下顺序建立依据。

1. 在 [routing.md](../projects/MP4-FM-R1/routing.md) 末尾保存唯一一行 `reda-board` 注释，内含项目相对路径 `board_file` 与实际 `pcb_sha256`。布线签认绑定这块板。
2. [PCB DRC](../projects/MP4-FM-R1/pcb-drc.json) 携带同一对字段。换路径、缺记录或内容有改动时不能沿用旧版。
3. 采用 [reda-fab-v1 清单](../projects/MP4-FM-R1/fab-manifest.json)。`files` 逐一指向 `fab/` 下的原始附件和摘要。本例另有 `verification_sha256` 绑定 [核验配置](../projects/MP4-FM-R1/checks/fabrication.json)，核对原生板、独立意图、Gerber、BOM 和坐标表。13 份附件加 PCB、配置和意图共 16 个文件，另有清单正文。
4. 使用 `connected_pads` 读取非空网络焊盘数，`distinct_nets` 读取不同网名数。旧字段 `pins.nets` 保留原计数语义。留空脚需要完整独立意图、原生空网以及单个独占且不与真网冲突的飞针名称。缺少其中任一证据不能直接判为 NC。过孔钻带属于完整金属化孔表的子集。

## 实物与演练

**AI-18。** 测试计划、软件预验或仿真报告若放入首件文件，请明确写入以下一行。

```text
<!-- reda-first-article unmeasured -->
```

保留该行时，预览、提交、核验和读取旧进度都会拦住误签。没有标记的历史文档仍需评审人鉴别实测来源。只有同版实物测试完成并保留波形、环境、仪器及判定依据后，才可另存实测记录并重新提交。标记检测不会证明任意测量的真实性。

本例已完成真实电脑计时和视频解码。声卡、SPI 传输与 FM 芯片读回使用模拟。未实测的显示、音画、收音、供电和散热见[首件规程](../projects/MP4-FM-R1/first-article.md)。独立两脚测试夹具只验证程序能补件续验和阻断过期记录。即使全部工序通过，生产也仍需独立评审。

## 离线复核

**AI-25。** [样机首页](../projects/MP4-FM-R1/README.md#从源码副本离线复核)列出依赖和命令。只读验证器能在没有本机运行库的 Git 副本上复核 113 份文件、5 页图纸、217 个焊盘、309 段线、159 个过孔、46 个网络、21 对去耦、13 份制造附件、签认和模型统计。原始长片仅留在本机。不要在已冻结的工程里直接保存试验版。

本机的桌面预验环境位于 `projects/MP4-FM-R1/.venv`，复用系统 Python 的 NumPy、Pillow、Shapely 和 pypdfium2，单独安装 PyAV 19.1.0。环境不进 Git，其他电脑按[播放器说明](../projects/MP4-FM-R1/software/README.md#在电脑预验)安装播放依赖。在本机仓库根目录可直接运行五秒短片，时钟、声卡和屏幕传输为模拟。

```powershell
& .\projects\MP4-FM-R1\.venv\Scripts\python.exe -B projects/MP4-FM-R1/software/host_play.py projects/MP4-FM-R1/media/markers-5s.mp4 --mhz 32
```

在仓库根目录可分别运行下列定向测试。

```powershell
python -B scripts/isolated_regression.py test_ai_catalog_design test_ai_board_evidence test_ai_first_article
python -B scripts/isolated_regression.py test_ah_dialogue test_ac_security test_ad_grants test_security test_ah7_approvals
node tests/ui/test-ui-state.mjs
python -B scripts/release_version.py --check
python -B scripts/isolated_regression.py test_release_version test_af_build_info
```

本轮修复后只做相关测试，再从受影响的工序继续。项目独立测试包括 12 项播放器测试、4 项测量核算和 7 项快照检查。四层图由光绘重建并比对像素，两份 ngspice 网表使用独立临时目录重算。[调用统计](../projects/MP4-FM-R1/verification/model-runs.md)将 65 份桌面回执与 225 次模型返回、173 条工具事件分别计数，记录了 4 次请求错误。未执行全量套件。

## Windows 单文件版与样例包

[下载当前 Windows 程序](../README.md#windows-单文件版) · [下载 MP4-FM-R1.zip](https://github.com/Oarf203/Reda/releases/download/v1.9.0/MP4-FM-R1.zip) · [v1.9.0 归档说明](https://github.com/Oarf203/Reda/releases/tag/v1.9.0)

v1.9.0 的便携程序已下架，R1 工程包继续提供。用 `Get-FileHash .\MP4-FM-R1.zip -Algorithm SHA256` 核对原始项目。该包不含本机模型配置、授权、聊天数据库或十分钟长片。如需 321 段的自动布局布线候选，请改看 [AJ 独立审查包](versions/AJ-AUTOBOARD.md#下载与离线查板)。

```text
e59b876588fc4166d0d01cfdfbb612ef6f1ee2c2df987f9643fd912cc3aa6def  MP4-FM-R1.zip
```

1. **只看图纸**。把 ZIP 完整解压，进入 `projects/MP4-FM-R1/`。打开 `docs/board.html` 逐网查板，打开 `docs/MP4-FM-R1-schematic.pdf` 查五页原理图。用嘉立创 EDA 专业版编辑前，请先复制整个 `board/` 目录。
2. **在 Reda 中查板**。先创建一个空白项目，再关闭 Reda。将解压后的 `projects/MP4-FM-R1/` 内的工程内容复制到这个新项目目录中，保留新项目自己的 `.pipeline`。默认项目根目录是 `%LOCALAPPDATA%\Reda\projects`。重开后在「设计工具 → 工程索引」选 `4 层 · 309 段`，输入 `U2.2`，预期网络为 `FMIN`。新项目从本机创建时的状态开始，演练进度见样例的 `verification/engineering-progress.json`。
3. **独立复核**。样例包附有对应的 Reda Python 源码和工序卡。在解压根目录按[样机说明](../projects/MP4-FM-R1/README.md#从源码副本离线复核)安装检查依赖并运行验证器。请保留原快照，另用副本做修改。

v1.9.0 的历史发布构建使用 `7a0b447` 的应用代码。首次解包和复用缓存启动均进入工作台并正常退出。在隔离目录中用内置 Python 3.13.9 和 Node.js 24.12.0 核对空模型配置、13 道工序、104 脚网表、DRC 正反例、SVG 图解、五页 PDF 读取和两份 PCB 的区分。发布前 22 项定向测试和界面状态检查通过。硬件验收仍以首件实测为准。

[版本规则](VERSIONING.md) · [逐文件索引](FILES.md#四层-mp4-播放器与-fm-收音机) · [模型操作指南](guides/AGENT.md)
