// The indexed drawing uses document coordinates. A native frame is always shown unmodified.
function drawingSurface(canvas) {
  const ctx=canvas.getContext('2d');
  let model, image, selected=[], highlighted=new Set(), points=[], bounds;
  let zoom=1, offsetX=0, offsetY=0, drag, width, height;
  const fit=()=>{ zoom=1; offsetX=offsetY=0; paint(); };
  function scaleBy(factor,x=width/2,y=height/2) {
    const next=Math.min(32,Math.max(.2,zoom*factor));
    offsetX=(offsetX+width/2-x)*next/zoom+x-width/2;
    offsetY=(offsetY+height/2-y)*next/zoom+y-height/2;
    zoom=next;
    paint();
  }
  function paint() {
    width=canvas.clientWidth; height=canvas.clientHeight;
    if (!width || !height) return;
    const dpr=window.devicePixelRatio||1;
    canvas.width=Math.round(width*dpr); canvas.height=Math.round(height*dpr);
    ctx.setTransform(dpr,0,0,dpr,0,0);
    $('#dv-scale').value=Math.round(zoom*100)+'%';
    points=[];
    if (!model?.board) return;
    const cx=width/2+offsetX, cy=height/2+offsetY;
    if (image) {
      const s=zoom*Math.min(width/image.width,height/image.height);
      ctx.drawImage(image,cx-image.width*s/2,cy-image.height*s/2,image.width*s,image.height*s);
      return;
    }
    ctx.fillStyle='#35505b';
    for (let x=cx%20;x<width;x+=20) for (let y=cy%20;y<height;y+=20) ctx.fillRect(x,y,1,1);
    const [left,top,right,bottom]=bounds;
    const size=zoom*Math.min(Math.max(40,width-110)/Math.max(1,right-left),Math.max(40,height-110)/Math.max(1,top-bottom));
    const X=x=>cx+(x-(left+right)/2)*size, Y=y=>cy-(y-(top+bottom)/2)*size;
    ctx.strokeStyle=model.document.kind==='pcb'?'#967251':'#588995';
    ctx.lineWidth=1.6;
    ctx.beginPath();
    for (const [x,y,u,v] of model.lines) {ctx.moveTo(X(x),Y(y));ctx.lineTo(X(u),Y(v));}
    ctx.stroke();
    const labels=[];
    for (const p of model.parts) {
      if (!Number.isFinite(p.x) || !Number.isFinite(p.y)) continue;
      const x=X(p.x),y=Y(p.y);
      if (x<-50 || x>width+50 || y<-30 || y>height+30) continue;
      points.push({x,y,p});
      const picked=selected.includes(p.object), match=highlighted.has(p.object);
      ctx.fillStyle=picked?'#ffcf72':match?'#8ae6dd':p.status==='conflict'?'#ff957d':'#71b4c3';
      ctx.beginPath();ctx.arc(x,y,picked?7:4,0,Math.PI*2);ctx.fill();
      if (picked) {
        ctx.strokeStyle='#ffcf72';
        ctx.beginPath();ctx.arc(x,y,12,0,Math.PI*2);ctx.stroke();
      }
      if (picked || match || model.parts.length<140 || zoom>2) labels.push({p,x,y,picked,match});
    }
    labels.sort((a,b)=>Number(b.picked)-Number(a.picked)||Number(b.match)-Number(a.match));
    ctx.font='12px Consolas,monospace';
    const taken=new Set();
    for (const {p,x,y,picked,match} of labels) {
      const cell=Math.round(x/42)+'/'+Math.round(y/20);
      if (taken.has(cell) && !picked) continue;
      taken.add(cell);
      const text=p.ref.slice(0,20), tw=ctx.measureText(text).width;
      const tx=Math.max(3,Math.min(x-tw/2,width-tw-3)),ty=y<30?y+24:y-12;
      ctx.fillStyle='#12232ee6';ctx.fillRect(tx-2,ty-11,tw+4,14);
      ctx.fillStyle=picked?'#ffcf72':match?'#95ffe3':'#d0e3eb';ctx.fillText(text,tx,ty);
    }
  }
  canvas.onwheel=e=>{e.preventDefault();scaleBy(e.deltaY<0?1.18:1/1.18,e.offsetX,e.offsetY);};
  canvas.onpointerdown=e=>{
    canvas.setPointerCapture(e.pointerId);
    drag={x:e.offsetX,y:e.offsetY,offsetX,offsetY};
  };
  canvas.onpointermove=e=>{
    if (!drag) return;
    offsetX=drag.offsetX+e.offsetX-drag.x;
    offsetY=drag.offsetY+e.offsetY-drag.y;
    paint();
  };
  canvas.onpointercancel=()=>{drag=null;};
  canvas.onpointerup=e=>{
    if (!drag) return;
    const click=Math.hypot(e.offsetX-drag.x,e.offsetY-drag.y)<5;
    drag=null;
    if (!click || image) return;
    let hit, nearest=15;
    for (const {p,x,y} of points) {
      const distance=Math.hypot(e.offsetX-x,e.offsetY-y);
      if (distance<nearest) {hit=p;nearest=distance;}
    }
    if (hit) canvas.dispatchEvent(new CustomEvent('pick',{detail:hit}));
  };
  canvas.ondblclick=fit;
  $('#dv-out').onclick=()=>scaleBy(.8);
  $('#dv-in').onclick=()=>scaleBy(1.25);
  $('#dv-fit').onclick=fit;
  new ResizeObserver(paint).observe(canvas);
  return {
    view:()=>({zoom,offsetX,offsetY}),
    restore(view){
      if(!view||![view.zoom,view.offsetX,view.offsetY].every(Number.isFinite))return;
      zoom=Math.min(32,Math.max(.2,view.zoom));
      offsetX=view.offsetX;offsetY=view.offsetY;paint();
    },
    load(data,frame,reset) {
      model=data; image=frame;
      if (model && !image) {
        let l=Infinity,t=-Infinity,r=-Infinity,b=Infinity;
        function add(x,y) {
          if (!Number.isFinite(x)||!Number.isFinite(y)) return;
          l=Math.min(l,x);r=Math.max(r,x);t=Math.max(t,y);b=Math.min(b,y);
        }
        for (const p of data.parts) add(p.x,p.y);
        for (const [x,y,u,v] of data.lines) {add(x,y);add(u,v);}
        bounds=[l,t,r,b];
      }
      if (reset) fit(); else paint();
    },
    highlight(ids,matches) {selected=ids;highlighted=matches;paint();}
  };
}

