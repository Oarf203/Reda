---
name: hw-acceptance
title: 验收驱动设计
description: 先定义可失败的硬件测试用例，再依据验收证据评价候选。
version: 1.0.0
license: MIT
inspired-by: tdd
tags: 验收,测试用例,判据,反例,tdd,测试计划
stages: P0,P2,P3,P4,P5,P6,P7,P8,P9,P10,P11
---
# 验收驱动设计

输入为验收编号、规格上下限和证据类型。按指标选计算、网表、ERC、DRC、仿真或实测。先构造一个会越界的输入，确保检查器能识别失败。

用 skill_read 读取 references/matrix.md，填入上下边界、边界外和缺失数据用例。主代理按已有回执运行 workflow_verify，工序使用已登记的 verify_ 检查器。

逐项返回 PASS、FAIL、UNVERIFIED 或 BLOCKED 及证据位置。若越界例仍通过，停止放行并修正判据。不得用 DRC 结论代替功能或实物测试。
