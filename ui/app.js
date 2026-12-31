const $ = s => document.querySelector(s);
const wallpaper = $('#wallpaper');
function setWallpaper(value) {
  wallpaper.value = ['pixel','ark'].includes(value) ? value : 'glass';
  document.documentElement.dataset.wallpaper = wallpaper.value;
}
try { setWallpaper(localStorage.getItem('reda.wallpaper')); }
catch { setWallpaper('glass'); }
wallpaper.onchange = () => {
  setWallpaper(wallpaper.value);
  try { localStorage.setItem('reda.wallpaper',wallpaper.value); }
  catch { error('壁纸已切换，但无法保存偏好'); }
};
const names = ['调研和可行性分析','需求确认','架构选型','电源树','原理图','器件封装','布局','布线','电气检查','可制造性','制造包','首件验证','复盘'];
const builtinStageKeys = ['P1','P0','P2','P3','P4','P5','P6','P7','P8','P9','P10','P11','P12'];
const labels = {pending:'待开始',running:'运行中',checking:'检查中',passed:'通过',failed:'未通过',blocked:'受阻',skipped:'已跳过'};


function el(tag,text,parent) {
  const node = document.createElement(tag);
  node.textContent = text;
  parent.append(node);
  return node;
}
const tones={passed:'ok',pass:'ok',ok:'ok',completed:'ok',done:'ok',matched:'ok',measured:'ok',
  failed:'danger',fail:'danger',error:'danger',conflict:'danger',
  blocked:'warn',unverified:'warn',stale:'warn',missing:'warn',interrupted:'warn',approval_required:'warn',
  running:'active',checking:'active',queued:'active'};
const toneOf=status=>tones[String(status||'').toLowerCase()]||'idle';
// Always pair the state with where it came from, so a copy read-back never reads as board acceptance.
function badge(parent,text,status,source=''){
  const node=el('span',text,parent);
  node.className='badge';node.dataset.tone=toneOf(status);
  if(source)el('small',source,node);
  return node;
}
function menu(parent,label,items,title=''){
  const wrap=el('div','',parent);wrap.className='toolbar-menu';
  const toggle=el('button',label,wrap);
  if(title){toggle.title=title;toggle.setAttribute('aria-label',title);}
  toggle.setAttribute('aria-haspopup','menu');toggle.setAttribute('aria-expanded','false');
  const list=el('div','',wrap);list.className='toolbar-menu-list';list.hidden=true;list.setAttribute('role','menu');
  const show=open=>{list.hidden=!open;toggle.setAttribute('aria-expanded',String(open));};
  for(const [text,action,danger] of items){
    const item=el('button',text,list);item.setAttribute('role','menuitem');
    if(danger)item.className='danger';
    item.onclick=()=>{show(false);action();};
  }
  toggle.onclick=()=>{show(list.hidden);if(!list.hidden)list.querySelector('button')?.focus();};
  return wrap;
}
const pendingReads=new Map();
const mergeableReads=new Set(['stage_list','stage_templates','decision_page','view','deliverables']);
function invoke(action,project='',stage='',artifact='') {
  const request=()=>window.__TAURI__.core.invoke('dashboard',{action,project,stage,artifact});
  if(!mergeableReads.has(action)){
    pendingReads.clear();
    return request();
  }
  const key=JSON.stringify([action,project,stage,artifact]);
  let promise=pendingReads.get(key);
  if(!promise){
    promise=request().finally(()=>{if(pendingReads.get(key)===promise)pendingReads.delete(key);});
    pendingReads.set(key,promise);
  }
  return promise;
}
let browseRequest=0,listedDirectory=null;
async function browse(path, action='files') {
  const project=selectedProject, seq=++browseRequest, list=$('#listing');
  listedDirectory=null;
  list.replaceChildren();
  if(!project)return;
  const view=await invoke(action,project,selectedStage,path);
  if(seq!==browseRequest||project!==selectedProject)return;
  const here=view.path??path;
  // Loading the tree and listing a directory can finish in either order.
  // Repaint shortcuts after a review without navigating away from a file.
  if(action==='stage_dir'||here==='.'||here==='')listedDirectory={project,here,view,action};
  paintListing(project,here,view,action);
}
function paintListing(project,here,view,action){
  const list=$('#listing'),shortcuts=new Set();
  list.replaceChildren();
  const owner=folders.get(project)?.data?.stages.find(s=>here===`stages/${s.id}` || here.startsWith(`stages/${s.id}/`));
  if(owner)el('strong',`${owner.number} ${owner.name}`,list);
  el('small',project+'/'+(here==='.'?'':here),list);
  if(action==='stage_dir'||here==='.'||here===''){
    const rows=folders.get(project)?.data?.deliverables||[];
    for(const item of rows.filter(d=>!owner||d.stage===owner.id)){
      fileShortcut(list,item);
      shortcuts.add(item.path);
    }
  }
  if(here && here!=='.')el('button','↑ 上一级',list).onclick=()=>browse(here.split('/').slice(0,-1).join('/')).catch(error);
  for(const item of view.items||[]){
    const child=[here==='.'?'':here,item.name].filter(Boolean).join('/');
    if(!item.dir&&shortcuts.has(child))continue;
    el('button',(item.dir?'📁 ':'')+item.name,list).onclick=()=>browse(child).catch(error);
  }
  if(view.text!==undefined)el('pre',view.text+(view.truncated?'\n…':''),list);
  else if(!view.items.length&&!shortcuts.size)el('p',owner?'暂无其他工序文件':'暂无文件',list);
}
function fileShortcut(parent,item){
  const tag=item.handed_off?(item.joint_signed?'已随需求签认':'已交给需求确认'):
    item.verification==='current'?(item.signed?'已签认':'已核验'):({draft:'草稿 · 未签核',modified:'手工修改 · 待复核',manual:'已有文件'})[item.status]||'待核对';
  const versions=Object.entries(item.versions||{}).map(([key,n])=>key+' v'+n);
  const verification=item.handed_off?'':({current:' · 同版检查通过',stale:' · 检查已过期',unverified:' · 未核验'})[item.verification]||'';
  const open=el('button',item.title+' · '+item.path+' · '+tag+verification,parent);
  open.title=versions.join('、')+' '+(item.sha256||'').slice(0,12);
  open.onclick=()=>{
    if(item.preview==='schematic')return schematicPreview(selectedProject,item.stage);
    switchPanel('files');browse(item.path).catch(error);
  };
}
async function refreshDeliverables(project,reply){
  if(project!==selectedProject)return;
  if(reply.reason==='approval_required'&&!reply.resumable)error('有操作等待审批，请核对对话中的审批卡片或打开安全中心。');
  else if($('#message').textContent.startsWith('有操作等待审批'))error('');
  const folder=folders.get(project);
  if(!folder?.data)return;
  const ticket=++folder.fileGeneration;
  const {stage_revision,stages:prior}=folder.data;
  // A streaming reply can change the project without going through invoke().
  pendingReads.clear();
  const update=await invoke('deliverables',project,'',stage_revision);
  if(ticket!==folder.fileGeneration||project!==selectedProject||folder!==folders.get(project))return;
  const view={...update,stages:update.stages??prior};
  if(view.stages.length!==prior.length||view.stages.some((s,i)=>s.id!==prior[i].id||s.name!==prior[i].name))return load(project);
  folder.fileRevision=ticket;
  Object.assign(folder.data,view);
  showDeliverables(view,selectedStage);
  if(activeTab==='files')browse('').catch(error);
  if(!update.stages)return;
  const buttons=folder.children.querySelectorAll('button[data-stage]');
  const states=new Map(view.stages.map(s=>[s.id,s]));
  for(const button of buttons){
    const s=states.get(button.dataset.stage);
    if(!s)continue;
    button.querySelector('i').className=s.status;
    button.title=s.name+' · '+(s.engineering?.document?.handoff_to?documentLabel(s.engineering.document):labels[s.status]);
    button.setAttribute('aria-label',`${s.number} ${button.title}`);
  }
  $('#progress').textContent=`${view.stages.filter(s=>s.status==='passed').length} / ${view.stages.length} 通过`;
  // A just-prepared design may now be drawable. Do not remount the composer
  // or replace the controls of a check/drawing that is still in progress.
  const head=$('.stage-head'),stage=view.stages.find(s=>s.id===selectedStage);
  if(head&&(!selectedStage||stage)&&!head.querySelector('.stage-run[data-busy="true"]')){
    const replacement=document.createDocumentFragment();
    stageHead(replacement,project,selectedStage,folder.data,stage);
    head.replaceWith(replacement);
  }
}
function boardVersions(panel,data,project,stage){
  const info=data.board_selection||{},roles={schematic:'原理图同步板',layout:'布局板',routed:'布线板'};
  const pinned=new Set();
  const current=()=>panel.isConnected&&project===selectedProject&&stage===selectedStage;
  const roleHere=stage&&info.by_stage?info.by_stage[stage]:info.role;
  const reason=info.reason||(!roleHere&&info.versions?.length?'本工序还没有匹配的板文件，请手动选择。':'');
  if(reason)el('p',reason,panel);
  for(const entry of info.versions||[]){
    if(entry.manifest)pinned.add(entry.manifest);
    const item=el('section','',panel);item.className='proof-board';
    const role=roles[entry.role]||'板文件';
    const name=(roleHere===entry.role?'当前 · ':'')+role;
    const open=el('button',name,item);
    open.title='打开同版工程视图';
    el('small',entry.sha256.slice(0,12),item);
    el('code',entry.manifest||entry.file,item).title=entry.file;
    open.onclick=async()=>{
      if(!current()||!open.isConnected||open.disabled)return;
      open.disabled=true;
      try{
        const view=await invoke('deliverables',project,'',data.stage_revision);
        if(!current()||!open.isConnected)return;
        if(!info.revision||view.board_selection?.revision!==info.revision)throw Error('工序或版本已变化，请刷新后再选板');
        const result=await invoke('canvas_view',project,stage||'project',JSON.stringify({board_file:entry.file}));
        if(!current()||!open.isConnected)return;
        if(result.board?.file!==entry.file||result.board.sha256!==entry.sha256||!result.board.snapshot)
          throw Error('板文件已变化，请刷新后再选板');
        openProjectView(entry.file,result.board.snapshot);
      }catch(e){if(current())error(e);}
      finally{open.disabled=false;}
    };
  }
  const others=data.files.filter(file=>!pinned.has(file.replaceAll('\\','/')));
  if(others.length){
    const more=el('details','',panel);
    el('summary','其他工程 · '+others.length,more);
    if(!pinned.size&&others.length<=3)more.open=true;
    for(const file of others)el('p',file,more);
  }
  if(reason||others.length)el('button','手动选择板文件',panel).onclick=()=>{
    if(current())openProjectView();
  };
}

