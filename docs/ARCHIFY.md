# Reda 本地图解与源码分析

[本地组件](../third_party/archify/README.md) · [Reda 接入文件](FILES.md#archify-本地图解) · [Archify 上游文件说明](architecture/ARCHIFY-FILES.md)

## 从聊天看图

在项目或工序对话上方点 **图解 → 载入本项目工序 → 预览**。显示的是当前界面的工序编号、名称和状态快照，连线表示目录顺序，不代表并行依赖、实际交付或验收。也可以恢复示例，或粘贴下面的 JSON。两种用法都不需要配置模型。

有模型时可问「用框图说明双探头到风扇的控制路径，列出待核对项」。明确请求框图、流程图等图解时，Reda 才会补充回答格式提示。完整答复和历史记录中的 ```archify 围栏会显示为可展开原文的卡片。普通 Markdown 管道表格按文本显示，保留位号定位。流式片段、普通代码、工具回执、用户输入不触发渲染。模型没按格式回答时，可复制 JSON 到「图解」手动修正。

```archify
{
  "type": "architecture",
  "title": "双探头风扇 · 设计意图",
  "nodes": [
    {"id":"sensorA","label":"探头 A"},
    {"id":"sensorB","label":"探头 B"},
    {"id":"mcu","label":"控制器","note":"采样范围待核实"},
    {"id":"fan","label":"风扇接口","note":"驱动方式待确认"}
  ],
  "edges": [
    {"from":"sensorA","to":"mcu","label":"温度 A"},
    {"from":"sensorB","to":"mcu","label":"温度 B"},
    {"from":"mcu","to":"fan","label":"PWM"}
  ]
}
```

- 对话只接收 **workflow** 和 **architecture**。以上四个顶层字段必填。1–32 个节点，0–64 条边；节点 id 以英文字母开头，其后允许英文字母、数字、下划线和短横线，总长不超过 32。节点 note、边 label 可省略。标题、节点名、说明和边名分别限 48、32、48、24 个字符，单行纯文本，不含尖括号。大图、拥挤或长标签未通过排版检查时请拆分。
- 点击预览才会启动本机 Node.js；单次限 20 秒。通过标准输入传递数据，临时目录排版，页面检查通过后提取静态 SVG，仅作为图片显示。预览不向项目写图。对话不接受脚本、文件路径、源码分析、品牌资源或自选输出位置，不开放给模型作为执行工具。
- 点击导出才会按当前项目及代理的写入规则生成新文件，位于项目的 `diagrams/`，不覆盖旧图。SVG 适合贴到报告，HTML 可用外部浏览器打开并交互，Excalidraw 可继续编辑。图解不更新工序状态，不生成 EDA 文件，不算 ERC/DRC、仿真或签核。

## 本地文件与完整图型

在仓库根目录运行，需 Python 3.11+ 和本机 Node.js 18+，不需要 npm 安装。可用 `REDA_NODE` 指定 Node 可执行文件绝对路径。使用已有目录和新文件名：

```powershell
python -m reda.engine archify validate third_party/archify/examples/review.workflow.json
python -m reda.engine archify render third_party/archify/examples/review.workflow.json review.svg dark
python -m reda.engine archify render third_party/archify/examples/review.archify.md guide.html
python -m reda.engine archify check guide.html
```

CLI 使用 [Archify 原生格式](../third_party/archify/archify/examples/)，不是对话简写。支持架构、流程、时序、数据流、生命周期、实体关系、类、树、时间线和瀑布图。原生图可导出 `.svg` 或 `.excalidraw`（可选 light/dark），也可以导出交互式 `.html`。说明页 explainer、[.archify.md](../third_party/archify/examples/review.archify.md) 支持表格和嵌图，仅导出 HTML。文件模式能解析关联文件，**只处理自己信任的输入**；不要把未经核对的模型输出直接交给文件模式。`check` 检查图解页面结构，不是任意 HTML 安全检查。

## 源码依赖分析

仅由用户从本地 CLI 指定源码目录，输出放在源码目录外。不会自动对打开的项目做扫描。

```powershell
python -m reda.engine archify analyze reda/core core-report.json py
python -m reda.engine archify analyze shell shell-report.json rust
python -m reda.engine archify analyze .\firmware firmware-report.json cpp
```

上面的 Rust 示例可能返回 `partial`：Reda 的 `shell/build.rs` 和 `target/` 生成文件不在默认源码分析范围。请在报告中查看 `facts.languageScope.excludedFiles` 和 `excludedTargets`，区分范围排除与解析失败。

- 分析器：`py / ts / java / kotlin / go / rust / c / cpp`。混合项目建议逐种显式指定。Go 需本机 Go SDK。Rust 在包含 Cargo.toml 的目录上分析，编译的是随附的解析辅助程序，不是目标软件。首次在新机器使用 Rust 时，须预备锁定依赖。普通分析只用离线缓存。
- C 与 C++ 需在源码根目录提供 `compile_commands.json` 并明确指定 `c` 或 `cpp`。依次使用 `ARCHIFY_CPP_PYTHON`、仓库内独立环境 `.venv/archify` 或当前 Python。若自行安装 LLVM，需匹配 Python 绑定，必要时设置 `ARCHIFY_LIBCLANG`。子进程启用 Python UTF-8，支持中文路径。

新机器按需准备，**下面的命令可能联网**，已有相应环境时无需重复运行：

```powershell
cargo fetch --locked --manifest-path third_party/archify/archify/modules/code-analysis/extract/rust/Cargo.toml
python -m venv .venv/archify
.venv\archify\Scripts\python.exe -m pip install libclang==18.1.1
```

结果包含静态事实 `facts`、模块依赖图 `graph`、诊断 `findings` 和覆盖摘要 `coverage`。有解析错误、未解析编译单元、文件被排除、模块缺失或没有文件时报告为 `partial`，已有结果保留。退出码 0 表示命令正常完成，1 表示覆盖不完整或页面检查不通过，2 表示请求或执行失败。**分析成功不表示工程无问题**：仍需检查未解析引用、规则覆盖、诊断和所选语言。报告省略 `sourceText`，仍可能含路径、标识符、源码片段和构建元数据，分享前需自行审查。

## 开发与验证

[本地核心与许可证](../third_party/archify/README.md)随源码保留。便携构建按清单校验并收集运行文件，不打包开发环境和 Cargo 缓存。源码运行时默认使用本机 Node；构建时加 `--node-dir` 指向含 node.exe、LICENSE 的可信 Windows Node 解压目录，可把运行时随包附带。v0.5.0 的 Windows 单文件版已附带 Node 24（MIT 许可证随包保留）。没有 Node 时，聊天和表格仍可用，图解保留原文并提示所需依赖。

```powershell
node --test tests/ui/test-archify-ui.mjs tests/ui/test-chat.mjs
node --test third_party/archify/test/core.test.mjs third_party/archify/test/browser.test.mjs
$env:REDA_ARCHIFY_NATIVE='1'  # 已准备 Rust、libclang 时才打开
python -B -X utf8 scripts/isolated_regression.py test_archify
```