// A decoded PNG can still be an empty render while the editor changes tabs.
async function renderedImage(png) {
  const image=new Image();
  image.src='data:image/png;base64,'+png;
  try {await image.decode();} catch {return null;}
  const probe=document.createElement('canvas');
  probe.width=Math.min(image.width,256);
  probe.height=Math.min(image.height,192);
  const ctx=probe.getContext('2d');
  ctx.imageSmoothingQuality='high';
  ctx.drawImage(image,0,0,probe.width,probe.height);
  const pixels=new Uint32Array(ctx.getImageData(0,0,probe.width,probe.height).data.buffer);
  return pixels.some(value=>value!==pixels[0])?image:null;
}

function drawingLayout(dialog) {
  const body=document.body, divider=$('#dv-divider'), expand=$('#dv-expand');
  const pane=$('#browser'), key='reda.engineering.width';
  const updateWidth=percent=>{
    if (Number.isFinite(percent)&&percent>0) body.style.setProperty('--view-width',`${percent}vw`);
    else body.style.removeProperty('--view-width');
  };
  try {updateWidth(Number(localStorage.getItem(key)));} catch {}
  const persist=()=>{
    try {localStorage.setItem(key,String(pane.offsetWidth*100/window.innerWidth));} catch {}
  };
  const resize=width=>updateWidth(Math.min(window.innerWidth,Math.max(264,width))*100/window.innerWidth);
  let drag;
  divider.onpointerdown=e=>{
    if (e.button!==0) return;
    divider.setPointerCapture(e.pointerId);
    drag={x:e.clientX,width:pane.offsetWidth};
    body.classList.add('resizing');
  };
  divider.onpointermove=e=>{
    if (drag && divider.hasPointerCapture(e.pointerId)) resize(drag.width+drag.x-e.clientX);
  };
  divider.onlostpointercapture=()=>{
    drag=null;
    body.classList.remove('resizing');
    persist();
  };
  divider.ondblclick=()=>{
    updateWidth(null);
    try {localStorage.removeItem(key);} catch {}
  };
  divider.onkeydown=e=>{
    if (e.key==='Enter') return divider.ondblclick();
    if (!['ArrowLeft','ArrowRight'].includes(e.key)) return;
    e.preventDefault();
    resize(pane.offsetWidth+(e.key==='ArrowLeft'?24:-24));
    persist();
  };
  new ResizeObserver(()=>{
    const percent=Math.round(pane.offsetWidth*100/window.innerWidth);
    divider.setAttribute('aria-valuenow',String(percent));
    divider.setAttribute('aria-valuetext',`工程视图宽度 ${pane.offsetWidth} 像素`);
  }).observe(pane);
  function maximize(value) {
    body.classList.toggle('maximized',value);
    expand.setAttribute('aria-pressed',String(value));
    expand.title=value?'恢复分栏':'最大化工程视图';
    expand.setAttribute('aria-label',expand.title);
    expand.textContent=value?'⧉':'⤢';
  }
  expand.onclick=()=>maximize(!body.classList.contains('maximized'));
  document.addEventListener('keydown',e=>{
    if (e.key==='Escape' && !e.isComposing && !document.querySelector(':modal') && body.classList.contains('maximized')) {
      e.preventDefault();
      maximize(false);
    }
  });
  return visible=>{
    if (!visible) maximize(false);
    body.classList.toggle('docked',visible);
    dialog.hidden=!visible;
    $('#panel-body').hidden=visible;
    $('#open-drawing').setAttribute('aria-pressed',String(visible));
    for (const tab of document.querySelectorAll('#tabs button')) {
      tab.setAttribute('aria-pressed',String(!visible && tab.dataset.page===activeTab));
    }
  };
}