function showDeliverables(data,stage){
  const panel=$('#deliverables');
  if(!panel)return;
  const items=(data.deliverables||[]).filter(d=>!stage||d.stage===stage);
  panel.replaceChildren();
  el('summary',`交付文件 · ${items.length} / 原生工程 · ${data.files.length}`,panel);
  for(const item of items)fileShortcut(panel,item);
  boardVersions(panel,data,selectedProject,stage);
  if(!items.length&&!data.files.length&&!data.board_selection?.versions?.length)el('p','暂无交付文件。对话和待审提案不会被当作正式成果。',panel);
}
$('#jump').disabled=true;
$('#jump').onclick=()=>browse('','stage_dir').catch(error);
function error(e) { $('#message').textContent = String(e); }
async function resolveApproval(row,project,item,payload){
  if(!row.isConnected||!manager.open||selectedProject!==project)return;
  const chat=visibleChat;
  if(chat?.active()&&chat.project===project&&(chat.stage===item.agent||chat.stage==='project'&&item.delegated)){
    if(!chat.ready(item))return reportError('当前对话正在处理，请稍后再试。');
    manager.close();
    return chat.respond(item,payload);
  }
  // The security center can also show requests belonging to other stages.
  // Keep their responses out of the currently selected conversation.
  const owner=threadKey(project,item.agent);
  if(activeChatActions.has(owner)||pendingThreads.has(owner))return reportError('此工序正在处理，请稍后再试。');
  const busy={};
  activeChatActions.set(owner,busy);
  for(const control of row.querySelectorAll('button,input'))control.disabled=true;
  const status=el('p',payload.choice==='rejected'?'正在拒绝操作…':'正在核对版本并继续任务…',row);
  status.setAttribute('role','status');
  let message;
  try{
    const result=await invoke('chat_respond',project,item.agent,JSON.stringify({id:item.id,...payload}));
    message=result.rejected?'已拒绝，未执行该操作。':result.awaiting_input?'工序有问题等你答复，请打开该工序。':
      result.resumable?'下一项操作需要确认。':(result.answer||'请查看工序回执').split('\n\n执行回执\n')[0];
    if(project===selectedProject)await refreshDeliverables(project,result);
  }catch(e){message=String(e);}
  finally{
    activeChatActions.delete(owner);
    if(busy.refresh)await busy.refresh();
  }
  if(row.isConnected&&manager.open&&selectedProject===project)
    await securityCenter('审批',false,displayStage(folders.get(project)?.data,item.agent)+' · '+message);
}
function resumeControl(row,project,item) {
  if(item.state==='pending'){
    el('small','批准后可从断点继续，不会自动发起请求。',row);
    return;
  }
  const btn=el('button','继续此任务',row);
  btn.onclick=async()=>{
    if(btn.disabled||selectedProject!==project)return;
    btn.disabled=true;
    const state=el('p','正在核对输入并续跑…',row);
    try {
      const result=await invoke('continue_run',project,item.agent,item.id);
      state.textContent=result.state==='queued'?'只读任务已重新入队':(result.answer||'请查看工序回执').split('\n\n执行回执\n')[0];
      if(folders.has(project))await load(project);
      if(project===selectedProject){
        await browse('');
        if(result.resumable&&manager.open&&row.isConnected)await securityCenter();
      }
    } catch(e){state.textContent=String(e);}
  };
}
function revealProject(folder){
  if(!folder?.data||!folder.node.open)return;
  folder.node.querySelector('summary')?.scrollIntoView({block:'start'});
  folder.children.querySelector('button[aria-current=true]')?.scrollIntoView({block:'nearest'});
}
function select(project,stage='') {
  const changed=project!==selectedProject;
  if (changed||selectedStage!==stage) workbench.leave();
  selectedProject=project; selectedStage=stage; error('');
  workbench.enter(project,stage);
  document.dispatchEvent(new Event('reda-selection'));
  publishProgress(threadKey(project,stage),'selected');
  $('#jump').disabled=!stage;
  browse('').catch(error);
  if(changed)showVersions().catch(error);
  for(const [name,folder] of folders) {
    for(const button of folder.node.querySelectorAll('button[data-stage]')) {
      button.setAttribute('aria-current',String(name===project && button.dataset.stage===stage));
    }
  }
  if(changed)revealProject(folders.get(project));
  render();
}
async function load(project) {
  const folder=folders.get(project), generation=++folder.generation;
  const ticket=++folder.fileGeneration;
  const [data,templates]=await Promise.all([invoke('view',project),invoke('stage_templates',project)]);
  if(folder.generation!==generation||folder!==folders.get(project))return;
  if(folder.fileRevision>ticket){
    data.files=folder.data.files;
    data.board_selection=folder.data.board_selection;
    data.assistance=folder.data.assistance;
    data.deliverables=folder.data.deliverables;
    data.stages=folder.data.stages;
    data.stage_revision=folder.data.stage_revision;
  }
  const firstLoad=!folder.data;
  folder.data=data;folder.templates=templates;
  folder.children.replaceChildren();
  const lead=el('button','P0　项目主代理',folder.children);
  lead.className='lead-row'; lead.dataset.stage=''; lead.onclick=()=>select(project);
  lead.setAttribute('aria-current',String(project===selectedProject&&!selectedStage));
  lead.oncontextmenu=e=>{e.preventDefault();confirmArchive(project,'',project);};
  for(const [i,s] of data.stages.entries()) {
    const button=el('button','',folder.children);
    button.dataset.stage=s.id;button.className=s.custom?'custom-row':'builtin-row';
    el('small',s.number,button);el('span',s.name+(s.scope==='logical_draft'?' · 草案':''),button);
    if(s.custom)el('em','自定义',button);
    const dot=el('i','',button);dot.className=s.status;dot.setAttribute('aria-hidden','true');
    button.title=s.name+' · '+(s.engineering?.document?.handoff_to?documentLabel(s.engineering.document):labels[s.status]);
    button.setAttribute('aria-label',`${s.number} ${button.title}`);
    button.setAttribute('aria-current',String(project===selectedProject&&s.id===selectedStage));
    button.onclick=()=>select(project,s.id);
    button.oncontextmenu=e=>{e.preventDefault();editStage(project,s.id);};
  }
  const add=el('details','',folder.children);el('summary','＋ 新建工序',add);
  const form=el('form','',add), input=el('input','',form);
  input.placeholder='工序名称';input.required=true;input.maxLength=80;input.setAttribute('aria-label','工序名称');
  form.className='stage-add';
  const template=el('select','',form);template.setAttribute('aria-label','工序模板');
  const choices=(templates||[]).filter(t=>!t.builtin);
  for(const t of choices)el('option',t.name,template).value=t.id;
  if(choices.some(t=>t.id==='review'))template.value='review';
  const hint=el('small','',form);hint.className='stage-template-hint';
  const describeTemplate=()=>{const t=(templates||[]).find(item=>item.id===template.value);
    hint.textContent=t?`默认技能：${(t.skills||[]).join('、')||'无'}；默认停用插件：${(t.disabled||[]).join('、')||'无'}`:'';};
  describeTemplate();template.onchange=describeTemplate;
  const anchor=el('select','',form);anchor.setAttribute('aria-label','参考工序');
  for(const s of data.stages)el('option',`${s.number} ${s.name}`,anchor).value=s.id;
  anchor.value=(selectedProject===project && selectedStage) || data.stages.at(-1).id;
  const side=el('select','',form);side.setAttribute('aria-label','插入位置');
  el('option','在该工序后面',side).value='after';el('option','在该工序前面',side).value='before';
  const submit=el('button','添加',form);
  form.onsubmit=async e=>{
    e.preventDefault();submit.disabled=true;
    try {const card=await invoke('add_stage',project,JSON.stringify({anchor:anchor.value,side:side.value,template:template.value}),input.value);await load(project);select(project,card.id);}
    catch(e){error(e);submit.disabled=false;}
  };
  if(project===selectedProject){
    if(firstLoad)revealProject(folder);
    if(listedDirectory?.project===project){
      const {here,view,action}=listedDirectory;
      paintListing(project,here,view,action);
    }
    render();
  }
}
function addFolder(project) {
  if(folders.has(project))return folders.get(project);
  const node=el('details','',$('#tree'));
  const summary=el('summary','',node);
  el('span',project,summary);
  const folder={node,children:el('div','',node),generation:0,fileGeneration:0,fileRevision:0,data:null};
  folders.set(project,folder);
  node.ontoggle=()=>{if(node.open){
    if(folder.activated){folder.activated=false;return;}
    select(project,folder.resume??workbench.state(project).stage??'');
    delete folder.resume;
    load(project).catch(error);
  }};
  return folder;
}
function displayStage(data,key) {
  if(key==='project')return 'P0 项目主代理';
  const i=data?.stages.findIndex(s=>s.id===key) ?? -1;
  return i<0?key:`${data.stages[i].number}　${data.stages[i].name}`;
}
let activeTab='files';
function learningScope(){
  const stage=selectedStage||'project',data=folders.get(selectedProject)?.data;
  const label=data?.stages.some(s=>s.id===stage)?displayStage(data,stage):'';
  return {project:selectedProject,stage,label};
}
function switchPanel(page){
  activeTab=page;
  for(const button of document.querySelectorAll('#tabs button')){
    const current=button.dataset.page===page;
    button.setAttribute('aria-pressed',String(current&&!document.body.classList.contains('docked')));
    const pane=document.getElementById(button.dataset.page);
    pane.hidden=!current;
    for(const detail of pane.querySelectorAll('details.auto'))detail.open=current;
  }
  if(page==='learning')hardwareStudy.showPanel($('#learning'),learningScope());
  $('#panel-body').scrollTop=0;
}
for(const button of document.querySelectorAll('#tabs button')) button.onclick=()=>switchPanel(button.dataset.page);
function filterActivity(kind){
  for(const button of document.querySelectorAll('.activity-filter button'))button.setAttribute('aria-pressed',String(button.dataset.filter===kind));
  for(const id of ['tasks','changes','records'])document.getElementById(id).hidden=kind!=='all'&&kind!==id;
}
for(const button of document.querySelectorAll('.activity-filter button'))button.onclick=()=>filterActivity(button.dataset.filter);
const showProof=()=>document.querySelector('#tabs [data-page=proof]').click();
function showDecisions(data){
  const project=selectedProject, body=modal('决策台账');
  const rows=el('section','',body), more=el('button','加载更早记录',body);
  const note=el('p','',body);
  let cursor='';
  more.onclick=async()=>{
    more.disabled=true;
    note.textContent='正在读取…';
    try{
      const page=await invoke('decision_page',project,'',cursor);
      if(!body.isConnected||project!==selectedProject)return;
      for(const d of page.rows){
        const row=el('article','',rows);
        el('span',`${displayStage(data,d.stage)} · ${d.kind} · ${d.owner}\n${d.reason}`,row);
      }
      cursor=page.next;
      more.hidden=!cursor;
      note.textContent=rows.childElementCount?'':'暂无记录';
    }catch(e){note.textContent=String(e);}
    finally{more.disabled=false;}
  };
  more.click();
}
async function schematicPreview(project,stage){
  const body=modal('原理图 · 层级与检查');
  body.textContent='正在从当前工程核对图纸和证据…';
  try{
    const view=await invoke('schematic_summary',project,stage);
    if(!body.isConnected||project!==selectedProject)return;
    body.replaceChildren();
    const levels={L0:'功能结构',L1:'逻辑草图',L2:'原生候选 · 待复核',L3:'原生重开与网表核对'};
    el('h3',view.level?view.level+' · '+levels[view.level]:'还没有可核对的图纸',body);
    const draft=view.draft||view;
    if(view.manifest)el('p','原生副本：'+view.manifest,body);
    if(view.last_failure)el('p','上次未通过：'+view.last_failure,body);
    if(view.actions?.length){
      const steps=el('div','',body);
      for(const action of view.actions){
        const owner=folders.get(project)?.data?.stages.find(s=>s.id===action.stage);
        if(!owner||owner.id===stage)continue;
        el('button','前往 '+owner.number+' '+owner.name,steps).onclick=()=>{
          if(selectedProject!==project)return;
          manager.close();select(project,owner.id);
        };
      }
    }
    for(const gap of view.missing||[])el('p',gap,body);
    if(draft.svg){
      el('p',draft.level+' 预审视图 · '+(draft.file||'根据当前输入预览，尚未保存'),body);
      const img=el('img','',body);
      img.alt='原理图预审视图';
      img.style.cssText='max-width:100%;height:auto';
      // Only the re-rendered, validated graph travels here; never insert SVG as HTML.
      img.src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(draft.svg);
    }
    el('small','草图不替代独立意图或网表。原生检查也不等于完成 PCB、签核或投板。',body);
    const save=el('button','从当前输入生成预审草图',body);
    save.onclick=async()=>{
      save.disabled=true;
      try{
        const result=await invoke('draw_draft',project,stage,'{}');
        if(!body.isConnected||selectedProject!==project)return;
        if(!result.file)throw Error((result.missing||[]).join('；'));
        await refreshDeliverables(project,result);
        if(!body.isConnected||selectedProject!==project)return;
        await schematicPreview(project,stage);
      }catch(e){reportError(e);save.disabled=false;}
    };
  }catch(e){if(body.isConnected)reportError(e);}
}
async function reviewDocument(project,stage){
  const box=modal((stage==='P0'?'核对调研和需求':'人工评审')+' · '+project);
  const current=()=>box.isConnected&&manager.open&&selectedProject===project;
  const message=el('p','正在核对工序、版本与依赖…',box);
  message.setAttribute('role','status');
  try{
    const view=await invoke('review_preview',project,stage);
    if(!current())return;
    const joint=!!view.research;
    if(stage==='P0'&&!joint)throw Error('缺少调研报告，请刷新项目后重新核对。');
    message.textContent=joint?'对照调研结论与需求规格。一次签认对当前两份文档有效，任一文档修改后需重新核对。':
      view.number+' · '+view.file+' · 本次只签认下面的文档，不批准制板。';
    const pair=el('div','',box);pair.className=joint?'review-pair':'review-single';
    function showDocument(title,file,digest,text){
      const pane=el('section','',pair);
      if(joint)el('h3',title,pane);
      const content=el('pre',text,pane);content.tabIndex=0;content.setAttribute('aria-label',title);
      const version=el('details','',pane);
      el('summary',file+' · 查看版本',version);
      el('small','SHA-256 · '+digest,version);
    }
    if(joint)showDocument(view.research.number+' 调研和可行性分析',view.research.file,view.research.sha256,view.research.content);
    showDocument(view.number+(joint?' 需求规格':' '+view.file),view.file,view.artifact_sha256,view.content);
    if(view.previous)el('p','已有签认将单独留档，本次只对当前版本有效。',box);
    const reviewer=el('input','',box);
    reviewer.placeholder='评审人姓名';reviewer.maxLength=80;reviewer.autocomplete='off';
    reviewer.setAttribute('aria-label','评审人姓名');
    const row=el('label','',el('p','',box));row.className='review-consent';
    const consent=el('input','',row);
    consent.type='checkbox';consent.autocomplete='off';consent.checked=false;
    el('span',joint?'我已核对两份全文和依据，同意签认当前调研报告与需求规格。此操作不批准制板。':
      '我已独立核对全文及依据，同意签认此版本并运行工序检查',row);
    const submit=el('button',joint?'一次签认两份文档':'签认并检查',box);submit.className='primary review-submit';
    submit.disabled=true;
    const result=el('p','',box);result.setAttribute('role','status');
    reviewer.oninput=()=>{consent.checked=false;submit.disabled=true;};
    consent.onchange=()=>{submit.disabled=!consent.checked||!reviewer.value.trim();};
    submit.onclick=async()=>{
      if(!current()||submit.disabled||!consent.checked||!reviewer.value.trim())return;
      submit.disabled=reviewer.disabled=consent.disabled=true;
      result.textContent='正在重新核对版本和检查工序…';
      try{
        const state=await invoke('review_submit',project,stage,JSON.stringify({
          reviewer:reviewer.value.trim(),approved:true,revision:view.revision}));
        result.textContent=state.status==='passed'?(joint?'调研和需求已签认，本工序检查通过。':'本工序检查通过。后续工序仍需分别验收。'):
          '签认已记录，工序未通过：'+(state.evidence?.error||state.requires?.join('、')||'请查看检查报告');
      }catch(e){
        result.textContent=String(e)+' 请重新核对当前状态，勿重复提交。';
        if(current())el('button','重新核对',box).onclick=()=>reviewDocument(project,stage);
      }
      if(folders.has(project))await load(project).catch(error);
      if(joint&&current()){
        const stages=folders.get(project)?.data?.stages||[];
        const next=stages.find(s=>s.engineering?.next_action);
        if(next&&stages.find(s=>s.id===stage)?.engineering?.approval==='approved')
          el('button','进入 '+next.number+' '+next.name,box).onclick=()=>{manager.close();select(project,next.id);};
      }
    };
  }catch(e){if(current())message.textContent=String(e);}
}
function documentLabel(doc){
  if(!doc)return '';
  if(doc.status==='signed')return '已签认';
  if(doc.status==='skipped')return '已跳过';
  if(doc.handoff_to)return doc.joint_signed?'已随需求签认':doc.status==='handed_off'?'已交给需求确认':doc.status==='missing'?'待调研':'待核对报告';
  if(doc.joint_file&&doc.status==='missing'&&doc.ready)return '调研报告已就绪';
  if(doc.joint_file&&doc.status==='unsigned'&&doc.ready)return '待一起核对调研和需求';
  if(!doc.ready)return '暂不可评审';
  return {missing:'待准备正文',unsigned:'待人工评审',stale:'版本变化，需重新核对'}[doc.status]||'待核对';
}

