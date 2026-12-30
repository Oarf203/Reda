// Original, schematic teaching diagrams. Only geometry derived from local lab controls enters the SVG.
function drawHardwareFigure(host,id,inputs,values){
  const ns='http://www.w3.org/2000/svg';
  const ink='#173744',muted='#40616c',teal='#007366',amber='#ae5318',base='#f7fbfa',soft='#cbece4',white='#fff';
  const svg=document.createElementNS(ns,'svg');
  svg.setAttribute('viewBox','0 0 408 182');
  svg.setAttribute('role','img');
  function shape(tag,attrs){
    const node=document.createElementNS(ns,tag);
    for(const [key,value] of Object.entries(attrs))node.setAttribute(key,String(value));
    svg.append(node);return node;
  }
  function caption(text){svg.setAttribute('aria-label',text);}
  function path(d,stroke=ink,width=2,dash='',fill='none'){
    return shape('path',{d,fill,stroke,'stroke-width':width,'stroke-linecap':'round','stroke-linejoin':'round','stroke-dasharray':dash||'none'});
  }
  function rect(x,y,width,height,fill=white,stroke=ink,rx=4){
    return shape('rect',{x,y,width,height,fill,stroke,rx,'stroke-width':1.5});
  }
  function dot(x,y,r=4,fill=ink){shape('circle',{cx:x,cy:y,r,fill});}
  function text(x,y,value,color=ink,anchor='middle',size=14){
    const label=shape('text',{x,y,fill:color,'text-anchor':anchor,'font-size':size,'font-weight':600});
    label.textContent=value;
  }
  function arrow(x,y,right,color){
    const dx=right?-8:8;
    path(`M${x+dx} ${y-5} L${x} ${y} l${dx} 5`,color,2.5);
  }
  function ground(x,y){
    path(`M${x} ${y} v6 m-12 0 h24 m-20 5 h16 m-12 5 h8`);
  }
  function resistor(x,y,label){
    rect(x,y-10,60,20,white,ink,1);text(x+30,y-18,label,teal);
  }
  function chip(x,y,w,h,main,sub){
    for(let dy=10;dy<h-3;dy+=15){
      rect(x-9,y+dy-3,w+18,6,'#d7e3e6',muted,1);
    }
    rect(x,y,w,h,ink,ink,6);dot(x+9,y+9,3,soft);
    text(x+w/2,y+h/2+(sub?-1:5),main,white);
    if(sub)text(x+w/2,y+h/2+17,sub,soft,'middle',12);
  }
  const [a,b,c,mode]=inputs;
  if(id==='bypass'){
    const x=246-(a-1)*27;
    caption('去耦电容与芯片相隔 '+a+' 格。上方供电，下方回流，阴影随间距变化。');
    rect(12,10,384,162,'#ecf7f3','#badbd4',12);
    for(let i=0;i<8;i++){
      const xx=246-27*i;
      path(`M${xx} 28 v127`,'#c0ded7',1,'2 5');
    }
    rect(x,56,285-x,75,'#ace1ce99','none',0);
    chip(294,31,79,120,'U1','芯片');
    path(`M${x} 81 V56 H294`,teal,5);
    path(`M294 131 H${x} V101`,amber,5);
    arrow((x+294)/2,56,true,teal);arrow((x+294)/2,131,false,amber);
    for(const yy of [81,101])path(`M${x-16} ${yy} h32`,ink,4);
    text(x,38,'C1',teal);text(x,152,'电容',muted);
    text(333,60,'VDD',soft);text(333,136,'GND','#ffd198');
    if(a>=5)text((x+286)/2,96,'瞬态回路',teal);
    if(a<5){text(34,83,'供电 →',teal,'start');text(34,111,'← 回流',amber,'start');}
  }else if(id==='return'){
    caption('信号由左向右，'+(a?'参考层中间开槽，示意回流沿槽边绕行。':'示意回流沿连续的参考层返回。'));
    rect(14,25,380,126,'#d9eee9','#afd4ca',9);
    if(a){
      rect(181,24,46,99,base,'#b3cbc6',1);text(204,46,'开槽',muted,'middle',12);
    }
    chip(33,53,58,61,'发送');chip(317,53,58,61,'接收');
    path('M91 63 H317',teal,4);arrow(264,63,true,teal);
    path(a?'M317 93 H243 V136 H165 V93 H91':'M317 93 H91',amber,3,'7 5');
    arrow(122,93,false,amber);
    text(134,49,'信号',teal);text(276,118,'回流',amber);
    text(204,172,a?'参考层有开槽':'参考层连续',muted);
  }else if(id==='pinout'){
    caption('示例八脚封装，'+(a?'底视图，一脚在右上方。':'顶视图，一脚在左上方。'));
    const left=a?8:1,right=a?1:8;
    for(let i=0;i<4;i++){
      const y=35+i*32;
      rect(106,y-7,196,14,'#d6e3e6',muted,2);
      text(89,y+5,a?left-i:left+i,!a&&!i?amber:ink);
      text(319,y+5,a?right+i:right-i,a&&!i?amber:ink);
    }
    rect(149,15,110,136,a?'#3b5c65':ink,ink,7);
    path('M192 16 a12 12 0 0 0 24 0',soft,2,a?'3 3':'');
    if(!a)dot(163,33,5,'#ffc766');
    rect(a?262:107,28,39,14,'#ffd89b',amber,2);
    text(204,78,a?'底视图':'顶视图',white);
    text(204,99,'S O I C  8',soft,'middle',12);
    text(204,173,a?'向后翻面，缺口仍朝上':'圆点示意一脚位置',muted);
  }else if(id==='led'){
    caption('电源、串联电阻与 LED，按正向压降估算电流。');
    path('M46 116 V64 H130 M190 64 H270 V83 M270 115 V142 H46 V126');
    path('M32 116 h28 M38 126 h16',ink,3);
    text(34,106,'+',teal);text(17,129,'−',ink);
    resistor(130,64,c+' Ω');text(86,111,a+' V',teal);
    if(values.ma>0)dot(270,99,Math.min(31,16+values.ma*.7),'#ffd26b75');
    path('M252 83 H288 L270 113 Z',amber,2,'',values.ma>0?'#ffb847':white);
    path('M252 115 H288',ink,3);
    if(values.ma>0){
      path('M292 80 l15 -14 m-7 0 h7 v7 M298 91 l15 -14 m-7 0 h7 v7',amber);
      arrow(230,64,true,teal);
    }
    text(338,111,'LED',amber);text(338,131,'VF '+b+' V',muted);
  }else if(id==='divider'){
    caption('R1 与 R2 串联，从中点取出电压。'+(mode?'已并联负载。':'负载未连接。'));
    text(30,81,a+' V',teal);dot(30,58);path('M30 58 H82 M142 58 H212 V92 M212 124 V148');
    resistor(82,58,'R1');text(112,91,b+' kΩ',muted);
    rect(202,92,20,32,white,ink,1);text(188,105,'R2',teal,'end');text(188,124,c+' kΩ',muted,'end');
    path('M212 58 H331 V92 M331 124 V148',mode?ink:'#93a7ae',2,mode?'':'4 5');
    rect(321,92,20,32,mode?soft:base,mode?ink:'#93a7ae',1);
    text(352,112,'RL',mode?teal:muted,'start');
    ground(212,148);ground(331,148);dot(212,58,5,teal);
    text(212,37,'Vout',teal);text(331,37,mode?(mode===1?'10 kΩ':'100 kΩ'):'断开',muted);
  }else if(id==='rc'){
    const {tau,out}=values;
    const right=Math.max(5*tau,c*1.1),x=t=>47+332*t/right,y=v=>146-109*v/3.3;
    caption('RC 充电曲线，虚线标记一个时间常数，橙点标记当前观察时刻。');
    path('M47 20 V146 H385',muted,1.5);
    path('M47 37 H379','#9fbab7',1.4,'4 4');
    text(38,42,'3.3',muted,'end');text(39,149,'0',muted,'end');
    text(47,15,'V',ink);
    path(`M${x(tau)} 146 V${y(3.3*(1-Math.exp(-1)))} H47`,muted,1.4,'4 4');
    path(Array.from({length:141},(_,i)=>{
      const t=right*i/140;
      return (i?'L':'M')+x(t)+' '+y(-3.3*Math.expm1(-t/tau));
    }).join(' '),teal,3);
    dot(x(c),y(out),5,amber);text(x(tau),166,'τ',teal);text(382,166,Number(right.toFixed(2))+' ms',muted,'end');
    text(216,118,'t = '+c+' ms',amber,'start');
  }else if(id==='budget'){
    const end=48+c*3.24,low=141-94*b/a,avg=141-94*values.avg/a;
    caption('一周期内工作与休眠电流的示例，虚线为平均值。');
    rect(48,47,end-48,94,soft,'none',0);
    path(`M48 141 V47 H${end} V${low} H372`,teal,3);
    path('M48 27 V141 H380',ink,1.5);
    path(`M48 ${avg} H372`,amber,2,'5 5');
    text(49,19,'电流',muted);text(48,162,'0',muted);text(372,162,'一个周期',muted,'end');
    text(124,34,'工作 '+c+'%',teal);text(302,34,'休眠 '+(100-c)+'%',muted);
    text(209,172,'虚线为平均值',amber,'middle',12);
  }else if(id==='levels'){
    caption('每行实点为发送端电平，空心点为接收端门限。');
    const line=(label,tx,rx,limit,y,ok)=>{
      const x=v=>101+264*v/limit,color=ok?teal:amber;
      text(16,y+5,label,ink,'start');
      path(`M101 ${y} H365`,'#cad9d8',7);
      path(`M${x(tx)} ${y} H${x(rx)}`,color,7);
      dot(x(tx),y,7,color);dot(x(rx),y,6,ink);dot(x(rx),y,3.5,white);
      text(x(tx),y-15,tx+' V',color);
      text(x(rx),y+26,rx+' V',muted);
    };
    line('高电平',a,b,5,43,values.high>=0);line('低电平',c,mode,1,119,values.low>=0);
    text(204,172,'上方标值为发送端，下方为接收门限',muted,'middle',12);
  }else if(id==='ldo'){
    caption('线性稳压器输入和目标输出，向下箭头示意损耗。');
    path('M33 72 H149 M259 72 H373',teal,3);
    chip(149,47,110,55,'LDO');dot(33,72,5,teal);dot(373,72,5,teal);
    text(79,50,'输入 '+a+' V',teal);text(327,50,'目标 '+b+' V',teal);
    if(values.loss===null)text(204,143,'压差不足',amber);
    else{
      path('M204 106 V136 l-6 -7 M204 136 l6 -7',amber,2+Math.min(6,values.loss/300));
      text(204,162,'耗散 '+Number(values.loss.toFixed(1))+' mW',amber);
    }
  }else if(id==='dfm'){
    const x=204-a*300,y=204+a*300;
    caption('铜线边缘间的距离与示例最小值对比，虚线标出要求的宽度。');
    rect(21,44,x-21,97,'#f9c896',amber,3);rect(y,44,387-y,97,'#f9c896',amber,3);
    text((21+x)/2,97,'铜',ink);text((387+y)/2,97,'铜',ink);
    path(`M${x} 92 H${y}`,teal,2);arrow(x+2,92,false,teal);arrow(y-2,92,true,teal);
    path(`M${204-b*300} 37 V149 M${204+b*300} 37 V149`,ink,1.7,'5 5');
    text(204,24,'间距 '+a+' mm',teal);text(204,171,'虚线间为要求下限 '+b+' mm',muted);
  }
  host.replaceChildren(svg);
}
