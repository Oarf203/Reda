/* Read-only external comparison. Do not merge or persist a selection into a project. */
(() => {
  const get = name => document.getElementById('uz-'+name);
  const dialog=document.getElementById('understanding');
  const status={supported:'支持（限此范围）',refuted:'有反例',unknown:'待验证'};
  let report, selected, request=0;
  const add=(to,tag,label,cls='')=>{
    const node=document.createElement(tag);
    if(cls) node.className=cls;
    node.textContent=label;
    to.append(node);
    return node;
  };
  const arr=v=>Array.isArray(v)?v:[];
  const caption=p=>[p.ref,p.pin,p.net,p.value,p.footprint].filter(Boolean).join(' · ');
  const card=(parent,title,desc='',state='')=>{
    const section=add(parent,'section','',state);
    add(section,'strong',title);
    if(desc)add(section,'p',desc);
    return section;
  };
  function selectOptions(select,items) {
    const old=select.value;
    select.replaceChildren();
    for(const [value,text] of items)add(select,'option',text).value=value;
    if(items.some(([value])=>value===old))select.value=old;
  }
  function inspect(row) {
    selected=row;
    draw();
  }
  function paint(root,lines,points,activeRefs,activeNets) {
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
    const shape=(name,attributes,highlight,label)=>{
      const item=document.createElementNS(svg.namespaceURI,name);
      for(const [key,value] of Object.entries(attributes))item.setAttribute(key,String(value));
      if(highlight)item.setAttribute('class','focus');
      if(label)item.textContent=label;
      svg.append(item);
      return item;
    };
    let loX=Infinity,loY=Infinity,hiX=-Infinity,hiY=-Infinity;
    const extend=([x,y])=>{loX=Math.min(loX,x);loY=Math.min(loY,y);hiX=Math.max(hiX,x);hiY=Math.max(hiY,y);};
    for(const row of lines){extend(row.a);extend(row.b);}
    for(const row of points)extend([row.x,row.y]);
    if(!Number.isFinite(loX)){
      card(root,'此范围没有可定位的图元','切换来源、图页或查看证据与手册。');
      return;
    }
    const span=Math.max(hiX-loX,hiY-loY,1),pad=span*.05;
    svg.setAttribute('viewBox',[loX-pad,loY-pad,hiX-loX+pad*2,hiY-loY+pad*2].join(' '));
    svg.setAttribute('aria-label','线段和器件位置示意图，不是原始图纸或 DRC');
    const paths=[[],[]];
    for(const r of lines)paths[Number(activeNets.has(r.net))].push('M'+r.a.join(' ')+'L'+r.b.join(' '));
    paths.forEach((d,i)=>shape('path',{d:d.join(' ')},i));
    for(const p of points.slice(0,2000)) {
      const active=activeRefs.has(p.ref);
      const dot=shape('circle',{cx:p.x,cy:p.y,r:span*(active ? .008 : .004)},active);
      dot.onclick=()=>inspect(p);
      if(p.ref&&(active||points.length<90))
        shape('text',{x:p.x+span*.006,y:p.y,'font-size':span*.018},active,p.ref);
    }
    root.append(svg);
    add(root,'small','图元示意 · '+lines.length+' 段 / '+points.length+' 个定位点 · 非电气证明'+
        (points.length>2000?' · 仅显示前 2000 点':''));
  }
  function draw(){
    if(!report)return;
    const view=get('view').value, sid=get('source').value, isBoard=view==='pcb';
    const base=report.primary.includes(sid)?report:(report.observations[sid]||{});
    const data=report.observations[sid]||{};
    const list=get('list'), detail=get('detail'), content=get('content');
    for(const n of [list,detail,content])n.replaceChildren();
    const refs=new Set(), nets=new Set();
    if(selected?.ref)refs.add(selected.ref);
    if(selected?.net)nets.add(selected.net);
    const pins=arr(base.pins);
    for(const p of pins){
      if(selected?.net&&p.net===selected.net)refs.add(p.ref);
      if(selected?.ref&&!selected.net&&p.ref===selected.ref&&p.net)nets.add(p.net);
    }
    const rows=[...arr(base.parts),...pins];
    const q=get('search').value.trim().toUpperCase();
    const matches=rows.filter(r=>caption(r).toUpperCase().includes(q));
    add(list,'small',matches.length+' 个对象 · 最多显示 250 条');
    for(const p of matches.slice(0,250)){
      const btn=add(list,'button',caption(p)||'未定位对象',refs.has(p.ref)||nets.has(p.net)?'focus':'');
      btn.onclick=()=>inspect(p);
    }
    if(selected){
      const info=card(detail,caption(selected),'','selected');
      add(info,'button','取消选择').onclick=()=>inspect(null);
      for(const p of pins.filter(p=>refs.has(p.ref)||nets.has(p.net)).slice(0,80))
        add(info,'button',caption(p)).onclick=()=>inspect(p);
    }
    const src=report.sources.find(s=>s.id===sid);
    if(src)card(detail,src.name,src.kind+' · SHA-256 '+src.sha256);
    for(const action of report.experiments.slice(0,15))
      card(detail,(action.schedule==='deferred'?'延期':'建议')+' · '+action.kind,
           action.reason+' · 相对成本 '+action.cost,'unknown');
    const chart=['diagram','pcb'].includes(view);
    get('page').hidden=!chart;
    if(chart){
      let lines=arr(isBoard?base.tracks:base.segments);
      const photo=data.mode==='pcb';
      const key=isBoard?'layer':'page';
      const valid=p=>Number.isFinite(p.x)&&Number.isFinite(p.y);
      let points=photo&&isBoard?arr(data.locations).map(p=>({...p,x:p.x??p.point?.[0],y:p.y??p.point?.[1]})):
        arr(base.parts).filter(p=>isBoard?!p.page:!!p.page);
      points=points.filter(valid);
      const pages=[...new Set([...lines,...points].map(r=>String(r[key]??'')))];
      selectOptions(get('page'),pages.map(s=>[s,s||'默认']));
      const filter=r=>String(r[key]??'')===get('page').value;
      paint(content,lines.filter(filter),points.filter(filter),refs,nets);
    } else if(view==='blocks'){
      add(content,'small','主来源的功能推断 · 条件和意图需独立验证');
      for(const d of report.semantic.domains)card(content,d.net,d.question+' · '+d.refs.join('、'),'unknown');
      for(const b of report.blocks){
        const group=card(content,b.kind,b.nets.join(' · ')+' / 规则 '+b.rules.join('、'),'unknown');
        for(const ref of b.refs.slice(0,30))add(group,'button',ref).onclick=()=>inspect({ref});
      }
      for(const rule of report.semantic.review)card(content,rule.title,rule.reason);
    } else {
      if(view==='issues')for(const issue of report.issues)card(content,'诊断',issue,'unknown');
      if(view==='proof'){
        for(const h of arr(report.manual?.hits))
          card(content,'手册 · 第 '+h.page+' 页',[...h.captions,...h.text].join(' / '),'unknown');
        for(const c of report.comparisons){
          const row=card(content,'来源对照 · '+c.sources.join(' ↔ '));
          if(c.overlay) for(const j of c.overlay.junctions) {
            const title=j.reference==='do_not_join'?'异网交叉 · 不合并':j.reference==='same_wire'?'同一原生线组':'待复核';
            add(row,'p',title+' · '+j.point.join(', ')+' · '+j.refs.map(p=>p.net||'未命名').join(' / '));
          }
          const {overlay,...summary}=c;
          add(row,'pre',JSON.stringify(summary,null,2).slice(0,16000));
        }
      }
      for(const r of report.claims){
        if(view==='issues'&&r.status==='supported')continue;
        const block=card(content,r.subject+' · '+status[r.status],r.summary,r.status);
        add(block,'small',r.id+' / '+r.method+' / '+r.sources.join('、'));
      }
    }
  }
  document.getElementById('open-understanding').onclick=()=>dialog.showModal();
  get('close').onclick=()=>dialog.close();
  dialog.onclose=()=>{
    request++; report=selected=null;
    for(const key of ['list','detail','content','source','page'])get(key).replaceChildren();
    get('query').value=get('search').value='';
    get('choose').disabled=get('ocr').checked=false;
    get('status').textContent='已清除上次视图。按 Ctrl 多选同一版本的资料。';
  };
  for(const key of ['source','page','view'])get(key).onchange=draw;
  get('search').oninput=draw;
  get('choose').onclick=async()=>{
    const seq=++request;
    get('choose').disabled=true;
    get('status').textContent='请选择本地文件，解析时请稍候…';
    try{
      const result=await invoke('understand','','',JSON.stringify({
        mode:get('mode').value,ocr:get('ocr').checked,query:get('query').value.trim()
      }));
      if(request!==seq)return;
      if(result.cancelled){get('status').textContent='已取消，未更新视图。';return;}
      report=result;selected=null;get('search').value='';
      selectOptions(get('source'),report.sources.map(r=>[r.id,r.id+' · '+r.name]));
      get('source').value=report.primary[0]||report.sources[0].id;
      get('view').value=report.manual?'proof':report.tracks.length||get('mode').value==='pcb'?'pcb':
          report.segments.length?'diagram':'issues';
      get('status').textContent='仅供复核 · '+report.conflicts.blockers.length+' 项待处理 · '+
        report.stats.elapsed_ms+' ms · 外部调用 '+report.stats.external_calls+' 次';
      draw();
    }catch(e){if(seq===request)get('status').textContent='未更新，请检查文件。'+String(e);}
    finally{if(seq===request)get('choose').disabled=false;}
  };
})();