function nextStage(head,project,stages){
  const target=stages.find(item=>item.engineering?.next_action);
  if(!target){
    const missing=stages.find(item=>item.engineering?.blocked_by&&!stages.some(s=>s.id===item.engineering.blocked_by));
    if(missing){
      const section=el('div','',head);section.className='stage-next';
      el('b','下一步',section);
      el('span',missing.engineering.reasons[0],section);
      el('button','打开回收站',section).onclick=()=>$('#trash').click();
    }
    return;
  }
  const {next_action:action,document:doc}=target.engineering;
  const review=action.action==='human_review';
  const section=el('div','',head);section.className='stage-next';
  el('b','下一步',section);
  const content=el('span','',section);
  el('span',target.number+' '+target.name,content);
  const detail=target.registration?.state==='ready'?'原理图已保存，继续核对网表即可。':doc?.hint?doc.hint:doc?.handoff_to||doc?.joint_file?
    (doc.status==='stale'?'文档已变化，请重新核对两份全文。':action.hint):review?(doc?.status==='stale'?'版本已变化，请重新核对 ':'请核对正文 ')+action.file:
    doc?'准备正文 '+doc.file:action.missing?.length?'待准备 '+action.missing[0]:'核对工序输入和检查结果';
  el('small',detail,content);
  const open=el('button',target.registration?.state==='ready'?'前往核对网表':review?(doc?.joint_file?'核对调研和需求':'查看全文与签认'):
    action.action==='clarify_requirements'?'汇总调研并提问':doc?.handoff_to&&doc.status==='missing'?'开始调研':'进入工序',section);
  open.setAttribute('aria-label',open.textContent+' · '+target.number+' '+target.name);
  if(doc?.handoff_to)open.title='把输入框里的项目想法带到调研工序，核对后由你发送';
  open.onclick=()=>review?reviewDocument(project,target.id):enterDocument(project,target);
}

