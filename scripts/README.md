# 维护、评测与验收

[返回首页](../README.md) · [脚本逐项说明](../docs/FILES.md#评测脚本与基线) · [测试分组](../tests/README.md) · [专题与版本](../docs/versions/README.md)

以下命令从仓库根目录运行。日常检查和打包入口在本目录，按专题复验的程序在 [acceptance](acceptance/)，界面与桌面测试分别在 [tests/ui](../tests/ui/) 和 [tests/desktop](../tests/desktop/)。

## 日常检查

| 目的 | 命令 | 执行范围 |
|---|---|---|
| 检查逐文件索引、相对链接、上游摘要和页面资源 | `python -B -X utf8 scripts/check_repository.py` | 只读，文件范围取自 Git 索引 |
| 检查尚未暂存的文件移动 | `python -B -X utf8 scripts/check_repository.py --worktree` | 包含未被忽略的新文件，排除已删除的路径，不改动暂存区 |
| 检查引擎、桌面、锁文件和首页版本 | `python -B scripts/release_version.py --check` | 只读 |
| 检查模块依赖边界 | `python -B scripts/check_architecture.py` | Python 静态分析 |
| 前端交互和 JavaScript 语法 | `python -B scripts/isolated_regression.py --ui` | 本地 Node.js，不启动桌面 |
| 引擎、基准和采样 | `python -B -X utf8 scripts/isolated_regression.py --all` | 临时项目和配置 |
| 主代理与技能 | `python -B -X utf8 -m scripts.agent_eval`，加 `--skills` 测技能 | 默认使用离线样例 |

## 复验一个版本

| 专题 | 入口 | 要确认的内容 |
|---|---|---|
| V、W | [回放程序](acceptance/vw_acceptance.py) · [操作记录](../docs/versions/VW-ACCEPTANCE.md) | R3、R10 工程与反例，预览耗时 |
| AA | [求解](acceptance/aa_acceptance.py) · [故障回放](acceptance/aa_faults.py) · [RVP-02](../docs/versions/RVP-02.md) | 求解边界和独立复核 |
| AJ | [候选复核](acceptance/aj_acceptance.py) · [查板页](acceptance/aj_plots.py) · [参数说明](../docs/versions/AJ-AUTOBOARD.md) | 已解压的审查目录用 `--verify`，`--native` 会调用原生工具并创建副本 |
| AK | [交付复核](acceptance/ak_acceptance.py) · [操作记录](../docs/versions/AK-TRACE.md) | `python -B -X utf8 scripts/acceptance/ak_acceptance.py`。加 `--review-zip` 和 AJ 原始压缩包路径可核对候选 |
| AL | [学堂](../tests/ui/test-learning.mjs) · [桌面交互](../tests/desktop/test-workbench.mjs) | 学习进度、认网、答题与画布回跳 |

专题模块命令改用 `python -B -m scripts.acceptance.模块名`。例如 `python -B -X utf8 -m scripts.acceptance.rvp02`。可按[旧路径](../docs/versions/AM-paths.csv)查找迁移后的入口。

## 需要单独准备的操作

- [真实模型取样](model_samples.py)和 [agent_eval](agent_eval.py) 的 `--live` 会请求供应商，先确认外发范围与费用。
- [原生工具检查](check-native.py)、[FreeCAD 宏](RedaPCB.FCMacro)与[桌面联测](../tests/README.md#桌面与外部工具)按实际工具环境执行。需要写入的实验使用独立副本。
- [版本同步](release_version.py)的 `--set` 会改源码版本字段。[便携构建](build-portable.py)会编译程序、获取依赖并写入输出目录。详见[版本和发布说明](../docs/VERSIONING.md#打包与清理)。
