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
const names = ['需求规格','参考与对标','架构选型','电源树','原理图','器件封装','布局','布线','电气检查','可制造性','制造包','首件验证','复盘'];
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
let browseRequest=0;
async function browse(path, action='files') {
  const project=selectedProject, seq=++browseRequest, list=$('#listing');
  list.replaceChildren();
  if(!project)return;
  const view=await invoke(action,project,selectedStage,path);
  if(seq!==browseRequest||project!==selectedProject)return;
  const here=view.path??path;
  const owner=folders.get(project)?.data?.stages.find(s=>here===`stages/${s.id}` || here.startsWith(`stages/${s.id}/`));
  if(owner)el('strong',`${owner.number} ${owner.name}`,list);
  el('small',project+'/'+(here==='.'?'':here),list);
  if(action==='stage_dir'||here==='.'||here===''){
    const rows=folders.get(project)?.data?.deliverables||[];
    for(const item of rows.filter(d=>!owner||d.stage===owner.id)){
      fileShortcut(list,item);
    }
  }
  if(here && here!=='.')el('button','↑ 上一级',list).onclick=()=>browse(here.split('/').slice(0,-1).join('/')).catch(error);
  for(const item of view.items||[]){
    const child=[here==='.'?'':here,item.name].filter(Boolean).join('/');
    el('button',(item.dir?'📁 ':'')+item.name,list).onclick=()=>browse(child).catch(error);
  }
  if(view.text!==undefined)el('pre',view.text+(view.truncated?'\n…':''),list);
  else if(!view.items.length)el('p',owner?'暂无其他工序文件':'暂无文件',list);
}
function fileShortcut(parent,item){
  const tag=item.verification==='current'?(item.signed?'已签认':'已核验'):({draft:'草稿 · 未签核',modified:'手工修改 · 待复核',manual:'已有文件'})[item.status]||'待核对';
  const versions=Object.entries(item.versions||{}).map(([key,n])=>key+' v'+n);
  const verification=({current:' · 同版检查通过',stale:' · 检查已过期',unverified:' · 未核验'})[item.verification]||'';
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
    button.title=s.name+' · '+labels[s.status];
    button.setAttribute('aria-label',`${s.number} ${button.title}`);
  }
  $('#progress').textContent=`${view.stages.filter(s=>s.status==='passed').length} / ${view.stages.length} 通过`;
  // A just-prepared design may now be drawable. Do not remount the composer
  // or replace the controls of a check/drawing that is still in progress.
  const head=$('.stage-head'),stage=view.stages.find(s=>s.id===selectedStage);
  if(head&&(!selectedStage||stage)&&!head.querySelector('.stage-run:disabled')){
    const replacement=document.createDocumentFragment();
    stageHead(replacement,project,selectedStage,folder.data,stage);
    head.replaceWith(replacement);
  }
}
function showDeliverables(data,stage){
  const panel=$('#deliverables');
  if(!panel)return;
  const items=(data.deliverables||[]).filter(d=>!stage||d.stage===stage);
  panel.replaceChildren();
  el('summary',`交付文件 · ${items.length} / 原生工程 · ${data.files.length}`,panel);
  for(const item of items)fileShortcut(panel,item);
  if(data.files.length)el('p',data.files.join('\n'),panel);
  if(!items.length&&!data.files.length)el('p','暂无交付文件。对话和待审提案不会被当作正式成果。',panel);
}
$('#jump').disabled=true;
$('#jump').onclick=()=>browse('','stage_dir').catch(error);
function error(e) { $('#message').textContent = String(e); }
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
  render();
}
async function load(project) {
  const folder=folders.get(project), generation=++folder.generation;
  const ticket=++folder.fileGeneration;
  const [data,templates]=await Promise.all([invoke('view',project),invoke('stage_templates',project)]);
  if(folder.generation!==generation||folder!==folders.get(project))return;
  if(folder.fileRevision>ticket){
    data.files=folder.data.files;
    data.deliverables=folder.data.deliverables;
    data.stages=folder.data.stages;
    data.stage_revision=folder.data.stage_revision;
  }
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
    const dot=el('i','',button);dot.className=s.status;
    button.title=(s.name)+' · '+labels[s.status];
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
  if(project===selectedProject)render();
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
function switchPanel(page){
  activeTab=page;
  for(const button of document.querySelectorAll('#tabs button')){
    const current=button.dataset.page===page;
    button.setAttribute('aria-pressed',String(current&&!document.body.classList.contains('docked')));
    const pane=document.getElementById(button.dataset.page);
    pane.hidden=!current;
    for(const detail of pane.querySelectorAll('details.auto'))detail.open=current;
  }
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
  const box=modal('人工评审 · '+project);
  const current=()=>box.isConnected&&manager.open&&selectedProject===project;
  const message=el('p','正在核对工序、版本与依赖…',box);
  message.setAttribute('role','status');
  try{
    const view=await invoke('review_preview',project,stage);
    if(!current())return;
    message.textContent=view.number+' · '+view.file+' · 本次只签认下面的文档，不批准制板。';
    el('small','SHA-256 · '+view.artifact_sha256,box);
    const content=el('pre',view.content,box);
    content.style.cssText='white-space:pre-wrap;overflow-wrap:anywhere;max-height:45vh;overflow:auto';
    content.tabIndex=0;
    if(view.previous)el('p','已有签认将单独留档，本次只对当前版本有效。',box);
    const reviewer=el('input','',box);
    reviewer.placeholder='评审人姓名';reviewer.maxLength=80;reviewer.autocomplete='off';
    reviewer.setAttribute('aria-label','评审人姓名');
    const row=el('label','',el('p','',box));
    const consent=el('input','',row);
    consent.type='checkbox';consent.autocomplete='off';consent.checked=false;
    el('span','我已独立核对全文及依据，同意签认此版本并运行工序检查',row);
    const submit=el('button','签认并检查',box);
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
        result.textContent=state.status==='passed'?'本工序检查通过。后续工序仍需分别验收。':
          '签认已记录，工序未通过：'+(state.evidence?.error||state.requires?.join('、')||'请查看检查报告');
      }catch(e){result.textContent=String(e)+' 请重新打开核对当前状态，勿重复提交。';}
      if(folders.has(project))await load(project).catch(error);
    };
  }catch(e){if(current())message.textContent=String(e);}
}
function stageHead(center,project,stage,data,s){
  const head=el('section','',center);head.className='stage-head';
  const row=el('div','',head);row.className='stage-row';
  if(!s){
    const passed=data.stages.filter(item=>item.status==='passed').length;
    const meter=el('meter','',row);meter.max=data.stages.length;meter.value=passed;
    meter.setAttribute('aria-label','工序进度');
    el('span',`${passed} / ${data.stages.length} 道工序通过`,row).className='stage-progress';
    const tools=el('div','',row);tools.className='stage-nav';
    el('button','决策台账',tools).onclick=()=>showDecisions(data);
    el('button','检查报告',tools).onclick=showProof;
    menu(row,'⋯',[['删除项目',()=>confirmArchive(project,'',project),true]],'更多项目操作');
    return;
  }
  badge(row,labels[s.status],s.status,'工序检查');
  const index=data.stages.indexOf(s);
  const previous=data.stages.slice(0,index).reverse().find(item=>item.status!=='skipped');
  const next=data.stages.slice(index+1).find(item=>item.status!=='skipped');
  const nav=el('div','',row);nav.className='stage-nav';
  for(const [label,target,back] of [['上一工序',previous,true],['下一工序',next,false]]){
    const text=target?(back?`‹ ${target.number} ${target.name}`:`${target.number} ${target.name} ›`):(back?'‹ 无':'无 ›');
    const button=el('button',text,nav);
    button.title=target?`${label} · ${displayStage(data,target.id)}`:label;
    button.setAttribute('aria-label',button.title);
    button.disabled=!target;
    if(target)button.onclick=()=>select(project,target.id);
  }
  const run=el('button','运行 '+s.number,row);run.className='primary stage-run';run.disabled=s.status==='skipped';
  run.onclick=async()=>{run.disabled=true;try{await invoke('run',project,stage);if(selectedProject===project&&selectedStage===stage)switchPanel('proof');await load(project);}catch(e){error(e);run.disabled=false;}};
  menu(row,'⋯',[['编辑工序',()=>editStage(project,stage)],
    [s.custom?'删除工序':'停用内置工序',()=>confirmArchive(project,stage,displayStage(data,stage),!s.custom),true]],'更多工序操作');
  const meta=el('p','',head);meta.className='stage-meta';
  const check=s.engineering;
  if(check){
    const proof={PASS:'同版通过',FAIL:'检查失败',BLOCKED:'受阻',UNVERIFIED:'未核验'}[check.verification];
    const approval={approved:'已签认',pending:'待签认'}[check.approval];
    el('span',[proof,approval].filter(Boolean).join(' · '),meta);
    if(check.reasons.length&&s.id!=='P4'&&s.status!=='skipped'){
      const detail=el('details','',head);
      el('summary',check.reasons[0],detail);
      for(const reason of check.reasons.slice(1))el('p',reason,detail);
      if(check.blocked_by)el('button','查看上游工序',detail).onclick=()=>select(project,check.blocked_by);
    }
  }
  if(['P0','P1','P2','P3'].includes(s.id)&&!['skipped','passed'].includes(s.status)){
    const review=el('button','人工评审',meta);review.className='link';
    review.onclick=()=>reviewDocument(project,s.id);
  }
  if(s.id==='P4' && !s.custom && s.status!=='skipped'){
    const preview=el('button','分级图纸与缺项',meta);preview.className='link';
    preview.onclick=()=>schematicPreview(project,stage);
    const draw=el('button','原生绘图',meta);draw.className='link';
    draw.disabled=!s.can_draw;
    const gaps=s.drawing.missing;
    draw.title=s.can_draw?'用可见嘉立创画布绘制新副本，保留现有工程':gaps.join('\n');
    if(!s.can_draw){
      const details=el('details','',head);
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
      draw.disabled=run.disabled=true;
      try{
        openProjectView();
        const job=invoke('draw_native',project,stage,JSON.stringify({mode:'canvas',previous:s.current_revision||''}));
        const follow=setTimeout(()=>{
          if(project===selectedProject&&stage===selectedStage&&$('#drawing').open&&$('#dv-progress').getAttribute('aria-pressed')==='false')
            $('#dv-progress').click();
        },1800);
        const result=await job.finally(()=>clearTimeout(follow));
        if(result.status!=='pass')throw Error(result.reason||result.missing?.join('；')||result.attempts?.at(-1)?.reason||'原生绘制未通过');
        const check=await invoke('run',project,stage);
        if(check.status!=='passed')throw Error(check.evidence?.error||'请核对验收证据');
        await load(project);
      }catch(e){error(e);}
      finally{draw.disabled=run.disabled=false;}
    };
  }
  if(s.scope==='logical_draft')el('span','逻辑草案 · 仅供器件预审',meta);
  if(s.scope==='engineering_schematic')el('span','真实器件与焊盘核对 · 未授权制造',meta);
  if(s.requires)el('span','前置 '+s.requires.map(k=>displayStage(data,k)).join('、'),meta);
  el('span','检查输入 '+(s.rule.files.join('、')||'无'),meta);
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
      if(view.next_action?.action==='human_review'){
        const owner=view.stages.find(s=>s.number===view.next_action.stage);
        if(owner)el('button',owner.number+' 人工评审 · '+view.next_action.file,body)
          .onclick=()=>reviewDocument(project,owner.key);
      }
      for(const item of view.stages){
        if(stage && item.key!==stage)continue;
        const row=el('details','',body);
        row.open=!!stage || item.number===view.next_check;
        const title=el('summary',item.number+' '+item.name+' ',row);
        badge(title,text[item.verification],item.verification,'工序复核');
        const approval=item.approval==='pending'?'待签认':text[item.approval];
        el('p',[text[item.execution],approval,text[item.evidence]].join(' · '),row);
        if(item.revision)el('small',item.scope+' · '+item.revision.slice(0,10),row);
        const upstream=view.stages.find(s=>s.key===item.blocked_by);
        if(upstream)el('p','前置未通过 · '+upstream.number+' '+upstream.name,row);
        if(item.explore)el('p','可在副本上预研，仍需单独授权',row);
        for(const [label,values] of [['缺失',item.missing],['变化',item.changed],['依赖',item.requires]]){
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
  const form=el('form','',box),field=el('input','',form);
  field.maxLength=100;field.required=true;field.placeholder='输入关键词，包含历次归档';
  field.setAttribute('aria-label','对话关键词');
  el('button','搜索',form);
  const results=el('div','',box),more=el('button','更早的匹配',box);
  more.hidden=true;
  let request=0;
  async function find(query,before){
    const ticket=++request;
    more.hidden=true;
    if(!before)results.replaceChildren();
    try{
      const page=await invoke('archive',project,stage,JSON.stringify({query,before}));
      if(ticket!==request||!box.isConnected||project!==selectedProject)return;
      for(const turn of page.turns){
        el('h3','第 '+turn.segment+' 段 · #'+turn.id,results);
        showChatTurn(results,turn);
      }
      if(!page.turns.length)el('p','没有匹配的对话。',results);
      more.hidden=!page.before;
      more.onclick=()=>find(query,page.before);
    }catch(e){if(ticket===request&&box.isConnected)reportError(e);}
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
  $('#crumb').textContent=project?'工作区 / '+project:'工作区';
  $('#title').textContent=stage?displayStage(data,stage):project||'项目工作区';
  for(const id of ['tasks','changes','records','proof'])document.getElementById(id).replaceChildren();
  $('#progress').textContent=data?`${data.stages.filter(s=>s.status==='passed').length} / ${data.stages.length} 通过`:'';
  switchPanel(activeTab);
  if(!data){el('p',project?'正在读取项目…':'暂无项目',center);return;}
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
      if(item.requires)el('p','前置：'+item.requires.map(id=>displayStage(data,id)).join('、'),entry);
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
    const request={scheme:$('#create-scheme').value,security:readCreateSecurity()};
    const reply=await invoke('create',name,'',JSON.stringify(request));
    addFolder(name).node.open=true;input.value='';$('#create-box').open=false;
    installCreateSecurity();
    if(reply.security_error){
      const body=modal('请核对新项目安全设置');el('p',reply.security_error,body);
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
