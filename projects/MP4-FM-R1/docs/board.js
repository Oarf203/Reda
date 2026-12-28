"use strict";
(() => {
  const $ = id => document.getElementById(id);
  const svg = $("plot"), marks = $("marks");
  const layers = ["top", "inner1", "inner2", "bottom"];
  const images = ["GTL", "G1", "G2", "GBL"];
  const sort = (a,b) => a.localeCompare(b, "en", {numeric:true});
  const refs = Object.keys(BOARD.parts).sort(sort);
  const pads = refs.flatMap(ref => BOARD.parts[ref].pads.map(([pin,net,x,y,side,name]) =>
    ({id:ref+"."+pin,ref,pin,net,x,y,side,name})));
  const nets = [...new Set(pads.map(p => p.net).filter(Boolean))].sort(sort);
  const probes = [
    ["5 V","J1.2"],["3.3 V","C4.1"],["3.0 V","C8.1"],["GND","J1.6"],
    ["I²C","R10.2"],["I²S","R3.2"],["SPI","J2.4"],["FM","U2.2"],["L OUT","J3.4"]
  ];
  const find = id => pads.find(p => p.id === id);
  const clamp = (x,lo,hi) => Math.min(hi,Math.max(lo,x));
  const fixed = x => x.toFixed(2);
  let layer=0, scale=1, cx=49, cy=38, part="", net="", pad=null, drag=null;
  const screenX = x => layer===3 ? 98-x : x;
  const screenY = y => 76-y;
  const accessible = p => !layer || p.side==="both";
  const xmlNS = "http://www.w3.org/2000/svg";

  function element(tag, value, parent) {
    const node = document.createElement(tag);
    node.textContent = value;
    parent.append(node);
    return node;
  }
  function draw(tag, attributes) {
    const shape=document.createElementNS(xmlNS,tag);
    for (const [key,val] of Object.entries(attributes)) shape.setAttribute(key, val);
    marks.append(shape);
  }
  function viewport() {
    const halfW=49/scale, halfH=38/scale;
    cx=clamp(cx,halfW,98-halfW);
    cy=clamp(cy,halfH,76-halfH);
    svg.setAttribute("viewBox",[cx-halfW,cy-halfH,2*halfW,2*halfH].join(" "));
    $("less").disabled=scale<=1;
    $("more").disabled=scale>=12;
    $("fit").textContent=scale===1 ? "整板" : scale.toFixed(1)+"×";
    $("fit").setAttribute("aria-label","恢复整板显示");
  }
  function zoom(next, x, y) {
    const target=clamp(next,1,12);
    if (x!==undefined) {
      cx=x+(cx-x)*scale/target;
      cy=y+(cy-y)*scale/target;
    }
    scale=target;
    viewport();
  }
  function focusPoint(enlarge) {
    const obj=pad || BOARD.parts[part];
    if (!obj) return;
    cx=screenX(obj.x);
    cy=screenY(obj.y);
    zoom(enlarge ? Math.max(scale,4) : scale);
  }
  function project() {
    marks.replaceChildren();
    const active=net || pad?.net;
    const tracks=BOARD.tracks.filter(t => t[0]===active && t[1]===layers[layer]);
    const vias=BOARD.vias.filter(v => v[0]===active);
    for (const [stroke,extra] of [["#051b25",.28],["#ffdb44",.06]]) {
      for (const [,,x1,y1,x2,y2,w] of tracks) {
        draw("line",{x1:screenX(x1),y1:screenY(y1),x2:screenX(x2),y2:screenY(y2),
          stroke,"stroke-width":w+extra,"stroke-linecap":"round"});
      }
    }
    for (const [,x,y] of vias) {
      draw("rect",{x:screenX(x)-.39,y:screenY(y)-.39,width:.78,height:.78,
        fill:"#ffdd46",stroke:"#152022","stroke-width":.16});
    }
    for (const p of pads) {
      const attached=active && p.net===active;
      if ((!attached && p.ref!==part) || (!accessible(p) && p!==pad)) continue;
      const attr={cx:screenX(p.x),cy:screenY(p.y),r:p===pad ? .7 : .42,fill:"none"};
      if (!accessible(p)) attr["stroke-dasharray"]=".3 .2";
      draw("circle",{...attr,stroke:"#052127","stroke-width":.36});
      draw("circle",{...attr,stroke:attached ? "#ffe455" : "#59feef","stroke-width":.21});
    }
    const obj=pad || BOARD.parts[part];
    if (obj) {
      const size=pad ? 1.07 : 1.35;
      const point={cx:screenX(obj.x),cy:screenY(obj.y),r:size,fill:"none"};
      if ((pad && !accessible(pad)) || (!pad && layer)) point["stroke-dasharray"]=".42 .22";
      draw("circle",{...point,stroke:"#152022","stroke-width":.6});
      draw("circle",{...point,stroke:"#ff7293","stroke-width":.37});
    }
    $("direction").textContent=["L1 · 顶视","L2 · 顶视 / 地平面","L3 · 顶视 / 分区供电","L4 · 从背面看 / 左右镜像"][layer];
    $("detail").textContent=active
      ? active+" · 本层 "+tracks.length+" 段线 · 全板 "+vias.length+" 个过孔"
      : (pad ? "独立留空脚，无连接。" : "青色圈标出当前器件的焊盘。");
  }
  function changeLayer(index) {
    if ((layer===3)!==(index===3)) cx=98-cx;
    layer=index;
    $("copper").setAttribute("href","PCB-"+images[index]+".png");
    for (const b of document.querySelectorAll("[data-layer]"))
      b.setAttribute("aria-pressed",String(+b.dataset.layer===index));
    viewport();
    project();
  }
  function select(ref, signal="", point=null, scroll=true) {
    part=ref;
    net=signal;
    pad=point;
    $("part").value=part;
    $("net").value=net;
    $("center").disabled=!(part || pad);
    const rows=pads.filter(p => net ? p.net===net : p.ref===part);
    const summary=$("summary"), list=$("pads");
    summary.replaceChildren();
    list.replaceChildren();
    const info=BOARD.parts[part];
    if (info) {
      element("h2",part+"　"+(info.value && info.value!==info.name ? info.value : info.name),summary);
      element("p",info.group+" · "+info.code+" · "+info.angle+"° · 顶装",summary);
      element("p",info.name+"　"+info.footprint,summary);
      if (pad) {
        const name=String(pad.name)!==String(pad.pin) ? " / "+pad.name : "";
        element("p",pad.id+name+"　"+(pad.net || "NC")+"　"+(pad.side==="both"?"贯穿":"顶面"),summary);
      }
      const link=element("a","原理图第 "+info.page+" 页 ↗",element("p","",summary));
      link.href="MP4-FM-R1-schematic.pdf#page="+info.page;
    } else {
      element("h2",net,summary);
      element("p",rows.length+" 个焊盘，涉及 "+new Set(rows.map(p=>p.ref)).size+" 个器件。选择一行可查看所属器件。",summary);
    }
    $("listname").textContent=(net ? "网络端点" : "器件引脚")+" · "+rows.length;
    for (const p of rows) {
      const row=element("button","",list);
      row.className="row";
      row.setAttribute("aria-pressed",String(p===pad));
      for (const cell of [p.id,p.net || "NC",fixed(p.x),fixed(p.y)]) element("span",cell,row);
      row.onclick=()=>{
        select(p.ref,"",p);
        list.querySelector('[aria-pressed="true"]').focus({preventScroll:true});
      };
    }
    if (scroll) list.scrollTop=Math.max(0,rows.indexOf(pad)-2)*(list.firstElementChild?.offsetHeight||0);
    for (const b of $("probes").children) b.setAttribute("aria-pressed",String(b.dataset.pad===pad?.id));
    if (scale>1) focusPoint(false);
    project();
  }
  function jump(id) {
    const p=find(id);
    if (p) select(p.ref,"",p);
  }
  function coords(event) {
    const point=new DOMPoint(event.clientX,event.clientY).matrixTransform(svg.getScreenCTM().inverse());
    return [point.x,point.y];
  }
  function updateReadout(event) {
    const [x,y]=coords(event);
    $("cursor").textContent="X "+fixed(screenX(x))+"   Y "+fixed(screenY(y))+" mm";
  }
  function pick(event) {
    const [x,y]=coords(event);
    const d=p => Math.hypot(screenX(p.x)-x,screenY(p.y)-y);
    const visible=pads.filter(accessible).sort((a,b)=>d(a)-d(b));
    const target=visible[0];
    if (target && d(target)<Math.max(1.1,2/scale)) return jump(target.id);
    if (!layer) {
      const ref=refs.slice().sort((a,b)=>d(BOARD.parts[a])-d(BOARD.parts[b]))[0];
      if (d(BOARD.parts[ref])<3) select(ref);
    }
  }
  svg.addEventListener("wheel",event=>{
    event.preventDefault();
    zoom(scale*(event.deltaY>0 ? .8 : 1.25),...coords(event));
    updateReadout(event);
  },{passive:false});
  svg.onpointerdown=event=>{
    if (event.button!==0 || drag) return;
    svg.setPointerCapture(event.pointerId);
    drag={id:event.pointerId,x:event.clientX,y:event.clientY,cx,cy,moved:false};
  };
  svg.onpointermove=event=>{
    if (drag && drag.id===event.pointerId) {
      const dx=event.clientX-drag.x, dy=event.clientY-drag.y;
      if (Math.hypot(dx,dy)>4) drag.moved=true;
      if (drag.moved) {
        svg.classList.add("drag");
        const ratio=98/svg.getBoundingClientRect().width/scale;
        cx=drag.cx-dx*ratio;
        cy=drag.cy-dy*ratio;
        viewport();
      }
    }
    updateReadout(event);
  };
  svg.onpointerup=event=>{
    if (!drag || drag.id!==event.pointerId) return;
    if (!drag.moved) pick(event);
    drag=null;
    svg.classList.remove("drag");
  };
  svg.onlostpointercapture=()=>{drag=null;svg.classList.remove("drag")};
  svg.onpointerleave=()=>$("cursor").textContent="左下角原点　98 × 76 mm";
  for(const button of document.querySelectorAll("[data-layer]"))
    button.onclick=()=>changeLayer(+button.dataset.layer);
  $("more").onclick=()=>{
    if (part && scale===1) {
      const p=pad || BOARD.parts[part];
      cx=screenX(p.x);
      cy=screenY(p.y);
    }
    zoom(scale*1.6);
  };
  $("less").onclick=()=>zoom(scale/1.6);
  $("fit").onclick=()=>zoom(1);
  $("center").onclick=()=>focusPoint(true);
  $("revision").textContent="PCB　SHA-256　"+BOARD.board.slice(0,16)+"…";
  for (const [title,id] of probes) {
    const b=element("button",title,$("probes"));
    b.dataset.pad=id;
    b.setAttribute("aria-label",title+" "+id);
    b.onclick=()=>{if (layer && find(id).side==="top") changeLayer(0);jump(id)};
  }
  for (const [id,items,placeholder] of [["part",refs,"位号"],["net",nets,"选择网络"]]) {
    const blank=new Option(placeholder,"");
    blank.disabled=true;
    $(id).add(blank);
    for (const item of items) $(id).add(new Option(item,item));
  }
  $("part").onchange=()=>select($("part").value);
  $("net").onchange=()=>select("",$("net").value);
  function route() {
    const id=location.hash.slice(1).toUpperCase();
    if (find(id)) jump(id);
    else if (refs.includes(id)) select(id);
    else if (nets.includes(id)) select("",id);
    else select("U2");
  }
  window.addEventListener("hashchange",route);
  viewport();
  route();
})();
