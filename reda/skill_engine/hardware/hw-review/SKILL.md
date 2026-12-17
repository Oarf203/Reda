---
name: hw-review
title: 独立工程审查
description: 对硬件候选、修改计划和交付证据进行独立复核，寻找遗漏与反例。
version: 1.0.0
license: MIT
inspired-by: code-review
tags: 审查,审计,复核,review,H4,设计评审
stages: P0,P1,P2,P3,P4,P5,P6,P7,P8,P9,P10,P11
---
# 独立工程审查

输入为冻结版本、验收表与候选差异。先根据规格独立推导边界，后读设计者结论。主代理用 hardware_verify_design 复核 source 和 snapshot，工序以登记输入及板级查询交叉核对。

按严重度列出位号或文件位置、触发工况、违反的约束、复现证据和最小修正。检查许可证、供电裕量、封装引脚、回流、热与制造约束。

输出阻断项、非阻断项、未覆盖项和独立复验建议。没有独立证据时不能自行签认 H4。历史回执需要先比对当前文件摘要。
