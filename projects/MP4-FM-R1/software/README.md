# MP4 与 FM 播放器

配合 MP4-FM-R1 载板。上电后保持静音，先照屏幕把 S1 拨到 DAC，然后按 PLAY。任何时候按 MODE，先停止当前声音，再显示目标挡。S1 为机械开关，程序没有位置传感器，PLAY 表示操作者已经确认，拨错需要重新操作。仅接每声道输入阻抗至少 10 kΩ 的有源音箱，初始音量调低。

## 在电脑预验

以下命令在本目录执行，使用 Python 3.11 或更高版本的独立虚拟环境。短片已随版本提供。长片保留在本机项目内，可用同一脚本重建。生成器需要带 libx264 和 AAC 编码器的 FFmpeg。生成和写报告均拒绝覆盖已有文件。

```powershell
python -m pip install -r requirements.txt
python -B test_player.py
python -B host_demo.py preview.png
python -B inspect_clip.py ../media/markers-5s.mp4 --seconds 5
python -B host_play.py ../media/markers-5s.mp4 --mhz 32
```

[六步桌面演示](../docs/playback.png) 由 host_demo 驱动真实状态机、短片解码和界面渲染，按键、时钟、总线和 FM 回读为模拟。输出选择新的文件名。

如果长片不存在，先运行 `python -B make_clip.py ../media/MP4-FM-R1-10min.mp4 --seconds 600`。不同字体、Pillow 或编码器版本会改变字节摘要，须对实际文件重新验标记。

```powershell
python -B inspect_clip.py ../media/MP4-FM-R1-10min.mp4
python -B host_play.py ../media/MP4-FM-R1-10min.mp4 --real-time --mhz 32
```

- 片源为自制色条、十进制帧号、时间码、下方 16 位格雷码、每帧翻转块和每秒一次的闪光。首帧编号为 0，显示 `分:秒.帧`。每秒第 6 号帧在 250 ms 处闪光，左右同时发 4 ms 双极短脉冲，右声道幅度减半。没有音乐或他人素材。
- inspect_clip 按真实播放格式解码，检验 320×180 的 RGB565 大端载荷、帧码、时间戳、每秒光标记和左右 PCM 阈值。文件验证不包含实体屏、DAC 或扬声器的延时。
- host_play 只接受带上述测试标记的短片或长片，使用同一播放调度器。默认用虚拟时钟加速，--real-time 按电脑时钟持续运行。声卡与 SPI 均用空接收器，SPI 只模拟数据量与时钟之比。它不会播放声音，不会占用电脑的 SPI 或音频设备。

## 在树莓派上

目标为带桌面或 Lite 的 64 位 Raspberry Pi OS。建议从本地系统包安装 Python 3、PyAV、NumPy、Pillow、gpiozero、spidev、smbus2、ALSA 工具、DejaVu 字体，外设接口留给实际设备。下载系统包须在联网准备机上完成，播放器本身无需网络。下列配置尚未在实物上试过，现场先记录内核、系统、软件包与 overlay 版本。

```bash
sudo apt install python3-av python3-numpy python3-pil python3-gpiozero python3-spidev python3-smbus2 alsa-utils fonts-dejavu-core
```

确认 `/boot/firmware/overlays/README` 中 `hifiberry-dac` 适配三线 PCM5102A，并先备份配置。核对 `/boot/firmware/config.txt` 对当前硬件生效的段，保持各项仅配置一次，避免其他 overlay 抢占 SPI0、I²S 与相同的 GPIO。

```ini
dtparam=spi=on
dtparam=i2c_arm=on,i2c_arm_baudrate=100000
dtparam=audio=off
dtoverlay=hifiberry-dac
```

