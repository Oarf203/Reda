---
name: hw-prototype
title: 原型与仿真验证
description: 用最小可复现原型、仿真模型和边界工况判断设计假设。
version: 1.0.0
license: MIT
inspired-by: prototype
tags: 原型,仿真,工况扫描,spice,模拟实验,逆变器
stages: P2,P3,P4,P8,P11
---
# 原型与仿真验证

输入为待验证假设、参数范围、模型来源与误差。列一个正常工况和一个预期失败的反例。主代理针对逆变器调用 workflow_inverter，传项目内的真实 file 和 simulate。其他电路按已登记模型使用 hardware_engineering_check。

每组保留模型版本、时间步长、输入、负载、输出、误差和判据。改变步长或边界条件复验敏感结论。演示文件 @demo 仅能验证工具链。

输出仿真工况表与实测缺口。模型不支持、激励缺失、结果不收敛或缺少原始波形时标 UNVERIFIED。实物验收另列。
