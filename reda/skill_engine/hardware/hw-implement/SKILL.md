---
name: hw-implement
title: 按规格修改工程副本
description: 按审核通过的差异计划预览和实施工程副本改动，核对非预期变化。
version: 1.0.0
license: MIT
inspired-by: implement-spec
tags: 实施改版,修改副本,按规格修改,工程改动,H5,换料
stages: P4,P5,P6,P7
---
# 按规格修改工程副本

输入为当前规格、参考交接、基线摘要和修改清单。主代理调用 workflow_propose 检查 H4，核实变更目标、允许差异和回退点。工序仅上交本工序证据与修改建议。

审查通过后按 evidence_id 使用 workflow_materialize，按 folder 调用 workflow_preview。逐项展示 request 和影响范围。取得相同请求的单次授权后才允许 workflow_apply。

用 workflow_verify 核对 apply 的 receipt_id，比较修改前后网表、器件、封装和非目标文件。发现意外差异立即隔离候选，保留基线。授权失效或版本变化需重审。
