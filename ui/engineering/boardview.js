// Board views for iBOM, DFM and version diff. One canvas renderer, three readings of the same file.
const boardInsight=(()=>{
  const palette={ground:'#10242a',edge:'#a9c3c2',top:'#f08a7e',bottom:'#6aa6ff',pad:'#d7b15f',padDim:'#6d6146',
    via:'#d9b27a',part:'#7c9a98',hot:'#ff5d73',placed:'#3fcf99',net:'#4fd6ff',fail:'#ff5a52',warn:'#f5b941',
    add:'#4be3a1',del:'#ff6b6b',move:'#f5b941',ink:'#e9fbf8'};
  const dpr=()=>Math.max(1,window.devicePixelRatio||1);

  function canvas(parent,g,{height=440,mirror=false,onPick,paint}={}){
    const wrap=el('div','',parent);wrap.className='board-view';
    const surface=el('canvas','',wrap);surface.tabIndex=0;
    surface.setAttribute('aria-label','板图 · 滚轮缩放，拖动平移，双击复位');
    const ctx=surface.getContext('2d');
    const pts=g.outline.length?g.outline:g.pads.flatMap(p=>p.poly);
    if(!pts.length)pts.push([0,0],[100,100]);
    const xs=pts.map(p=>p[0]),ys=pts.map(p=>p[1]);
    const l=Math.min(...xs),r=Math.max(...xs),b=Math.min(...ys),t=Math.max(...ys);
    const mx=(l+r)/2,my=(b+t)/2;
    const view={zoom:1,px:0,py:0,mirror,width:0,layer:0};
    let base=1;
    const S=()=>base*view.zoom;
    const X=x=>view.width/2+(view.mirror?mx-x:x-mx)*S()+view.px;
    const Y=y=>height/2-(y-my)*S()+view.py;
    const toBoard=(u,v)=>{
      const dx=(u-view.width/2-view.px)/S();
      return [view.mirror?mx-dx:mx+dx,my-(v-height/2-view.py)/S()];
    };
    const api={view,X,Y,S,ctx,surface,draw,focus,reset,toBoard,palette};
    function poly(points,close=true){
      ctx.beginPath();
      points.forEach(([a,c],i)=>i?ctx.lineTo(X(a),Y(c)):ctx.moveTo(X(a),Y(c)));
      if(close)ctx.closePath();
    }
    api.poly=poly;
    api.line=(points,color,width,dash)=>{
      poly(points,false);ctx.setLineDash(dash||[]);ctx.strokeStyle=color;
      ctx.lineWidth=Math.max(1,width*S());ctx.stroke();ctx.setLineDash([]);
    };
    api.box=([a,c,d,e],stroke,fill,dash)=>{
      const x0=Math.min(X(a),X(d)),y0=Y(e),w=Math.abs(X(d)-X(a)),h=Y(c)-Y(e);
      if(fill){ctx.fillStyle=fill;ctx.fillRect(x0,y0,w,h);}
      if(stroke){ctx.setLineDash(dash||[]);ctx.strokeStyle=stroke;ctx.lineWidth=1.5;ctx.strokeRect(x0,y0,w,h);ctx.setLineDash([]);}
    };
    api.dot=([a,c],radius,color,ring)=>{
      ctx.beginPath();ctx.arc(X(a),Y(c),radius,0,2*Math.PI);
      if(ring){ctx.strokeStyle=color;ctx.lineWidth=2;ctx.stroke();}else{ctx.fillStyle=color;ctx.fill();}
    };
    function draw(){
      ctx.setTransform(dpr(),0,0,dpr(),0,0);
      ctx.fillStyle=palette.ground;ctx.fillRect(0,0,view.width,height);
      if(g.outline.length){
        poly(g.outline);ctx.fillStyle='#163238';ctx.fill();
        ctx.strokeStyle=palette.edge;ctx.lineWidth=1.5;ctx.stroke();
        for(const ring of g.cutouts){poly(ring);ctx.fillStyle=palette.ground;ctx.fill();ctx.stroke();}
      }
      const side=view.layer;
      for(const s of g.traces){
        const own=!side||s.layer===side;
        ctx.globalAlpha=own?.55:.12;
        api.line(s.points,s.layer===1?palette.top:palette.bottom,s.width);
      }
      ctx.globalAlpha=.8;
      for(const v of g.vias)api.dot(v.center,Math.max(1.5,v.diameter*S()/2),palette.via);
      ctx.globalAlpha=1;
      for(const p of g.pads){
        const own=!side||p.layers.includes(side);
        poly(p.poly);ctx.fillStyle=own?palette.pad:palette.padDim;ctx.fill();
      }
      paint?.(api);
    }
    function size(){
      view.width=Math.max(240,wrap.clientWidth||720);
      surface.width=Math.round(view.width*dpr());surface.height=Math.round(height*dpr());
      surface.style.height=height+'px';
      base=Math.min((view.width-32)/Math.max(r-l,1),(height-32)/Math.max(t-b,1));
      draw();
    }
    function focus([a,c],zoom=4){
      view.zoom=Math.max(view.zoom,zoom);view.px=0;view.py=0;
      view.px=view.width/2-X(a);view.py=height/2-Y(c);draw();
    }
    function reset(){view.zoom=1;view.px=0;view.py=0;draw();}
    surface.addEventListener('wheel',e=>{
      e.preventDefault();
      const box=surface.getBoundingClientRect(),u=e.clientX-box.left,v=e.clientY-box.top;
      const before=toBoard(u,v);
      view.zoom=Math.min(80,Math.max(.5,view.zoom*(e.deltaY<0?1.2:1/1.2)));
      view.px+=u-X(before[0]);view.py+=v-Y(before[1]);draw();
    },{passive:false});
    let drag=null;
    surface.onpointerdown=e=>{drag={x:e.clientX,y:e.clientY,px:view.px,py:view.py,moved:false};surface.setPointerCapture(e.pointerId);};
    surface.onpointermove=e=>{
      if(!drag)return;
      const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
      if(Math.abs(dx)+Math.abs(dy)>4)drag.moved=true;
      if(drag.moved){view.px=drag.px+dx;view.py=drag.py+dy;draw();}
    };
    surface.onpointerup=e=>{
      const was=drag;drag=null;
      if(was&&!was.moved&&onPick){
        const box=surface.getBoundingClientRect();
        onPick(toBoard(e.clientX-box.left,e.clientY-box.top));
      }
    };
    surface.ondblclick=reset;
    new ResizeObserver(()=>{if(wrap.isConnected&&Math.abs((wrap.clientWidth||0)-view.width)>2)size();}).observe(wrap);
    size();
    return api;
  }

  function swatches(parent,items){
    const legend=el('div','',parent);legend.className='pcb-legend';
    for(const [color,name] of items)el('span',name,legend).style.setProperty('--swatch',color);
    return legend;
  }

  function segmented(parent,label,options,value,onChange){
    const wrap=el('div','',parent);wrap.className='segmented';wrap.setAttribute('role','group');wrap.setAttribute('aria-label',label);
    const buttons=options.map(([key,text])=>{
      const b=el('button',text,wrap);b.type='button';b.setAttribute('aria-pressed',String(key===value));
      b.onclick=()=>{for(const x of buttons)x.setAttribute('aria-pressed',String(x===b));onChange(key);};
      return b;
    });
    return wrap;
  }

  // iBOM: one BOM line per reel, linked both ways to footprints on the board.
  function ibom(parent,data,{project}={}){
    const root=el('div','',parent);root.className='ibom';
    const s=data.summary;
    const head=el('div','',root);head.className='ibom-head';
    el('strong',`交互式装配图 · ${s.parts} 个器件 · ${s.lines} 行物料`,head);
    badge(head,'仅供核对','unverified','当前文件快照 · 非实物验收');
    const key=`reda.ibom.${project||''}.${data.source}.${data.snapshot}`;
    let placed;
    try{placed=new Set(JSON.parse(localStorage.getItem(key)||'[]'));}catch{placed=new Set();}
    const save=()=>{try{localStorage.setItem(key,JSON.stringify([...placed]));}catch{}};
    const bar=el('div','',root);bar.className='ibom-bar';
    const search=el('input','',bar);search.type='search';search.placeholder='位号、值、封装或型号';
    search.setAttribute('aria-label','筛选物料');
    let side=s.bottom&&!s.top?'bottom':'top';
    const sides=[['top','正面'],['bottom','背面'],['both','双面']];
    segmented(bar,'显示面',sides,side,v=>{side=v;board.view.mirror=v==='bottom';board.view.layer=v==='top'?1:v==='bottom'?2:0;board.reset();table();});
    const nets=el('select','',bar);nets.setAttribute('aria-label','高亮网络');
    nets.add(new Option('高亮网络',''));
    for(const n of [...new Set(data.geometry.pads.map(p=>p.net).filter(Boolean))].sort())nets.add(new Option(n,n));
    const progress=el('small','',bar);progress.className='ibom-progress';
    const layout=el('div','',root);layout.className='ibom-layout';
    const list=el('div','',layout);list.className='ibom-list';
    const stage=el('div','',layout);stage.className='ibom-stage';
    const status=el('p','',root);status.className='ibom-status';status.setAttribute('role','status');
    const parts=new Map(data.parts.map(p=>[p.ref,p]));
    const groupOf=new Map();for(const g of data.groups)for(const ref of g.refs)groupOf.set(ref,g);
    let active=null,activeRef='';
    const visible=p=>side==='both'||p.side===side;
    const board=canvas(stage,data.geometry,{height:460,mirror:side==='bottom',onPick:pick,paint:paintParts});
    board.view.layer=side==='top'?1:side==='bottom'?2:0;board.draw();
    function paintParts(api){
      const {ctx}=api;
      const hot=new Set(activeRef?[activeRef]:active?active.refs:[]);
      for(const p of data.parts){
        if(!visible(p))continue;
        const g=groupOf.get(p.ref);
        const done=g&&placed.has(g.key);
        api.box(p.bounds,hot.has(p.ref)?palette.hot:palette.part,hot.has(p.ref)?'#ff5d7355':done?'#3fcf9933':null);
      }
      if(nets.value){
        ctx.fillStyle=palette.net;
        for(const pad of data.geometry.pads)if(pad.net===nets.value){api.poly(pad.poly);ctx.fill();}
      }
      ctx.font='12px Consolas,monospace';ctx.textAlign='center';ctx.textBaseline='middle';
      for(const p of data.parts){
        if(!visible(p))continue;
        const [a,b,c,d]=p.bounds,w=Math.abs(api.X(c)-api.X(a));
        if(w<ctx.measureText(p.ref).width+4&&!hot.has(p.ref))continue;
        ctx.fillStyle=hot.has(p.ref)?'#ffffff':palette.ink;
        ctx.fillText(p.ref,api.X((a+c)/2),api.Y((b+d)/2));
      }
    }
    function pick([x,y]){
      let best=null;
      for(const p of data.parts){
        if(!visible(p))continue;
        const [a,b,c,d]=p.bounds;
        if(x>=a&&x<=c&&y>=b&&y<=d){const area=(c-a)*(d-b);if(!best||area<best.area)best={p,area};}
      }
      if(best)select(groupOf.get(best.p.ref),best.p.ref,true);
      else{select(null,'');}
    }
    function describe(){
      if(!active){status.textContent='点选物料行或板上器件；滚轮缩放，拖动平移，双击复位。';return;}
      const p=activeRef&&parts.get(activeRef);
      status.textContent=[activeRef||active.refs.join(' '),active.value,active.package,active.mpn,active.supplier_part,
        p?(p.side==='bottom'?'背面':'正面')+` (${p.x}, ${p.y}) mil · ${p.angle}°`:`${active.qty} 个`].filter(Boolean).join(' · ');
    }
    function select(group,ref='',scroll=false){
      active=group;activeRef=ref;
      for(const row of list.querySelectorAll('tr[data-key]'))row.classList.toggle('active',!!group&&row.dataset.key===group.key);
      for(const chip of list.querySelectorAll('button[data-ref]'))chip.classList.toggle('active',chip.dataset.ref===ref);
      if(scroll&&group)list.querySelector(`tr[data-key="${CSS.escape(group.key)}"]`)?.scrollIntoView({block:'nearest'});
      describe();board.draw();
    }
    function table(){
      const q=search.value.trim().toLowerCase();
      list.replaceChildren();
      const grid=el('table','',list);
      const head=el('tr','',el('thead','',grid));
      for(const name of ['已贴','数量','值','封装 · 型号','位号'])el('th',name,head);
      const bodyRows=el('tbody','',grid);
      let shown=0;
      for(const g of data.groups){
        const text=[g.value,g.package,g.mpn,g.supplier_part,...g.refs].join(' ').toLowerCase();
        if(q&&!text.includes(q))continue;
        const refs=g.refs.filter(r=>{const p=parts.get(r);return !p||visible(p);});
        if(!refs.length)continue;
        shown++;
        const row=el('tr','',bodyRows);row.dataset.key=g.key;
        if(active&&active.key===g.key)row.classList.add('active');
        const check=el('input','',el('td','',row));check.type='checkbox';check.checked=placed.has(g.key);
        check.setAttribute('aria-label','已贴 '+g.refs.join(' '));
        check.onclick=e=>e.stopPropagation();
        check.onchange=()=>{check.checked?placed.add(g.key):placed.delete(g.key);save();count();board.draw();};
        el('td',String(refs.length),row).className='qty';
        el('td',g.value||'—',row);
        const pk=el('td',g.package||'—',row);if(g.mpn)el('small',g.mpn,pk);
        const cell=el('td','',row);cell.className='refs';
        for(const ref of refs){
          const chip=el('button',ref,cell);chip.type='button';chip.dataset.ref=ref;
          if(!parts.has(ref)){chip.disabled=true;chip.title='未放置在板上';}
          if(ref===activeRef)chip.classList.add('active');
          chip.onclick=e=>{e.stopPropagation();select(g,ref);const p=parts.get(ref);if(p)board.focus([(p.bounds[0]+p.bounds[2])/2,(p.bounds[1]+p.bounds[3])/2],3);};
        }
        row.onclick=()=>select(active&&active.key===g.key&&!activeRef?null:g);
      }
      if(!shown)el('p','没有匹配的物料',list);
    }
    function count(){
      const total=data.groups.length,done=data.groups.filter(g=>placed.has(g.key)).length;
      progress.textContent=`已贴 ${done}/${total} 行`;
    }
    search.oninput=table;
    nets.onchange=()=>board.draw();
    table();count();describe();
    if(s.unplaced.length)el('small','未放置：'+s.unplaced.join(' '),root);
    swatches(root,[[palette.pad,'焊盘'],[palette.hot,'选中'],['#3fcf99','已贴'],[palette.net,'网络']]);
    if(data.limits.length)el('small','几何限制：'+data.limits.join('；'),root);
    return root;
  }

  // DFM: every finding has a place on the board, so the list and the markers stay together.
  function dfm(parent,data){
    const root=el('div','',parent);root.className='dfm';
    const p=data.profile,v=p.values;
    const head=el('div','',root);head.className='ibom-head';
    el('strong',`DFM 预检 · ${data.fail} 项不满足 · ${data.warn} 项提示`,head);
    badge(head,data.status,data.status,'离线预检 · 非制造放行');
    el('p',`${p.name} · ${p.layers} 层 · ${p.copper_oz} oz · 线宽/线距 ${v.track}/${v.space} mm · 过孔 ${v.via_hole}/${v.via_diameter} mm · 通孔环宽 ≥${v.ring} mm · 铜到板边 ≥${v.edge} mm`,root).className='dfm-profile';
    const src=el('small','参数取自 ',root);
    const link=el('a',p.source.replace(/^https?:\/\//,''),src);link.href=p.source;link.target='_blank';link.rel='noreferrer';
    src.append(` · ${p.fetched} 读取${data.board.size_mm.length?` · 板尺寸 ${data.board.size_mm.join(' × ')} mm`:''}`);
    const counts=el('div','',root);counts.className='dfm-counts';
    let filter='';
    for(const [rule,c] of Object.entries(data.counts)){
      const b=el('button','',counts);b.type='button';b.dataset.rule=rule;
      el('span',c.title,b);
      if(c.fail)el('b',String(c.fail),b).dataset.tone='danger';
      if(c.warn)el('b',String(c.warn),b).dataset.tone='warn';
      b.onclick=()=>{filter=filter===rule?'':rule;for(const x of counts.children)x.classList.toggle('active',x.dataset.rule===filter);render();};
    }
    if(!Object.keys(data.counts).length)el('p','已建模几何未发现超出工艺能力的项目。',counts);
    const layout=el('div','',root);layout.className='ibom-layout'+(data.findings.length?'':' single');
    const list=el('div','',layout);list.className='dfm-list ibom-list';
    if(!data.findings.length)list.hidden=true;
    const stage=el('div','',layout);stage.className='ibom-stage';
    let selected=null;
    const board=canvas(stage,data.geometry,{height:440,paint(api){
      for(const f of data.findings){
        if(filter&&f.rule!==filter)continue;
        api.dot(f.at,f===selected?11:6,f.level==='fail'?palette.fail:palette.warn,f===selected);
        if(f===selected)api.dot(f.at,4,palette.fail);
      }
    }});
    function render(){
      list.replaceChildren();
      const rows=data.findings.filter(f=>!filter||f.rule===filter);
      for(const f of rows){
        const row=el('button','',list);row.type='button';row.className='dfm-row';row.dataset.level=f.level;
        if(f===selected)row.classList.add('active');
        el('span',f.level==='fail'?'不满足':'提示',row).className='dfm-level';
        el('strong',f.title,row);
        el('span',f.subject+(f.count>1?` ×${f.count}`:''),row);
        el('small',`${f.measured_mm} mm，要求 ≥ ${f.limit_mm} mm${f.refs.length?' · '+f.refs.slice(0,8).join(' '):''}`,row);
        row.onclick=()=>{selected=f;for(const x of list.children)x.classList.toggle('active',x===row);board.focus(f.at,4);};
      }
      if(data.truncated)el('small','仅显示前 300 组，请先处理上方问题。',list);
      board.draw();
    }
    render();
    swatches(root,[[palette.fail,'不满足'],[palette.warn,'提示'],[palette.pad,'焊盘']]);
    const limits=el('details','',root);el('summary',`检查范围与限制 · ${data.limits.length} 条`,limits);
    el('p',`已检查 ${data.checked.traces} 段走线、${data.checked.pads} 个焊盘、${data.checked.vias} 个过孔、${data.checked.holes} 个钻孔、${data.checked.silk} 段丝印、${data.checked.texts} 处字符。`,limits);
    for(const item of data.limits)el('p',item,limits);
    el('p',data.note,limits);
    return root;
  }

  // Version diff drawn over the compared board: green added, red removed, amber moved.
  function diff(parent,data){
    const root=el('div','',parent);root.className='pcb-diff';
    const c=data.counts;
    const head=el('div','',root);head.className='ibom-head';
    const hasChanges=Object.values(c).some(n=>n>0);
    el('strong',hasChanges?'版本差异':data.limits?.length?'比较不完整，已检查项未发现差异':'已检查项未发现差异',head);
    if(data.limits?.length)el('small','比较范围受限 · '+data.limits.join('、'),root);
    if(!hasChanges)return root;
    const chips=el('div','',root);chips.className='dfm-counts';
    const names={added:'新增器件',removed:'删除器件',moved:'移动',rotated:'旋转',flipped:'换面',changed:'属性变更',
      pins:'引脚网络',nets_added:'新增网络',nets_removed:'删除网络',traces_added:'新增走线',traces_removed:'删除走线',
      vias_added:'新增过孔',vias_removed:'删除过孔',net_length:'走线长度变化',outline:'板框'};
    for(const [k,n] of Object.entries(c))if(n){const b=el('span','',chips);el('span',names[k],b);el('b',String(n),b);}
    const view=data.view;
    const removedParts=new Set(data.components.removed);
    canvas(root,view.after,{height:420,paint(api){
      if(data.outline.changed&&view.before_outline.length)api.line(view.before_outline,palette.del,0,[6,4]);
      for(const s of data.copper.traces_removed)api.line(s.points,palette.del,s.width,[5,3]);
      for(const s of data.copper.traces_added)api.line(s.points,palette.add,s.width);
      for(const v of data.copper.vias_removed)api.dot(v.center,Math.max(3,v.diameter*api.S()/2),palette.del,true);
      for(const v of data.copper.vias_added)api.dot(v.center,Math.max(3,v.diameter*api.S()/2),palette.add);
      for(const ref of removedParts)if(view.bounds_before[ref])api.box(view.bounds_before[ref],palette.del,'#ff6b6b33',[4,3]);
      for(const ref of data.components.added)if(view.bounds_after[ref])api.box(view.bounds_after[ref],palette.add,'#4be3a133');
      const {ctx}=api;
      for(const m of data.components.moved){
        if(view.bounds_before[m.ref])api.box(view.bounds_before[m.ref],palette.part,null,[4,3]);
        if(view.bounds_after[m.ref])api.box(view.bounds_after[m.ref],palette.move,'#f5b94133');
        ctx.beginPath();ctx.moveTo(api.X(m.before[0]),api.Y(m.before[1]));ctx.lineTo(api.X(m.after[0]),api.Y(m.after[1]));
        ctx.strokeStyle=palette.move;ctx.lineWidth=1.5;ctx.stroke();
        api.dot(m.after,3,palette.move);
      }
      for(const m of [...data.components.rotated,...data.components.flipped])
        if(view.bounds_after[m.ref])api.box(view.bounds_after[m.ref],palette.move,null);
      // Rings stay a fixed screen size so a small change is still visible on the whole board.
      const centre=b=>[(b[0]+b[2])/2,(b[1]+b[3])/2];
      for(const ref of data.components.added)if(view.bounds_after[ref])api.dot(centre(view.bounds_after[ref]),10,palette.add,true);
      for(const ref of removedParts)if(view.bounds_before[ref])api.dot(centre(view.bounds_before[ref]),10,palette.del,true);
      for(const m of [...data.components.moved,...data.components.rotated,...data.components.flipped])
        if(view.bounds_after[m.ref])api.dot(centre(view.bounds_after[m.ref]),10,palette.move,true);
    }});
    swatches(root,[[palette.add,'新增'],[palette.del,'删除'],[palette.move,'移动、旋转或换面']]);
    const section=(title,rows,text)=>{
      if(!rows.length)return;
      const d=el('details','',root);el('summary',`${title} · ${rows.length}`,d);
      d.ontoggle=()=>{if(d.open&&d.childElementCount===1){const ul=el('ul','',d);for(const r of rows)el('li',text(r),ul);}};
    };
    section('新增器件',data.components.added,r=>r);
    section('删除器件',data.components.removed,r=>r);
    section('移动',data.components.moved,r=>`${r.ref} · (${r.before.join(', ')}) → (${r.after.join(', ')}) · ${r.distance} mil`);
    section('旋转',data.components.rotated,r=>`${r.ref} · ${r.before}° → ${r.after}°`);
    section('换面',data.components.flipped,r=>`${r.ref} · ${r.before==='top'?'正面':'背面'} → ${r.after==='top'?'正面':'背面'}`);
    section('属性变更',data.components.changed,r=>`${r.ref} · ${r.field} · ${r.before||'空'} → ${r.after||'空'}`);
    section('引脚网络变更',data.connections.pins,r=>`${r.ref}.${r.pin} · ${r.before||'无'} → ${r.after||'无'}`);
    section('新增网络',data.connections.nets_added,r=>r);
    section('删除网络',data.connections.nets_removed,r=>r);
    section('走线长度变化',data.copper.net_length,r=>`${r.net||'无网络'} · ${r.before} → ${r.after} mil (${r.delta>0?'+':''}${r.delta})`);
    section('新增走线',data.copper.traces_added,r=>`${r.net||'无网络'} · 层 ${r.layer} · ${r.width} mil`);
    section('删除走线',data.copper.traces_removed,r=>`${r.net||'无网络'} · 层 ${r.layer} · ${r.width} mil`);
    const viaText=r=>`${r.net||'无网络'} · (${r.center.join(', ')}) · 外径 ${r.diameter} mil · 孔径 ${r.drill==null?'未知':r.drill+' mil'}`;
    section('删除过孔 · 原版',data.copper.vias_removed,viaText);
    section('新增过孔 · 新版',data.copper.vias_added,viaText);
    if(data.truncated.length)el('small','部分列表仅显示前 400 项：'+data.truncated.map(k=>names[k]).join('、'),root);
    return root;
  }
  return {canvas,ibom,dfm,diff};
})();
