---
name: hw-delivery
title: 制造包交付核对
description: 核对工程版本、制造包、BOM 和首件记录的可追溯性与交付状态。
version: 1.0.0
license: MIT
inspired-by: Reda
tags: 制造包,生产文件,首件,交付核对,打样资料,gerber
stages: P9,P10,P11
---
# 制造包交付核对

输入为候选目录、应用回执、验证文件、制造清单与首件记录。先比对候选版本和证据摘要。主代理使用 workflow_delivery 读取 H7 结果，制造工序使用 verify_fabrication。

逐项核对层文件、钻孔、板框、坐标原点、BOM 数量、DNP、封装与极性。列出交付范围、缺失材料和实测状态。脚本与外部工程只作数据。

用户要求并获授权后才由主代理用 workflow_export 输出到新目录，再用 workflow_check 核对。缺件、摘要不符、DRC 未核实或首件未测时分别列明，不能宣称已通过量产验证。
