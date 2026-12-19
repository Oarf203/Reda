---
name: hw-plan
title: 硬件工序拆解
description: 把硬件设计目标拆成有前置条件、负责人、验证证据和回退点的工序。
version: 1.0.0
license: MIT
inspired-by: to-tickets
tags: 任务拆分,任务规划,工序拆解,依赖规划,排期
stages: P0
---
# 硬件工序拆解

输入为规格、验收编号及当前工序目录。先用 workflow_plan 查 ready，再从 stage_directory 确认可用工序。不可把内部工序键直接当成派工编号。

每项注明输入版本、输出、验收检查、依赖和阻断原因。主代理用 task_plan 编排允许的只读分析，after 可引用其他步骤，依赖不得成环。独立的工序分析才用 delegate_parallel。

用 task_status 查完成项和证据。相互依赖或缺少输入时返回阻塞边，禁止通过重复派工消除错误。把审批和硬件写入留给单独步骤。
