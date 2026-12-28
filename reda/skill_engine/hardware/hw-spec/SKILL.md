---
name: hw-spec
title: 硬件需求规格书
description: 把已确认需求转成带单位、范围、出处和验收编号的硬件规格书。
version: 1.0.0
license: MIT
inspired-by: to-spec
tags: spec,规格书,需求文档,规格整理,设计指标
stages: P0
depends: hw-clarify
---
# 硬件需求规格书

输入为调研报告 refs/refs.md、用户答复、已知条件和参数表。调用 workflow_plan 取得 criteria、questions 与 ready。将每条需求链接到一个或多个实际返回的验收编号。

每行给出指标、上下限、单位、温度、负载、测点、依据、验收编号和待证项。分开典型值、保证值和绝对最大值。对效率约束同时声明输入输出测量边界。

对照原文反查遗漏和冲突。仅在用户要求保存且工具可用时，用 publish_record 发布 SPEC，核对实际保存的 spec.md 路径。已有记录按当前版本提出变更。没有确认的项保留待定。提示评审人打开「核对调研和需求」，一次核对并签认两份文档。
