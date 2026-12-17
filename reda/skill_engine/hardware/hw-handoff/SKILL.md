---
name: hw-handoff
title: 多模型工序交接
description: 切换模型、上下文或工序前整理可复核的项目交接摘要。
version: 1.0.0
license: MIT
inspired-by: handoff
tags: 交接,移交,切换模型,工序交接,handoff,换模型
---
# 多模型工序交接

输入为当前任务、决策记录、版本与未完成项。按权限用 lookup_record 或 shared_status 核对当前版本。主代理用 evidence_read 抽查关键证据。

将已确认事实、推断、待核实项分开。每项写上工程相对路径、版本、证据编号、验收状态和下一步负责人。指出哪些回执只在原任务可读。

输出可在下一工序复查的简短清单。缺失版本或发生变更时标为待复验。去除密钥、私有配置与无关历史。交接不继承写入审批。
