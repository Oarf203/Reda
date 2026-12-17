---
name: hw-repair
title: 限次修复与回归
description: 针对失败判据定位根因，限次修复候选并执行同条件回归。
version: 1.0.0
license: MIT
inspired-by: loop-me
tags: 自动修复,重新验证,回归,反复失败,限次重试
stages: P2,P3,P4,P5,P6,P7,P8,P9,P11
depends: hw-diagnose
---
# 限次修复与回归

输入为失败回执、可复现反例、基线和预算。先给出最大迭代次数、时间或费用上限，以及回退版本。缺少授权时仅给出修复计划。

每轮记录失败编号、位置和根因，主代理用 workflow_verify 的 propose 请求建议。一次只改一个原因，新增硬件候选必须重新预览与授权。草稿语法才使用 draft_repair。

对同一反例、目标判据及邻近指标复验。错误重复、无改善、出现回归、版本变化或达到预算立即停止，保留基线并报告最后一轮证据。