function enterDocument(project,target){
  const doc=target.engineering?.document;
  const idea=doc?.handoff_to&&selectedProject===project&&!selectedStage?$('.chat-composer textarea')?.value.trim():'';
  select(project,target.id);
  if(doc?.joint_file||doc?.handoff_to)prepareDocument(project,target.id,doc,idea);
}

function prepareDocument(project,stage,doc,idea=''){
  if(selectedProject!==project||selectedStage!==stage||(!doc.ready&&!doc.handoff_to)||doc.status!=='missing')return;
  const field=$('.chat-composer textarea');
  if(!field)return;
  if(!field.value){
    const brief='请先调研并分析可行性，保存报告，列出方案、风险和需要我决定的问题。\n'+(idea||'我想做');
    field.value=doc.handoff_to?(brief.length>field.maxLength?idea:brief):
      doc.joint_file?'请汇总调研结果，讲清可行性、方案取舍和风险，把需要我决定的问题一起问我。收到答复后整理并保存需求规格。':
      '请根据项目已有资料起草「'+doc.name+'」（'+doc.file+'）。先核对已有内容，缺少关键条件时一起问我。未核实的信息请标成待确认。';
    field.oninput();
  }
  field.focus();
}

function pendingDocumentAction(row,kind,label){
  const btn=el('button',label,row);btn.className='primary stage-pending-'+kind;
  btn.onclick=()=>{
    const panel=$('#content .chat-actions .chat-action[data-kind='+kind+']');
    if(!panel)return;
    panel.tabIndex=-1;
    panel.focus({preventScroll:true});
    panel.scrollIntoView({block:'nearest'});
  };
}

