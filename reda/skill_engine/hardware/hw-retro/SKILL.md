---
name: hw-retro
title: 工程复盘与经验沉淀
description: 从打样反馈、失败案例和用户纠正提取适用条件明确的工程经验。
version: 1.0.0
license: MIT
inspired-by: retro
tags: 复盘,经验沉淀,故障反馈,打样反馈,retro,回顾
stages: P11,P12
---
# 工程复盘与经验沉淀

输入为原验收标准、实际结果、变更记录与可复查证据。先用 workflow_find 或 find_lessons 搜索既有经验，标明相同和不同条件。

按现象、根因、修复、适用边界、禁用条件、回归反例写成经验草案。区分用户观察、仿真与实测。将未解决的问题保留为独立任务。

已闭环且有授权时按实际工序能力使用 save_lesson 或由主代理 workflow_capture 存档。缺少实测或无法追溯时只留草案，技能升级须经用户选择。
