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
function invoke(action,project='',stage='',artifact='') {
  return window.__TAURI__.core.invoke('dashboard',{action,project,stage,artifact});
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
  if(here && here!=='.')el('button','↑ 上一级',list).onclick=()=>browse(here.split('/').slice(0,-1).join('/')).catch(error);
  for(const item of view.items||[]){
    const child=[here==='.'?'':here,item.name].filter(Boolean).join('/');
    el('button',(item.dir?'📁 ':'')+item.name,list).onclick=()=>browse(child).catch(error);
  }
  if(view.text!==undefined)el('pre',view.text+(view.truncated?'\n…':''),list);
  else if(!view.items.length)el('p','空文件夹',list);
}
$('#jump').disabled=true;
$('#jump').onclick=()=>browse('','stage_dir').catch(error);
function error(e) { $('#message').textContent = String(e); }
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
  const [data,templates]=await Promise.all([invoke('view',project),invoke('stage_templates',project)]);
  if(folder.generation!==generation)return;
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
  const folder={node,children:el('div','',node),generation:0,data:null};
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
  const body=modal('决策台账');
  if(!data.decisions.length)el('p','暂无记录',body);
  for(const d of data.decisions){
    const row=el('article','',body);
    el('span',`${displayStage(data,d.stage)} · ${d.kind} · ${d.owner}\n${d.reason}`,row);
  }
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
  if(s.id==='P4' && !s.custom && s.status!=='skipped'){
    const draw=el('button','原生绘图',meta);draw.className='link';
    draw.disabled=!s.can_draw;
    draw.title=s.can_draw?'用可见嘉立创画布绘制新副本，保留现有工程':'请先由架构工序提供独立引脚意图、功率工序提供真实器件设计';
    if(!s.can_draw)el('span','等待真实器件设计和独立引脚意图',meta);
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
        if(result.status!=='pass')throw Error(result.attempts?.at(-1)?.reason||'原生绘制未通过');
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
      el('small','仅复核，不改变审批或放行状态 · '+view.revision.slice(0,10),body);
      const summary=el('p','',body);
      for(const [label,value] of [['试制审查',view.trial_review],['首件记录',view.sample],['生产审查',view.production]]){
        badge(summary,text[value],value,label);
      }
      for(const warning of view.review_warnings)el('p',warning,body);
      if(view.next_check)el('p','下一项检查 · '+view.next_check,body);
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
      const states={queued:'排队中',running:'运行中',failed:'失败',done:'已完成',interrupted:'已中断',cancelled:'已取消'};
      if(!rows.length)el('p','暂无后台任务',jobs);
      for(const job of rows){
        const item=el('details','',jobs);
        item.dataset.id=job.id;
        item.open=expanded.has(job.id);
        badge(el('summary',displayStage(data,job.target),item),states[job.state]||job.state,job.state,'后台任务');
        el('small',`${job.provider} · ${job.id.slice(0,8)}`,item);
        el('p',job.task,item);
        if(job.result)el('pre',JSON.parse(job.result).answer,item);
        if(job.state==='done')continue;
        const cancel=['queued','running'].includes(job.state);
        const btn=el('button',cancel?'取消任务':'重试',item);
        btn.onclick=async()=>{
          btn.disabled=true;
          try{await invoke(cancel?'cancel_job':'retry_job',project,'',job.id);await updateJobs();}
          catch(e){error(e);btn.disabled=false;}
        };
      }
      if(rows.some(j=>!j.result))timer=setTimeout(()=>updateJobs().catch(error),2500);
    }
    tasks.ontoggle=()=>updateJobs().catch(error);
    const changes=el('details','',$('#changes'));changes.className='auto';
    el('summary','共享需求与变更',changes);
    const body=el('div','',changes);
    async function showChanges(){
      const view=await invoke('shared_status',project,stage||'project');body.replaceChildren();
      for(const record of view.records)el('p',`${record.key}@${record.version} · ${displayStage(data,record.owner)}　${record.value}`,body);
      for(const change of view.changes){
        el('p',`${displayStage(data,change.origin)} 提议修改 ${change.key}@${change.base} → ${change.value}。${change.reason}　证据：${change.evidence}`,body);
        el('small',`${change.status} · 待复核 ${change.pending.map(([s,k])=>displayStage(data,s)+'/'+k).join('、')||'无'} · 返回 ${displayStage(data,change.origin)}`,body);
        if(!stage && change.status==='proposed'){
          const why=el('input','',body);why.placeholder='决定理由';
          for(const [label,accept] of [['采纳','true'],['驳回','false']]){
            const button=el('button',label,body);button.onclick=async()=>{try{await invoke('decide_change',project,'project',JSON.stringify({id:change.id,accept:accept==='true',reason:why.value}));await showChanges();}catch(e){error(e);}};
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
          const line=el('p',toolNames[d.name]||d.name||d.model||event.kind,row);
          if(d.status)badge(line,d.status,d.status);
        }
      }catch(e){recordRows.textContent=String(e);}
    };
    const proof=$('#proof');
    const files=el('details','',proof);files.className='proof-files';
    el('summary',`工程文件 · ${data.files.length}`,files);
    el('p',data.files.join('\n')||'暂无工程文件',files);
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
  try{await invoke('create',name,'',$('#create-scheme').value);addFolder(name).node.open=true;input.value='';$('#create-box').open=false;}catch(e){error(e);}
};
async function start(){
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
