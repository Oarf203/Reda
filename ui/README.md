# 工作台与硬件学堂

[返回首页](../README.md) · [工作台操作](../docs/guides/WORKBENCH.md) · [逐文件说明](../docs/FILES.md#界面) · [界面测试](../tests/ui/)

## 两个入口

- [index.html](index.html) 由 [Tauri 桌面程序](../shell/src/main.rs) 加载。用 [app.js](app.js) 查操作入口，[state.js](state.js) 查当前项目、代理、草稿与运行状态。
- [learn.html](learn.html) 可以离线使用。下载源码后保留整个 `ui/`，在本机双击页面。GitHub 文件页只展示源码。基于真实焊盘的认网题需要在桌面工作台选中器件。

## 按功能修改

| 目录 | 从哪里读 | 如何验证 |
|---|---|---|
| [workspace](workspace/) | [工作台与项目](workspace/workbench.js)、[模型](workspace/providers.js)、[安全中心](workspace/security.js)、[命令面板](workspace/palette.js) | [状态与切换](../tests/ui/test-ui-state.mjs) |
| [chat](chat/) | [输入与回复](chat/chat.js)、[历史](chat/chat-history.js)、[来路](chat/turn-inspector.js)、[交付](chat/turn-deliveries.js)、[图解](chat/archify.js) | [聊天](../tests/ui/test-chat.mjs) · [图解](../tests/ui/test-archify-ui.mjs) |
| [engineering](engineering/) | [画布](engineering/canvas.js)、[板图](engineering/boardview.js)、[四层候选](engineering/autoboard.js)、[实时 EDA](engineering/gateway.js) | [四层板](../tests/ui/test-autoboard.mjs) · [网关](../tests/ui/test-gateway.mjs) |
| [learning](learning/) | [课程与题目](learning/hardware-lessons.js)、[实验计算](learning/hardware-labs.js)、[电路示意图](learning/hardware-figures.js)、[阅读与回图](learning/learning.js) | [课程与实验](../tests/ui/test-learning.mjs) · [学堂验收](../docs/versions/AL-LEARNING.md) |
| [themes](themes/) | [玻璃](themes/glass.css)、[像素](themes/pixel.css)、[方舟](themes/ark.css)。基础配色见 [tokens.css](tokens.css)，窗口布局见 [layout.css](layout.css) | [主题截图](../docs/proofs/screenshots/) |

这些页面按 HTML 标签顺序加载普通脚本。调整课程依赖时同步核对两个入口。CSS 中的图片路径以样式文件为起点。新增文件加入 Git 索引后，在仓库根目录运行以下命令。

```powershell
python -B -X utf8 scripts/check_repository.py
python -B -X utf8 scripts/isolated_regression.py --ui
```

验证桌面交互、草稿和焦点恢复时再运行[桌面联测](../tests/README.md#桌面与外部工具)。
