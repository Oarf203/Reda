# Reda 版本规划

**每轮 26 个专题，完成末尾的 Z 时升一个大版本。** 首轮从 A 到 Z，下一轮从 AA 到 AZ，再下一轮从 BA 到 BZ。首次采用这套规则的源码里程碑为 `AH.4`，对应 `v1.8.4`。

## 三段数字怎么读

| 版本字段 | 取值规则 | 以 AH.4 为例 |
|---|---|---|
| 主版本 | 已完成的整轮数，每次完成 Z 加一 | 已完成 A–Z，取 1 |
| 次版本 | 当前轮已完成的专题数，A 到 Y 对应 1 到 25，完成 Z 归零 | H 是本轮第 8 个，取 8 |
| 修订号 | 同一专题的独立交付次数，基础版从 0 起，跨专题重新计数 | .4 对应修订 4 |

仅登记新专题或增加一条改动记录时，版本保持不变。确定交付里程碑后再换版。`AH-39` 表示专题内第 39 项改动，`AH.4` 表示该专题第 4 次修订。二者独立计数。工序、PCB 版次、项目快照和网关协议沿用各自的编号。

## 版本对照

| 专题或修订 | 产品版本 | 说明 |
|---|---|---|
| A → Y | v0.1.0 → v0.25.0 | 第一轮 |
| Z | **v1.0.0** | 第一轮完成 |
| AA → AG | v1.1.0 → v1.7.0 | 第二轮开始 |
| AH → AH.4 | v1.8.0 → **v1.8.4** | 新规则从 AH.4 启用 |
| AH.5 | **v1.8.5** | [四项核心修复](versions/ah/AH5-CORE-FIXES.md) |
| AH.6 | **v1.8.6** | [当前进度、派工与审批](versions/ah/AH6-STATUS.md) |
| AH.7 | **v1.8.7** | [审批与工序协作](versions/ah/AH7-APPROVALS.md) |
| AH.8 | **v1.8.8** | [调研、需求确认与外部检索](versions/ah/AH8-RESEARCH.md) |
| AI | **v1.9.0** | [四层 MP4 / FM 样机与同版工序复核](AI-MP4-FM.md) |
| AJ | **v1.10.0** | [四层自动布局布线、原生复验与按网返工](versions/AJ-AUTOBOARD.md) |
| AK | **v1.11.0** | [工程交付追溯与长对话体验](versions/AK-TRACE.md)，源码版 |
| AL | **v1.12.0** | [工作台布局与离线硬件学堂](versions/AL-LEARNING.md)，[Windows 单文件版](https://github.com/Oarf203/Reda/releases/tag/v1.12.0)与源码 |
| AM | **v1.13.0** | [设计协作、绘图恢复与工序选板](versions/AM-WORKFLOW.md)，源码版 |
| AN | **v1.14.0** | [工程核验与工具效率](versions/AN-ENGINEERING.md)，源码版 |
| AO | **v1.15.0** | [新手选型与变更核验](versions/AO-SELECTION.md)，源码版 |
| AP | **v1.16.0** | [跨项目复用与参考模块](versions/AP-MODULES.md)，源码版 |
| AQ → AY | v1.17.0 → v1.25.0 | 后续专题 |
| AZ | **v2.0.0** | 第二轮完成 |
| AZ.1 → BA | v2.0.1 → v2.1.0 | 大版本修订后进入下一轮 |
| BZ | **v3.0.0** | 第三轮完成 |

字母按 A、B、…、Z、AA、AB、…、ZZ、AAA 顺序从 1 编号。序号除以 26，商是主版本，余数是次版本。版本比较按三段数字分别比较，例如 `v1.10.0` 晚于 `v1.9.0`。

## 查看和换版

在仓库根目录运行。前两条命令只读。

```powershell
python -B scripts/release_version.py --check
python -B scripts/release_version.py --preview AZ
```

当前源码为 AP，对应 v1.16.0。[Windows 单文件版](../README.md#windows-单文件版)仍为 AL，对应 v1.12.0，包含 AK 的交付追溯和 [AM 目录整理](versions/AM-ORGANIZATION.md)。AP-01 至 AP-13 组成[本次源码里程碑](versions/AP-MODULES.md)。同专题下一次独立修订使用 `AP.1`。

```powershell
python -B scripts/release_version.py --set AP
python -B scripts/release_version.py --check
python -B scripts/isolated_regression.py test_release_version test_af_build_info
```

换版命令修改 [里程碑](../reda/core/version.py)、桌面配置、Cargo 包版本及锁文件中的 `reda-shell` 条目和 README 顶部的源码版标识。网关直接读取引擎版本。便携版构建前检查版本一致性。`--build-label test.17` 仅用于区分本地构建，不参与数字版本排序。

## 打包与清理

在 Windows x64 仓库根目录执行。先按[开发版说明](../README.md#启动桌面开发版)安装构建工具，并准备 .NET Framework 的 64 位 C# 编译器。若要随包提供本地图解，请将 `$nodeDir` 设为包含 `node.exe` 和 `LICENSE` 的 Windows x64 Node.js 发行目录。v1.12.0 使用 Node.js 24.12.0 和嵌入式 Python 3.13.9。

```powershell
python -B scripts/release_version.py --check
$nodeDir = 'D:\tools\node-v24.12.0-win-x64'
$version = python -B -c "from reda.core.version import VERSION; print(VERSION)"
$dir = "dist/v$version"
New-Item -ItemType Directory -Force -Path $dir | Out-Null
python -B scripts/build-portable.py --node-dir $nodeDir --output "$dir/Reda.exe"
Get-FileHash -Algorithm SHA256 -LiteralPath "$dir/Reda.exe"
node tests/desktop/test-workbench.mjs "$dir/Reda.exe"
```

- 首次构建需要获取依赖。脚本核对嵌入式 Python 的 SHA-256，按目标 Python 版本安装 PCB 与 PDF 依赖，并校验 Archify 清单。省略 `--node-dir` 时需另行提供 Node.js。
- 开发版使用 `shell/target/release/reda-shell.exe`，便携版外壳单独编译到 `shell/target/portable/`。分发时只取生成的 `Reda.exe`。单文件版仍会在本机解包，配置及项目位置见[本地数据说明](FILES.md#本地数据位置)。
- `dist/v<版本>/` 存放当前程序、独立样例及校验表。先核对本地文件，再验证公开下载的 SHA-256，最后清理旧版程序和只对应旧程序的校验附件。补丁、截图、工程样例和验证记录分开保存。避免整目录删除 `dist/` 或 `tmp/`，其中可能有未入库的成果。
- `shell/target/` 和 `shell/gen/` 是可再生成的构建目录。清理前先退出程序并确认无需保留开发版入口。项目的 `.pipeline/`、`~/.reda` 和便携版的项目目录包含运行数据，请随项目备份。

## 发布和历史

正式 Git 标签采用 `v主版本.次版本.修订号`。换版命令只更新本地版本字段。打包、创建标签和发布附件分别执行。README 的下载区指向已经发布的程序。

从 [GitHub Releases 的最新版本](https://github.com/Oarf203/Reda/releases/latest)下载当前 Windows 程序与同版校验表。旧版保留标签、源代码、发布说明和原程序摘要。v1.9.0 的 [MP4-FM-R1 原始工程](AI-MP4-FM.md#windows-单文件版与样例包)仍可单独下载。请按对应版本的校验值核对文件，切勿混用历史构建的摘要。

早期版本按当时标识存档。`0.5.2+AH.4` 与 `1.8.4` 对应同一专题修订。v0.5.0 Windows x64 单文件构建的 SHA-256 为 `c977dd8cfa2e31134d85fef92adad3b6bf18749612c47cef1f6420effa545dcc`。

[早期版本记录](HISTORY.md) · [改动编号](CHANGES.md) · [GitHub Releases](https://github.com/Oarf203/Reda/releases) · [返回工作台说明](../README.md)
