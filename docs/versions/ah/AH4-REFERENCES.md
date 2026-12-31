# Reda v0.5.2+AH.4 参考与对标

在「参考与对标」对话中，可以直接要求代理根据已签认的需求整理对标草稿，逐项列出来源、差异和缺少的证据。涉及云端调用、联网检索或项目写入，仍按各自的权限处理。点击「运行 P2」只会运行工序检查。准备好文档后，请打开「人工评审」核对本版内容。

## 卡在清单时

共享清单只列编号和版本。大记录省略正文时，模型可以按编号取正文，也可以直接读取上游的 `spec.md`。同一轮中，读过的清单在版本不变时从参考工序的工具列表中移除。遇到明确的撰写任务而模型仍要求重复列清单时，最多再请模型选择一次下一步，不执行重复请求。模型调用仍计入预算。

检索到合适候选后可分析、对比，并按委托范围用 `reference_select` 生成交接材料。撰写对标草稿时使用 `publish_record`，首次可用编号 `REFS`。文件路径由 Reda 决定。主路径为 `refs/refs.md`，遇到人工编辑的文件会保留原文，以写入回执给出的路径为准。已有记录需要按版本提出变更。资料不足时标明缺口，不将未核实来源列为已采纳。评审文件 `reviews/P1.json` 使用内部工序键，由人工评审产生。

在允许使用历史的对话里，询问「你复用第一步干什么」「为什么卡住了」「哪里看回执」会直接根据当前会话的操作记录回答。可展开回复下方的「工具调用」查阅原始步骤。主代理在派工中止时会显示停止原因、已经取得的规格和交付缺项。

## DeepSeek 官方端点

[Responses API 兼容说明](https://api-docs.deepseek.com/zh-cn/guides/responses_api)列出了函数调用、流式结束事件和不生效的参数。[思考模式说明](https://api-docs.deepseek.com/zh-cn/guides/thinking_mode)解释了工具轮的推理历史要求。

- 对官方端点的 `deepseek-flash` 和 `deepseek-v4-pro`，自动模式优先使用原生函数。旧版 Responses 记录的默认文本选择在读取时按原生模式打开，不自动改写磁盘配置。需要固定文本调用时，可在新版本中重新选择「文本 JSON」并保存。「仅当前问题」始终不启用工具。自建转发服务保留原协议。
- Reda 保留函数调用和回执，不存储模型的内部推理。DeepSeek 原生工具请求使用非思考模式。Responses 用 `reasoning.effort=none`，Chat Completions 用 `thinking.type=disabled`。无工具和无工具历史的普通请求保留接口默认值。
- Responses 使用 `function_call` 和同一个 `call_id` 的 `function_call_output`。流式调用只在 `response.completed` 后执行。不能靠 `parallel_tool_calls` 限制 DeepSeek 的调用数，Reda 在本地按预算、权限和批量规则整批校验。
- `engineering_search` 向模型声明同层的 `query`、`kind`、`limit` 等字段。仍接受独立的旧版 `params` 对象或 JSON 字符串。混合两套字段、重复键和缺少独立公开检索词的外发请求会被拒绝。

## 短回归

```powershell
python -B -X utf8 scripts/isolated_regression.py test_ah4_references
```

测试使用隔离工程和模拟 HTTP，检查上游规格不变、草稿实际写出、审批独立、未代签、重复查询受限和追问零外发。只验证桌面启动、版本及清理时可设置 `REDA_WORKBENCH_SMOKE=1` 再运行 `node tests/desktop/test-workbench.mjs dist/AH.4/Reda.exe`。桌面脚本退出时回收自己启动的窗口和临时文件。离线回放不保证真实模型每次都会选择相同的工具。
