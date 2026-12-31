# Reda 项目目录

开发版默认在本目录读取项目。Windows 单文件版默认使用 `%LOCALAPPDATA%\Reda\projects`，两者均可用 `REDA_PROJECTS` 更改。每个项目占用一个独立子目录，项目说明、工程文件、检查记录和制造资料都收纳在各自目录内；工作台运行时产生的 `.pipeline/` 留在对应项目下，不进入版本库。

| 项目 | 说明 | 状态 | 入口 |
|---|---|---|---|
| [MP4-FM-R1](MP4-FM-R1/README.md) | 四层 MP4 播放器与 FM 收音机 | 文件同版核验至 P11，首件未测，未授权生产 | [查板](MP4-FM-R1/docs/board.html) · [可编辑工程](MP4-FM-R1/board/board.eprj3) · [问题记录](MP4-FM-R1/engineering-log.md) |
| [BREATH-555-R3](BREATH-555-R3/README.md) | 单节锂电呼吸灯首件评审版 | 网表与 PCB DRC 通过，实物未验证 | [工程包](BREATH-555-R3.zip) · [制造文件](BREATH-555-R3/fab/) · [验收记录](../docs/proofs/验收报告.md) |
| [INV48-CN](INV48-CN/README.md) | 48 W 离网逆变器预研 | R10 主板已布通，整机未验证，禁止投板上电 | [R10 审查记录](INV48-CN/R10/README.md) · [快照核验脚本](INV48-CN/verify_snapshot.py) |

## MP4 工程的版本区别

- [R1 原始项目](MP4-FM-R1/README.md)的 `board/` 中是 309 段布线板，`engineering/` 中是同步空板。
- [AJ 自动生成的候选](../docs/versions/AJ-AUTOBOARD.md)从同步空板重新计算，含 321 段走线。请用独立的[审查包](https://github.com/Oarf203/Reda/releases/download/v1.10.0/MP4-FM-AJ-review.zip)复核，保留 R1 目录和快照原样。

## 核对原始文件

工程回执按原始字节核验，换行变化也会影响结果。[R3 的检出规则](.gitattributes)放在工程外，避免将额外文件计入快照。MP4 和逆变器分别沿用各自的 [MP4 规则](MP4-FM-R1/.gitattributes)与[逆变器规则](INV48-CN/.gitattributes)。

| 归档 | AM 整理时与仓库的比对结果 | 复核建议 |
|---|---|---|
| [MP4-FM-R1.zip](https://github.com/Oarf203/Reda/releases/download/v1.9.0/MP4-FM-R1.zip) | 包内 `Reda-MP4-FM-R1/projects/MP4-FM-R1/` 的 114 个文件与 [R1 目录](MP4-FM-R1/)逐字节相同，包括摘要清单本身。包中另带当时的引擎与模板。 | [项目校验](MP4-FM-R1/checks/verify_project.py)读取清单，核对其余 113 个文件。 |
| [BREATH-555-R3.zip](BREATH-555-R3.zip) | 19 个文件中 13 个逐字节相同。原理图 `P5.esch2` 和 `checks/` 里的 `intent.json`、`netlist.json`、`pcb.js.json`、`review.json`、`sch.js.json` 仅有 CRLF 与 LF 的差异。 | 保留历史 ZIP 的原始字节。复跑仓库验收时直接使用 [R3 目录](BREATH-555-R3/)，避免用解压结果覆盖。 |

运行 `python -B scripts/isolated_regression.py test_v_acceptance` 可以同时检查 R3 和 R10 的回放条件。旧工作区若出现摘要不符，先保留改动并用全新检出副本比对。原生工程请保持板文件、图页和配置目录完整。

## 目录约定

- 一个项目一个目录，目录名即工作台中的项目名；项目入口统一为 `README.md`。
- 项目自己的需求、规格、工程、检查与交付资料放在项目目录内，不散落到仓库其他位置。
- 已入库的工程归档与项目目录同级。单独分发的大型附件见 [GitHub Releases](https://github.com/Oarf203/Reda/releases)。
- 工作台新建的项目也保存在此目录下；`.pipeline/` 等本机运行状态已由 `.gitignore` 忽略。
