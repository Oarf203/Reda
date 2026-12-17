---
name: hw-diagnose
title: 电路故障定位
description: 排查异常波形、掉电、失效与间歇故障，记录可区分假设的证据。
version: 1.0.0
license: MIT
inspired-by: diagnosing-bugs
tags: 排障,根因,诊断,异常波形,故障定位,debug,掉电
stages: P2,P3,P4,P5,P6,P7,P8,P9,P11,P12
---
# 电路故障定位

输入为现象、最后正常版本、首次异常版本和复现条件。用 board_query 或 hardware_inspect_hardware 将症状映射到引脚与网络，再对照历史变更。

建立至少两个相互竞争的解释，例如供电跌落和复位时序。列出每个解释预言的现象、可证伪证据与最小单变量检查。优先用已有测量和仿真回执。

输出症状、证据、已排除项、候选根因与下一项验证。无法区分假设时标未定位，禁止据此直接换料。涉及危险电压的实测交给具备条件的人员。
