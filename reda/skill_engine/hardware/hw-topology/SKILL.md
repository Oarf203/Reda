---
name: hw-topology
title: 拓扑与功能模块建模
description: 从 Hardware IR、原理图和网表还原器件连接、电源路径与功能模块。
version: 1.0.0
license: MIT
inspired-by: domain-modeling
tags: 网表,拓扑,电源路径,模块识别,hardware ir,netlist
stages: P1,P2,P3,P4,P5,P6,P7,P8
---
# 拓扑与功能模块建模

输入为工程 source、目标板和关键位号。主代理调用 hardware_inspect_hardware 固定 snapshot，再用 hardware_analyze_modules 识别模块。工序使用 board_query 核实位号、引脚和两点路径。

已有模块、引脚与电压声明时，主代理用 hardware_system_check 复核必需模块和接口。没有限值时传 null，不能虚构依据。比较候选时同时固定 candidate_snapshot，用 reviews 列出受影响的位号、网络和复验依赖。候选器件的手册供电条件用 hardware_screen_parts 单独核对，保留原始证据编号。

每条功能路径列出起点、器件、引脚、网络和终点，标明同网、电阻路径或仅由标签推测。分离信号地、功率回流和隔离边界，标出方向依据。

输出模块端口表、跨模块连接和未决冲突。多板未指定、版本变化或未匹配引脚时停止推断。网表连通不能证明铜箔、时序与实际波形。
