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
  const progress=$('#dv-progress'), frame=$('#dv-native-frame');
  let watch=0, poll;
  function stopWatching(){
    watch++;
    clearTimeout(poll);
    progress.setAttribute('aria-pressed','false');
    frame.hidden=true;
    frame.removeAttribute('src');
  }
  progress.onclick=()=>{
    if(progress.getAttribute('aria-pressed')==='true'){stopWatching();notify('已停止跟随');return;}
    if(connection||pending||closing)return;
    const token=++watch;
    progress.setAttribute('aria-pressed','true');
    const phases={library:'读取真实器件库',placement:'试放并核对引脚',checking_devices:'核对器件属性与料号',wiring:'按实际引脚连线',reopen:'重开工程并检查网表',pcb:'核对 PCB 焊盘'};
    async function tick(){
      if(token!==watch||!dialog.open)return;
      try{
        const state=await call('progress');
        if(token!==watch||!dialog.open)return;
        if(state.phase==='failed'){stopWatching();notify(state.reason||'绘图未通过，请检查工序回执',true);return;}
        if(state.phase==='verified'&&state.board&&!pending&&!connection){
          stopWatching();
          await perform(async()=>{
            const view=await load(state.board);
            const sheet=view.documents.find(d=>d.kind==='sch');
            present(sheet?await load(state.board,view.board.snapshot,sheet.id):view);
          },'打开已验证的工程副本…');
          return;
        }
        if(typeof state.png==='string'&&state.png.startsWith('iVBOR')){
          frame.src='data:image/png;base64,'+state.png;
          frame.hidden=false;
        }
        notify((phases[state.phase]||'等待本项目绘图')+(state.page?' · '+state.page+'/'+state.total:''));
        poll=setTimeout(tick,1600);
      }catch(e){if(token===watch){stopWatching();notify(String(e),true);}}
    }
    tick();
  };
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
    progress.disabled=!!connection||pending||closing;
    if(connection)stopWatching();
    board.disabled=pending||!!connection||!model?.files?.length;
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
    for (const btn of dialog.querySelectorAll('#dv-docs button,#dv-list button,.dv-peer,.dv-study')) btn.disabled=pending||stale;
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
      else board.value='';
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
    const pinButtons=new Map();
    const actions=el('div','',details);actions.className='dv-part-head';
    const name=el('h3',p.ref+(parts.length>1?` +${parts.length-1}`:''),actions);
    name.title=name.textContent;
    const cite=el('button','引用到对话',actions);
    cite.className='dv-cite';
    cite.onclick=()=>{
      if(stale||pending||closing||stageView()!==workbench.scope())return;
      if(document.body.classList.contains('maximized'))$('#dv-expand').click();
      workbench.quote({file:model.board.file,snapshot:model.board.snapshot,document:model.document.id,
        object:p.object,ref:p.ref});
    };
    if(parts.length===1&&model.board){
      const study=el('button','学一学',actions);study.className='dv-study';
      study.title='按位号推荐硬件课程，示例参数独立于实际电路';
      study.onclick=()=>{
        if(!study.isConnected||stale||pending||closing||stageView()!==workbench.scope())return;
        const part={ref:p.ref,mpn:p.mpn,value:p.value,package:p.package||p.footprint_name,
          file:model.board.file,document:model.document.title||model.document.kind,snapshot:model.board.snapshot,
          pins:hardwareLessons.boardQuiz(model,p)};
        // Resolve the original row only on explicit return. Never navigate EDA or run a search here.
        const source=model;
        for(const item of part.pins){
          const row=pinButtons.get(item.pin);
          if(!row)continue;
          item.locate=()=>model===source&&row.isConnected&&dialog.open&&!dialog.hidden&&
            !pending&&!closing&&!stale&&stageView()===workbench.scope()&&!row.disabled?row:null;
        }
        hardwareStudy.open(study,{...learningScope(),part});
      };
    }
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
        if(pin.net)pinButtons.set(String(pin.pin),btn);
        btn.onclick=()=>{query.value=pin.net;renderList();};
      }
      if (pins.length>100) el('small',`显示前 100 / ${pins.length} 个焊盘`,details);
    }
    details.scrollTop=0;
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
      if(!data.board&&data.files.length)board.add(new Option('请手动选择板文件',''));
      for (const file of data.files) {
        const short=file.split('/').at(-1);
        const label=data.files.length===1?short:file;
        const option=new Option(label,file);
        option.title=file;
        board.add(option);
      }
      board.title=data.board?.file||'';
      if (data.board) board.value=data.board.file;
      $('#dv-empty').hidden=!!data.files.length;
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
    notify(!data.board?(data.board_selection?.reason||'未导入板文件'):image?`原生画布 · 选中 ${selected.length} 个器件 · ${new Date().toLocaleTimeString()}`:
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
    if(manager.open&&!manager.classList.contains('sheet'))manager.close();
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
        el('p',`${displayStage(folders.get(project).data,event.stage)} · ${timelineAuditLabel(event)||toolNames[d.name]||d.name||event.kind}`,row);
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
    stopWatching();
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
        // A remembered viewport must not silently choose an obsolete PCB.
        const current=await load();
        if(!current.board||current.board.file!==prior.file||current.board.snapshot!==prior.snapshot){
          present(current);
          if(current.board)notify('工程版本已变化，已重置选区');
          return;
        }
        const data=current.document?.id===prior.document?current:await load(prior.file,prior.snapshot,prior.document);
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