function runDrawingCheck(project,stage,revision){
  if(stage!=='P4'||!revision||project!==selectedProject||stage!==selectedStage)
    throw Error('原理图已保存，请返回原项目核对网表。');
  return invoke('run',project,stage,JSON.stringify({project,stage,native_revision:revision}));
}

function bindCheck(run,project,stage,s){
  const reg=s.registration;
  const ready=reg?.state==='ready';
  if(ready){
    run.textContent='继续核对网表';
    run.title='检查已保存的原理图并登记工序 · '+reg.revision.slice(0,12);
  }
  if(reg?.state==='registered')run.textContent='网表已登记';
  run.disabled=s.status==='skipped'||['disabled','checking','stale','registered'].includes(reg?.state);
  run.onclick=async()=>{
    if(!run.isConnected||run.disabled||selectedProject!==project||selectedStage!==stage)return;
    run.disabled=true;run.dataset.busy='true';
    try{
      const result=ready?await runDrawingCheck(project,stage,reg.revision):await invoke('run',project,stage);
      if(selectedProject!==project||selectedStage!==stage)return;
      switchPanel('proof');
      if(ready&&result.status!=='passed')error(result.evidence?.error||'检查未通过，请核对工序证据。');
      await load(project);
    }catch(e){
      if(selectedProject===project&&selectedStage===stage){
        error(e);
        if(ready)await load(project).catch(error);
      }
    }finally{delete run.dataset.busy;run.disabled=false;}
  };
}

