---
name: hw-factory
title: 硬件全流程调度
description: 协调从一句话需求、参考复用、修改验证到工程交接的完整流程。
version: 1.0.0
license: MIT
inspired-by: software-factory
tags: 全流程,完整硬件,自动设计,从需求到交付,闭环开发
stages: P0
depends: hw-spec,hw-plan,hw-acceptance
---
# 硬件全流程调度

输入为原始需求与预算。先按依赖阅读澄清、规格、拆解和验收方法。用 workflow_plan 固定验收项，列出可并行的只读任务。

主代理按 stage_directory 分派参考、拓扑和独立审查。每个工序返回版本和证据。通过 H4 后才预览副本，逐次授权 H5，H6 重验，H7 复核交付，H8 收集实物反馈。

按阶段给出状态、证据编号、被阻塞的下一步与回退路径。审批、预算或依赖阻断时停止相关分支，保留独立分析结果。不得用任务已派发代替已完成。
