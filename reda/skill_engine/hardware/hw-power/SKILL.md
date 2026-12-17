---
name: hw-power
title: 效率与损耗预算
description: 依据输出功率和目标效率计算损耗上限，分项核对功率与热裕量。
version: 1.0.0
license: MIT
inspired-by: Reda
tags: 损耗,功耗预算,效率,效率预算,efficiency,导通损耗
stages: P2,P3,P4,P8,P11
---
# 效率与损耗预算

输入为输出有功功率 watts 和效率下限 eta，单位 W 和小数。确认同一稳态工况及辅助电源是否计入输入。用 skill_run 调用 scripts/loss.calc，例如 {"watts":48,"eta":0.88}。

允许总损耗等于 Pout / eta − Pout。48 W 与 88% 对应约 6.54545 W。分列开关、导通、磁性器件、辅助、驱动和其他损耗，标明每项温度、依据与不确定度，防止重复计入。

列上限、分项和、剩余裕量和未计入项。缺少损耗项或实测输入时只能报告预算。若分项和已经超限，标出差额，停止效率达标结论。
