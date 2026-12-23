# Archify 3.4.0 · Reda 本地核心

来自 tt-a1i/archify 的本地提取版。按 [UPSTREAM.json](UPSTREAM.json) 核对上游文件和 SHA-256；有 `upstreamSha256` 的为提取时修改的文件：禁远程品牌图、移除更新查询、修正长 SVG 命名空间检查、去掉分析模块未打包的服务脚本。其余清单文件保持原始字节。根目录入口、清单、中文示例和测试为本地新增。Reda 版 `cli.mjs` 增加分析覆盖摘要，输出报告不复制 `sourceText` 字段。

上游 [Apache-2.0](archify/LICENSE)、[历史 MIT](archify/LICENSE-MIT)、[NOTICE](archify/NOTICE)、[第三方声明](archify/THIRD_PARTY_NOTICES.md)、[源码分析器 MIT](archify/modules/code-analysis/LICENSE)、[依赖许可](archify/modules/code-analysis/vendor/LICENSES.txt) 及各字体、解析器等随附声明均保留。

开发版在本目录运行 `node --test test/core.test.mjs test/browser.test.mjs`。预生成查看器已包含在运行时，无需安装 npm 包。便携版仅带运行文件、声明与溯源清单，不带开发模板源码、样例和测试。使用说明见 Reda 源码的 `docs/ARCHIFY.md`。