重启后先核对 `/dev/i2c-1`、`/dev/spidev0.0` 与 `aplay -l` 的实际 DAC 卡号。确保运行账号具有相应的 gpio、i2c、spi、audio 设备组权限。勿把 SPI 屏同时交给内核帧缓冲驱动。确认 [首件步骤](../first-article.md) 的电源、接线与静态项合格后再接负载。示例假定 I²S 卡号为 1，必须按实机改。专用硬件设备名可避免把音频误发到 HDMI。

```bash
python3 -B player.py ../media --pcm plughw:1,0 --decoder auto --channel 975 --deemphasis 50 --mhz 32
```

- 只收集目录下常规本地 MP4 文件，按文件名排序。文件需单视频、单音频、无旋转、两路从零开始，640×360 方像素 24 fps H.264 Baseline 或 Constrained Baseline 加 AAC-LC 双声道。44.1 / 48 kHz 均输出 48 kHz、16 位。请用有效媒体，损坏或不支持的文件会停止播放并报告异常。
- `auto` 在 Linux 的 FFmpeg 构建提供 h264_v4l2m2m 时优先试首帧硬解，未提供或首帧无法解码时用软件解码。可显式用 `--decoder v4l2` 验证硬件，或用 `--decoder software` 对照。硬解途中失败会停机提示，避免无声切换时间线。实际内核支持、温度和性能均待核。
- 以 ALSA 已提交采样数减待播长度作为时钟。队列目标 120 ms，播放暂停时在队尾渐降并送零。屏幕上下各保留 30 行黑边，只写中间 180 行，理想 32 MHz 时像素传输 28.8 ms。过晚画面可丢弃，按声卡进度继续。终端显示提交数和跳过数，不能用该数字代替光学实显。片尾停止，PLAY 从头开始。
- `--channel 975` 表示 97.5 MHz，87.5 到 108.0 MHz 每步 0.1 MHz，边界回绕。按地区和测试源选择 `--deemphasis 50` 或 `75`。FM 增益初值 8，可用 `--level 1` 至 `15`。RSSI 为上次调谐读回的寄存器值，未换算场强。没有频道时也允许手调到下一步。
- Ctrl+C 退出。若总线中断，不能保证硬件成功静音，先关闭外部音箱，断电检查接线。调试结束后正常关机，勿直接拔卡。

| 键 | BCM | J1 | 视频 | FM |
|---|---:|---:|---|---|
| S2 MODE | 5 | 29 | 请求转 FM | 请求转 DAC |
| S3 PLAY | 6 | 31 | 确认或播放 / 暂停 | 确认或静音 / 恢复 |
| S4 PREV | 16 | 36 | 上一文件 | 减 100 kHz |
| S5 NEXT | 26 | 37 | 下一文件 | 加 100 kHz |

四键低有效，采样稳定 30 ms 后认一次，释放后才再触发。开机按住或组合按键不会确认音源。J2 从 1 到 8 对应 3.3 V、GND、BCM10、11、8、25、27、24。I²S 为 BCM18/19/21，I²C 为 BCM2/3。详细接线见 [接线表](../connections.txt)。

## 收音干扰对照

在音箱关闭或高阻记录仪接好后，确认同一固定频率、天线位置和音量。每次启动时在前述命令末尾加一种 `--fm-panel` 选项。MODE 选到 FM，手拨 S1，再按 PLAY。切换试验条件前按 PLAY 静音，屏幕会重新点亮，退出程序后再换参数。

| 选项 | 固定画面后持续发 SPI 像素 | 背光 |
|---|---|---|
| `still`（默认） | 否 | 开 |
| `refresh` | 是 | 开 |
| `refresh-dark` | 是 | 关 |
| `still-dark` | 否 | 关 |

持续发送时重复同一幅 320 × 180 画面，目标每秒 24 次。实际速率以 J2.4 测量为准。静态条件只在切换、更新频率等操作时发数据，停止操作后再记录。关背光仅在 FM 出声时生效。按 PLAY 静音、MODE 切换或显示故障会重新开背光。比较时记录同一调制源下的 J3 频谱、可辨度和噪声，独立区分背光和总线的影响。
