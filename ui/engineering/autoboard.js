// Four-layer candidate preview in millimetres. Planes show intended extents only.
function autoBoardPreview(host,p,details,generate){
  const header=el('div','',host);header.className='pcb-group-row auto-head';
  el('strong',p.selected?'四层候选 · 方案 '+p.selected:'四层预检未通过',header);
  if(!p.selected){
    for(const reason of p.blockers)el('p',reason,host);
    details(host,'布局与布线失败详情',p.versions);
    return;
  }
  const g=p.geometry,q=p.result;
  const [w,h]=g.size_mm;
  el('small',w+' × '+h+' mm · '+q.parts+' 件 · '+q.net_count+' 网 · '+q.vias+' 过孔',header);
  const tabs=el('div','',host);tabs.className='pcb-group-row auto-view';
  const layer=el('select','',tabs);layer.setAttribute('aria-label','候选铜层');
  const net=el('select','',tabs);net.setAttribute('aria-label','高亮候选网络');
  const pick=(select,name,value)=>select.add(new Option(name,value));
  for(const [v,label] of [['','两面走线'],['1','L1　顶层'],['15','L2　地平面'],
                           ['16','L3　电源分区'],['2','L4　底层']])pick(layer,label,v);
  pick(net,'所有网络','');
  for(const n of Object.keys(g.routes).sort())pick(net,n,n);
  const label=el('label',' 显示位号 ',tabs);
  const text=el('input','',label);text.type='checkbox';text.checked=true;
  const hint=el('small','',tabs);
  const canvas=el('canvas','',host);
  canvas.width=1440;
  canvas.height=Math.min(1180,Math.max(520,Math.round(1440*h/w)));
  canvas.setAttribute('aria-label','候选 PCB 布局、走线与内层分区预览');
  const ctx=canvas.getContext('2d');
  const scale=Math.min((canvas.width-60)/w,(canvas.height-60)/h);
  const x=a=>(canvas.width-w*scale)*.5+a*scale;
  const y=b=>(canvas.height+h*scale)*.5-b*scale;
  const box=([a,b,c,d],fill,stroke)=>{
    if(fill){ctx.fillStyle=fill;ctx.fillRect(x(a),y(d),(c-a)*scale,(d-b)*scale);}
    if(stroke){ctx.strokeStyle=stroke;ctx.lineWidth=1.4;ctx.strokeRect(x(a),y(d),(c-a)*scale,(d-b)*scale);}
  };
  const disk=(a,b,r,color)=>{
    ctx.beginPath();ctx.arc(x(a),y(b),r*scale,0,Math.PI*2);ctx.fillStyle=color;ctx.fill();
  };
  const draw=()=>{
    const side=Number(layer.value),active=net.value;
    const highlight=n=>!active||n===active;
    const info=q.nets[active];
    hint.textContent=info?info.length_mm.toFixed(2)+' mm · '+info.lines+' 段 · '+info.vias+' 过孔':
      (side>=15?'分区意图 · 尚未重铺':'红色顶层 · 蓝色底层 · 金色焊盘');
    ctx.globalAlpha=1;
    ctx.fillStyle='#0c1c26';ctx.fillRect(0,0,canvas.width,canvas.height);
    box([0,0,w,h],'#12343c','#83c7ba');
    if(g.module&&side<15)box(g.module,'#45635e40','#9ab4a6');
    if(side>=15){
      let i=0;
      for(const [n,region] of Object.entries(g.fields)){
        if((side===15)!==(n===g.ground))continue;
        ctx.globalAlpha=highlight(n)?1:.22;
        box(region,i++?'#594433':'#1b5954','#65d1bb');
        const [a,b,c,d]=region;
        ctx.textAlign='center';ctx.font='bold 30px Consolas';ctx.fillStyle='#f3ffe4';
        ctx.fillText(n,x((a+c)/2),y((b+d)/2));
      }
    }
    ctx.lineCap='round';
    for(const l of [2,1]){
      if(side&&side!==l)continue;
      for(const [n,row] of Object.entries(g.routes)){
        ctx.globalAlpha=highlight(n)?.95:.12;
        ctx.strokeStyle=active===n?'#8fff75':l===1?'#ff8273':'#68afff';
        ctx.lineWidth=Math.max(1.5,row.width*scale);
        ctx.beginPath();
        for(const [k,a,b,c,d] of row.lines){
          if(l!==k)continue;
          ctx.moveTo(x(a),y(b));ctx.lineTo(x(c),y(d));
        }
        ctx.stroke();
      }
    }
    for(const p of g.pads){
      if(side>1&&!p.through)continue;
      ctx.globalAlpha=highlight(p.net)?.95:.18;
      box(p.bounds,active&&active===p.net?'#affd88':p.net?'#edc277':'#acafb8');
    }
    for(const [n,r] of Object.entries(g.routes)){
      ctx.globalAlpha=highlight(n)?1:.16;
      for(const [a,b] of r.vias){disk(a,b,.32,n===active?'#9eff84':'#e4b98c');disk(a,b,.15,'#0d252a');}
    }
    ctx.globalAlpha=1;
    for(const [a,b,d] of g.holes){disk(a,b,d/2+.08,'#87a19f');disk(a,b,d/2,'#0c1c26');}
    if(side===0||side===1){
      for(const [r,b] of Object.entries(g.bounds))box(b,null,'#f9fcf559');
      if(text.checked){
        ctx.textAlign='center';ctx.textBaseline='middle';ctx.lineWidth=4;
        ctx.font='bold 15px Consolas';ctx.fillStyle='#f4fffd';ctx.strokeStyle='#10252b';
        for(const [r,[a,b]] of Object.entries(g.parts)){
          ctx.strokeText(r,x(a),y(b));ctx.fillText(r,x(a),y(b));
        }
      }
    }
  };
  layer.onchange=net.onchange=text.onchange=draw;
  draw();
  const dec=q.decoupling?' · '+q.decoupling+' 对去耦最远 '+q.max_decoupling_mm.toFixed(3)+' mm':'';
  el('p',q.lines+' 段 · '+q.length_mm.toFixed(1)+' mm · 外层预检最小间距 '+q.minimum_clearance_mm+' mm'+dec,host);
  el('small','将重算并校验预览，在独立副本中重铺、重开、检查 DRC 和光绘。'+
     (p.native_rework?'原生错误最多局部返工 '+p.native_rework+' 轮。':'')+'不签认生产。',host);
  const button=el('button','生成副本并做原生复验',host);
  button.className='primary';button.onclick=generate;
  details(host,'候选对比及局部返工记录',p.versions);
  details(host,'网络分类与长度',q.nets);
  details(host,'去耦引脚复核',p.readback.decoupling);
  details(host,'封装丝印和钢网调整',p.artwork);
}
