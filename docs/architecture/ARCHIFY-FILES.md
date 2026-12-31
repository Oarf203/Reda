# Archify 上游文件说明

[返回 Reda 逐文件说明](../FILES.md#archify-本地图解) · [本地图解](../ARCHIFY.md) · [组件说明](../../third_party/archify/README.md) · [上游清单与摘要](../../third_party/archify/UPSTREAM.json)

本页逐项说明从 `tt-a1i/archify` 3.4.0 提取的文件。路径以 [third_party/archify](../../third_party/archify/) 为起点。Reda 自己的桥接代码、命令入口、中文示例和测试见[主索引](../FILES.md#archify-本地图解)。

## 查阅方法

- 查看一张图怎样产生，先从[格式与示例](#图形格式与示例)找输入，再找相应的渲染模块。多种图形共享连线、标签、几何计算和导出工具。
- 查语言支持时，区分提取器源码、分析依赖和实际运行环境。文件收录不保证本机具备所有编译器和运行库。
- 下表中的 **提取时调整** 对应来源清单里另存 `upstreamSha256` 的四项。运行 [仓库检查](../../scripts/check_repository.py)核对本页覆盖范围与本地文件摘要。更新上游时一并检查原许可、来源和调整原因。

| 分区 | 文件数 |
|---|---:|
| [来源、入口与浏览器复查](#来源入口与浏览器复查) | 11 |
| [图形格式与示例](#图形格式与示例) | 25 |
| [语言和界面文案](#语言和界面文案) | 12 |
| [图文说明与页面生成](#图文说明与页面生成) | 26 |
| [Pele 图表依赖](#pele-图表依赖) | 23 |
| [架构图的布局和连线](#架构图的布局和连线) | 41 |
| [流程图与数据流图](#流程图与数据流图) | 38 |
| [关系、时序与层次图](#关系时序与层次图) | 30 |
| [共用渲染和导出能力](#共用渲染和导出能力) | 53 |
| [源码分析的核心和规则](#源码分析的核心和规则) | 35 |
| [报告导入与数据约束](#报告导入与数据约束) | 18 |
| [多语言源码提取](#多语言源码提取) | 43 |
| [Python 提取与解析器来源](#python-提取与解析器来源) | 34 |
| [查看器源码与样式](#查看器源码与样式) | 38 |
| **合计** | **427** |

## 来源、入口与浏览器复查

| 上游相对路径 | 用途 |
|---|---|
| [`archify/LICENSE`](../../third_party/archify/archify/LICENSE) | Archify 的 Apache 2.0 许可全文。 |
| [`archify/LICENSE-MIT`](../../third_party/archify/archify/LICENSE-MIT) | 存档的 MIT 许可文本，保留早期代码授权依据。 |
| [`archify/NOTICE`](../../third_party/archify/archify/NOTICE) | 上游版权、归属和附加声明。 |
| [`archify/THIRD_PARTY_NOTICES.md`](../../third_party/archify/archify/THIRD_PARTY_NOTICES.md) | 上游引用的第三方组件与许可证清单。 |
| [`archify/assets/JetBrainsMono-OFL.txt`](../../third_party/archify/archify/assets/JetBrainsMono-OFL.txt) | JetBrains Mono 字体的开放字体许可。 |
| [`archify/assets/template.html`](../../third_party/archify/archify/assets/template.html) | 生成后的查看器 HTML 模板，包含页面样式与交互代码。 |
| [`archify/bin/update-notice.mjs`](../../third_party/archify/archify/bin/update-notice.mjs) | **提取时调整**　本地提取版保留接口，停用更新查询。 |
| [`archify/bin/visual-check-browser.mjs`](../../third_party/archify/archify/bin/visual-check-browser.mjs) | 组织浏览器启动、连接和现场渲染检查。 |
| [`archify/bin/visual-check-constants.mjs`](../../third_party/archify/archify/bin/visual-check-constants.mjs) | 统一视觉检查用的约束常量。 |
| [`archify/bin/visual-check-metrics.mjs`](../../third_party/archify/archify/bin/visual-check-metrics.mjs) | 从页面与图元测量结果计算视觉检查指标。 |
| [`archify/scripts/check-render-output.mjs`](../../third_party/archify/archify/scripts/check-render-output.mjs) | 核验渲染产物的结构、可视区域与图元信息。 |

## 图形格式与示例

| 上游相对路径 | 用途 |
|---|---|
| [`archify/schemas/README.md`](../../third_party/archify/archify/schemas/README.md) | 说明图形输入的结构约束与各类定义。 |
| [`archify/schemas/common.schema.json`](../../third_party/archify/archify/schemas/common.schema.json) | 节点、样式和通用字段的共享定义。 |
| [`archify/schemas/workflow.schema.json`](../../third_party/archify/archify/schemas/workflow.schema.json) | 工作流图的输入结构和字段约束。 |
| [`archify/examples/agent-tool-call.workflow.json`](../../third_party/archify/archify/examples/agent-tool-call.workflow.json) | 代理与工具调用步骤示例。 |
| [`archify/schemas/dataflow.schema.json`](../../third_party/archify/archify/schemas/dataflow.schema.json) | 数据流图的输入结构和字段约束。 |
| [`archify/examples/product-analytics.dataflow.json`](../../third_party/archify/archify/examples/product-analytics.dataflow.json) | 产品分析各阶段间的数据传送示例。 |
| [`archify/schemas/lifecycle.schema.json`](../../third_party/archify/archify/schemas/lifecycle.schema.json) | 生命周期图的输入结构和字段约束。 |
| [`archify/examples/agent-run.lifecycle.json`](../../third_party/archify/archify/examples/agent-run.lifecycle.json) | 代理执行状态及其迁移示例。 |
| [`archify/schemas/sequence.schema.json`](../../third_party/archify/archify/schemas/sequence.schema.json) | 时序图的输入结构和字段约束。 |
| [`archify/examples/cache-miss-request.sequence.json`](../../third_party/archify/archify/examples/cache-miss-request.sequence.json) | 缓存未命中时的请求和应答示例。 |
| [`archify/schemas/erd.schema.json`](../../third_party/archify/archify/schemas/erd.schema.json) | 实体关系图的输入结构和字段约束。 |
| [`archify/examples/orders.erd.json`](../../third_party/archify/archify/examples/orders.erd.json) | 订单、字段与实体关联示例。 |
| [`archify/schemas/class.schema.json`](../../third_party/archify/archify/schemas/class.schema.json) | 类图的输入结构和字段约束。 |
| [`archify/examples/payments.class.json`](../../third_party/archify/archify/examples/payments.class.json) | 支付相关类型、成员和关系示例。 |
| [`archify/schemas/tree.schema.json`](../../third_party/archify/archify/schemas/tree.schema.json) | 树形图的输入结构和字段约束。 |
| [`archify/examples/payment-platform.tree.json`](../../third_party/archify/archify/examples/payment-platform.tree.json) | 支付平台的父子层次结构示例。 |
| [`archify/schemas/waterfall.schema.json`](../../third_party/archify/archify/schemas/waterfall.schema.json) | 瀑布图的输入结构和字段约束。 |
| [`archify/examples/checkout-request.waterfall.json`](../../third_party/archify/archify/examples/checkout-request.waterfall.json) | 结账请求的时间与依赖关系示例。 |
| [`archify/schemas/timeline.schema.json`](../../third_party/archify/archify/schemas/timeline.schema.json) | 时间线图的输入结构和字段约束。 |
| [`archify/examples/payment-incident.timeline.json`](../../third_party/archify/archify/examples/payment-incident.timeline.json) | 支付事件的时间顺序示例。 |
| [`archify/schemas/explainer.schema.json`](../../third_party/archify/archify/schemas/explainer.schema.json) | 图文说明图的输入结构和字段约束。 |
| [`archify/examples/delivery.explainer.json`](../../third_party/archify/archify/examples/delivery.explainer.json) | 交付主题的多段图文说明示例。 |
| [`archify/schemas/architecture.schema.json`](../../third_party/archify/archify/schemas/architecture.schema.json) | 架构图的输入结构和字段约束。 |
| [`archify/examples/web-app.architecture.json`](../../third_party/archify/archify/examples/web-app.architecture.json) | Web 应用的组件与连线布局示例。 |
| [`archify/examples/web-app-auto.architecture.json`](../../third_party/archify/archify/examples/web-app-auto.architecture.json) | Web 应用的自动布局输入，可与指定布局版本对照。 |

## 语言和界面文案

| 上游相对路径 | 用途 |
|---|---|
| [`archify/locales/README.md`](../../third_party/archify/archify/locales/README.md) | 翻译文件的组织方式与维护说明。 |
| [`archify/locales/manifest.json`](../../third_party/archify/archify/locales/manifest.json) | 可用语言和翻译资源清单。 |
| [`archify/locales/ar.json`](../../third_party/archify/archify/locales/ar.json) | 阿拉伯语查看器与图解界面文案。 |
| [`archify/locales/en.json`](../../third_party/archify/archify/locales/en.json) | 英语查看器与图解界面文案。 |
| [`archify/locales/es.json`](../../third_party/archify/archify/locales/es.json) | 西班牙语查看器与图解界面文案。 |
| [`archify/locales/ja.json`](../../third_party/archify/archify/locales/ja.json) | 日语查看器与图解界面文案。 |
| [`archify/locales/ko.json`](../../third_party/archify/archify/locales/ko.json) | 韩语查看器与图解界面文案。 |
| [`archify/locales/pt-BR.json`](../../third_party/archify/archify/locales/pt-BR.json) | 巴西葡萄牙语查看器与图解界面文案。 |
| [`archify/locales/ru.json`](../../third_party/archify/archify/locales/ru.json) | 俄语查看器与图解界面文案。 |
| [`archify/locales/th.json`](../../third_party/archify/archify/locales/th.json) | 泰语查看器与图解界面文案。 |
| [`archify/locales/zh-CN.json`](../../third_party/archify/archify/locales/zh-CN.json) | 简体中文查看器与图解界面文案。 |
| [`archify/locales/zh-TW.json`](../../third_party/archify/archify/locales/zh-TW.json) | 繁体中文查看器与图解界面文案。 |

## 图文说明与页面生成

| 上游相对路径 | 用途 |
|---|---|
| [`archify/explainer/parse.mjs`](../../third_party/archify/archify/explainer/parse.mjs) | 解析图文说明的原始输入与段落。 |
| [`archify/explainer/prepare.mjs`](../../third_party/archify/archify/explainer/prepare.mjs) | 在生成前检查内容预算、替换规则、输入与诊断。 |
| [`archify/explainer/validate.mjs`](../../third_party/archify/archify/explainer/validate.mjs) | 校验解析后的说明结构。 |
| [`archify/explainer/writing.mjs`](../../third_party/archify/archify/explainer/writing.mjs) | 检查说明文案，给出写作诊断。 |
| [`archify/explainer/inline.mjs`](../../third_party/archify/archify/explainer/inline.mjs) | 解析和转义行内文字，生成对应的 HTML。 |
| [`archify/explainer/diff.mjs`](../../third_party/archify/archify/explainer/diff.mjs) | 解析说明文中的差异片段。 |
| [`archify/explainer/sources.mjs`](../../third_party/archify/archify/explainer/sources.mjs) | 解析引用材料，识别敏感输入并复查需保留的图表。 |
| [`archify/explainer/revision.mjs`](../../third_party/archify/archify/explainer/revision.mjs) | 计算说明文的修订标识。 |
| [`archify/explainer/chart-series.mjs`](../../third_party/archify/archify/explainer/chart-series.mjs) | 规划图表序列与系列数据。 |
| [`archify/explainer/charts.mjs`](../../third_party/archify/archify/explainer/charts.mjs) | 将说明文里的图表数据编译成可展示内容。 |
| [`archify/explainer/diagrams.mjs`](../../third_party/archify/archify/explainer/diagrams.mjs) | 编译嵌入图形，生成出错位置和保留图形的诊断。 |
| [`archify/explainer/diagram-worker.mjs`](../../third_party/archify/archify/explainer/diagram-worker.mjs) | 在独立工作进程中执行嵌入图形的渲染任务。 |
| [`archify/explainer/layout.mjs`](../../third_party/archify/archify/explainer/layout.mjs) | 计算图文面板位置，识别引导阅读面板。 |
| [`archify/explainer/page-bundle.mjs`](../../third_party/archify/archify/explainer/page-bundle.mjs) | 组合独立页面的阅读与导出资源。 |
| [`archify/explainer/render.mjs`](../../third_party/archify/archify/explainer/render.mjs) | 生成图文说明及可移植的输出包。 |
| [`archify/explainer/check.mjs`](../../third_party/archify/archify/explainer/check.mjs) | 扫描 HTML、页面标记和内嵌图形，复查生成内容。 |
| [`archify/explainer/image.css`](../../third_party/archify/archify/explainer/image.css) | 说明文中图像的显示样式。 |
| [`archify/explainer/reader.css`](../../third_party/archify/archify/explainer/reader.css) | 图文阅读器的页面样式。 |
| [`archify/explainer/reader.js`](../../third_party/archify/archify/explainer/reader.js) | 图文阅读器在浏览器中的交互逻辑。 |
| [`archify/renderers/explainer/render-explainer.mjs`](../../third_party/archify/archify/renderers/explainer/render-explainer.mjs) | 启动说明文渲染，衔接输入、页面生成和输出。 |
| [`archify/story/native-motion.js`](../../third_party/archify/archify/story/native-motion.js) | 故事页面的浏览器动画与播放控制。 |
| [`archify/story/output.mjs`](../../third_party/archify/archify/story/output.mjs) | 故事页面的输出组织与检查。 |
| [`archify/story/vendor/README.md`](../../third_party/archify/archify/story/vendor/README.md) | 记录 HTML 解析依赖的来源及提取方式。 |
| [`archify/story/vendor/entities-LICENSE.txt`](../../third_party/archify/archify/story/vendor/entities-LICENSE.txt) | HTML 实体编解码依赖的许可。 |
| [`archify/story/vendor/parse5-LICENSE.txt`](../../third_party/archify/archify/story/vendor/parse5-LICENSE.txt) | parse5 解析器的许可。 |
| [`archify/story/vendor/html-parser.mjs`](../../third_party/archify/archify/story/vendor/html-parser.mjs) | 故事输出处理中使用的本地 HTML 解析器。 |

## Pele 图表依赖

| 上游相对路径 | 用途 |
|---|---|
| [`archify/explainer/vendor/pele/LICENSE`](../../third_party/archify/archify/explainer/vendor/pele/LICENSE) | Pele 图表引擎的许可证。 |
| [`archify/explainer/vendor/pele/README.md`](../../third_party/archify/archify/explainer/vendor/pele/README.md) | 记录引入版本、打包来源和分块。 |
| [`archify/explainer/vendor/pele/core.js`](../../third_party/archify/archify/explainer/vendor/pele/core.js) | 本地绘图核心和图表类型调度。 |
| [`archify/explainer/vendor/pele/diagrams/pie.js`](../../third_party/archify/archify/explainer/vendor/pele/diagrams/pie.js) | 饼图模块的导出入口，加载 MSKIJHB2 等分块。 |
| [`archify/explainer/vendor/pele/chunks/MSKIJHB2.js`](../../third_party/archify/archify/explainer/vendor/pele/chunks/MSKIJHB2.js) | 饼图对应的解析与绘制实现分块。 |
| [`archify/explainer/vendor/pele/diagrams/quadrantChart.js`](../../third_party/archify/archify/explainer/vendor/pele/diagrams/quadrantChart.js) | 象限图模块的导出入口，加载 42UTT654 等分块。 |
| [`archify/explainer/vendor/pele/chunks/42UTT654.js`](../../third_party/archify/archify/explainer/vendor/pele/chunks/42UTT654.js) | 象限图对应的解析与绘制实现分块。 |
| [`archify/explainer/vendor/pele/diagrams/radar.js`](../../third_party/archify/archify/explainer/vendor/pele/diagrams/radar.js) | 雷达图模块的导出入口，加载 UKSIWDDN 等分块。 |
| [`archify/explainer/vendor/pele/chunks/UKSIWDDN.js`](../../third_party/archify/archify/explainer/vendor/pele/chunks/UKSIWDDN.js) | 雷达图对应的解析与绘制实现分块。 |
| [`archify/explainer/vendor/pele/diagrams/sankey.js`](../../third_party/archify/archify/explainer/vendor/pele/diagrams/sankey.js) | 桑基图模块的导出入口，加载 UPTXNAXN 等分块。 |
| [`archify/explainer/vendor/pele/chunks/UPTXNAXN.js`](../../third_party/archify/archify/explainer/vendor/pele/chunks/UPTXNAXN.js) | 桑基图对应的解析与绘制实现分块。 |
| [`archify/explainer/vendor/pele/diagrams/venn.js`](../../third_party/archify/archify/explainer/vendor/pele/diagrams/venn.js) | 韦恩图模块的导出入口，加载 EEIX5ZYH 等分块。 |
| [`archify/explainer/vendor/pele/chunks/EEIX5ZYH.js`](../../third_party/archify/archify/explainer/vendor/pele/chunks/EEIX5ZYH.js) | 韦恩图对应的解析与绘制实现分块。 |
| [`archify/explainer/vendor/pele/diagrams/xychart.js`](../../third_party/archify/archify/explainer/vendor/pele/diagrams/xychart.js) | 直角坐标图模块的导出入口，加载 L4LY553T 等分块。 |
| [`archify/explainer/vendor/pele/chunks/L4LY553T.js`](../../third_party/archify/archify/explainer/vendor/pele/chunks/L4LY553T.js) | 直角坐标图对应的解析与绘制实现分块。 |
| [`archify/explainer/vendor/pele/chunks/3DKXF73K.js`](../../third_party/archify/archify/explainer/vendor/pele/chunks/3DKXF73K.js) | 饼图和雷达图共享的词法模式与标记处理。 |
| [`archify/explainer/vendor/pele/chunks/DKTLEL5E.js`](../../third_party/archify/archify/explainer/vendor/pele/chunks/DKTLEL5E.js) | 图表最大宽度、边距和尺寸适配。 |
| [`archify/explainer/vendor/pele/chunks/EJ5KOXYD.js`](../../third_party/archify/archify/explainer/vendor/pele/chunks/EJ5KOXYD.js) | 解析 YAML 行内容、缩进和配置值并报告无效输入。 |
| [`archify/explainer/vendor/pele/chunks/GUJTEFZK.js`](../../third_party/archify/archify/explainer/vendor/pele/chunks/GUJTEFZK.js) | 识别空白、数字等输入字符。 |
| [`archify/explainer/vendor/pele/chunks/IZOKQ2GT.js`](../../third_party/archify/archify/explainer/vendor/pele/chunks/IZOKQ2GT.js) | 图形样式、文本转义和尺寸处理的共享实现。 |
| [`archify/explainer/vendor/pele/chunks/RVARI57O.js`](../../third_party/archify/archify/explainer/vendor/pele/chunks/RVARI57O.js) | 象限图和直角坐标图共用的字符序列比较。 |
| [`archify/explainer/vendor/pele/chunks/XTDUIGUI.js`](../../third_party/archify/archify/explainer/vendor/pele/chunks/XTDUIGUI.js) | 带行列位置的错误对象、片段和解析辅助。 |
| [`archify/explainer/vendor/pele/chunks/YAYTP6L5.js`](../../third_party/archify/archify/explainer/vendor/pele/chunks/YAYTP6L5.js) | 图表识别、配置与渲染分派的公共分块。 |

## 架构图的布局和连线

| 上游相对路径 | 用途 |
|---|---|
| [`archify/renderers/architecture/render-architecture.mjs`](../../third_party/archify/archify/renderers/architecture/render-architecture.mjs) | 架构图的文件渲染入口。 |
| [`archify/renderers/architecture/architecture-compiler.mjs`](../../third_party/archify/archify/renderers/architecture/architecture-compiler.mjs) | 编译架构图输入，串联布局、寻路和输出。 |
| [`archify/renderers/architecture/architecture-boundaries.mjs`](../../third_party/archify/archify/renderers/architecture/architecture-boundaries.mjs) | 计算分组边框、边界标题及路径需要绕开的范围。 |
| [`archify/renderers/architecture/architecture-channels.mjs`](../../third_party/archify/archify/renderers/architecture/architecture-channels.mjs) | 计算文字与端口所需的布线通道。 |
| [`archify/renderers/architecture/architecture-composition.mjs`](../../third_party/archify/archify/renderers/architecture/architecture-composition.mjs) | 综合页面构图、文字适配与路径余量。 |
| [`archify/renderers/architecture/architecture-output.mjs`](../../third_party/archify/archify/renderers/architecture/architecture-output.mjs) | 生成架构图输出。 |
| [`archify/renderers/architecture/architecture-placement.mjs`](../../third_party/archify/archify/renderers/architecture/architecture-placement.mjs) | 组织组件位置计算的各个阶段。 |
| [`archify/renderers/architecture/architecture-reading.mjs`](../../third_party/archify/archify/renderers/architecture/architecture-reading.mjs) | 计算阅读区、字体和卡片可读尺寸。 |
| [`archify/renderers/architecture/architecture-repairs.mjs`](../../third_party/archify/archify/renderers/architecture/architecture-repairs.mjs) | 在校验反馈下尝试修复布局。 |
| [`archify/renderers/architecture/architecture-route-refinement.mjs`](../../third_party/archify/archify/renderers/architecture/architecture-route-refinement.mjs) | 细化既有路径，生成可替换的布线方案。 |
| [`archify/renderers/architecture/architecture-validation.mjs`](../../third_party/archify/archify/renderers/architecture/architecture-validation.mjs) | 构建架构图专用的布局检查器。 |
| [`archify/renderers/architecture/automatic-placement.mjs`](../../third_party/archify/archify/renderers/architecture/automatic-placement.mjs) | 将边界层次、组件顺序和连接计划转成自动布局。 |
| [`archify/renderers/architecture/automatic-placement-candidates.mjs`](../../third_party/archify/archify/renderers/architecture/automatic-placement-candidates.mjs) | 比较自动放置候选的交叉、跨度与构图平衡。 |
| [`archify/renderers/architecture/banded-frames.mjs`](../../third_party/archify/archify/renderers/architecture/banded-frames.mjs) | 分带排布框架，并比较网格成本。 |
| [`archify/renderers/architecture/component-ranks.mjs`](../../third_party/archify/archify/renderers/architecture/component-ranks.mjs) | 计算依赖图中组件的层级和排序。 |
| [`archify/renderers/architecture/compress-frames.mjs`](../../third_party/archify/archify/renderers/architecture/compress-frames.mjs) | 对已布局的框架尝试紧凑重排。 |
| [`archify/renderers/architecture/crossed-leaf-placement.mjs`](../../third_party/archify/archify/renderers/architecture/crossed-leaf-placement.mjs) | 改善叶节点位置引起的路径交叉。 |
| [`archify/renderers/architecture/dependency-columns.mjs`](../../third_party/archify/archify/renderers/architecture/dependency-columns.mjs) | 按依赖关系确定组件分列。 |
| [`archify/renderers/architecture/frame-attachment-lanes.mjs`](../../third_party/archify/archify/renderers/architecture/frame-attachment-lanes.mjs) | 为附属框架和共享汇聚节点分配通道。 |
| [`archify/renderers/architecture/frame-attachment-placement.mjs`](../../third_party/archify/archify/renderers/architecture/frame-attachment-placement.mjs) | 放置外围框架及附属节点。 |
| [`archify/renderers/architecture/frame-lane-placement.mjs`](../../third_party/archify/archify/renderers/architecture/frame-lane-placement.mjs) | 产生框架与通道的位置候选。 |
| [`archify/renderers/architecture/frame-row-order.mjs`](../../third_party/archify/archify/renderers/architecture/frame-row-order.mjs) | 按直连路径的干扰程度调整框架行顺序。 |
| [`archify/renderers/architecture/frame-spine.mjs`](../../third_party/archify/archify/renderers/architecture/frame-spine.mjs) | 对齐框架的主干和中心位置。 |
| [`archify/renderers/architecture/grid.mjs`](../../third_party/archify/archify/renderers/architecture/grid.mjs) | 解释网格、换算组件坐标并校验放置。 |
| [`archify/renderers/architecture/grid-crossings.mjs`](../../third_party/archify/archify/renderers/architecture/grid-crossings.mjs) | 检查网格中的交叉、端口顺序和重新规划条件。 |
| [`archify/renderers/architecture/hub-trunks.mjs`](../../third_party/archify/archify/renderers/architecture/hub-trunks.mjs) | 生成汇聚连接的公共主干。 |
| [`archify/renderers/architecture/junction-placement.mjs`](../../third_party/archify/archify/renderers/architecture/junction-placement.mjs) | 生成连接点、拐角和密集端口的位置候选。 |
| [`archify/renderers/architecture/label-spacing-placement.mjs`](../../third_party/archify/archify/renderers/architecture/label-spacing-placement.mjs) | 为标签与直线段、相邻卡片预留间隔。 |
| [`archify/renderers/architecture/labels.mjs`](../../third_party/archify/archify/renderers/architecture/labels.mjs) | 保持已有标签放置函数的兼容导出。 |
| [`archify/renderers/architecture/layered-placement.mjs`](../../third_party/archify/archify/renderers/architecture/layered-placement.mjs) | 按图层次制定节点几何布局。 |
| [`archify/renderers/architecture/layered-routing.mjs`](../../third_party/archify/archify/renderers/architecture/layered-routing.mjs) | 规划层间走线及回复标签需要的间隙。 |
| [`archify/renderers/architecture/layered-text.mjs`](../../third_party/archify/archify/renderers/architecture/layered-text.mjs) | 依据文字与卡片尺寸确定层宽和标签位置。 |
| [`archify/renderers/architecture/parallel-path-placement.mjs`](../../third_party/archify/archify/renderers/architecture/parallel-path-placement.mjs) | 排列并行路径涉及的节点。 |
| [`archify/renderers/architecture/peer-columns.mjs`](../../third_party/archify/archify/renderers/architecture/peer-columns.mjs) | 处理同级节点的扇出、分列和轨道压缩。 |
| [`archify/renderers/architecture/route-exchange.mjs`](../../third_party/archify/archify/renderers/architecture/route-exchange.mjs) | 依据交叉和转折成本分派路径。 |
| [`archify/renderers/architecture/routing.mjs`](../../third_party/archify/archify/renderers/architecture/routing.mjs) | 创建架构图连接线寻路器。 |
| [`archify/renderers/architecture/routing-finished.mjs`](../../third_party/archify/archify/renderers/architecture/routing-finished.mjs) | 在最终路径上查找并处理可修复问题。 |
| [`archify/renderers/architecture/routing-geometry.mjs`](../../third_party/archify/archify/renderers/architecture/routing-geometry.mjs) | 计算路径坐标和标签到走线的距离。 |
| [`archify/renderers/architecture/routing-readability.mjs`](../../third_party/archify/archify/renderers/architecture/routing-readability.mjs) | 提升连线及其标签的可读性。 |
| [`archify/renderers/architecture/straight-chain-placement.mjs`](../../third_party/archify/archify/renderers/architecture/straight-chain-placement.mjs) | 为顺序连接的一组节点选择直线排列方向。 |
| [`archify/renderers/architecture/structured-subtree-candidates.mjs`](../../third_party/archify/archify/renderers/architecture/structured-subtree-candidates.mjs) | 为结构化子树生成整体移动方案。 |

## 流程图与数据流图

| 上游相对路径 | 用途 |
|---|---|
| [`archify/renderers/workflow/README.md`](../../third_party/archify/archify/renderers/workflow/README.md) | 工作流图的输入与渲染约定。 |
| [`archify/renderers/workflow/render-workflow.mjs`](../../third_party/archify/archify/renderers/workflow/render-workflow.mjs) | 工作流图文件的渲染入口。 |
| [`archify/renderers/workflow/lane-channels.mjs`](../../third_party/archify/archify/renderers/workflow/lane-channels.mjs) | 泳道之间的连线通道。 |
| [`archify/renderers/workflow/semantic-placement.mjs`](../../third_party/archify/archify/renderers/workflow/semantic-placement.mjs) | 按流程语义安排步骤位置。 |
| [`archify/renderers/workflow/workflow-choice.mjs`](../../third_party/archify/archify/renderers/workflow/workflow-choice.mjs) | 在多个工作流布局间进行选择。 |
| [`archify/renderers/workflow/workflow-compiler.mjs`](../../third_party/archify/archify/renderers/workflow/workflow-compiler.mjs) | 将流程定义编译为可渲染的布局。 |
| [`archify/renderers/workflow/workflow-layout.mjs`](../../third_party/archify/archify/renderers/workflow/workflow-layout.mjs) | 组织流程图整体布局。 |
| [`archify/renderers/workflow/workflow-migration-geometry.mjs`](../../third_party/archify/archify/renderers/workflow/workflow-migration-geometry.mjs) | 工作流格式迁移时处理绝对几何、层次和显式坐标。 |
| [`archify/renderers/workflow/workflow-order.mjs`](../../third_party/archify/archify/renderers/workflow/workflow-order.mjs) | 计算步骤与节点的排列顺序。 |
| [`archify/renderers/workflow/workflow-pins.mjs`](../../third_party/archify/archify/renderers/workflow/workflow-pins.mjs) | 处理固定位置和布局约束。 |
| [`archify/renderers/workflow/workflow-placement-repair.mjs`](../../third_party/archify/archify/renderers/workflow/workflow-placement-repair.mjs) | 修复节点放置引发的几何冲突。 |
| [`archify/renderers/workflow/workflow-rescue.mjs`](../../third_party/archify/archify/renderers/workflow/workflow-rescue.mjs) | 在常规布局不满足要求时尝试补救方案。 |
| [`archify/renderers/workflow/workflow-return-fan.mjs`](../../third_party/archify/archify/renderers/workflow/workflow-return-fan.mjs) | 分开回返连线的扇入和扇出。 |
| [`archify/renderers/workflow/workflow-route-candidates.mjs`](../../third_party/archify/archify/renderers/workflow/workflow-route-candidates.mjs) | 为流程边生成候选路径。 |
| [`archify/renderers/workflow/workflow-routing.mjs`](../../third_party/archify/archify/renderers/workflow/workflow-routing.mjs) | 为流程步骤之间的连线安排路径。 |
| [`archify/renderers/workflow/workflow-svg.mjs`](../../third_party/archify/archify/renderers/workflow/workflow-svg.mjs) | 将流程节点和路径写为 SVG。 |
| [`archify/renderers/workflow/workflow-validation.mjs`](../../third_party/archify/archify/renderers/workflow/workflow-validation.mjs) | 检查工作流图的布局与连线。 |
| [`archify/renderers/dataflow/README.md`](../../third_party/archify/archify/renderers/dataflow/README.md) | 说明数据流图格式和布局行为。 |
| [`archify/renderers/dataflow/render-dataflow.mjs`](../../third_party/archify/archify/renderers/dataflow/render-dataflow.mjs) | 数据流图文件的渲染入口。 |
| [`archify/renderers/dataflow/crowded-tracks.mjs`](../../third_party/archify/archify/renderers/dataflow/crowded-tracks.mjs) | 识别和处理拥挤的走线轨道。 |
| [`archify/renderers/dataflow/dataflow-compiler.mjs`](../../third_party/archify/archify/renderers/dataflow/dataflow-compiler.mjs) | 编译数据流定义并组织渲染阶段。 |
| [`archify/renderers/dataflow/dataflow-labels.mjs`](../../third_party/archify/archify/renderers/dataflow/dataflow-labels.mjs) | 安排数据流说明标签。 |
| [`archify/renderers/dataflow/dataflow-layout.mjs`](../../third_party/archify/archify/renderers/dataflow/dataflow-layout.mjs) | 计算数据流图节点的整体布局。 |
| [`archify/renderers/dataflow/dataflow-proposals.mjs`](../../third_party/archify/archify/renderers/dataflow/dataflow-proposals.mjs) | 组织布局和路径候选。 |
| [`archify/renderers/dataflow/dataflow-repairs.mjs`](../../third_party/archify/archify/renderers/dataflow/dataflow-repairs.mjs) | 修复数据流图的布局问题。 |
| [`archify/renderers/dataflow/dataflow-routing.mjs`](../../third_party/archify/archify/renderers/dataflow/dataflow-routing.mjs) | 为数据流连接线选择走向。 |
| [`archify/renderers/dataflow/dataflow-svg.mjs`](../../third_party/archify/archify/renderers/dataflow/dataflow-svg.mjs) | 输出节点、标签和连线的 SVG。 |
| [`archify/renderers/dataflow/dataflow-tracks.mjs`](../../third_party/archify/archify/renderers/dataflow/dataflow-tracks.mjs) | 分配数据流图的走线轨道。 |
| [`archify/renderers/dataflow/dataflow-validation.mjs`](../../third_party/archify/archify/renderers/dataflow/dataflow-validation.mjs) | 校验数据流几何布局。 |
| [`archify/renderers/dataflow/incoming-fans.mjs`](../../third_party/archify/archify/renderers/dataflow/incoming-fans.mjs) | 规划多条输入流在目标端的汇入方式。 |
| [`archify/renderers/dataflow/joint-label-routing.mjs`](../../third_party/archify/archify/renderers/dataflow/joint-label-routing.mjs) | 联合考虑标签和路径的占位。 |
| [`archify/renderers/dataflow/label-capacity.mjs`](../../third_party/archify/archify/renderers/dataflow/label-capacity.mjs) | 判断可用空间能否容纳标签。 |
| [`archify/renderers/dataflow/label-ownership.mjs`](../../third_party/archify/archify/renderers/dataflow/label-ownership.mjs) | 确定标签对应的数据流关系。 |
| [`archify/renderers/dataflow/ordered-lanes.mjs`](../../third_party/archify/archify/renderers/dataflow/ordered-lanes.mjs) | 为并行流分配有序通道。 |
| [`archify/renderers/dataflow/return-routing.mjs`](../../third_party/archify/archify/renderers/dataflow/return-routing.mjs) | 处理反向和回流路径。 |
| [`archify/renderers/dataflow/row-bypasses.mjs`](../../third_party/archify/archify/renderers/dataflow/row-bypasses.mjs) | 为绕过节点行的连接线寻找通道。 |
| [`archify/renderers/dataflow/stage-rows.mjs`](../../third_party/archify/archify/renderers/dataflow/stage-rows.mjs) | 按阶段排列节点行。 |
| [`archify/renderers/dataflow/through-lanes.mjs`](../../third_party/archify/archify/renderers/dataflow/through-lanes.mjs) | 计算贯穿多个区域的连线通道。 |

## 关系、时序与层次图

| 上游相对路径 | 用途 |
|---|---|
| [`archify/renderers/class/README.md`](../../third_party/archify/archify/renderers/class/README.md) | 类图的输入约定和渲染说明。 |
| [`archify/renderers/class/render-class.mjs`](../../third_party/archify/archify/renderers/class/render-class.mjs) | 类图的文件渲染入口。 |
| [`archify/renderers/erd/README.md`](../../third_party/archify/archify/renderers/erd/README.md) | 实体关系图的输入约定和渲染说明。 |
| [`archify/renderers/erd/render-erd.mjs`](../../third_party/archify/archify/renderers/erd/render-erd.mjs) | 实体关系图的文件渲染入口。 |
| [`archify/renderers/lifecycle/README.md`](../../third_party/archify/archify/renderers/lifecycle/README.md) | 生命周期图的输入约定和渲染说明。 |
| [`archify/renderers/lifecycle/render-lifecycle.mjs`](../../third_party/archify/archify/renderers/lifecycle/render-lifecycle.mjs) | 生命周期图的文件渲染入口。 |
| [`archify/renderers/sequence/README.md`](../../third_party/archify/archify/renderers/sequence/README.md) | 时序图的输入约定和渲染说明。 |
| [`archify/renderers/sequence/render-sequence.mjs`](../../third_party/archify/archify/renderers/sequence/render-sequence.mjs) | 时序图的文件渲染入口。 |
| [`archify/renderers/timeline/README.md`](../../third_party/archify/archify/renderers/timeline/README.md) | 时间线的输入约定和渲染说明。 |
| [`archify/renderers/timeline/render-timeline.mjs`](../../third_party/archify/archify/renderers/timeline/render-timeline.mjs) | 时间线的文件渲染入口。 |
| [`archify/renderers/tree/README.md`](../../third_party/archify/archify/renderers/tree/README.md) | 树形图的输入约定和渲染说明。 |
| [`archify/renderers/tree/render-tree.mjs`](../../third_party/archify/archify/renderers/tree/render-tree.mjs) | 树形图的文件渲染入口。 |
| [`archify/renderers/waterfall/README.md`](../../third_party/archify/archify/renderers/waterfall/README.md) | 瀑布图的输入约定和渲染说明。 |
| [`archify/renderers/waterfall/render-waterfall.mjs`](../../third_party/archify/archify/renderers/waterfall/render-waterfall.mjs) | 瀑布图的文件渲染入口。 |
| [`archify/renderers/class/branch-corridors.mjs`](../../third_party/archify/archify/renderers/class/branch-corridors.mjs) | 为类关系的分支线寻找可用通道。 |
| [`archify/renderers/erd/branch-lanes.mjs`](../../third_party/archify/archify/renderers/erd/branch-lanes.mjs) | 对实体关系的分支连线分配轨道。 |
| [`archify/renderers/erd/domain-placement.mjs`](../../third_party/archify/archify/renderers/erd/domain-placement.mjs) | 按实体所属领域分组放置。 |
| [`archify/renderers/erd/erd-layout.mjs`](../../third_party/archify/archify/renderers/erd/erd-layout.mjs) | 确定实体和字段表的几何布局。 |
| [`archify/renderers/erd/erd-routing.mjs`](../../third_party/archify/archify/renderers/erd/erd-routing.mjs) | 选择实体之间关系线的路径。 |
| [`archify/renderers/erd/erd-svg.mjs`](../../third_party/archify/archify/renderers/erd/erd-svg.mjs) | 输出实体表格和关系线的 SVG。 |
| [`archify/renderers/erd/erd-validation.mjs`](../../third_party/archify/archify/renderers/erd/erd-validation.mjs) | 检查实体关系图布局和路径。 |
| [`archify/renderers/erd/fan-grid.mjs`](../../third_party/archify/archify/renderers/erd/fan-grid.mjs) | 在网格中处理多条关系线的扇出。 |
| [`archify/renderers/erd/grid-placement.mjs`](../../third_party/archify/archify/renderers/erd/grid-placement.mjs) | 调整实体在网格中的位置。 |
| [`archify/renderers/erd/grid.mjs`](../../third_party/archify/archify/renderers/erd/grid.mjs) | 定义实体关系图布局网格。 |
| [`archify/renderers/lifecycle/leader-captions.mjs`](../../third_party/archify/archify/renderers/lifecycle/leader-captions.mjs) | 安排引线旁的状态说明。 |
| [`archify/renderers/lifecycle/lifecycle-captions.mjs`](../../third_party/archify/archify/renderers/lifecycle/lifecycle-captions.mjs) | 测量状态文字、注释和换行宽度。 |
| [`archify/renderers/lifecycle/lifecycle-underpasses.mjs`](../../third_party/archify/archify/renderers/lifecycle/lifecycle-underpasses.mjs) | 为跨越其他路径的连线规划下穿通道。 |
| [`archify/renderers/lifecycle/serpentine.mjs`](../../third_party/archify/archify/renderers/lifecycle/serpentine.mjs) | 将连续状态折返排列。 |
| [`archify/renderers/lifecycle/terminal-grid.mjs`](../../third_party/archify/archify/renderers/lifecycle/terminal-grid.mjs) | 计算终止状态的网格位置。 |
| [`archify/renderers/sequence/reflow.mjs`](../../third_party/archify/archify/renderers/sequence/reflow.mjs) | 在内容或间距变化后对时序图重新排布。 |

## 共用渲染和导出能力

| 上游相对路径 | 用途 |
|---|---|
| [`archify/renderers/shared/arrowhead.mjs`](../../third_party/archify/archify/renderers/shared/arrowhead.mjs) | 生成箭头外形、端点与接近方向。 |
| [`archify/renderers/shared/artifact-stages.mjs`](../../third_party/archify/archify/renderers/shared/artifact-stages.mjs) | 按打包环境选择并执行产物检查阶段。 |
| [`archify/renderers/shared/atomic-output.md`](../../third_party/archify/archify/renderers/shared/atomic-output.md) | 说明输出文件的原子写入与替换约束。 |
| [`archify/renderers/shared/atomic-output.mjs`](../../third_party/archify/archify/renderers/shared/atomic-output.mjs) | 核对输出文件身份，完成临时写入、替换与清理。 |
| [`archify/renderers/shared/automatic-labels.mjs`](../../third_party/archify/archify/renderers/shared/automatic-labels.mjs) | 选择自动标签位置，避让受保护区域。 |
| [`archify/renderers/shared/brand-marks.mjs`](../../third_party/archify/archify/renderers/shared/brand-marks.mjs) | **提取时调整**　查找与准备品牌标记，本地版本停用远程图片。 |
| [`archify/renderers/shared/change-marks.mjs`](../../third_party/archify/archify/renderers/shared/change-marks.mjs) | 将变动状态映射成节点、边和框架属性。 |
| [`archify/renderers/shared/cli.mjs`](../../third_party/archify/archify/renderers/shared/cli.mjs) | 读取图形输入、生成 HTML 并发布文件。 |
| [`archify/renderers/shared/composition-choice.mjs`](../../third_party/archify/archify/renderers/shared/composition-choice.mjs) | 计算布局代价并选取构图。 |
| [`archify/renderers/shared/connector-style.mjs`](../../third_party/archify/archify/renderers/shared/connector-style.mjs) | 统一连接线拐角、端口和交汇点样式。 |
| [`archify/renderers/shared/desktop-readability.mjs`](../../third_party/archify/archify/renderers/shared/desktop-readability.mjs) | 按桌面阅读区域检查最小可读尺寸。 |
| [`archify/renderers/shared/diagnostics.mjs`](../../third_party/archify/archify/renderers/shared/diagnostics.mjs) | 收集、隔离或暂时抑制渲染诊断。 |
| [`archify/renderers/shared/diagram-semantics.mjs`](../../third_party/archify/archify/renderers/shared/diagram-semantics.mjs) | 收集元素解释，核对关系编号与跨集合引用。 |
| [`archify/renderers/shared/element-details.mjs`](../../third_party/archify/archify/renderers/shared/element-details.mjs) | 向图元附加详细说明与主张信息。 |
| [`archify/renderers/shared/engineering-profiles.mjs`](../../third_party/archify/archify/renderers/shared/engineering-profiles.mjs) | 检查工程说明文字和相关语义字段。 |
| [`archify/renderers/shared/excalidraw-export.mjs`](../../third_party/archify/archify/renderers/shared/excalidraw-export.mjs) | 将 SVG 图元转换为 Excalidraw 场景并导出。 |
| [`archify/renderers/shared/generated-brand-marks.mjs`](../../third_party/archify/archify/renderers/shared/generated-brand-marks.mjs) | 预生成的内置品牌标记集合。 |
| [`archify/renderers/shared/generated-validators.mjs`](../../third_party/archify/archify/renderers/shared/generated-validators.mjs) | 预生成的各类图形输入校验函数。 |
| [`archify/renderers/shared/geometry.mjs`](../../third_party/archify/archify/renderers/shared/geometry.mjs) | 点、矩形、线段相交和净距计算。 |
| [`archify/renderers/shared/glyph-fit.mjs`](../../third_party/archify/archify/renderers/shared/glyph-fit.mjs) | 测量字形占用的显示宽度。 |
| [`archify/renderers/shared/i18n.mjs`](../../third_party/archify/archify/renderers/shared/i18n.mjs) | 选择语言资源，校验翻译并转义文案。 |
| [`archify/renderers/shared/layout-report.mjs`](../../third_party/archify/archify/renderers/shared/layout-report.mjs) | 从 SVG 读取节点框、路径及布局报告。 |
| [`archify/renderers/shared/legend.mjs`](../../third_party/archify/archify/renderers/shared/legend.mjs) | 为关系图例计算占位与避让范围。 |
| [`archify/renderers/shared/node-card-style.mjs`](../../third_party/archify/archify/renderers/shared/node-card-style.mjs) | 提供节点卡片样式和属性定义。 |
| [`archify/renderers/shared/node-card.mjs`](../../third_party/archify/archify/renderers/shared/node-card.mjs) | 生成节点卡片图元。 |
| [`archify/renderers/shared/node-collections.mjs`](../../third_party/archify/archify/renderers/shared/node-collections.mjs) | 列出各图种的节点集合。 |
| [`archify/renderers/shared/output-path.mjs`](../../third_party/archify/archify/renderers/shared/output-path.mjs) | 核对输出目录、目标别名和写入路径。 |
| [`archify/renderers/shared/owned-temp-directory.mjs`](../../third_party/archify/archify/renderers/shared/owned-temp-directory.mjs) | 创建并管理本次任务专用的临时目录。 |
| [`archify/renderers/shared/path-semantics.mjs`](../../third_party/archify/archify/renderers/shared/path-semantics.mjs) | 处理共享路径、物理位置与伴随文件命名。 |
| [`archify/renderers/shared/portable-path.mjs`](../../third_party/archify/archify/renderers/shared/portable-path.mjs) | 检查跨平台相对路径和路径集合。 |
| [`archify/renderers/shared/reference-repair.mjs`](../../third_party/archify/archify/renderers/shared/reference-repair.mjs) | 搜索需要修复的端点引用及近似名称。 |
| [`archify/renderers/shared/renderer-context.mjs`](../../third_party/archify/archify/renderers/shared/renderer-context.mjs) | 保存单次渲染使用的环境与上下文。 |
| [`archify/renderers/shared/repair-text.mjs`](../../third_party/archify/archify/renderers/shared/repair-text.mjs) | 生成多项建议修改的文字列表。 |
| [`archify/renderers/shared/repository-evidence.mjs`](../../third_party/archify/archify/renderers/shared/repository-evidence.mjs) | 读取 Git 对象，核对源文件、提交与引用行范围。 |
| [`archify/renderers/shared/repository-location.mjs`](../../third_party/archify/archify/renderers/shared/repository-location.mjs) | 解析并脱敏远端地址，生成源码与目录链接。 |
| [`archify/renderers/shared/route-crossings.mjs`](../../third_party/archify/archify/renderers/shared/route-crossings.mjs) | 分析实际绘制的路径交叉、净距以及对固定标签的影响。 |
| [`archify/renderers/shared/route-proposal-clearance.mjs`](../../third_party/archify/archify/renderers/shared/route-proposal-clearance.mjs) | 对候选走线按绘制线宽复核避让空间。 |
| [`archify/renderers/shared/route-quality.mjs`](../../third_party/archify/archify/renderers/shared/route-quality.mjs) | 判断多余绕行并搜索正交网格路径。 |
| [`archify/renderers/shared/route-shape-cache.mjs`](../../third_party/archify/archify/renderers/shared/route-shape-cache.mjs) | 缓存归一化的折线、圆角和交叉检查数据。 |
| [`archify/renderers/shared/side-channels.mjs`](../../third_party/archify/archify/renderers/shared/side-channels.mjs) | 分配侧面通道并细化路径轨道。 |
| [`archify/renderers/shared/sidecar-path.mjs`](../../third_party/archify/archify/renderers/shared/sidecar-path.mjs) | 处理图形伴随文件名的长度与扩展名。 |
| [`archify/renderers/shared/software-notices.mjs`](../../third_party/archify/archify/renderers/shared/software-notices.mjs) | 生成本地软件与依赖许可说明。 |
| [`archify/renderers/shared/spatial-grid.mjs`](../../third_party/archify/archify/renderers/shared/spatial-grid.mjs) | 建立用于邻近与相交查询的空间索引。 |
| [`archify/renderers/shared/stacked-routes.mjs`](../../third_party/archify/archify/renderers/shared/stacked-routes.mjs) | 处理重叠或并列的多条连接路径。 |
| [`archify/renderers/shared/svg-bake.mjs`](../../third_party/archify/archify/renderers/shared/svg-bake.mjs) | **提取时调整**　把主题样式写入 SVG，本地提取版调整长 SVG 的命名空间检查。 |
| [`archify/renderers/shared/svg-export.mjs`](../../third_party/archify/archify/renderers/shared/svg-export.mjs) | 处理 SVG 导出格式、主题组合和输出位置。 |
| [`archify/renderers/shared/svg-path-analysis.mjs`](../../third_party/archify/archify/renderers/shared/svg-path-analysis.mjs) | 识别 SVG 直线、斜线与正交路径。 |
| [`archify/renderers/shared/svg-semantics.mjs`](../../third_party/archify/archify/renderers/shared/svg-semantics.mjs) | 为 SVG 设置可访问文字、语义和下钻链接。 |
| [`archify/renderers/shared/svg-tags.mjs`](../../third_party/archify/archify/renderers/shared/svg-tags.mjs) | 读取 SVG 标签、属性并解码实体。 |
| [`archify/renderers/shared/text-fit.mjs`](../../third_party/archify/archify/renderers/shared/text-fit.mjs) | 计算节点可用文字宽度和适配字号。 |
| [`archify/renderers/shared/utils.mjs`](../../third_party/archify/archify/renderers/shared/utils.mjs) | 提供 SVG 定义、语义标记与卡片等共用渲染函数。 |
| [`archify/renderers/shared/validator.mjs`](../../third_party/archify/archify/renderers/shared/validator.mjs) | 调用图形输入结构校验器。 |
| [`archify/renderers/shared/wrapped-lines.mjs`](../../third_party/archify/archify/renderers/shared/wrapped-lines.mjs) | 平衡换行，计算标识符与连线说明框的文字布局。 |

## 源码分析的核心和规则

| 上游相对路径 | 用途 |
|---|---|
| [`archify/modules/code-analysis/LICENSE`](../../third_party/archify/archify/modules/code-analysis/LICENSE) | 源码分析模块的 MIT 许可。 |
| [`archify/modules/code-analysis/NOTICE`](../../third_party/archify/archify/modules/code-analysis/NOTICE) | 源码分析模块的归属与声明。 |
| [`archify/modules/code-analysis/package.json`](../../third_party/archify/archify/modules/code-analysis/package.json) | **提取时调整**　分析模块的包配置，本地提取时移除未配套的服务脚本。 |
| [`archify/modules/code-analysis/config/defaults.json`](../../third_party/archify/archify/modules/code-analysis/config/defaults.json) | 源码检查的默认配置。 |
| [`archify/modules/code-analysis/core/diagnostics.mjs`](../../third_party/archify/archify/modules/code-analysis/core/diagnostics.mjs) | 分析各阶段共用的错误与诊断结构。 |
| [`archify/modules/code-analysis/core/glob.mjs`](../../third_party/archify/archify/modules/code-analysis/core/glob.mjs) | 文件名模式的匹配工具。 |
| [`archify/modules/code-analysis/core/index.mjs`](../../third_party/archify/archify/modules/code-analysis/core/index.mjs) | 导出不依赖外部工具的核心辅助函数。 |
| [`archify/modules/code-analysis/core/line-ranges.mjs`](../../third_party/archify/archify/modules/code-analysis/core/line-ranges.mjs) | 源码行区间的计算与检查。 |
| [`archify/modules/code-analysis/core/source-decoding.mjs`](../../third_party/archify/archify/modules/code-analysis/core/source-decoding.mjs) | 将原始字节解码为待分析的源码。 |
| [`archify/modules/code-analysis/core/source-range.mjs`](../../third_party/archify/archify/modules/code-analysis/core/source-range.mjs) | 表达和校验源码中的定位范围。 |
| [`archify/modules/code-analysis/core/typescript-text.mjs`](../../third_party/archify/archify/modules/code-analysis/core/typescript-text.mjs) | 解码供 TypeScript 分析使用的文本。 |
| [`archify/modules/code-analysis/lib/analysis.mjs`](../../third_party/archify/archify/modules/code-analysis/lib/analysis.mjs) | 读取配置、提取事实、构造依赖图并执行评估。 |
| [`archify/modules/code-analysis/lib/evidence.mjs`](../../third_party/archify/archify/modules/code-analysis/lib/evidence.mjs) | 在仓库内按源码位置与摘要核查任务证据。 |
| [`archify/modules/code-analysis/lib/external.mjs`](../../third_party/archify/archify/modules/code-analysis/lib/external.mjs) | 导入外部分析报告。 |
| [`archify/modules/code-analysis/lib/review.mjs`](../../third_party/archify/archify/modules/code-analysis/lib/review.mjs) | 核验基线，汇总当前和已保存的评审问题。 |
| [`archify/modules/code-analysis/lib/snapshot.mjs`](../../third_party/archify/archify/modules/code-analysis/lib/snapshot.mjs) | 计算确定性摘要和快照标识，绑定分析事实。 |
| [`archify/modules/code-analysis/graphs/module.mjs`](../../third_party/archify/archify/modules/code-analysis/graphs/module.mjs) | 根据分析事实构造模块依赖图。 |
| [`archify/modules/code-analysis/evaluate/index.mjs`](../../third_party/archify/archify/modules/code-analysis/evaluate/index.mjs) | 执行分析规则并归集检查发现。 |
| [`archify/modules/code-analysis/evaluate/rules/index.mjs`](../../third_party/archify/archify/modules/code-analysis/evaluate/rules/index.mjs) | 登记可运行的规则。 |
| [`archify/modules/code-analysis/evaluate/rules/architecture/boundary.mjs`](../../third_party/archify/archify/modules/code-analysis/evaluate/rules/architecture/boundary.mjs) | 检查跨模块依赖边界。 |
| [`archify/modules/code-analysis/evaluate/rules/complexity/function.mjs`](../../third_party/archify/archify/modules/code-analysis/evaluate/rules/complexity/function.mjs) | 对函数复杂程度应用规则。 |
| [`archify/modules/code-analysis/evaluate/rules/coupling/concentration.mjs`](../../third_party/archify/archify/modules/code-analysis/evaluate/rules/coupling/concentration.mjs) | 检查依赖是否过度集中。 |
| [`archify/modules/code-analysis/evaluate/rules/coupling/cycle-graph.mjs`](../../third_party/archify/archify/modules/code-analysis/evaluate/rules/coupling/cycle-graph.mjs) | 按边建立路径索引并查找短环。 |
| [`archify/modules/code-analysis/evaluate/rules/coupling/cycle.mjs`](../../third_party/archify/archify/modules/code-analysis/evaluate/rules/coupling/cycle.mjs) | 报告耦合关系中的环。 |
| [`archify/modules/code-analysis/evaluate/rules/coupling/hub.mjs`](../../third_party/archify/archify/modules/code-analysis/evaluate/rules/coupling/hub.mjs) | 查找同时有大量依赖和被依赖关系的枢纽模块。 |
| [`archify/modules/code-analysis/evaluate/rules/coupling/import-cycle.mjs`](../../third_party/archify/archify/modules/code-analysis/evaluate/rules/coupling/import-cycle.mjs) | 检查导入关系形成的环。 |
| [`archify/modules/code-analysis/evaluate/rules/coupling/internal-leak.mjs`](../../third_party/archify/archify/modules/code-analysis/evaluate/rules/coupling/internal-leak.mjs) | 识别对其他模块内部实现的依赖。 |
| [`archify/modules/code-analysis/evaluate/rules/coupling/scc.mjs`](../../third_party/archify/archify/modules/code-analysis/evaluate/rules/coupling/scc.mjs) | 计算有向图的强连通分量。 |
| [`archify/modules/code-analysis/evaluate/rules/redundancy/duplicate-block.mjs`](../../third_party/archify/archify/modules/code-analysis/evaluate/rules/redundancy/duplicate-block.mjs) | 标记可能重复的代码块。 |
| [`archify/modules/code-analysis/evaluate/rules/redundancy/jscpd.mjs`](../../third_party/archify/archify/modules/code-analysis/evaluate/rules/redundancy/jscpd.mjs) | 对接 jscpd 的重复片段检查。 |
| [`archify/modules/code-analysis/overlay/client/entry.css`](../../third_party/archify/archify/modules/code-analysis/overlay/client/entry.css) | 图形工具栏中源码分析入口的样式。 |
| [`archify/modules/code-analysis/overlay/vendor/THREE-LICENSE.txt`](../../third_party/archify/archify/modules/code-analysis/overlay/vendor/THREE-LICENSE.txt) | THREE 相关依赖的许可声明。 |
| [`archify/modules/code-analysis/vendor/LICENSES.txt`](../../third_party/archify/archify/modules/code-analysis/vendor/LICENSES.txt) | 内置分析依赖的许可汇总。 |
| [`archify/modules/code-analysis/vendor/deps.cjs`](../../third_party/archify/archify/modules/code-analysis/vendor/deps.cjs) | 打包后的分析依赖集合。 |
| [`archify/modules/code-analysis/vendor/typescript.cjs`](../../third_party/archify/archify/modules/code-analysis/vendor/typescript.cjs) | 内置的 TypeScript 分析运行库。 |

## 报告导入与数据约束

| 上游相对路径 | 用途 |
|---|---|
| [`archify/modules/code-analysis/import/common.mjs`](../../third_party/archify/archify/modules/code-analysis/import/common.mjs) | 归一化外部诊断的级别、行号和输入错误。 |
| [`archify/modules/code-analysis/import/eslint.mjs`](../../third_party/archify/archify/modules/code-analysis/import/eslint.mjs) | 将 ESLint 报告解析为内部记录。 |
| [`archify/modules/code-analysis/import/fingerprints.mjs`](../../third_party/archify/archify/modules/code-analysis/import/fingerprints.mjs) | 为源码行计算问题定位指纹。 |
| [`archify/modules/code-analysis/import/github-review.mjs`](../../third_party/archify/archify/modules/code-analysis/import/github-review.mjs) | 解析 GitHub 评审报告。 |
| [`archify/modules/code-analysis/import/ruff.mjs`](../../third_party/archify/archify/modules/code-analysis/import/ruff.mjs) | 导入 Ruff 检查结果。 |
| [`archify/modules/code-analysis/import/sarif.mjs`](../../third_party/archify/archify/modules/code-analysis/import/sarif.mjs) | 解析 SARIF 外部分析报告。 |
| [`archify/modules/code-analysis/import/vendor/CODEQL-LICENSE.txt`](../../third_party/archify/archify/modules/code-analysis/import/vendor/CODEQL-LICENSE.txt) | 随 SARIF 相关资源保留的 CodeQL 许可。 |
| [`archify/modules/code-analysis/import/vendor/OASIS-LICENSE.md`](../../third_party/archify/archify/modules/code-analysis/import/vendor/OASIS-LICENSE.md) | 随 SARIF 规范资源保留的 OASIS 授权说明。 |
| [`archify/modules/code-analysis/import/vendor/README.md`](../../third_party/archify/archify/modules/code-analysis/import/vendor/README.md) | 说明导入模块第三方文件的来源和许可。 |
| [`archify/modules/code-analysis/import/vendor/sarif-schema-2.1.0.json`](../../third_party/archify/archify/modules/code-analysis/import/vendor/sarif-schema-2.1.0.json) | SARIF 2.1.0 报告的结构定义。 |
| [`archify/modules/code-analysis/schemas/index.mjs`](../../third_party/archify/archify/modules/code-analysis/schemas/index.mjs) | 对外提供分析数据结构的定义和校验入口。 |
| [`archify/modules/code-analysis/schemas/semantics.mjs`](../../third_party/archify/archify/modules/code-analysis/schemas/semantics.mjs) | 核对分析字段之间的语义约束。 |
| [`archify/modules/code-analysis/schemas/validate.mjs`](../../third_party/archify/archify/modules/code-analysis/schemas/validate.mjs) | 校验分析数据的结构。 |
| [`archify/modules/code-analysis/schemas/ai-task.schema.json`](../../third_party/archify/archify/modules/code-analysis/schemas/ai-task.schema.json) | 向代理交接分析任务时的数据定义。 |
| [`archify/modules/code-analysis/schemas/baseline.schema.json`](../../third_party/archify/archify/modules/code-analysis/schemas/baseline.schema.json) | 历史比较基线的字段约束。 |
| [`archify/modules/code-analysis/schemas/findings.schema.json`](../../third_party/archify/archify/modules/code-analysis/schemas/findings.schema.json) | 诊断与检查发现的字段约束。 |
| [`archify/modules/code-analysis/schemas/module-graph.schema.json`](../../third_party/archify/archify/modules/code-analysis/schemas/module-graph.schema.json) | 模块依赖图的节点与边格式。 |
| [`archify/modules/code-analysis/schemas/raw-facts.schema.json`](../../third_party/archify/archify/modules/code-analysis/schemas/raw-facts.schema.json) | 源码提取器原始事实的结构。 |

## 多语言源码提取

| 上游相对路径 | 用途 |
|---|---|
| [`archify/modules/code-analysis/extract/index.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/index.mjs) | 组织语言识别与源码事实提取。 |
| [`archify/modules/code-analysis/extract/shared/diagnostics.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/shared/diagnostics.mjs) | 各语言提取器共用的诊断入口。 |
| [`archify/modules/code-analysis/extract/shared/files.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/shared/files.mjs) | 枚举或读取待提取的源文件。 |
| [`archify/modules/code-analysis/extract/shared/git.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/shared/git.mjs) | 读取仓库标识并去除远端地址中的凭据信息。 |
| [`archify/modules/code-analysis/extract/shared/glob.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/shared/glob.mjs) | 按文件名模式筛选输入。 |
| [`archify/modules/code-analysis/extract/shared/schema.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/shared/schema.mjs) | 提取结果的结构校验入口。 |
| [`archify/modules/code-analysis/extract/shared/semantics.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/shared/semantics.mjs) | 保留旧导入路径并转发到语义校验模块。 |
| [`archify/modules/code-analysis/extract/shared/source-range.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/shared/source-range.mjs) | 供提取器定位源码范围。 |
| [`archify/modules/code-analysis/extract/c/index.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/c/index.mjs) | 复用 C 和 C++ 分析适配层，处理 C 语言输入。 |
| [`archify/modules/code-analysis/extract/cpp/index.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/cpp/index.mjs) | 识别 C++ 源码与编译数据库并调用提取器。 |
| [`archify/modules/code-analysis/extract/cpp/extract.py`](../../third_party/archify/archify/modules/code-analysis/extract/cpp/extract.py) | 通过 libclang 的 Python 接口分析固定输入及其编译信息。 |
| [`archify/modules/code-analysis/extract/go/extract.go`](../../third_party/archify/archify/modules/code-analysis/extract/go/extract.go) | 使用 Go 工具读取源码结构。 |
| [`archify/modules/code-analysis/extract/go/index.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/go/index.mjs) | 检查 Go 输入并组织提取过程。 |
| [`archify/modules/code-analysis/extract/rust/Cargo.lock`](../../third_party/archify/archify/modules/code-analysis/extract/rust/Cargo.lock) | 固定 Rust 分析工具的依赖版本。 |
| [`archify/modules/code-analysis/extract/rust/Cargo.toml`](../../third_party/archify/archify/modules/code-analysis/extract/rust/Cargo.toml) | 声明 Rust 源码提取程序及依赖。 |
| [`archify/modules/code-analysis/extract/rust/index.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/rust/index.mjs) | 识别 Rust 项目，组织本地提取。 |
| [`archify/modules/code-analysis/extract/rust/src/main.rs`](../../third_party/archify/archify/modules/code-analysis/extract/rust/src/main.rs) | 读取已捕获的 JSON 输入提取 Rust 源码证据，不运行工程构建脚本。 |
| [`archify/modules/code-analysis/extract/java/SourceBindings.java`](../../third_party/archify/archify/modules/code-analysis/extract/java/SourceBindings.java) | 使用 Java 编译工具解析源码符号绑定。 |
| [`archify/modules/code-analysis/extract/java/calls.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/java/calls.mjs) | 收集 Java 调用关系。 |
| [`archify/modules/code-analysis/extract/java/functions.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/java/functions.mjs) | 提取 Java 方法及函数信息。 |
| [`archify/modules/code-analysis/extract/java/imports.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/java/imports.mjs) | 解析 Java 导入关系。 |
| [`archify/modules/code-analysis/extract/java/index.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/java/index.mjs) | 识别 Java 输入并协调分析。 |
| [`archify/modules/code-analysis/extract/java/parse.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/java/parse.mjs) | 解析 Java 源码单元。 |
| [`archify/modules/code-analysis/extract/java/projects.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/java/projects.mjs) | 识别 Java 项目边界与源文件组织。 |
| [`archify/modules/code-analysis/extract/java/semantic.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/java/semantic.mjs) | 利用 JDK 绑定信息补充调用目标。 |
| [`archify/modules/code-analysis/extract/kotlin/bodies.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/kotlin/bodies.mjs) | 分析 Kotlin 声明体。 |
| [`archify/modules/code-analysis/extract/kotlin/calls.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/kotlin/calls.mjs) | 提取 Kotlin 调用关系。 |
| [`archify/modules/code-analysis/extract/kotlin/describe.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/kotlin/describe.mjs) | 汇总 Kotlin 源码单元中的声明信息。 |
| [`archify/modules/code-analysis/extract/kotlin/functions.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/kotlin/functions.mjs) | 识别 Kotlin 函数定义。 |
| [`archify/modules/code-analysis/extract/kotlin/imports.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/kotlin/imports.mjs) | 解析 Kotlin 导入语句。 |
| [`archify/modules/code-analysis/extract/kotlin/index.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/kotlin/index.mjs) | 识别 Kotlin 输入并协调分析。 |
| [`archify/modules/code-analysis/extract/kotlin/lexer.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/kotlin/lexer.mjs) | 将 Kotlin 文本分解为词法标记。 |
| [`archify/modules/code-analysis/extract/kotlin/parse.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/kotlin/parse.mjs) | 解析 Kotlin 文件。 |
| [`archify/modules/code-analysis/extract/kotlin/projects.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/kotlin/projects.mjs) | 识别 Kotlin 项目与源码组织方式。 |
| [`archify/modules/code-analysis/extract/kotlin/syntax.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/kotlin/syntax.mjs) | 识别 Kotlin 语法结构和范围。 |
| [`archify/modules/code-analysis/extract/ts/calls.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/ts/calls.mjs) | 分析 TypeScript 调用目标。 |
| [`archify/modules/code-analysis/extract/ts/functions.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/ts/functions.mjs) | 从 TypeScript 语法树提取函数。 |
| [`archify/modules/code-analysis/extract/ts/imported-calls.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/ts/imported-calls.mjs) | 解析经导入符号发出的调用。 |
| [`archify/modules/code-analysis/extract/ts/index.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/ts/index.mjs) | 组织 TypeScript 及相关语言的输入检测和提取。 |
| [`archify/modules/code-analysis/extract/ts/runtime-package-target.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/ts/runtime-package-target.mjs) | 定位依赖包的运行时目标。 |
| [`archify/modules/code-analysis/extract/ts/sdk.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/ts/sdk.mjs) | 选择可用的 TypeScript 工具版本。 |
| [`archify/modules/code-analysis/extract/ts/snapshot-host.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/ts/snapshot-host.mjs) | 为 TypeScript 编译接口提供固定的文件视图。 |
| [`archify/modules/code-analysis/extract/ts/syntax-walk.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/ts/syntax-walk.mjs) | 遍历语法节点的子项。 |

## Python 提取与解析器来源

| 上游相对路径 | 用途 |
|---|---|
| [`archify/modules/code-analysis/extract/py/index.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/py/index.mjs) | 识别 Python 输入并运行源码分析。 |
| [`archify/modules/code-analysis/extract/py/analyze.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/py/analyze.mjs) | 包含 Pyright 解析器的预构建分析模块。 |
| [`archify/modules/code-analysis/extract/py/analyze.ts`](../../third_party/archify/archify/modules/code-analysis/extract/py/analyze.ts) | Python 源码分析的 TypeScript 入口。 |
| [`archify/modules/code-analysis/extract/py/bindings.ts`](../../third_party/archify/archify/modules/code-analysis/extract/py/bindings.ts) | 按作用域处理绑定、注解和类型参数。 |
| [`archify/modules/code-analysis/extract/py/collect.ts`](../../third_party/archify/archify/modules/code-analysis/extract/py/collect.ts) | 收集模块导入与单文件分析结果。 |
| [`archify/modules/code-analysis/extract/py/declarations.mjs`](../../third_party/archify/archify/modules/code-analysis/extract/py/declarations.mjs) | 只读收集显式依赖声明。 |
| [`archify/modules/code-analysis/extract/py/facts.ts`](../../third_party/archify/archify/modules/code-analysis/extract/py/facts.ts) | 提取名称、函数度量、绑定和源码上下文。 |
| [`archify/modules/code-analysis/extract/py/flow.ts`](../../third_party/archify/archify/modules/code-analysis/extract/py/flow.ts) | 根据控制流计算当前位置可达的符号绑定。 |
| [`archify/modules/code-analysis/extract/py/source.ts`](../../third_party/archify/archify/modules/code-analysis/extract/py/source.ts) | 解析源码中调用到的目标。 |
| [`archify/modules/code-analysis/extract/py/syntax.ts`](../../third_party/archify/archify/modules/code-analysis/extract/py/syntax.ts) | 提供 Python 语法树操作。 |
| [`archify/modules/code-analysis/extract/py/tsconfig.json`](../../third_party/archify/archify/modules/code-analysis/extract/py/tsconfig.json) | 分析器 TypeScript 编译选项。 |
| [`archify/modules/code-analysis/extract/py/upstream/LICENSE.txt`](../../third_party/archify/archify/modules/code-analysis/extract/py/upstream/LICENSE.txt) | 所含 Pyright 代码的授权文本。 |
| [`archify/modules/code-analysis/extract/py/upstream/UPSTREAM.json`](../../third_party/archify/archify/modules/code-analysis/extract/py/upstream/UPSTREAM.json) | 记录内嵌解析器的来源及文件信息。 |
| [`archify/modules/code-analysis/extract/py/upstream/common/charCodes.ts`](../../third_party/archify/archify/modules/code-analysis/extract/py/upstream/common/charCodes.ts) | 字符编码常量。 |
| [`archify/modules/code-analysis/extract/py/upstream/common/collectionUtils.ts`](../../third_party/archify/archify/modules/code-analysis/extract/py/upstream/common/collectionUtils.ts) | 解析器使用的集合操作。 |
| [`archify/modules/code-analysis/extract/py/upstream/common/core.ts`](../../third_party/archify/archify/modules/code-analysis/extract/py/upstream/common/core.ts) | 上游解析器通用基础函数。 |
| [`archify/modules/code-analysis/extract/py/upstream/common/debug.ts`](../../third_party/archify/archify/modules/code-analysis/extract/py/upstream/common/debug.ts) | 解析器断言和调试辅助。 |
| [`archify/modules/code-analysis/extract/py/upstream/common/diagnostic.ts`](../../third_party/archify/archify/modules/code-analysis/extract/py/upstream/common/diagnostic.ts) | 表示解析过程中的诊断条目。 |
| [`archify/modules/code-analysis/extract/py/upstream/common/diagnosticSink.ts`](../../third_party/archify/archify/modules/code-analysis/extract/py/upstream/common/diagnosticSink.ts) | 接收和收集解析诊断。 |
| [`archify/modules/code-analysis/extract/py/upstream/common/positionUtils.ts`](../../third_party/archify/archify/modules/code-analysis/extract/py/upstream/common/positionUtils.ts) | 换算源码偏移、行列与位置。 |
| [`archify/modules/code-analysis/extract/py/upstream/common/pythonVersion.ts`](../../third_party/archify/archify/modules/code-analysis/extract/py/upstream/common/pythonVersion.ts) | 表示和比较 Python 语法版本。 |
| [`archify/modules/code-analysis/extract/py/upstream/common/textRange.ts`](../../third_party/archify/archify/modules/code-analysis/extract/py/upstream/common/textRange.ts) | 表示一段文本的起点与长度。 |
| [`archify/modules/code-analysis/extract/py/upstream/common/textRangeCollection.ts`](../../third_party/archify/archify/modules/code-analysis/extract/py/upstream/common/textRangeCollection.ts) | 按位置检索多段文本区间。 |
| [`archify/modules/code-analysis/extract/py/upstream/localization/localize.ts`](../../third_party/archify/archify/modules/code-analysis/extract/py/upstream/localization/localize.ts) | 为解析诊断选择本地化消息。 |
| [`archify/modules/code-analysis/extract/py/upstream/localization/strings.ts`](../../third_party/archify/archify/modules/code-analysis/extract/py/upstream/localization/strings.ts) | 解析器的消息文本。 |
| [`archify/modules/code-analysis/extract/py/upstream/parser/characterStream.ts`](../../third_party/archify/archify/modules/code-analysis/extract/py/upstream/parser/characterStream.ts) | 顺序读取输入文本并管理当前位置。 |
| [`archify/modules/code-analysis/extract/py/upstream/parser/characters.ts`](../../third_party/archify/archify/modules/code-analysis/extract/py/upstream/parser/characters.ts) | 识别词法分析使用的字符类别。 |
| [`archify/modules/code-analysis/extract/py/upstream/parser/parseNodes.ts`](../../third_party/archify/archify/modules/code-analysis/extract/py/upstream/parser/parseNodes.ts) | 定义语法树节点。 |
| [`archify/modules/code-analysis/extract/py/upstream/parser/parser.ts`](../../third_party/archify/archify/modules/code-analysis/extract/py/upstream/parser/parser.ts) | 将 Python 标记解析成语法树。 |
| [`archify/modules/code-analysis/extract/py/upstream/parser/stringTokenUtils.ts`](../../third_party/archify/archify/modules/code-analysis/extract/py/upstream/parser/stringTokenUtils.ts) | 解读字符串标记与转义。 |
| [`archify/modules/code-analysis/extract/py/upstream/parser/stringVersionChecks.ts`](../../third_party/archify/archify/modules/code-analysis/extract/py/upstream/parser/stringVersionChecks.ts) | 检查字符串语法的版本限制。 |
| [`archify/modules/code-analysis/extract/py/upstream/parser/tokenizer.ts`](../../third_party/archify/archify/modules/code-analysis/extract/py/upstream/parser/tokenizer.ts) | 将 Python 源码分解为标记。 |
| [`archify/modules/code-analysis/extract/py/upstream/parser/tokenizerTypes.ts`](../../third_party/archify/archify/modules/code-analysis/extract/py/upstream/parser/tokenizerTypes.ts) | 定义词法标记的种类和数据。 |
| [`archify/modules/code-analysis/extract/py/upstream/parser/unicode.ts`](../../third_party/archify/archify/modules/code-analysis/extract/py/upstream/parser/unicode.ts) | 解析器使用的 Unicode 字符信息。 |

## 查看器源码与样式

| 上游相对路径 | 用途 |
|---|---|
| [`scripts/generate-viewer.mjs`](../../third_party/archify/scripts/generate-viewer.mjs) | 由查看器源码生成可嵌入的页面模板。 |
| [`viewer/README.md`](../../third_party/archify/viewer/README.md) | 查看器源码结构和模板生成说明。 |
| [`viewer/template.source.html`](../../third_party/archify/viewer/template.source.html) | 生成查看器页面使用的 HTML 源模板。 |
| [`viewer/fonts.css`](../../third_party/archify/viewer/fonts.css) | 查看器字体资源定义。 |
| [`viewer/direct-edit.js`](../../third_party/archify/viewer/direct-edit.js) | 按需启用图元编辑，分开处理原始位置、实时预览和提交值。 |
| [`viewer/export-cleanup.js`](../../third_party/archify/viewer/export-cleanup.js) | 清理准备导出的副本中的界面元素。 |
| [`viewer/export.js`](../../third_party/archify/viewer/export.js) | 导出图片、SVG、Excalidraw 与 WebM，支持剪贴板。 |
| [`viewer/focus.js`](../../third_party/archify/viewer/focus.js) | 管理图形元素的聚焦状态。 |
| [`viewer/guided-views.js`](../../third_party/archify/viewer/guided-views.js) | 按预定义路径引导阅读。 |
| [`viewer/intent-trace.js`](../../third_party/archify/viewer/intent-trace.js) | 悬停或键盘聚焦时临时预览相邻节点和一跳关系。 |
| [`viewer/motion-governor.js`](../../third_party/archify/viewer/motion-governor.js) | 协调查看器的运动与过渡效果。 |
| [`viewer/node-finder.js`](../../third_party/archify/viewer/node-finder.js) | 查找和定位图中的节点。 |
| [`viewer/node-outline.js`](../../third_party/archify/viewer/node-outline.js) | 按节点组织可浏览的大纲。 |
| [`viewer/reader-layout.js`](../../third_party/archify/viewer/reader-layout.js) | 调整阅读面板布局。 |
| [`viewer/route-probe.js`](../../third_party/archify/viewer/route-probe.js) | 查看与探查连接路径。 |
| [`viewer/semantic-lens.js`](../../third_party/archify/viewer/semantic-lens.js) | 根据语义聚焦相关图形。 |
| [`viewer/semantic-radar.js`](../../third_party/archify/viewer/semantic-radar.js) | 显示简化的图形范围并标出当前视口。 |
| [`viewer/sketch-surface.js`](../../third_party/archify/viewer/sketch-surface.js) | 按固定种子生成手绘风格的装饰层。 |
| [`viewer/tree-branches.js`](../../third_party/archify/viewer/tree-branches.js) | 控制树形图分支的展开与折叠。 |
| [`viewer/viewer-camera.js`](../../third_party/archify/viewer/viewer-camera.js) | 控制视口缩放、平移和取景。 |
| [`viewer/viewer-chrome-layout.js`](../../third_party/archify/viewer/viewer-chrome-layout.js) | 布置查看器工具栏和外围控件。 |
| [`viewer/css/01-theme.css`](../../third_party/archify/viewer/css/01-theme.css) | 查看器的主题配色与变量样式。 |
| [`viewer/css/02-shell.css`](../../third_party/archify/viewer/css/02-shell.css) | 查看器的页面外框样式。 |
| [`viewer/css/03-diagram.css`](../../third_party/archify/viewer/css/03-diagram.css) | 查看器的图形区域样式。 |
| [`viewer/css/04-radar.css`](../../third_party/archify/viewer/css/04-radar.css) | 查看器的概览与定位样式。 |
| [`viewer/css/05-lens.css`](../../third_party/archify/viewer/css/05-lens.css) | 查看器的语义聚焦样式。 |
| [`viewer/css/06-route.css`](../../third_party/archify/viewer/css/06-route.css) | 查看器的连接路径样式。 |
| [`viewer/css/07-focus.css`](../../third_party/archify/viewer/css/07-focus.css) | 查看器的选中和焦点反馈样式。 |
| [`viewer/css/08-guide.css`](../../third_party/archify/viewer/css/08-guide.css) | 查看器的导读样式。 |
| [`viewer/css/09-finder.css`](../../third_party/archify/viewer/css/09-finder.css) | 查看器的查找节点样式。 |
| [`viewer/css/10-reader.css`](../../third_party/archify/viewer/css/10-reader.css) | 查看器的阅读面板样式。 |
| [`viewer/css/11-print.css`](../../third_party/archify/viewer/css/11-print.css) | 查看器的打印样式。 |
| [`viewer/css/12-toolbar.css`](../../third_party/archify/viewer/css/12-toolbar.css) | 查看器的工具栏样式。 |
| [`viewer/css/13-menus.css`](../../third_party/archify/viewer/css/13-menus.css) | 查看器的菜单样式。 |
| [`viewer/css/14-canvas.css`](../../third_party/archify/viewer/css/14-canvas.css) | 查看器的画布样式。 |
| [`viewer/css/15-motion.css`](../../third_party/archify/viewer/css/15-motion.css) | 查看器的运动与过渡样式。 |
| [`viewer/css/16-explanation.css`](../../third_party/archify/viewer/css/16-explanation.css) | 查看器的说明内容样式。 |
| [`viewer/css/17-direct-edit.css`](../../third_party/archify/viewer/css/17-direct-edit.css) | 查看器的直接编辑样式。 |