function stageHead(center,project,stage,data,s){
  const head=el('section','',center);head.className='stage-head';
  const row=el('div','',head);row.className='stage-row';
  const title=el('h1',s?displayStage(data,stage):project,row);
  title.id='title';title.title=s?project+' / '+title.textContent:project;
  if(!s){
    row.classList.add('project-row');
    const passed=data.stages.filter(item=>item.status==='passed').length;
    const meter=el('meter','',row);meter.max=data.stages.length;meter.value=passed;
    meter.setAttribute('aria-label','工序进度');
    el('span',`${passed} / ${data.stages.length} 道工序通过`,row).className='stage-progress';
    const tools=el('div','',row);tools.className='stage-nav';
    const assistance=el('button','协作与授权',tools);
    assistance.id='assistance-open';
    describeAssistance(assistance,data.assistance||'standard');
    assistance.onclick=()=>{if(project===selectedProject)securityCenter('协作');};
    el('button','决策台账',tools).onclick=()=>showDecisions(data);
    el('button','检查报告',tools).onclick=showProof;
    menu(row,'⋯',[['删除项目',()=>confirmArchive(project,'',project),true]],'更多项目操作');
    nextStage(head,project,data.stages);
    return;
  }
  const doc=s.engineering?.document;
  const intake=doc?.handoff_to||doc?.joint_file;
  badge(row,intake?documentLabel(doc):labels[s.status],s.status,intake?'':'工序检查');
  const index=data.stages.indexOf(s);
  const previous=data.stages.slice(0,index).reverse().find(item=>item.status!=='skipped');
  const next=data.stages.slice(index+1).find(item=>item.status!=='skipped');
  const handoff=doc?.status==='handed_off'&&data.stages.find(item=>item.id===doc.handoff_to&&item.engineering?.next_action);
  const nav=el('div','',row);nav.className='stage-nav';
  for(const [label,target,back] of [['上一工序',previous,true],['下一工序',next,false]]){
    if(!target||(!back&&target===handoff))continue;
    const button=el('button',back?'‹ '+target.number:target.number,nav);
    el('span',' '+target.name,button);
    if(!back)button.append(' ›');
    button.title=`${label} · ${displayStage(data,target.id)}`;
    button.setAttribute('aria-label',button.title);
    button.onclick=()=>select(project,target.id);
  }
  if((doc?.ready||doc?.handoff_to)&&doc.status==='missing'){
    const draft=el('button',doc.handoff_to?'填写项目想法':doc.joint_file?'汇总调研并提问':'填写起草请求',row);draft.className='primary stage-draft';
    draft.title='在输入框准备一条可编辑的消息，核对后由你发送';
    draft.onclick=()=>prepareDocument(project,stage,doc);
    if(intake){
      row.classList.add('stage-intake');
      pendingDocumentAction(row,'question','查看待答问题');
      pendingDocumentAction(row,'approval','查看待处理操作');
    }
  }
  let run;
  if(doc?.handoff_to){
    if(handoff){
      const go=el('button','进入 '+handoff.number+' 需求确认',row);go.className='primary stage-handoff';
      go.onclick=()=>enterDocument(project,handoff);
    }
  }else if(doc?.joint_file){
    if(s.engineering.next_action?.action==='human_review'){
      const joint=el('button','核对调研和需求',row);joint.className='primary stage-joint';
      joint.onclick=()=>reviewDocument(project,s.id);
    }
  }else{
    run=el('button','运行 '+s.number+' 检查',row);
    run.className=doc?.ready?'stage-run':'primary stage-run';
    bindCheck(run,project,stage,s);
  }
  menu(row,'⋯',[['编辑工序',()=>editStage(project,stage)],
    [s.custom?'删除工序':'停用内置工序',()=>confirmArchive(project,stage,displayStage(data,stage),!s.custom),true]],'更多工序操作');
  const info=el('div','',head);info.className='stage-info';
  const meta=el('div','',info);meta.className='stage-meta';
  const check=s.engineering;
  if(check){
    const proof={PASS:'同版通过',FAIL:'检查失败',BLOCKED:'受阻',UNVERIFIED:'未核验'}[check.verification];
    const approval=documentLabel(check.document)||{approved:'已签认',pending:'待签认'}[check.approval];
    if(!intake)el('span',[proof,approval].filter(Boolean).join(' · '),meta);
    const preparing=intake&&s.status==='pending'&&check.next_action&&!doc.hint;
    if(check.reasons.length&&!preparing&&s.id!=='P4'&&s.status!=='skipped'){
      const detail=el('details','',info);detail.className='stage-reason';
      el('summary',check.reasons[0],detail);
      for(const reason of check.reasons.slice(1))el('p',reason,detail);
      if(check.blocked_by){
        if(data.stages.some(item=>item.id===check.blocked_by))
          el('button','查看上游工序',detail).onclick=()=>select(project,check.blocked_by);
        else el('button','打开回收站',detail).onclick=()=>$('#trash').click();
      }
    }
  }
  if(check?.document?.ready&&!doc.joint_file&&!doc.handoff_to){
    const missing=check.document.status==='missing';
    const review=el('button',missing?'已有正文？核对文件':'人工评审',meta);review.className='link';
    review.title='打开 '+check.document.file+' 全文，核对后可由评审人签认';
    review.onclick=()=>reviewDocument(project,s.id);
  }
  if(s.id==='P4' && !s.custom && s.status!=='skipped'){
    const reg=s.registration;
    if(reg){
      const note={ready:'原理图已保存 · '+reg.pages+' 页 · '+reg.parts+' 个器件 · '+reg.nets+' 个网络 · 待登记',
        registered:'同版网表已登记',stale:'工程或输入已变化，请先复核图纸',
        disabled:'网表检查不可用，请核对权限和插件',checking:'正在核对网表'}[reg.state];
      if(note)el('span',note,meta).className='drawing-state';
    }
    const preview=el('button','分级图纸与缺项',meta);preview.className='link';
    preview.onclick=()=>schematicPreview(project,stage);
    const draw=el('button',reg?.state==='ready'?'另绘副本':'原生绘图',meta);draw.className='link';
    draw.disabled=!s.can_draw;
    const gaps=s.drawing.missing;
    draw.title=s.can_draw?'用可见嘉立创画布绘制新副本，保留现有工程':gaps.join('\n');
    if(!s.can_draw){
      const details=el('details','',info);details.className='stage-reason';
      el('summary',`原生绘图受阻 · ${gaps.length} 项待处理`,details);
      gaps.forEach((gap,i)=>{
        const action=s.drawing.actions[i];
        const button=el('button',action?.number||'项目',details);
        button.className='link';
        button.onclick=()=>select(project,action?.number?action.stage:'');
        el('span',gap,details);
        el('br','',details);
      });
    }
    draw.onclick=async()=>{
      if(!draw.isConnected||draw.disabled||run.dataset.busy||project!==selectedProject||stage!==selectedStage)return;
      const wasDisabled=run.disabled;
      draw.disabled=run.disabled=true;run.dataset.busy='true';
      try{
        openProjectView();
        const job=invoke('draw_native',project,stage,JSON.stringify({mode:'canvas',previous:s.current_revision||''}));
        const follow=setTimeout(()=>{
          if(project===selectedProject&&stage===selectedStage&&$('#drawing').open&&$('#dv-progress').getAttribute('aria-pressed')==='false')
            $('#dv-progress').click();
        },1800);
        const result=await job.finally(()=>clearTimeout(follow));
        if(result.status!=='pass')throw Error(result.reason||result.missing?.join('；')||result.attempts?.at(-1)?.reason||'原生绘制未通过');
        if(selectedProject!==project||selectedStage!==stage||!draw.isConnected)return;
        const check=await runDrawingCheck(project,stage,result.revision);
        if(check.status!=='passed')throw Error(check.evidence?.error||'请核对验收证据');
        await load(project);
      }catch(e){
        if(selectedProject===project&&selectedStage===stage){
          error(e);
          await load(project).catch(error);
        }
      }finally{delete run.dataset.busy;draw.disabled=false;run.disabled=wasDisabled;}
    };
  }
  if(s.scope==='logical_draft')el('span','逻辑草案 · 仅供器件预审',meta);
  if(s.scope==='engineering_schematic')el('span','真实器件与焊盘核对 · 未授权制造',meta);
  const requires=(s.requires||[]).filter(k=>k!==doc?.signoff);
  if(requires.length)el('span','前置 '+requires.map(k=>displayStage(data,k)).join('、'),meta);
  if(intake&&s.status==='skipped')el('span','此工序已跳过。',meta);
  else if(intake&&doc.hint)el('span',doc.hint,meta);
  else if(doc?.handoff_to&&!doc.joint_signed)el('span','调研报告直接交给需求确认，无需单独签认。',meta);
  else if(doc?.joint_file&&doc.ready)el('span',doc.status==='missing'?'回答影响方案的关键问题后，核对调研报告和需求规格。':'核对两份全文，确认无误后一次签认。',meta);
  else if(intake&&s.status==='passed')el('span','两份文档已一起签认。',meta);
  else if(intake)el('span','请先核对上游工序。',meta);
  else if(doc)el('span','正文 '+doc.file+' · 签认记录由系统生成',meta);
  else if(s.rule.files.length){
    const inputs=el('details','',meta);
    el('summary','检查输入 · '+s.rule.files.length,inputs);
    for(const path of s.rule.files)el('code',path,inputs);
  }else el('span','检查输入 无',meta);
  if(s.evidence||Object.keys(s.artifacts||{}).length){
    const link=el('button','查看证据',meta);link.className='link';
    link.onclick=showProof;
  }
}
function engineeringProgress(parent, project, stage) {
  const panel=el('details','',parent);
  panel.className='engineering-progress';
  el('summary','工程状态与证据复核',panel);
  const controls=el('div','',panel);
  controls.className='record-tools';
  const mode=el('select','',controls);
  mode.setAttribute('aria-label','复核范围');
  for(const [value,label] of [['engineering','工程'],['research','预研'],['manufacturing','制造']]){
    el('option',label,mode).value=value;
  }
  const refresh=el('button','重新核对',controls);
  const body=el('div','',panel);
  const text={...labels,completed:'已执行',paused:'暂停',not_required:'无需签认',approved:'已签认',
    current:'证据有效',missing:'文件缺失',stale:'需复验',not_checked:'未核实',
    BLOCKED:'阻断',UNVERIFIED:'未验证',PASS:'通过',FAIL:'未通过',PENDING_REVIEW:'待人工审查'};
  let request=0;
  async function update(){
    const ticket=++request;
    if(!panel.open)return;
    body.textContent='正在核对工程文件…';
    try{
      const view=await invoke('engineering_progress',project,'',mode.value);
      if(ticket!==request||!panel.isConnected)return;
      body.replaceChildren();
      el('small','刷新只核对证据，不改变审批或放行状态 · '+view.revision.slice(0,10),body);
      const d=view.current_draft;
      if(d?.sha256){
        const count=d.level==='L1'?d.pins+' 个引脚 / '+d.nets+' 个网络':d.blocks+' 个功能块';
        el('p','当前草图 '+d.level+' · '+count+' · '+d.sha256.slice(0,12)+' · 未验证',body);
      }else if(d?.reason)el('p',d.reason,body);
      const summary=el('p','',body);
      for(const [label,value] of [['试制审查',view.trial_review],['首件记录',view.sample],['生产审查',view.production]]){
        badge(summary,text[value],value,label);
      }
      for(const warning of view.review_warnings)el('p',warning,body);
      if(view.next_check)el('p','下一项检查 · '+view.next_check,body);
      if(view.next_action?.action==='recheck'&&view.next_action.hint)el('p',view.next_action.hint,body);
      if(view.next_action?.action==='human_review'){
        const owner=view.stages.find(s=>s.number===view.next_action.stage);
        if(owner)el('button',owner.number+(view.next_action.joint_file?' 核对调研和需求':' 人工评审 · '+view.next_action.file),body)
          .onclick=()=>reviewDocument(project,owner.key);
      }
      for(const item of view.stages){
        if(stage && item.key!==stage)continue;
        const row=el('details','',body);
        row.open=!!stage || item.number===view.next_check;
        const title=el('summary',item.number+' '+item.name+' ',row);
        badge(title,text[item.verification],item.verification,'工序复核');
        const approval=documentLabel(item.document)||(item.approval==='pending'?'待签认':text[item.approval]);
        const doc=item.document;
        const evidence=doc?.status==='unsigned'&&item.evidence==='missing'?
          (doc.ready?'签认后核验':'暂未核验'):doc?.status==='blocked'?'等待上游':text[item.evidence];
        el('p',[text[item.execution],approval,evidence].join(' · '),row);
        if(item.revision)el('small',item.scope+' · '+item.revision.slice(0,10),row);
        const upstream=view.stages.find(s=>s.key===item.blocked_by);
        if(upstream)el('p','前置未通过 · '+upstream.number+' '+upstream.name,row);
        if(doc?.hint)el('p',doc.hint,row);
        if(item.explore)el('p','可在副本上预研，仍需单独授权',row);
        const inputs=values=>values.filter(path=>path!==item.document?.signoff);
        const requires=inputs(item.requires).filter(key=>!upstream||key!==upstream.key).map(key=>{
          const parent=view.stages.find(s=>s.key===key);
          return parent?parent.number+' '+parent.name:key;
        });
        if(item.document?.status==='unsigned'&&item.document.ready)
          el('p','请由评审人核对全文，签认记录将自动生成。',row);
        for(const [label,values] of [['缺失',inputs(item.missing)],['变化',item.changed],['依赖',requires]]){
          if(values.length)el('p',label+' · '+values.join('、'),row);
        }
      }
    }catch(e){if(ticket===request&&panel.isConnected)body.textContent=String(e);}
  }
  panel.ontoggle=update;
  mode.onchange=update;
  refresh.onclick=update;
}

