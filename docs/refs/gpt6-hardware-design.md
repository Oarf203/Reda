# 视频笔记：《使用 GPT-6 进行硬件设计：原理图、PSpice 与 PCB》

- 来源：<https://b23.tv/ORHA56n>（BV1Ygy7zvEBj，中文配音）
- 原作者：Inside Embedded | Polezero（YouTube `WF07pZi8Nrc`，2026-09-27）；搬运/配音：myfreax
- 视频时长 11 分 08 秒，无语音字幕。笔记根据[第一组画面](gpt6-hardware-frames1.png)和[第二组画面](gpt6-hardware-frames2.png)整理。

## 他做了什么

让 GPT-6（Codex）从零设计一块 **12 V → 5 V / 1 A 的四层 Buck 板**（TI **TPS54360**），
全流程：TI 选型 → 数据手册核算 → **PSpice 仿真** → 嘉立创 EDA 画原理图 → 布局 → 下单。

## 时间与成本（他自己报的数）

| 项 | 数值 |
|---|---|
| AI 运行时间 | **10 小时 16 分** |
| 总工时（含人） | **23 小时 06 分** |
| Token | **4.22 亿** |
| API 报价（9 月 24 日价） | 标准 ≈ **$630**；Fast/Priority ≈ **$1,260** |
| 实际支付 | Pro 套餐 + 重置券（不是按量付费） |

## AI 干了什么 / 人干了什么（他自己列的表）

| AI 做的（都打了勾） | 工程师做的 |
|---|---|
| Part search（选型检索） | Set scope（定需求边界） |
| Datasheets（读手册） | **IC choice / Check math（选型与算式复核）** |
| Simulation（仿真） | **Comp. redesign fc 1.5 → 10 kHz（补偿网络重设计）** |
| PCB design（画板） | **Schematic cleanup（原理图清理）** |
| | **Key parts placement（关键器件摆位）** |
| | **Final check / Order（终检与下单）** |

他原话（字幕）："Just looking at this, an engineer might seem to have little to do,
but whenever I dug into the results, someone had to step in."
—— **AI 全都"做完了"，但每一处细看都得人来兜底。**

## 三个最值得记住的点

### 1. 仿真 PASS ≠ 板子能用

画面最后直接对比：

```
Simulation  →  PASS（波形干净）
Real board  →  FAIL（噪声、容差、温度）
```

原话："It works in simulation, but real-world boards can be noisy and part variation
or temperature can cause unexpected results."
**仿真只是必要条件，不是充分条件。**

### 2. AI 自己也会说"布局有点散"

PCB 阶段字幕："但现在是元件有点分散，二极管可能也需要旋转一下
/ But right now, the parts look a bit scattered, and the diode should probably be rotated too."
—— **这正是我们今天在 BREATH-555 上遇到的同一个问题**（器件散、方向乱）。

### 3. 成本要按"工程"算，不是按"次"算

4.22 亿 token、$630–$1260 的 API 报价、10–23 小时工时 ——
这条视频给了一个真实的量级感：**AI 做一块小板不是几分钟的事，是一个工作日。**

## 对我们的意义（Reda）

| 他的观察 | Reda 的对应设计 |
|---|---|
| 选型与算式要人复核 | P5 器件选型 / P8 电气检查 必须留人工签核 |
| 补偿网络要重设计 | 判据里要有"仿真 → 实测偏差"的回归步骤（P11 首件验证） |
| 原理图要人工清理 | P4 之后强制"网表人工核对"（教程也强调） |
| 关键器件摆位靠人 | P6 布局：机器给初始解，人定关键器件位置 |
| 终检与下单靠人 | P10 制造包 / P12 复盘 留人工卡口 |
| 仿真 ≠ 实物 | P11 首件验证 必须实测（电压/纹波/温升） |

**结论**：这条视频其实是对 Reda「工序 + 判据 + 人工卡口」设计的一次外部验证——
AI 能把 80% 的活干完，剩下 20% 恰恰是决定板子能不能用的部分，而那 20% 必须产品化地留出人工环节。