const drawingTools={};
const openProjectView=(()=>{
  const dialog=$('#drawing'), surface=drawingSurface($('#dv-surface'));
  const dock=drawingLayout(dialog);
  const board=$('#dv-board'), query=$('#dv-query'), details=$('#dv-details'), list=$('#dv-list');
  const connect=$('#dv-connect'), follow=$('#dv-follow'), note=$('#dv-note');
  let project,actor,model,connection='',selection=[],pending=false,timer,stale=false,closing=false;
  let paused=false,fullPage=false,reopen=null,ending=false,historyRequest=0;
  let locateNext,activity=Date.now(),idleTimer;
  const stageView=()=>JSON.stringify([project,actor]);
  drawingTools.owns=token=>token===connection;
  function remember(){
    if(!project||!workbench.states.has(project)||!model?.board||stale||closing)return;
    const views=workbench.state(project).views??={};
    views[stageView()]={file:model.board.file,snapshot:model.board.snapshot,document:model.document.id,
      selection,filter:query.value,position:connection?null:surface.view()};
    workbench.save();
  }
  window.addEventListener('pagehide',remember);
  for(const name of ['pointerdown','keydown','wheel'])dialog.addEventListener(name,()=>{activity=Date.now();},{passive:true});
  function checkIdle(){
    clearTimeout(idleTimer);
    if(!connection)return;
    idleTimer=setTimeout(()=>{
      if(Date.now()-activity>=15*60*1000&&!pending&&!closing){
        connect.click();
      }else checkIdle();
    },30000);
  }
  const call=(action,params={})=>invoke('canvas_'+action,project,actor,JSON.stringify(params));
  const notify=(text,bad=false)=>{note.textContent=text;note.dataset.error=String(bad);};
  function controls() {
    board.disabled=pending||!!connection||!model?.board;
    connect.disabled=pending||(!connection&&(!model?.native||stale));
    connect.textContent=connection?'断开立创':'连接立创 EDA';
    connect.dataset.linked=String(!!connection);
    $('#dv-refresh').disabled=pending||!!connection;
    $('#dv-more').disabled=pending||closing;
    $('#dv-pull').hidden=$('#dv-auto').hidden=!connection;
    $('#dv-pull').disabled=pending||stale;
    $('#dv-source').dataset.live=String(!!connection&&!stale&&!paused);
    $('#dv-source').textContent=stale?'快照已失效':paused?'同步中断 · 上次画面':
      connection?(fullPage?'立创 EDA · 原理图整页':'立创 EDA · 查看副本'):'本地索引 · 示意图';
    for (const btn of dialog.querySelectorAll('#dv-docs button,#dv-list button,.dv-peer')) btn.disabled=pending||stale;
  }
  function schedule() {
    clearTimeout(timer);
    if (!pending && !closing && !stale && connection && follow.checked && dialog.open && !dialog.hidden) {
      timer=setTimeout(()=>{
        if (document.hidden) schedule(); else sync();
      },3500);
    }
  }
  async function perform(task,message='') {
    if (pending||closing) return;
    pending=true;
    clearTimeout(timer);
    controls();
    if (message) notify(message);
    try { await task(); }
    catch(e) {
      follow.checked=false;
      paused=!!connection;
      if (/变化|失效|停止|被拒绝|权限|已关闭/.test(String(e))) {
        stale=true;
        surface.load(null,null,true);
        details.replaceChildren();list.replaceChildren();
      }
      if (model?.board) board.value=model.board.file;
      notify(String(e),true);
    } finally {
      pending=false;
      controls();
      if (closing) await finish();
      else if(locateNext && !stale && !note.matches('[data-error=true]'))resolvePick();
      else {locateNext=null;schedule();}
    }
  }
  function showSelection() {
    details.replaceChildren();
    const parts=model.parts.filter(p=>selection.includes(p.object));
    if (!parts.length) return;
    const p=parts[0];
    el('h3',p.ref+(parts.length>1?` +${parts.length-1}`:''),details);
    const cite=el('button','引用到对话',details);
    cite.className='dv-cite';
    cite.onclick=()=>{
      if(stale||pending||closing||stageView()!==workbench.scope())return;
      if(document.body.classList.contains('maximized'))$('#dv-expand').click();
      workbench.quote({file:model.board.file,snapshot:model.board.snapshot,document:model.document.id,
        object:p.object,ref:p.ref});
    };
    const description=[p.mpn,p.value,p.package||p.footprint_name,p.supplier_part].filter(Boolean);
    if (description.length) el('p',description.join(' · '),details);
    if (Number.isFinite(p.x)) el('small',`X ${p.x}   Y ${p.y}${model.document.kind==='pcb'?' mil':''}`,details);
    if (p.peer && p.peerObject) {
      const btn=el('button',model.document.kind==='pcb'?'定位原理图 ↗':'定位 PCB ↗',details);
      btn.className='dv-peer';
      btn.onclick=()=>navigate(p.peer,p.peerObject);
    } else {
      el('p',({conflict:'实例冲突',ambiguous:'多个关联实例',candidate:'仅位号一致'})[p.status]||'未确认跨页关联',details).className='dv-warn';
    }
    if (model.document.kind==='pcb'||p.status==='matched') {
      const pins=model.pads.filter(pin=>pin.ref===p.ref);
      for (const pin of pins.slice(0,100)) {
        const btn=el('button','',details);btn.className='dv-pin';
        el('span',`${p.ref}.${pin.pin}`,btn);el('span',pin.net||'未连接',btn);
        btn.disabled=!pin.net;
        btn.onclick=()=>{query.value=pin.net;renderList();};
      }
      if (pins.length>100) el('small',`显示前 100 / ${pins.length} 个焊盘`,details);
    }
  }
  function renderList() {
    if (!model||stale) return;
    const q=query.value.trim().toLowerCase();
    const refs=new Set();
    if (q) for (const pin of model.pads) {
      if (pin.net.toLowerCase().includes(q)||`${pin.ref}.${pin.pin}`.toLowerCase()===q) refs.add(pin.ref);
    }
    const parts=model.parts.filter(p=>!q||[p.ref,p.value,p.mpn,p.supplier_part,p.package].some(v=>v?.toLowerCase().includes(q))||
      (refs.has(p.ref)&&(model.document.kind==='pcb'||p.status==='matched')));
    list.replaceChildren();
    el('small',`${parts.length} 个器件${parts.length>200?' · 前 200 项':''}`,list);
    for (const p of parts.slice(0,200)) {
      const button=el('button','',list);
      el('span',p.ref,button);el('span',p.value||p.mpn||p.package||'',button);
      button.title=[p.ref,p.value,p.mpn].filter(Boolean).join(' · ');
      button.setAttribute('aria-pressed',String(selection.includes(p.object)));
      button.onclick=()=>pick(p);
      button.disabled=pending;
    }
    surface.highlight(selection,new Set(q?parts.map(p=>p.object):[]));
  }
  function present(data,image=null,selected=[],reset=true) {
    const changed=data!==model;
    model=data;
    stale=paused=false;
    const update=changed||selection.join('\n')!==selected.join('\n');
    selection=selected;
    if (changed) {
      board.replaceChildren();
      for (const file of data.files) {
        const short=file.split('/').at(-1);
        const label=data.files.length===1?short:file;
        const option=new Option(label,file);
        option.title=file;
        board.add(option);
      }
      board.title=data.board?.file||'';
      if (data.board) board.value=data.board.file;
      $('#dv-empty').hidden=!!data.board;
      const tabs=$('#dv-docs');tabs.replaceChildren();
      for (const doc of data.documents) {
        const button=el('button',doc.kind==='pcb'?'PCB':`原理图 · ${doc.title}`,tabs);
        button.setAttribute('aria-pressed',String(doc.id===data.document.id));
        button.title=doc.file;
        button.onclick=()=>navigate(doc.id,'');
      }
      $('#dv-rev').textContent=data.board?.snapshot.slice(0,10)||'';
    }
    surface.load(data,image,reset);
    if (update) {
      showSelection();renderList();
      if (selection.length) $('#dv-panel').scrollTop=0;
    }
    const warnings=data.board?.warnings||[];
    notify(!data.board?'未导入板文件':image?`原生画布 · 选中 ${selected.length} 个器件 · ${new Date().toLocaleTimeString()}`:
      warnings[0]||(data.truncated?'仅显示前 30000 段线':`${data.parts.length} 个器件 · ${data.lines.length} 段线`));
  }
  const load=(board_file='',snapshot='',document='')=>call('view',{board_file,snapshot,document});
  async function accept(frame,reset,primitive='') {
    const requested=frame.document;
    for (let attempt=0;attempt<3;attempt++) {
      if (frame.snapshot!==model.board.snapshot||frame.board_file!==model.board.file) throw Error('返回快照已失效');
      if (reset && (frame.document!==requested || (primitive && !frame.selected.includes(primitive)))) {
        throw Error('立创已切换图页或选区，请同步当前画面');
      }
      const image=await renderedImage(frame.png);
      if (image) {
        const data=model.document.id===frame.document?model:await load(frame.board_file,frame.snapshot,frame.document);
        const changed=fullPage!==!!frame.full_page;
        fullPage=!!frame.full_page;
        present(data,image,frame.selected,reset||changed||data!==model);
        return;
      }
      if (attempt===2) break;
      notify(`等待立创渲染 · 重试 ${attempt+1}/2`);
      await new Promise(resolve=>setTimeout(resolve,500*(attempt+1)));
      if (closing) return;
      frame=await call('sync',{connection});
    }
    throw Error('立创返回空白画面，请检查图页和缩放范围后重新同步');
  }
  function navigate(document,primitive) {
    perform(async()=>{
      if (connection) return accept(await call('locate',{connection,document,primitive}),true,primitive);
      const data=await load(model.board.file,model.board.snapshot,document);
      present(data,null,primitive?[primitive]:[]);
    },'定位中…');
  }
  function pick(part) {
    if (pending||stale) return;
    if (connection) return navigate(model.document.id,part.object);
    selection=[part.object];
    showSelection();renderList();
  }
  function resolvePick(){
    const text=locateNext;
    locateNext=null;
    if(!model?.board||stale||closing||stageView()!==workbench.scope())return;
    panel(false);
    query.value=text;
    renderList();
    const exact=model.parts.filter(p=>p.ref.toLowerCase()===text.split('.')[0].toLowerCase());
    if(exact.length===1)pick(exact[0]);
    else {notify('当前图页未找到唯一位号，请核对板文件和图页');schedule();}
  }
  drawingTools.locate=(text,source,auto=false)=>{
    if(!selectedProject||!text)return;
    if(auto&&(pending||closing||stale||model?.board?.file!==source?.file||model?.board?.snapshot!==source?.snapshot))return;
    if(manager.open)manager.close();
    locateNext=text;
    if(dialog.open&&!closing&&(!source||(source.file===model?.board?.file&&source.snapshot===model?.board?.snapshot))){
      dock(true);
      if(!pending)resolvePick();
    }else open(source?.file||'',source?.snapshot||'',text);
  };
  $('#dv-more').onchange=e=>{
    const action=e.target.value;
    e.target.value='';
    if(!action||closing||pending)return;
    if(action==='sessions')return inspector.sessions(project,actor);
    if(!model?.board)return notify('请先导入板文件',true);
    if(stale)return notify('请刷新当前快照',true);
    if(action==='pcb')return pcbWorkbench(project,actor,model,connection?null:file=>perform(async()=>{
      query.value='';
      present(await load(file));
    },'读取候选副本…'));
    if(action==='3d'){
      if(!connection)return notify('请先连接立创 EDA',true);
      follow.checked=false;
      return perform(async()=>{
        await call('3d',{connection});
        paused=true;
        notify('3D 预览已在立创打开，返回 PCB 后可手动同步');
      },'打开立创 3D 预览…');
    }
    inspector.open(project,actor,model,action);
  };
  function sync() {return perform(async()=>accept(await call('sync',{connection}),false));}
  async function disconnect() {
    if (!connection) return;
    const result=await call('disconnect',{connection});
    if (result.retained) error(`已保留临时画布副本 ${result.retained}`);
    connection='';
    clearTimeout(idleTimer);
  }
  connect.onclick=()=>perform(async()=>{
    if (connection) {
      await disconnect();
      present(await load(model.board.file));
      return;
    }
    const frame=await call('connect',{board_file:model.board.file,snapshot:model.board.snapshot,document:model.document.id});
    connection=frame.connection;
    activity=Date.now();checkIdle();
    follow.checked=true;
    await accept(frame,true);
  },connection?'断开中…':'正在打开立创 EDA 临时副本…');
  $('#dv-surface').addEventListener('pick',e=>pick(e.detail));
  $('#dv-pull').onclick=sync;
  follow.onchange=schedule;
  query.oninput=renderList;
  query.onkeydown=e=>{if (e.key==='Enter'&&!e.isComposing) list.querySelector('button')?.click();};
  board.onchange=()=>perform(async()=>{query.value='';present(await load(board.value));},'读取板文件…');
  $('#dv-refresh').onclick=()=>perform(async()=>present(await load()),'重新读取工程…');
  function panel(history) {
    $('#dv-panel').hidden=history;
    $('#dv-history').hidden=!history;
    $('#dv-inspect').setAttribute('aria-pressed',String(!history));
    $('#dv-log').setAttribute('aria-pressed',String(history));
  }
  $('#dv-inspect').onclick=()=>panel(false);
  $('#dv-log').onclick=async()=>{
    panel(true);
    const box=$('#dv-history'),owner=project,request=++historyRequest;
    box.textContent='读取中…';
    try {
      const {events}=await invoke('timeline',owner,actor);
      if (request!==historyRequest||owner!==project||!dialog.open) return;
      box.replaceChildren();
      if (!events.length) el('p','暂无执行记录',box);
      for (const event of events) {
        const d=event.detail;
        const row=el('article','',box);
        el('small',`${event.time} UTC`,row);
        el('p',`${displayStage(folders.get(project).data,event.stage)} · ${toolNames[d.name]||d.name||event.kind}`,row);
        el('small',d.status||d.model||'',row);
        if (model?.board && d.manifest===model.board.manifest && d.before===model.board.sha256 && d.ref) {
          const p=model.parts.find(part=>part.ref===d.ref);
          if (p && (model.document.kind==='pcb'||p.status==='matched')) {
            el('button',`定位 ${p.ref}`,row).onclick=()=>{panel(false);pick(p);};
          }
        }
      }
    } catch(e) {if(request===historyRequest) box.textContent=String(e);}
  };
  async function finish() {
    if (ending) return;
    remember();
    closing=true;
    historyRequest++;
    clearTimeout(timer);
    if (pending) {notify('等待当前操作结束…');return;}
    ending=true;
    $('#dv-close').disabled=true;
    try {await disconnect();}
    catch(e) {error(`画布会话可能仍处于打开状态，请核对临时立创窗口。${e}`);}
    connection='';model=null;selection=[];clearTimeout(idleTimer);
    surface.load(null,null,true);
    for (const node of [list,details,board,$('#dv-history'),$('#dv-docs')]) node.replaceChildren();
    $('#dv-rev').textContent='';
    dialog.close();
    dock(false);
    $('#dv-close').disabled=false;
    ending=closing=false;
    const next=reopen;
    reopen=null;
    if (next && selectedProject) open(...next);
  }
  $('#dv-close').onclick=()=>{reopen=locateNext=null;finish();};
  for (const tab of document.querySelectorAll('#tabs button')) tab.addEventListener('click',()=>{
    reopen=null;
    dock(false);
    clearTimeout(timer);
  });
  document.addEventListener('reda-selection',()=>{
    const restore=!!selectedProject&&workbench.state().visible;
    if(!dialog.open){if(restore)open();return;}
    if(!closing&&selectedProject===project&&(selectedStage||'project')===actor)return;
    locateNext=null;
    reopen=restore?[]:null;
    dock(false);
    finish();
  });
  $('#dv-import').onclick=async()=>{
    await finish();
    $('#workbench-tools').click();
    document.querySelector('.operations [data-id=project_index]')?.click();
  };
  function open(file='',snapshot='',filter='') {
    if (!selectedProject) return error('请先选择项目');
    if (manager.open && manager.querySelector('.operations')) manager.close();
    if (closing || (dialog.open && file && (file!==model?.board?.file || snapshot!==model?.board?.snapshot))) {
      reopen=[file,snapshot,filter];
      return finish();
    }
    dock(true);
    if (dialog.open) {
      if (file) {query.value=filter;panel(false);renderList();}
      schedule();
      return;
    }
    project=selectedProject;actor=selectedStage||'project';
    const prior=!file&&!locateNext&&workbench.state().views?.[stageView()];
    query.value=filter;
    stale=closing=paused=false;
    panel(false);
    $('#dv-empty').hidden=true;
    dialog.show();
    perform(async()=>{
      if(!prior)return present(await load(file,snapshot));
      try {
        const data=await load(prior.file,prior.snapshot,prior.document);
        const ids=new Set(data.parts.map(p=>p.object));
        query.value=prior.filter||'';
        present(data,null,prior.selection.filter(id=>ids.has(id)));
        surface.restore(prior.position);
      }catch(e){
        if(!/变化|失效|不在项目索引|文档未绑定/.test(String(e)))throw e;
        present(await load());
        notify('工程版本已变化，已重置选区');
      }
    },'读取工程快照…');
  }
  return open;
})();
$('#open-drawing').onclick=()=>openProjectView();