function searchHistory(project,stage){
  const box=modal('搜索当前代理的全部对话');
  const folder=folders.get(project),active=()=>box.isConnected&&folders.get(project)===folder&&
    workbench.scope()===threadKey(project,stage);
  const form=el('form','',box),field=el('input','',form);
  field.maxLength=100;field.required=true;field.placeholder='输入关键词，包含历次归档';
  field.setAttribute('aria-label','对话关键词');
  el('button','搜索',form);
  const results=el('div','',box),more=el('button','更早的匹配',box);
  more.hidden=true;
  let request=0;
  async function find(query,before,history_id){
    const ticket=++request;
    more.hidden=true;
    if(!before)results.replaceChildren();
    try{
      const page=await invoke('turn_page',project,stage,JSON.stringify({query,before,history_id}));
      if(ticket!==request||!active())return;
      for(const turn of page.turns){
        el('h3','第 '+turn.segment+' 段 · #'+turn.id,results);
        showChatTurn(results,turn,{project,stage,number:turn.segment,history_id:page.history_id,active});
      }
      if(!page.turns.length)el('p','没有匹配的对话。',results);
      more.hidden=!page.before;
      more.onclick=()=>find(query,page.before,page.history_id);
    }catch(e){if(ticket===request&&active())reportError(e);}
  }
  form.onsubmit=e=>{e.preventDefault();find(field.value.trim());};
  field.focus();
}
function renderReferenceCycles(parent,project,data,view,refresh){
  const list=pairs=>pairs.map(([s,k])=>displayStage(data,s)+' / '+k).join('、')||'无';
  if(view.reference_cycles?.length){
    el('strong','历史循环引用',parent);
    el('p','请核对依赖方向，只解除不再成立的引用。解除会重算待复核项，保留原始证据。变更仍由发起工序恢复。',parent);
  }
  for(const ref of view.reference_cycles||[]){
    const row=el('details','',parent);
    el('summary',displayStage(data,ref.stage)+' 引用 '+ref.key+' v'+ref.version,row);
    el('p',ref.path,row);
    el('p','原引用依据　'+ref.evidence,row);
    for(const item of ref.impact){
      el('p',item.key+' 变更 '+item.id+' 将移出复核范围的引用　'+list(item.removed),row);
      el('p','仍待复核　'+list(item.pending),row);
    }
    const why=el('input','',row);
    why.placeholder='填写解除理由';why.maxLength=3000;why.setAttribute('aria-label','解除引用的理由');
    const label=el('label','',row),consent=el('input','',label);
    consent.type='checkbox';el('span','已核对上述影响，确认解除这条引用',label);
    const save=el('button','解除循环引用',row);save.disabled=true;
    why.oninput=()=>{consent.checked=false;save.disabled=true;};
    consent.onchange=()=>{save.disabled=!consent.checked||!why.value.trim();};
    save.onclick=async()=>{
      if(save.disabled||!row.isConnected||!why.value.trim()||!consent.checked)return;
      save.disabled=why.disabled=consent.disabled=true;
      try{
        await invoke('resolve_cycle',project,'project',JSON.stringify({
          stage:ref.stage,key:ref.key,version:ref.version,revision:view.reference_revision,reason:why.value.trim()}));
        await refresh();
      }catch(e){error(e);why.disabled=consent.disabled=false;consent.checked=false;}
    };
  }
  for(const item of view.resolved_cycles||[]){
    const row=el('details','',parent);
    el('summary','已解除 '+displayStage(data,item.reference.stage)+' 对 '+item.reference.key+' v'+item.reference.version+' 的引用',row);
    el('p',item.path,row);
    el('p','原引用依据　'+item.reference.evidence,row);
    el('p','解除理由　'+item.reason,row);
    for(const change of item.impact)el('p',change.id+' 当时移出复核范围　'+list(change.removed),row);
  }
}
function render() {
  const center=$('#content');center.replaceChildren();
  const project=selectedProject, stage=selectedStage, data=folders.get(project)?.data;
  for(const id of ['tasks','changes','records','proof'])document.getElementById(id).replaceChildren();
  $('#progress').textContent=data?`${data.stages.filter(s=>s.status==='passed').length} / ${data.stages.length} 通过`:'';
  switchPanel(activeTab);
  if(!data){
    el('h1',project||'项目工作区',center).id='title';
    if(project)el('p','正在读取项目…',center);
    else{
      const intro=el('section','',center);intro.className='workspace-start';
      el('p',folders.size?'从左侧选择项目，也可以继续学习。':'在左侧新建第一个项目，也可以先动手做个实验。',intro);
      hardwareStudy.welcome(intro);
    }
    return;
  }
  const s=stage?data.stages.find(item=>item.id===stage):null;
  if(stage&&!s){select(project);return;}
  stageHead(center,project,stage,data,s);
  const bar=el('div','',center);bar.className='chat-toolbar';
  el('strong',stage?'工序代理':'项目主代理',bar);
  el('button','搜索对话',bar).onclick=()=>searchHistory(project,stage||'project');
  menu(bar,'技能与插件',[['能力管理',()=>openLibrary(project,stage,'skills')]]);
  const toggle=el('button','代理',bar);toggle.title='代理模型、职责、记忆与会话分段';toggle.setAttribute('aria-expanded','false');
  toggle.className='agent-toggle';
  const box=el('section','',center);box.className='chat-options';box.hidden=true;
  toggle.onclick=()=>{
    box.hidden=!box.hidden;toggle.setAttribute('aria-expanded',String(!box.hidden));
    box.style.top=(bar.offsetTop+bar.offsetHeight+4)+'px';
  };
  renderAssistant(center,project,stage||'project',box);
  {
    engineeringDecisions($('#tasks'),project);
    engineeringProgress($('#tasks'),project,stage);
    const tasks=el('details','',$('#tasks'));
    tasks.className='auto';
    el('summary','后台任务',tasks);
    const jobs=el('div','',tasks);
    let timer;
    async function updateJobs(){
      clearTimeout(timer);
      if(!tasks.isConnected || !tasks.open)return;
      const rows=(await invoke('jobs',project)).filter(job=>!stage||job.target===stage);
      if(!tasks.isConnected || !tasks.open)return;
      const expanded=new Set([...jobs.querySelectorAll('details[open]')].map(row=>row.dataset.id));
      jobs.replaceChildren();
      const states={queued:'排队中',running:'运行中',failed:'分析失败',done:'分析结束 · 非工序通过',interrupted:'已中断',
        cancelled:'已取消',approval_required:'等待审批',ready_to_resume:'已批准 · 待续跑',rejected:'审批已拒绝',expired:'审批已失效'};
      if(!rows.length)el('p','暂无后台任务',jobs);
      for(const job of rows){
        const item=el('details','',jobs);
        item.dataset.id=job.id;
        item.open=expanded.has(job.id);
        const result=job.result?chatRecord(job.result):null;
        const legacy=job.state==='failed'&&result?.reason==='approval_required';
        const waiting=legacy||['approval_required','ready_to_resume'].includes(job.state);
        badge(el('summary',displayStage(data,job.target),item),legacy?'等待审批':states[job.state]||job.state,
              waiting?'approval_required':job.state,'后台任务');
        el('small',`${job.provider} · ${job.id.slice(0,8)}`,item);
        el('p',job.task,item);
        if(result&&job.state!=='ready_to_resume')el('pre',result.answer,item);
        if(waiting){
          el('button','核对审批与续跑',item).onclick=()=>securityCenter('审批');
          el('small','在审批页继续原分析，不要重复派工。若无有效断点，请先取消并核对回执。',item);
        }
        if(['done','rejected','expired'].includes(job.state))continue;
        const cancel=waiting||['queued','running'].includes(job.state);
        const btn=el('button',cancel?'取消任务':'重试',item);
        btn.onclick=async()=>{
          btn.disabled=true;
          try{await invoke(cancel?'cancel_job':'retry_job',project,'',job.id);await updateJobs();}
          catch(e){error(e);btn.disabled=false;}
        };
      }
      if(rows.some(j=>['queued','running','approval_required','ready_to_resume'].includes(j.state)))
        timer=setTimeout(()=>updateJobs().catch(error),2500);
    }
    tasks.ontoggle=()=>updateJobs().catch(error);
    const changes=el('details','',$('#changes'));changes.className='auto';
    el('summary','共享需求与变更',changes);
    const body=el('div','',changes);
    async function showChanges(){
      const view=await invoke('shared_status',project,stage||'project');body.replaceChildren();
      if(!stage)renderReferenceCycles(body,project,data,view,showChanges);
      for(const record of view.records)el('p',`${record.key}@${record.version} · ${displayStage(data,record.owner)}　${record.value}`,body);
      for(const change of view.changes){
        el('p',`${displayStage(data,change.origin)} 提议修改 ${change.key}@${change.base} → ${change.value}。${change.reason}　证据：${change.evidence}`,body);
        el('small',`${change.status} · 待复核 ${change.pending.map(([s,k])=>displayStage(data,s)+'/'+k).join('、')||'无'} · 返回 ${displayStage(data,change.origin)}`,body);
        if(!stage && change.status==='proposed'){
          const why=el('input','',body);why.placeholder='决定理由';
          for(const [label,accept] of [['采纳','true'],['驳回','false']]){
            const button=el('button',label,body);
            button.onclick=async()=>{
              button.disabled=true;
              try{
                const result=await invoke('decide_change',project,'project',JSON.stringify({id:change.id,accept:accept==='true',reason:why.value}));
                await Promise.all([showChanges(),refreshDeliverables(project,result)]);
              }catch(e){error(e);button.disabled=false;}
            };
          }
        }
      }
      if(!view.records.length)el('p','暂无共享记录',body);
      if(view.changes.length && view.untracked_stages.length)el('p','尚无依赖登记，影响待判定：'+view.untracked_stages.map(s=>displayStage(data,s)).join('、'),body);
    }
    changes.ontoggle=()=>{if(changes.open)showChanges().catch(error);};
    const records=el('details','',$('#records'));records.className='auto';
    el('summary','运行记录',records);
    const recordTools=el('div','',records);recordTools.className='record-tools';
    el('button','完整时间线',recordTools).onclick=()=>openOperations('timeline');
    el('button','审批与安全',recordTools).onclick=()=>securityCenter();
    const recordRows=el('div','',records);
    records.ontoggle=async()=>{
      if(!records.open)return;
      recordRows.textContent='读取中…';
      try{
        const {events}=await invoke('timeline',project,stage||'project');
        if(!records.isConnected)return;
        recordRows.replaceChildren();
        if(!events.length)el('p','暂无执行记录',recordRows);
        for(const event of events.slice(0,15)){
          const d=event.detail,row=el('article','',recordRows);
          el('small',`${event.time} UTC · ${displayStage(data,event.stage)}`,row);
          const line=el('p',timelineAuditLabel(event)||toolNames[d.name]||d.name||d.model||event.kind,row);
          if(d.status)badge(line,d.status,d.status);
        }
      }catch(e){recordRows.textContent=String(e);}
    };
    const proof=$('#proof');
    const files=el('details','',proof);files.className='proof-files';
    files.id='deliverables';showDeliverables(data,stage);
    for(const item of data.stages.filter(s=>stage?s.id===stage:s.evidence||s.requires)){
      const entry=el('details','',proof);
      badge(el('summary',`${item.number} ${item.name}`,entry),labels[item.status],item.status,item.evidence?'工序检查':'');
      entry.open=Boolean(stage);
      const needed=(item.requires||[]).filter(id=>id!==item.engineering?.document?.signoff);
      if(needed.length)el('p','前置 '+needed.map(id=>displayStage(data,id)).join('、'),entry);
      if(item.evidence){
        const ev=item.evidence;
        if(ev.error)el('p',ev.error,entry);
        if(Array.isArray(ev.violations)){
          el('strong',`违规 ${ev.violations.length} 项`,entry);
          for(const v of ev.violations.slice(0,3)){
            el('p',v.errorType,entry).className='violation';
            el('small',[v.obj1Type,v.obj2Type].filter(Boolean).join(' / '),entry);
            for(const ref of new Set([v.ref,v.obj1Ref,v.obj2Ref].filter(r=>typeof r==='string'&&r))){
              el('button','定位 '+ref,entry).onclick=()=>drawingTools.locate(ref);
            }
            if(Number.isFinite(v.minDistance)&&Number.isFinite(v.clearance))
              el('p',`实测 ${+v.minDistance.toFixed(4)} · 要求 ${+v.clearance.toFixed(4)}`,entry);
          }
        }
        const raw=el('details','',entry);el('summary','原始报告',raw);
        el('pre',JSON.stringify(ev,null,2),raw);
      }
      for(const file of Object.keys(item.artifacts||{})){
        const show=el('button',file,entry), preview=el('pre','',entry);
        show.onclick=async()=>{
          try{preview.textContent=await invoke('evidence',project,item.id,file);}
          catch(e){preview.textContent=String(e);}
        };
      }
      if(!item.evidence&&!item.requires)el('p','暂无检查结果',entry);
      if(!stage)el('button','进入工序',entry).onclick=()=>select(project,item.id);
    }
    if(proof.childElementCount===1)el('p','暂无检查证据',proof);
    switchPanel(activeTab);
  }
}
$('#create').onsubmit=async e=>{
  e.preventDefault();const input=e.target.querySelector('input'),name=input.value.trim();
  const submit=e.target.querySelector('button');
  if(submit.disabled)return;
  submit.disabled=true;
  try{
    const request={scheme:$('#create-scheme').value,assistance:$('#create-assistance').value,security:readCreateSecurity()};
    const reply=await invoke('create',name,'',JSON.stringify(request));
    addFolder(name).node.open=true;input.value='';$('#create-box').open=false;
    installCreateSecurity();
    if(reply.security_error||reply.assistance_error){
      const body=modal('请核对新项目设置');
      for(const issue of [reply.security_error,reply.assistance_error])if(issue)el('p',issue,body);
    }
  }catch(e){error(e);}finally{submit.disabled=false;}
};
async function showBuildInfo(){
  const label=$('#app-version');
  if(!window.__TAURI__){label.textContent='开发版';return;}
  try{
    const {version,exe,portable}=await window.__TAURI__.core.invoke('build_info');
    const [base,build]=version.split('+');
    label.replaceChildren();
    el('span',portable?`v${base}`:`开发版 v${base}`,label);
    if(build)el('b',`+${build}`,label);
    label.title=[`Reda ${label.textContent}`,exe].filter(Boolean).join('\n');
  }catch{label.textContent='版本未知';}
}
window.addEventListener('DOMContentLoaded',showBuildInfo);
async function start(){
  installCreateSecurity();
  const [scheme,projects]=await Promise.all([invoke('model_scheme'),invoke('list')]);
  syncScheme(scheme);
  $('#create-box').open=!projects.length;
  await window.__TAURI__.core.invoke('engine_ping');
  projects.forEach(addFolder);
  workbench.start(projects);
}


