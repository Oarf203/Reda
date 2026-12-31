// Lessons are bundled with the UI. Stage keys are storage IDs, independent of visible P numbers.
const hardwareLessons=(()=>{
  const topics=[
    {
      id:'led',stage:'P4',group:'电路基础',title:'LED 限流',tags:'发光二极管 串联电阻 欧姆定律 正向压降 灯',
      terms:[
        ['VF','LED 正向导通时两端的电压。它随电流、温度和型号变化。'],
        ['mA','毫安是电流单位。1 A 等于 1000 mA。图中箭头表示约定的电流方向。']
      ],
      question:'换一颗 LED，限流电阻要跟着换吗？',
      idea:'供电电压减去 LED 的正向压降，剩下的电压落在串联电阻上。电阻值不变时，电阻两端的电压越大，通过 LED 的电流越大。',
      lab:'led',tryIt:'把电源从 3.3 V 调到 5 V，再把电阻调大，试着让电流回到原来的值。',
      task:'从原理图找到指示灯和串联电阻。核对灯的方向、正向压降范围、电源上限、驱动脚能力和电阻功率。',
      source:'基尔霍夫电压定律与欧姆定律。把正向压降近似为常量，电源剩余电压落在串联电阻上。',
      quiz:[
        ['供电 3.3 V，正向压降按 2 V 算，串联 330 Ω。电流约多少？',['10 mA','3.94 mA','1.3 mA'],1,'先减去 LED 上的 2 V。电阻承受 1.3 V，除以 330 Ω 得到约 0.00394 A。'],
        ['电源和电阻不变，换了一颗正向压降更低的灯，电流会怎样？',['变大','变小','不变'],0,'在定压降模型里，电阻分到的电压升高了。实物还要看温度和电流对正向压降的影响。']
      ]
    },
    {
      id:'divider',group:'电路基础',title:'分压与负载',tags:'电阻 ADC 采样 输入阻抗 分压器 并联',
      terms:[
        ['上臂与下臂','从输入到取样点的电阻叫上臂，从取样点到参考地的电阻叫下臂。'],
        ['并联 ∥','两个元件分别接在相同的两个节点上。接入并联负载后，多了一条分流路径。']
      ],
      question:'两颗一样的电阻，为什么测不到一半电压？',
      idea:'分压点接上负载后，负载与下臂电阻并联。下臂的等效阻值变小，输出电压也跟着降低。',
      lab:'divider',tryIt:'先让 R1 和 R2 都等于 10 kΩ，再接入一个 10 kΩ 负载，比较空载和带载输出。',
      task:'沿采样网络找到上、下臂和后级输入。若接 ADC，再查采样时间、允许的源阻抗和输入电压范围。',
      source:'直流电路基础 · 欧姆定律、基尔霍夫电流定律和并联电阻等效',
      quiz:[
        ['3.3 V 电源，两个 10 kΩ 电阻串联。空载中点是多少？',['3.3 V','1.1 V','1.65 V'],2,'两只电阻流过同一电流，阻值相同，电压各占一半。'],
        ['在上题中点与地之间再接 10 kΩ，输出约多少？',['1.1 V','1.65 V','2.2 V'],0,'下臂等效 5 kΩ，输出为 3.3 × 5 ÷ (10 + 5) = 1.1 V。']
      ]
    },
    {
      id:'rc',group:'电路基础',title:'RC 低通与充电',tags:'RC 滤波 电容 时间常数 截止频率 延时 电阻 噪声',
      terms:[
        ['时间常数 τ','描述一阶电路变化的快慢。由零开始充电，经过一个 τ，电压达到终值的约 63%。'],
        ['截止频率 fc','在这个一阶低通的截止频率处，正弦输出幅度降到低频时的约 70.7%。']
      ],
      question:'电容加大一倍，信号要等多久？',
      idea:'电阻限制充电电流，电容两端的电压会逐渐接近输入。电阻或电容变大，响应会变慢，一阶低通的截止频率也会降低。',
      lab:'rc',tryIt:'保持 R 不变，把 C 从 100 nF 改为 200 nF。观察同一时刻的电压和截止频率。',
      task:'在原理图标出输入和输出，看输出是否取自电容两端。核对信号源内阻、后级负载和允许的响应时间。',
      source:'Analog Devices · ADALM1000 SMU Training Topic 4，RC 电路的阶跃响应。一阶空载低通的幅频响应在 2πfRC = 1 时降至通带的约 0.707 倍。',
      quiz:[
        ['R 为 10 kΩ，C 为 100 nF，时间常数是多少？',['1 s','1 ms','100 ms'],1,'10,000 Ω × 0.0000001 F = 0.001 s，也就是 1 ms。'],
        ['从零开始，经过一个时间常数，电容电压大约达到阶跃幅度的多少？',['100%','50%','63%'],2,'一阶充电曲线在 t = RC 处的比例是 1 − exp(−1)，约为 63.2%。']
      ]
    },
    {
      id:'limits',stage:'P1',group:'选型与供电',title:'读懂数据手册',tags:'规格书 额定值 绝对最大值 推荐条件 电压 调研 datasheet',
      terms:[
        ['推荐工作条件','厂商给出的正常工作范围。阅读具体电气指标时，还要逐项核对测试条件。'],
        ['典型值 TYP','一组代表性条件下的常见表现。要查保证边界，请找适用条件下的 MIN 和 MAX。']
      ],
      question:'绝对最大值写着 6 V，就能长期用 5 V 吗？',
      idea:'先读推荐工作条件，再在电气特性表里查测试条件与保证值。绝对最大额定值描述应力边界，单靠它无法判断功能能否正常工作。',
      cases:[
        ['查工作范围','示例芯片推荐供电 3.0～3.6 V，绝对最大值 6 V。','3.3 V 落在推荐范围内。还应核对纹波、上电过程和温度。'],
        ['换成 5 V','同一颗芯片，电源改为 5 V。','5 V 已超出推荐范围。即使小于 6 V，也没有正常工作的保证。']
      ],
      task:'找出项目里一颗芯片的完整型号和手册修订号。记录供电范围、环境温度及对应表格，典型值单独标明。',
      source:'Texas Instruments · SZZA036C，Understanding and Interpreting Standard-Logic Data Sheets，第 3.3、3.5、3.6 节',
      quiz:[
        ['要判断一颗器件能否在 5 V 下正常工作，先看哪一栏？',['推荐工作条件','绝对最大额定值','包装数量'],0,'推荐条件给出器件的工作范围，还要结合电气特性的条件读保证值。'],
        ['只看到典型值，能直接把它写成整批器件的保证上限吗？',['温度相同就能','不能，需查最大值及测试条件','型号相同就能'],1,'典型值反映代表性表现。需要保证的上限，要在对应条件下查明确的最大规格。']
      ]
    },
    {
      id:'budget',stage:'P0',group:'选型与供电',title:'峰值与平均电流',tags:'需求确认 功耗 电源预算 待机 占空比 电池 续航',
      terms:[
        ['占空比 D','工作时长占整个周期的比例。每秒工作 100 ms，工作占比就是 10%。'],
        ['峰值','观察时段中出现的最高值。短时的电流峰值可能远高于一段时间的平均值。']
      ],
      question:'平时只有几毫安，为什么启动时会复位？',
      idea:'一段时间内消耗的电荷除以这段时长，就是平均电流。要判断供电能否应对短时负载，还要看峰值、持续时间、电源响应、储能和路径阻抗。',
      lab:'budget',tryIt:'把工作占比从 10% 降到 1%，观察平均电流和工作电流分别怎么变。',
      task:'在需求里把工作、待机、启动三种状态分开。写明电流、持续时间、允许的最低电压和测量点。',
      source:'电流的时间平均值。把工作与休眠两段的电流分别乘以持续时间，加起来再除以整个周期。',
      quiz:[
        ['工作时 100 mA，占 10% 时间，剩余时间为 1 mA。平均约多少？',['50.5 mA','10 mA','10.9 mA'],2,'100 × 0.1 + 1 × 0.9 = 10.9 mA，休眠期间仍消耗电流。'],
        ['降低工作占比，单次工作电流保持不变。供电设计还需要看什么？',['只看平均电流','峰值持续时间和电压跌落','只看休眠电流'],1,'平均值下降并不意味着突发负载消失。需要在负载端核对瞬态电压。']
      ]
    },
    {
      id:'levels',stage:'P2',group:'选型与供电',title:'数字接口电平',tags:'GPIO 高低电平 门限 噪声容限 VIH VOH VIL VOL UART 接口',
      terms:[
        ['VOH 与 VOL','输出端的高、低电压。分别关注保证的最低高电平和最高低电平。'],
        ['VIH 与 VIL','输入端能可靠识别为高或低的电压边界。落在两者之间时，逻辑值没有保证。']
      ],
      question:'两颗芯片都用 3.3 V，就一定能直连吗？',
      idea:'沿信号方向，把发送端保证的输出电平和接收端要求的输入门限成对比较。高、低电平都要留出余量。',
      lab:'levels',tryIt:'把接收端的高电平门限调到高于发送端保证值，看看哪一侧失去保证。',
      task:'选一条单向信号，分别找发送端和接收端的手册。核对供电、负载电流、温度、输入耐压和时序。',
      source:'Texas Instruments · SZZA036C，第 4.5.5、4.5.6 节的输入门限和第 4.6.5、4.6.7 节的输出电平',
      quiz:[
        ['VOH 最小 2.4 V，VIH 最小 2.0 V。高电平静态余量是多少？',['0.4 V','−0.4 V','4.4 V'],0,'高电平余量取输出下限减输入门限，即 2.4 − 2.0 = 0.4 V。'],
        ['两项静态余量都为正，能据此确定输入脚耐受 5 V 吗？',['能','时钟慢就能','仍须查输入电压限制和容限条件'],2,'静态逻辑判定和输入耐压是两项独立检查，断电状态也可能有额外限制。']
      ]
    },
    {
      id:'ldo',stage:'P3',group:'选型与供电',title:'LDO 压差与发热',tags:'电源树 稳压器 线性 降压 热 功率 损耗 压降',
      terms:[
        ['LDO','低压差线性稳压器。电流经过内部调整元件，部分电能转为热量。'],
        ['所需压差','在给定负载与温度下维持稳压所需的最小输入输出电压差。']
      ],
      question:'同样输出 3.3 V，输入越高越好吗？',
      idea:'线性稳压器需要一定压差才能稳压。超过所需压差后，在相同负载下，更多的输入电压会带来更大的耗散功率。',
      lab:'ldo',tryIt:'先把输入从 5 V 提高到 9 V，再降到 3.4 V，看看损耗和稳压条件如何变化。',
      task:'核对最低输入、峰值负载和温度对应的最大压差。再用最高输入检查耗散功率和板上散热条件。',
      source:'Texas Instruments · LDO Basics，压差与热设计。功率损耗取输入功率与输出功率之差，本例忽略接地电流。',
      quiz:[
        ['输入 5 V，输出 3.3 V，负载 100 mA，忽略静态电流，耗散多少？',['500 mW','170 mW','330 mW'],1,'输入和输出之差为 1.7 V，乘以 0.1 A 得到 0.17 W。'],
        ['目标 3.3 V，给定负载下要求至少 0.2 V 压差，输入最低 3.4 V，如何判断？',['保证稳压','只要功耗低就可以','压差不足，输出缺少保证'],2,'只有 0.1 V 的可用压差。实际输出需要查器件的掉压特性。']
      ]
    },
    {
      id:'pinout',stage:'P5',group:'封装与布板',title:'一脚与封装方向',tags:'封装 器件 顶视图 底视图 管脚 引脚 焊盘 极性 SOIC',
      terms:[
        ['一脚标记','圆点、缺口或倒角可能帮助定位 1 脚，含义以对应封装图为准。'],
        ['顶视图与底视图','从器件上面和下面观察同一组引脚。本图沿竖直轴翻转，所以左右位置互换。']
      ],
      question:'引脚数相同，为什么还会接反？',
      idea:'手册里的顶视图和底视图可能互为镜像。先看观察方向和一脚标记，再把引脚编号、功能和 PCB 焊盘逐个对齐。',
      lab:'pinout',tryIt:'将示例器件绕竖直轴翻到背面。一脚从画面的哪一侧移到了哪一侧？',
      task:'选一个有方向的器件，对照对应封装的机械图和引脚表，核对一脚、间距、外露焊盘及方向标记。',
      source:'Texas Instruments · SZZA036C，第 3.2 节 Pin Configuration and Functions',
      quiz:[
        ['引脚图标有 Bottom View，准备与顶视图比较，第一步做什么？',['按纸面位置直接抄','忽略一脚标记','先把观察面和朝向统一'],2,'翻面会改变观察方向。先对齐一脚与参照边，再比较编号和功能。'],
        ['两个八脚封装的引脚数相同，还要检查什么？',['脚距、尺寸、引脚功能和焊盘对应关系','只查丝印颜色','只查料号长度'],0,'脚数相同仍可能有不同的尺寸、定义或散热结构。']
      ]
    },
    {
      id:'bypass',stage:'P6',group:'封装与布板',title:'去耦电容的位置',tags:'PCB 布局 旁路 VDD GND 回路 电容 高频 电源 去耦',
      terms:[
        ['VDD 与 GND','图中的芯片电源端和电路参考地。实际板子可能有多组电源与参考地。'],
        ['寄生电感','焊盘、过孔和走线也具有电感。电流快速变化时，路径上的电感会影响电压。']
      ],
      question:'电容值没变，挪近芯片为什么有帮助？',
      idea:'芯片切换时会短暂需要更大的电流。附近的去耦电容能提供一部分电荷。供电和回流一起围成的路径越紧凑，通常越有利于降低寄生电感。',
      lab:'bypass',tryIt:'拖动电容的位置。从电容上端沿供电路径走进芯片，再沿地线回到电容下端，看看回路围住了多大一块区域。',
      task:'选一颗芯片，在原理图确认电源脚和对应去耦电容。到 PCB 上同时查看供电路径、回流路径、平面和过孔。',
      source:'Analog Devices · MT-101 Decoupling Techniques，局部去耦与寄生电感',
      quiz:[
        ['比较两种去耦布局时，应优先看哪一项？',['电容丝印与芯片中心的距离','供电和回流构成的完整回路','哪一颗电容更靠板边'],1,'电流要回到电容。如果地端绕远，即使供电一侧很短，整个回路仍可能很大。'],
        ['只凭图里一颗 C12 的位号，能确认它是去耦电容吗？',['不能，要查两端网络和电路用途','能，所有 C 都用于去耦','能，编号大于 10 即可'],0,'位号只提供线索。电容也可用于滤波或耦合，需要对照网络和手册。']
      ]
    },
    {
      id:'return',stage:'P7',group:'封装与布板',title:'信号回流路径',tags:'布线 参考平面 跨缝 GND 地平面 信号完整性 高速 走线',
      terms:[
        ['参考平面','与走线相邻的大面积导体层，可以为信号电流提供返回路径。'],
        ['快速边沿','信号从低到高或从高到低变化很快。即使重复频率低，边沿也可能含有高频成分。']
      ],
      question:'顶层走线很短，为什么仍要看下一层？',
      idea:'信号电流需要闭合回路。对紧邻连续参考平面的高速走线，高频回流往往集中在走线附近的平面上。跨过平面开槽，回流可能要绕行。',
      lab:'return',tryIt:'切换参考平面，观察信号路径保持不变时，回流路径为什么改变。',
      task:'在叠层里找出某条快速边沿信号的参考层。沿线检查开槽、换层和回流连接，结合实际接口指南复核。',
      source:'Texas Instruments · SCAA082A High-Speed Layout Guidelines，图 7～10',
      quiz:[
        ['图中信号跨过参考平面的开槽，最直接的风险是什么？',['铜厚必然改变','直流网络一定断开','回流可能绕行，回路变大'],2,'信号依然可能在直流上连通，但高频回流不再能沿原路径返回。'],
        ['检查回流时，除了信号层还需要看什么？',['邻近参考层与层间连接','只看丝印层','只看元件价格'],0,'叠层、参考平面的连续性和换层位置共同影响回流路径。']
      ]
    },
    {
      id:'rules',stage:'P8',group:'检查与验证',title:'读懂 ERC 和 DRC',tags:'电气检查 原理图 设计规则 PCB 间距 违规 网络 断线',
      terms:[
        ['ERC','电气规则检查。结合原理图连接与引脚类型，提示如驱动冲突等问题。'],
        ['DRC','设计规则检查。按启用的规则检查间距、线宽、连接等项目。']
      ],
      question:'布局看起来连好了，检查还要看什么？',
      idea:'ERC 依据原理图连接和引脚类型查找电气问题。PCB DRC 按已配置的规则检查板上几何与连接。两份报告各有覆盖范围。',
      cases:[
        ['原理图检查','某个网络连接了两个推挽输出。','先查引脚电气类型、实际驱动方式和使能条件。原理图检查能否提示冲突取决于库和规则配置。'],
        ['PCB 检查','同一块板上两条不同网络的线间距小于配置要求。','定位对象，核对网络、层、实测距离和适用规则。改动后应在同一版板文件上重新检查。']
      ],
      task:'在「证据」里找一项检查。记录运行工具、板文件版本和检查范围，遇到忽略项时核对原因。',
      source:'KiCad 9.0 · Schematic Editor 的 ERC 与 PCB Editor 的 DRC 说明。实际检查项以本项目工具配置为准。',
      quiz:[
        ['两条线不满足铜间距要求，先看哪一类报告？',['项目需求','PCB DRC','元件价格表'],1,'间距属于版图几何规则。需要查具体网络、层和使用的约束。'],
        ['PCB DRC 没有报错，可以直接确认电路功能正常吗？',['可以','重新命名文件就可以','还要核对设计意图、检查覆盖和实物表现'],2,'没有违反已启用的规则，仍可能有选型、时序或功能方面的问题。']
      ]
    },
    {
      id:'dfm',stage:'P9',group:'检查与验证',title:'制造间距与余量',tags:'DFM 可制造性 线宽 线距 板厂 工艺 极限 间隙',
      terms:[
        ['DFM','面向制造的设计。把图上的尺寸和结构同选定工艺的可制造范围逐项对照。'],
        ['铜间距','本例取两处铜图形相邻边缘的最短距离。从中心线量会把部分线宽也算进去。']
      ],
      question:'刚好达到最小间距，和留有余量有什么区别？',
      idea:'把测得的铜间距减去目标工艺的最小间距，能看出这条几何规则还剩多少余量。换铜厚、层别或厂家时，适用规则可能改变。',
      lab:'dfm',tryIt:'保持线距不变，调大示例要求值。注意余量等于零和小于零两种情况。',
      task:'从制造要求里查本次层数、铜厚及工艺对应的规则版本。分清线间距、孔到铜和铜到板边的约束。',
      source:'KiCad 9.0 · PCB Editor，Board Setup 中的 Constraints 与 Design Rules。练习数值为虚构工艺。',
      quiz:[
        ['示例要求至少 0.15 mm，测得 0.18 mm，余量是多少？',['0.03 mm','0.33 mm','−0.03 mm'],0,'0.18 − 0.15 = 0.03 mm。这里只比较了一个位置的一条规则。'],
        ['换到另一种铜厚，旧检查报告还可以直接用于放行吗？',['可以，走线没动','应先核对新工艺规则并重新检查','只需改项目名称'],1,'新的工艺条件可能改变制造约束。要确认适用规则和对应的设计版本。']
      ]
    },
    {
      id:'cam',stage:'P10',group:'检查与验证',title:'从 PCB 到制造包',tags:'DRC CAM Gerber IPC 钻孔 输出 制造包 光绘 网表 交付 生产',
      terms:[
        ['CAM','计算机辅助制造。这里关注准备交给工厂的文件、层别、钻孔和连接信息。'],
        ['Gerber','描述铜层、阻焊、丝印等图形的常用格式。还要核对配套钻孔和板框等资料。']
      ],
      question:'PCB 检查通过，为什么还要看导出的文件？',
      idea:'DRC 看的是编辑器中的设计和规则。制造复核还要看实际导出的铜层、钻孔和板框，并按检查范围与预期网络对照。',
      cases:[
        ['只看 DRC','板上规则检查通过，但导出的压缩包漏了一层铜。','编辑器里的结果无法证明压缩包内容齐全。先复核输出层表、钻孔和板框。'],
        ['再看 CAM','报告与候选版本相符，所查网络没有发现开路或短路。','这只覆盖报告列出的检查。仍须单独核对工艺、装配、授权和实物验证状态。']
      ],
      task:'在候选 PCB 的「核对本版」里对照版本与来源、原生 DRC 和 CAM 报告。确认它们指向同一候选，再看检查范围。',
      source:'Reda · AJ 四层板审查流程及 AK 交付核对规则。KiCad 9.0 · PCB Editor，Fabrication Outputs',
      quiz:[
        ['DRC 是昨天的，今天改了布线。先做什么？',['只看旧报告最后一行','用今天的设计重新生成并核对报告与制造文件','把旧文件改成今天的文件名'],1,'布线已经变化，旧证据无法覆盖新版本。需要在同一版资料上完成检查。'],
        ['同版 DRC 和 CAM 都通过，Reda 是否自动授权生产？',['会','只要没有短路就会','不会，仍需独立的授权流程'],2,'版本核对和检查报告描述技术证据。授权与首件实测各自独立。']
      ]
    },
    {
      id:'probe',stage:'P11',group:'检查与验证',title:'测量也会影响波形',tags:'示波器 探头 首件验证 过冲 振铃 负载 测量 实测',
      terms:[
        ['探头负载','探头接入后，其输入电阻与电容也参与电路，可能改变被测点的信号。'],
        ['振铃','波形在变化后围绕目标值来回摆动。电路本身和测量接法都可能造成这种现象。']
      ],
      question:'看到尖峰，怎么分辨是电路还是测量带来的？',
      idea:'探头会给被测点增加负载，连接路径也有寄生电感。尤其在快速边沿下，测量系统可能改变你看到的上升时间和振铃。',
      cases:[
        ['观察记录 A','低压教学板，示例记录使用较长的探头接地线，边沿后有明显振铃。','这条记录还不足以定位根因。先确认探头补偿、带宽、参考点及接法等测量条件。'],
        ['对照记录 B','同一低压教学板和信号，示例记录仅缩短接地连接，振铃明显减小。','测量回路可能贡献了部分振铃。要保留两份条件和波形，继续验证其他可能原因。']
      ],
      task:'查看已有的低压测试记录。检查是否写明测点、参考点、带宽、探头衰减、负载与接法。空白项目标为待测。',
      source:'Tektronix · The ABCs of Probes，探头负载与接地引线电感。这里只比较已有记录。',
      quiz:[
        ['两次记录的测点相同，接地引线不同，振铃变化明显，说明什么？',['测量回路可能影响结果','元件一定损坏','一定是软件错误'],0,'引线电感和探头电容可能产生附加振铃，需要控制测量条件再判断。'],
        ['想让同事复核一张波形，除了截图还需要什么？',['只写项目名','只写截图日期','板版次、测点、接法、量程和负载等条件'],2,'记录完整测量条件，才有机会复现并判断变化来自哪里。']
      ]
    },
    {
      id:'retest',stage:'P12',group:'检查与验证',title:'改板后的对照复测',tags:'复盘 复测 变量 归因 版本 验证 证据 实验',
      terms:[
        ['控制变量','只改变想验证的一项条件，尽量保持其他因素一致，并记录仍有差异的地方。'],
        ['重复性','在相同条件下多次测量，观察结果是否接近，同时记录偏差范围。']
      ],
      question:'新版表现更好，能确定是哪项修改起作用吗？',
      idea:'先固定板版次、激励、负载、环境和测量方法，再比较目标变量。多个条件一起变化时，保留观察结果，同时标明尚未排除的解释。',
      cases:[
        ['同时改三项','示例中更换了电容、负载和探头接法，纹波从 40 mV 降至 18 mV。','可以记录差异，但无法单独归因给电容。先把负载和测量配置对齐。'],
        ['只改一项','同版样板、相同测点和负载，只有电容变化，多次记录一致。','这组对照更能支持电容影响的假设。仍需给出测量误差和适用范围。']
      ],
      task:'在复盘里写下原假设、变更、同条件前后记录、残余风险和下一次要验证的点。把仿真、设计检查、实测分栏。',
      source:'Reda · 首件验证、复盘与版本追溯流程。示例数值为教学假设。',
      quiz:[
        ['电容和负载同时改变后纹波下降，能归因于电容吗？',['能，下降就能证明','暂不能，负载也改变了','能，只要结果是毫伏级'],1,'还有一个变量同时发生了变化，需要控制负载，再重复观察。'],
        ['只有仿真波形，首件栏应该怎么写？',['实测通过','无需实测','实测待完成，另附仿真条件与结果'],2,'仿真结果来自模型。样板测量需要独立记录，不能由课程答题或仿真替代。']
      ]
    }
  ];
  const byId=new Map(topics.map(topic=>[topic.id,topic]));
  const byStage=new Map(topics.filter(t=>t.stage).map(t=>[t.stage,t]));
  function recommend(stage,part){
    const fallback=byStage.get(stage)||byId.get('led');
    if(!part)return fallback;
    const prefix=/^([A-Z]+)\d/i.exec(String(part.ref||''))?.[1].toUpperCase();
    const match={R:'divider',C:stage==='P6'?'bypass':'rc',LED:'led',D:'pinout',U:'pinout',J:'pinout',Q:'pinout'};
    return byId.get(match[prefix])||fallback;
  }
  // Choose up to three distinct nets from an unambiguous part in the already displayed snapshot.
  // A schematic label by itself cannot establish a link to a PCB pad.
  function boardQuiz(model,part){
    if(!model?.board?.snapshot||!part?.ref||!model.document||!Array.isArray(model.pads)||!Array.isArray(model.parts))return [];
    if(model.document.kind!=='pcb'&&(model.document.kind!=='sch'||part.status!=='matched'))return [];
    if(model.parts.filter(p=>p.ref===part.ref).length!==1)return [];
    const pins=new Map();
    for(const pad of model.pads){
      if(pad.ref!==part.ref)continue;
      const pin=String(pad.pin??''),net=pad.net;
      if(!pin.trim()||pin.length>24)continue;
      if(pins.has(pin)&&pins.get(pin)!==net)return [];
      pins.set(pin,net);
      if(pins.size>512)return [];
    }
    const choices=[];
    for(const [pin,net] of [...pins].sort(([a],[b])=>a.localeCompare(b,'en',{numeric:true}))){
      if(typeof net!=='string'||!net.trim()||net.length>64||choices.some(c=>c.net===net))continue;
      choices.push({pin,net});
      if(choices.length===3)break;
    }
    if(choices.length<2)return [];
    // Keep a few other pad labels as reading examples, never a copy of the whole circuit.
    for(const choice of choices){
      const examples=new Set();
      for(const pad of model.pads){
        if(pad.net!==choice.net||!pad.ref||pad.ref===part.ref||!String(pad.pin??'').trim())continue;
        const name=pad.ref+'.'+pad.pin;
        if(name.length<=48)examples.add(name);
        if(examples.size===3)break;
      }
      choice.others=[...examples];
    }
    return choices;
  }
  function find(query){
    const terms=String(query||'').trim().toLowerCase().split(/\s+/);
    return topics.filter(t=>{
      const text=[t.title,t.group,t.tags,t.question,...t.terms.map(([name])=>name)].join(' ').toLowerCase();
      return terms.every(term=>text.includes(term));
    });
  }
  // Store only finite topic IDs and per-question outcomes in this WebView profile.
  function progress(storage){
    const key='reda.learning.v1';
    const state={last:'',grades:{}};
    let saved=true;
    try{
      const data=JSON.parse(storage().getItem(key)||'{}');
      if(byId.has(data?.last))state.last=data.last;
      for(const t of topics){
        const grades=data?.grades?.[t.id];
        if(Array.isArray(grades)&&grades.length===t.quiz.length&&grades.every(g=>[0,1,-1].includes(g)))
          state.grades[t.id]=grades;
      }
    }catch{saved=false;}
    function visit(id){
      if(!byId.has(id))return;
      state.last=id;
      try{storage().setItem(key,JSON.stringify(state));saved=true;}catch{saved=false;}
    }
    function grade(id,index,choice){
      const item=byId.get(id);
      if(!item||!Number.isInteger(index)||!item.quiz[index]||!Number.isInteger(choice)||
         choice<0||choice>=item.quiz[index][1].length)return;
      const grades=state.grades[id]??=item.quiz.map(()=>0);
      grades[index]=item.quiz[index][2]===choice?1:-1;
      visit(id);
      return grades[index];
    }
    function status(id){
      const grades=state.grades[id]||[];
      if(grades.includes(-1))return 'review';
      if(grades.length&&grades.every(g=>g===1))return 'done';
      return 'open';
    }
    function first(id){
      const grades=state.grades[id]||[];
      const missed=grades.indexOf(-1);
      return missed>=0?missed:Math.max(0,grades.indexOf(0));
    }
    function summary(){
      const done=topics.filter(t=>status(t.id)==='done').length;
      const review=topics.filter(t=>status(t.id)==='review');
      return {done,review,last:byId.get(state.last),saved};
    }
    return {visit,grade,status,first,summary};
  }
  return {topics,byId,recommend,boardQuiz,find,progress};
})();
