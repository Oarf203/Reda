# Reda 项目目录

本目录是 Reda 的默认项目根目录（可用 `REDA_PROJECTS` 更改）。每个项目占用一个独立子目录，项目说明、工程文件、检查记录和制造资料都收纳在各自目录内；工作台运行时产生的 `.pipeline/` 留在对应项目下，不进入版本库。

| 项目 | 说明 | 状态 | 入口 |
|---|---|---|---|
| [MP4-FM-R1](MP4-FM-R1/README.md) | 四层 MP4 播放器与 FM 收音机 | 文件同版核验至 P11，首件未测，未授权生产 | [查板](MP4-FM-R1/docs/board.html) · [可编辑工程](MP4-FM-R1/board/board.eprj3) · [问题记录](MP4-FM-R1/engineering-log.md) |
| [BREATH-555-R3](BREATH-555-R3/README.md) | 单节锂电呼吸灯首件评审版 | 网表与 PCB DRC 通过，实物未验证 | [工程包](BREATH-555-R3.zip) · [制造文件](BREATH-555-R3/fab/) · [验收记录](../docs/验收报告.md) |
| [INV48-CN](INV48-CN/README.md) | 48 W 离网逆变器预研 | R10 主板已布通，整机未验证，禁止投板上电 | [R10 审查记录](INV48-CN/R10/README.md) · [快照核验脚本](INV48-CN/verify_snapshot.py) |

## 目录约定

- 一个项目一个目录，目录名即工作台中的项目名；项目入口统一为 `README.md`。
- 项目自己的需求、规格、工程、检查与交付资料放在项目目录内，不散落到仓库其他位置。
- 发布归档使用 `<项目名>.zip`，与项目目录同级存放。
- 工作台新建的项目也保存在此目录下；`.pipeline/` 等本机运行状态已由 `.gitignore` 忽略。