function closeMenus(except){
  for(const wrap of document.querySelectorAll('.toolbar-menu')){
    if(wrap===except)continue;
    const list=wrap.querySelector('.toolbar-menu-list'),button=wrap.querySelector('button');
    if(list&&!list.hidden){list.hidden=true;button.setAttribute('aria-expanded','false');}
  }
}
document.addEventListener('click',event=>closeMenus(event.target.closest?.('.toolbar-menu')));
// Menus: Esc closes and returns focus, arrows move between items.
document.addEventListener('keydown',event=>{
  const wrap=event.target.closest?.('.toolbar-menu');
  if(!wrap)return;
  const list=wrap.querySelector('.toolbar-menu-list');
  if(event.key==='Escape'&&!list.hidden){event.preventDefault();event.stopPropagation();closeMenus();wrap.querySelector('button').focus();return;}
  if(!['ArrowDown','ArrowUp'].includes(event.key))return;
  event.preventDefault();
  if(list.hidden)wrap.querySelector('button').click();
  const items=[...list.querySelectorAll('button')],at=items.indexOf(document.activeElement);
  items[(at+(event.key==='ArrowDown'?1:items.length-1))%items.length]?.focus();
});
document.addEventListener('keydown',event=>{
  if(event.ctrlKey && event.shiftKey && !event.altKey && !event.metaKey && event.code==='KeyM' && !event.repeat && !event.isComposing && !document.querySelector('dialog:modal')) {
    const button=document.getElementById('follow-project-model');
    if(button && !button.disabled){event.preventDefault();button.click();}
  }
});
window.addEventListener('DOMContentLoaded',()=>invoke('providers').then(value=>{config=value;return start();}).catch(error));
