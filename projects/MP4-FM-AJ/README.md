# MP4-FM-AJ · 四层自动布线候选

[全部工程](../README.md) · [板级约束](board-constraints.json) · [求解与原生复验记录](../../docs/versions/AJ-AUTOBOARD.md)

这是从 [R1 同步空板](../MP4-FM-R1/engineering/G-9ba5b73babb742d9/)重新计算的第 3 套方案。该候选有 67 个器件、217 个焊盘、46 个网络、321 段走线和 119 个过孔。实物未测，制造仍被阻断。

R1 的 309 段原板、播放器软件和功能文档在 [MP4-FM-R1](../MP4-FM-R1/README.md)。本目录的约束和审查数据与 AJ 候选配套。请勿用 R1 的光绘或检查记录替换 AJ 文件。

## 离线复核

1. 本机已有 `.local/review/index.html` 时可直接打开查板。需要恢复资料时，取 [v1.10.0 审查包](https://github.com/Oarf203/Reda/releases/download/v1.10.0/MP4-FM-AJ-review.zip)，按[校验表](https://github.com/Oarf203/Reda/releases/download/v1.10.0/SHA256SUMS.txt)核对。
2. 将压缩包内 `MP4-FM-AJ/` 的全部内容展开到本目录的 `.local/review/`。保持 31 个文件的结构，首页、说明和 `SHA256SUMS` 位于同一层。原始 ZIP 可放在 `.local/archive/`。
3. 在当前 Reda 仓库根目录运行以下命令。旧包内 README 的示例命令对应当时的源码目录。

```powershell
python -B -X utf8 scripts/acceptance/aj_acceptance.py --verify "projects/MP4-FM-AJ/.local/review"
```

此命令重算已有候选，核对清单和原生回执。预期结果为 `status=PASS`、`tracks=321`、`production=blocked`。新增试版请使用单独的空目录，保留原审查数据。
