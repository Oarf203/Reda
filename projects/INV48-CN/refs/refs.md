# P1 · 参考设计与复用判断

本地两次检索均无候选，见 [原始查询](initial.json)、[扩展查询](broad.json) 和 [比较结果](broad-comparison.json)。以下厂商资料用于架构研究。没有授权可直接复用的网表，未下载或执行外部程序。

| 来源 | 适用范围 | 本项目处置 |
|---|---|---|
| [TI TIDM-HV-1PH-DCAC](https://www.ti.com/tool/TIDM-HV-1PH-DCAC) | 380 V 直流输入、220 V / 50 Hz 输出，具备电压源模式 | 优先参考独立电压源模式。不能据此推断低压升压级效率或 48 W 下表现。控制器、磁件与保护均需重做 |
| [Microchip AN1279](https://www.microchip.com/en-us/application-notes/an1279) | 正弦 UPS 架构线索 | 厂商站直接核验返回 HTTP 403，暂不采信器件值和效率，也不引入充电、切换及并网功能 |
| [TI TIDM-SOLAR-DCDC](https://www.ti.com/tool/TIDM-SOLAR-DCDC) | 输入 200–300 V，输出 400 V，500 W | 与 20–30 V 输入不匹配，淘汰。输出母线相近不足以满足准入条件 |

TI 官方页面本次读取的响应 SHA-256 依次为 `78bb0a96e6cd517b413f252024b1848dd1cd8f29619754bc9226ac9aa6c66aaf` 和 `592cb09c2aca4ebb293398003213b98b4f0fcfdc94e1e2a90a2fa986f3327d6d`。动态网页哈希只代表当次响应。

Reda 已登记 [TIDUAY6E](tiduay6e.json) 和 [TIDUB21D](tidub21d.json)，均为 TI terms / research_only。下载请求受本机安全中心 cloud 审批限制，PDF 原文及其哈希尚缺。优先审查电压源指南，排除并网方案。无可复用工程前不发布 S6 修改计划，不对参考作虚假签认。
