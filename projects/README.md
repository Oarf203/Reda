# PCB 工程目录

[Reda 首页](../README.md) · [软件文档](../docs/README.md) · [通用测试输入](../examples/README.md)

每个工程或独立候选占一个目录。先按板名和版次选工程，再从该目录查原理图、PCB、物料、制造文件和检查记录。需要编辑时请复制整份原生工程，保留清单、图页、板文件及配置的相对位置。

| 工程 | 设计与状态 | 常用入口 |
|---|---|---|
| [BREATH-555-R3](BREATH-555-R3/README.md) | 单节锂电呼吸灯。供电和铜环预检未通过，禁止据此投板或上电。 | [可编辑工程](BREATH-555-R3/BREATH-555-R3/BREATH-555-R3.eprj3) · [验收](BREATH-555-R3/docs/验收报告.md) · [制造文件](BREATH-555-R3/fab/) · [早期版本](BREATH-555-R3/history/early/) |
| [INV48-CN](INV48-CN/README.md) | 48 W 离网逆变器。R10 主板布线预研，整机未测，禁止投板、上电或并网。 | [R10 评审](INV48-CN/R10/README.md) · [查板](INV48-CN/R10/review.html) · [初版需求](INV48-CN/history/initial-spec/README.md) |
| [MP4-FM-R1](MP4-FM-R1/README.md) | 播放器与收音机原板，309 段走线。首件未测，未授权生产。 | [查板](MP4-FM-R1/docs/board.html) · [可编辑工程](MP4-FM-R1/board/board.eprj3) · [问题记录](MP4-FM-R1/engineering-log.md) |
| [MP4-FM-AJ](MP4-FM-AJ/README.md) | 四层自动布线候选，321 段走线。仅供审查，未授权生产。 | [板级约束](MP4-FM-AJ/board-constraints.json) · [取得审查包与核验](MP4-FM-AJ/README.md#离线复核) |

## MP4 工程的版本区别

R1 的 [board/](MP4-FM-R1/board/) 是原板，[engineering/](MP4-FM-R1/engineering/) 是生成候选的同步空板。AJ 在这块空板上重新布局布线。两版的 PCB、光绘、钻孔和检查回执须各自配套，不能互换。

## 核对原始文件

- [R1 发行附件](https://github.com/Oarf203/Reda/releases/download/v1.9.0/MP4-FM-R1.zip)内的工程目录与仓库的 114 个文件逐字节一致。运行[校验脚本](MP4-FM-R1/checks/verify_project.py)可复核摘要表中的 113 份文件。发行附件另含当时的 Reda 源码和模板。
- [R3 历史评审包](BREATH-555-R3/archive/BREATH-555-R3.zip)保留 19 个原始文件。与当前工程相比，11 份一致，原理图和 5 份检查记录仅换行不同，说明和复核脚本已更新。回放请使用当前工程目录。新版脚本只向工程内的 `out/` 写入新包。
- 原生回执按文件字节核验。检出规则见 [R3](.gitattributes)、[R1](MP4-FM-R1/.gitattributes)、[AJ](MP4-FM-AJ/.gitattributes) 与 [INV48-CN](INV48-CN/.gitattributes)。R3 和 R10 可在仓库根目录运行 `python -B scripts/isolated_regression.py test_v_acceptance` 联合复核。

## 目录约定

- 开发版默认使用本目录，Windows 单文件版默认使用 `%LOCALAPPDATA%\Reda\projects`，均可通过 `REDA_PROJECTS` 更改。新建工程默认只在本机保存。
- 同一工程的需求、设计、检查输入和输出都留在该工程下。旧版资料放 `history/`，原始工程包放 `archive/`。已发布的工程按原有结构保存。
- 样板的本机补充资料放 `.local/`，本机生成结果放 `out/`，工作台状态保留在 `.pipeline/`。这些目录不随源码提交。若本机有 `本机项目.md`，可由它直接打开本地资料。
- 软件的通用工具、测试代码与跨工程验收留在 Reda。发行校验表绑定的附件保留在对应发行版本中。自动参考检索只从内置样板、当前工程和显式配置的参考库取材。
