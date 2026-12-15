const $ = s => document.querySelector(s);
const wallpaper = $('#wallpaper');
function setWallpaper(value) {
  wallpaper.value = value === 'pixel' ? 'pixel' : 'glass';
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
const folders = new Map();
const drafts = new Map();
let selectedProject = '', selectedStage = '';
function el(tag,text,parent) {
  const node = document.createElement(tag);
  node.textContent = text;
  parent.append(node);
  return node;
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
  const data=await invoke('view',project);
  if(folder.generation!==generation)return;
  folder.data=data;
  folder.children.replaceChildren();
  const lead=el('button','P0　项目主代理',folder.children);
  lead.className='lead-row'; lead.dataset.stage=''; lead.onclick=()=>select(project);
  lead.setAttribute('aria-current',String(project===selectedProject&&!selectedStage));
  for(const [i,s] of data.stages.entries()) {
    const button=el('button','',folder.children);
    button.dataset.stage=s.id;button.className=s.custom?'custom-row':'builtin-row';
    el('small',s.number,button);el('span',s.name,button);
    if(s.custom)el('em','自定义',button);
    const dot=el('i','',button);dot.className=s.status;
    button.title=(s.name)+' · '+labels[s.status];
    button.setAttribute('aria-label',`${s.number} ${button.title}`);
    button.setAttribute('aria-current',String(project===selectedProject&&s.id===selectedStage));
    button.onclick=()=>select(project,s.id);
  }
  const add=el('details','',folder.children);el('summary','＋ 新建工序',add);
  const form=el('form','',add), input=el('input','',form);
  input.placeholder='工序名称';input.required=true;input.maxLength=80;input.setAttribute('aria-label','工序名称');
  form.className='stage-add';
  const anchor=el('select','',form);anchor.setAttribute('aria-label','参考工序');
  for(const s of data.stages)el('option',`${s.number} ${s.name}`,anchor).value=s.id;
  anchor.value=(selectedProject===project && selectedStage) || data.stages.at(-1).id;
  const side=el('select','',form);side.setAttribute('aria-label','插入位置');
  el('option','在该工序后面',side).value='after';el('option','在该工序前面',side).value='before';
  const submit=el('button','添加',form);
  form.onsubmit=async e=>{
    e.preventDefault();submit.disabled=true;
    try {const card=await invoke('add_stage',project,JSON.stringify({anchor:anchor.value,side:side.value}),input.value);await load(project);select(project,card.id);}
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
    const detail=pane.querySelector(':scope > details.auto');
    if(detail)detail.open=current;
  }
  $('#panel-body').scrollTop=0;
}
for(const button of document.querySelectorAll('#tabs button')) button.onclick=()=>switchPanel(button.dataset.page);
function render() {
  const center=$('#content');center.replaceChildren();
  const project=selectedProject, stage=selectedStage, data=folders.get(project)?.data;
  $('#crumb').textContent=project?'工作区 / '+project:'工作区';
  $('#title').textContent=stage?displayStage(data,stage):project||'项目工作区';
  for(const id of ['tasks','changes','proof'])document.getElementById(id).replaceChildren();
  $('#progress').textContent=data?`${data.stages.filter(s=>s.status==='passed').length} / ${data.stages.length} 通过`:'';
  switchPanel(activeTab);
  if(!data){el('p',project?'正在读取项目…':'暂无项目',center);return;}
  const bar=el('div','',center);bar.className='chat-toolbar';
  el('strong',stage?'工序代理':'项目主代理',bar);
  el('button','技能库',bar).onclick=()=>openLibrary(project,stage,'skills');
  el('button','插件库',bar).onclick=()=>openLibrary(project,stage,'plugins');
  const toggle=el('button','选项',bar);toggle.setAttribute('aria-expanded','false');
  const box=el('section','',center);box.className='chat-options';box.hidden=true;
  toggle.onclick=()=>{box.hidden=!box.hidden;toggle.setAttribute('aria-expanded',String(!box.hidden));};
  renderAssistant(center,project,stage||'project',box);
  if(!stage || data.stages.find(s=>s.id===stage)?.custom){
    const remove=el('button',stage?'删除工序':'删除项目',box);
    remove.className='danger';
    remove.onclick=()=>confirmArchive(project,stage,stage?displayStage(data,stage):project);
  }
  {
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
        el('summary',`${displayStage(data,job.target)} · ${states[job.state]}`,item);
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
    el('p',`${data.stages.filter(s=>s.status==='passed').length} / ${data.stages.length} 道工序通过`,box);
    el('h2','工程文件',box);el('p',data.files.join('\n')||'暂无工程文件',box);
    const proof=$('#proof');
    for(const item of data.stages.filter(s=>stage?s.id===stage:s.evidence||s.requires)){
      const entry=el('details','',proof);
      el('summary',`${item.number} ${item.name} · ${labels[item.status]}`,entry);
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
    if(!proof.childElementCount)el('p','暂无检查证据',proof);
    switchPanel(activeTab);
  }
  if(!stage){
    el('h2','决策台账',box);
    if(!data.decisions.length)el('p','暂无记录',box);
    for(const d of data.decisions)el('p',`${displayStage(data,d.stage)} · ${d.kind} · ${d.owner}　${d.reason}`,box);
    const report=el('details','',box);el('summary','项目检查报告',report);
    for(const s of data.stages.filter(s=>s.evidence||s.requires)){
      const button=el('button',`${s.number}　${labels[s.status]}`,report);button.onclick=()=>select(project,s.id);
    }
    return;
  }
  const index=data.stages.findIndex(item=>item.id===stage);
  const s=data.stages[index];
  if(!s){select(project);return;}
  const sequence=el('div','',box);
  const previous=data.stages.slice(0,index).reverse().find(item=>item.status!=='skipped');
  const next=data.stages.slice(index+1).find(item=>item.status!=='skipped');
  for(const [label,target] of [['上一工序',previous],['下一工序',next]]) {
    const button=el('button',target?`${label} · ${displayStage(data,target.id)}`:label,sequence);
    button.disabled=!target;
    if(target)button.onclick=()=>select(project,target.id);
  }
  el('p','当前状态　'+labels[s.status],box);
  if(s.requires)el('p','等待前置工序　'+s.requires.map(k=>displayStage(data,k)).join('、'),box);
  el('h2','检查输入',box);el('p',s.rule.files.join('、'),box);
  const run=el('button','运行 '+s.number,box);run.className='primary';run.disabled=s.status==='skipped';
  run.onclick=async()=>{run.disabled=true;try{await invoke('run',project,stage);if(selectedProject===project&&selectedStage===stage)switchPanel('proof');await load(project);}catch(e){error(e);run.disabled=false;}};
  if(s.evidence){el('h2','检查结果',box);el('pre',JSON.stringify(s.evidence,null,2),box);}
  for(const file of Object.keys(s.artifacts||{})){
    const button=el('button','查看 '+file,box),preview=el('pre','',box);
    button.onclick=async()=>{try{preview.textContent=await invoke('evidence',project,stage,file);}catch(e){error(e);}};
  }
}
$('#create').onsubmit=async e=>{
  e.preventDefault();const input=e.target.querySelector('input'),name=input.value.trim();
  try{await invoke('create',name,'',$('#create-scheme').value);addFolder(name).node.open=true;input.value='';}catch(e){error(e);}
};
async function start(){
  const [scheme,projects]=await Promise.all([invoke('model_scheme'),invoke('list')]);
  syncScheme(scheme);
  await window.__TAURI__.core.invoke('engine_ping');
  projects.forEach(addFolder);
  workbench.start(projects);
}
let config;
const pendingThreads = new Map();
const providerForm = $('#model-form');
let editingProfile = '';
function editProvider(name = '') {
  editingProfile = name;
  const profile = config.profiles[name] || {};
  $('#provider-list').hidden = true;
  providerForm.hidden = false;
  $('#model-title').textContent = name ? '编辑模型配置' : '添加模型配置';
  $('#model-error').textContent = '';
  const field = providerForm.elements.namedItem('name');
  field.value = name;
  field.readOnly = Boolean(name);
  if(!providerForm.elements.namedItem('data_scope')){
    const api=el('select','',el('label','接口协议',providerForm));api.name='protocol';
    for(const [value,label] of Object.entries({chat:'Chat Completions',responses:'OpenAI Responses',messages:'Anthropic Messages'}))el('option',label,api).value=value;
    const backup=el('select','',el('label','备用配置',providerForm));backup.name='fallback';
    const label=document.createElement('label');label.textContent='允许发送的数据';
    const scope=el('select','',label);scope.name='data_scope';
    for(const [k,v] of Object.entries({question:'仅当前问题',stage:'问题与工序上下文',full:'问题、工序上下文、历史与记忆'})){
      el('option',v,scope).value=k;
    }
    providerForm.insertBefore(label,providerForm.querySelector('small'));
    const limits=el('details','',providerForm);
    el('summary','工具调用与执行预算',limits);
    const protocol=el('select','',el('label','工具协议',limits));
    protocol.name='tool_mode';
    el('option','文本 JSON',protocol).value='text';
    const native=el('option','原生 Function Calling',protocol);native.value='native';
    const batch=el('select','',el('label','原生工具调用方式',limits));
    batch.name='batch_reads';
    el('option','每次一个（兼容模式）',batch).value='false';
    el('option','批量只读（每次最多 4 个）',batch).value='true';
    el('small','独立文件读取最多两项并发，按请求顺序返回并逐项计入预算。共用工程索引的查询按顺序执行。写入、检查和派工须单独调用。',limits);
    const stream=el('select','',el('label','响应方式',providerForm));stream.name='stream';
    el('option','流式优先（SSE）',stream).value='true';
    el('option','非流式（JSON）',stream).value='false';
    const base=providerForm.elements.namedItem('base_url');
    const hint=providerForm.querySelector('small');
    api.onchange=scope.onchange=protocol.onchange=base.oninput=()=>{
      native.disabled=scope.value==='question';
      if(native.disabled)protocol.value='text';
      batch.disabled=protocol.value!=='native';
      const suffix={chat:'/chat/completions',responses:'/responses',messages:'/messages'}[api.value];
      const url=base.value.trim().replace(/\/+$/,'');
      const wrong=/\/(chat\/completions|responses|messages)$/.test(url)&&!url.endsWith(suffix);
      base.setCustomValidity(wrong?'地址末尾与所选协议不符，请更正协议或使用 API 基址。':'');
      hint.textContent=wrong?base.validationMessage:`请求地址：${url||'API 基址'}${url.endsWith(suffix)?'':suffix}`;
    };
    providerForm.append(api.parentNode,hint,stream.parentNode,backup.parentNode,limits,providerForm.querySelector('div'));
    el('small','仅当前问题时不调用工具。备用模型须使用相同数据范围、工具模式和单价；临时不可用时最多切换一次。',backup.parentNode);
    for(const [key,title,min,max] of [['max_tools','工具调用上限',1,64],['max_seconds','执行时限（秒）',1,3600],['max_tokens_total','累计 Token 上限（可选）',0,10000000]]){
      const input=el('input','',el('label',title,limits));
      Object.assign(input,{name:key,type:'number',min,max,step:1});
    }
    for(const [key,title] of [['max_cost','单轮费用上限'],['input_price','每百万输入 Token 单价'],['output_price','每百万输出 Token 单价']]){
      const input=el('input','',el('label',title,limits));
      Object.assign(input,{name:key,type:'number',min:0,step:'any',placeholder:'可选，同一币种'});
    }
  }
  providerForm.elements.namedItem('data_scope').value=profile.data_scope||'full';
  for(const field of ['max_cost','input_price','output_price'])providerForm.elements.namedItem(field).value=profile[field]??'';
  providerForm.elements.namedItem('protocol').value=profile.protocol||'chat';
  const backup=providerForm.elements.namedItem('fallback');backup.replaceChildren();
  el('option','不回退',backup).value='';
  for(const key of Object.keys(config.profiles))if(key!==name)el('option',key,backup).value=key;
  backup.value=profile.fallback||'';
  providerForm.elements.namedItem('stream').value=String(profile.stream!==false);
  providerForm.elements.namedItem('batch_reads').value=String(profile.batch_reads===true);
  for(const [key,initial] of Object.entries({tool_mode:'text',max_tools:12,max_seconds:300,max_tokens_total:''})){
    providerForm.elements.namedItem(key).value=profile[key]||initial;
  }
  for (const key of ['base_url','model','key_env','window']) {
    providerForm.elements.namedItem(key).value = profile[key] || '';
  }
  providerForm.elements.namedItem('protocol').onchange();
  providerForm.elements.namedItem(name ? 'model' : 'name').focus();
}
function syncScheme(scheme) {
  const select = $('#create-scheme');
  const custom = select.querySelector('[value="custom"]');
  custom.disabled = !scheme.routes.project;
  custom.textContent = custom.disabled ? '自定义方案（待配置）' : '自定义方案';
  select.value = scheme.mode;
}
const schemeForm = $('#scheme-form');
$('#edit-scheme').onclick = async () => {
  try {
    const scheme = await invoke('model_scheme');
    const routes = $('#scheme-routes'); routes.replaceChildren();
    for (const [i, name] of ['项目主代理', ...names].entries()) {
      const scope = i === 0 ? 'project' : `P${i-1}`;
      const select = el('select','',el('label',`P${i} ${name}`,routes));
      select.name = scope;
      el('option', i ? '跟随项目主代理' : '请选择项目模型', select).value = '';
      for (const profile of Object.keys(config.profiles)) el('option',profile,select).value = profile;
      select.value = scheme.routes[scope] || '';
    }
    schemeForm.elements.mode.value = scheme.mode;
    schemeForm.elements.mode.onchange = () => {routes.hidden=schemeForm.elements.mode.value==='default';};
    schemeForm.elements.mode.onchange();
    $('#model-title').textContent='项目模型方案'; $('#provider-list').hidden=true;schemeForm.hidden=false;
    $('#model-error').textContent='';
  } catch(e) { $('#model-error').textContent=String(e); }
};
$('#scheme-back').onclick=()=>showProviders();
schemeForm.onsubmit=async e=>{
  e.preventDefault();
  const {mode,...routes}=Object.fromEntries(new FormData(schemeForm));
  try {syncScheme(await invoke('save_model_scheme','','',JSON.stringify({mode,routes})));showProviders();}
  catch(err){$('#model-error').textContent=String(err);}
};
function showProviders() {
  schemeForm.hidden=true;
  $('#model-title').textContent = '模型供应商';
  $('#provider-list').hidden = false;
  providerForm.hidden = true;
  $('#model-error').textContent = '';
  const cards = $('#provider-cards');
  cards.replaceChildren();
  if (!Object.keys(config.profiles).length) el('p','尚未配置模型。添加自己的供应商后，点击「设为默认」。',cards);
  const health = invoke('model_health').catch(()=>({}));
  for (const [name, profile] of Object.entries(config.profiles)) {
    const card = el('article','',cards);
    card.className = 'provider-card';
    const active = name === config.active;
    const title = el('div','',card);
    el('strong',name,title);
    if (active) el('small','当前默认',title).className = 'active-provider';
    el('p',`${profile.model} · ${profile.protocol||'chat'}${profile.fallback?' · 备用 '+profile.fallback:''}`,card);
    const address=el('small',profile.base_url,card);
    const state=el('small','',card);
    function updateHealth(all) {
      const info=all[name];
      if (!info) return;
      address.textContent=info.endpoint||profile.base_url;
      state.textContent=info.error||(info.retry_in?`冷却中，约 ${info.retry_in} 秒后可重试`:info.failures?`临时失败 ${info.failures} 次`:'');
    }
    health.then(updateHealth);
    const output=el('p','',card);output.className='probe-result';output.setAttribute('role','status');
    const actions = el('footer','',card);
    el('button','编辑',actions).onclick = () => editProvider(name);
    const test=el('button','检测模型',actions);
    test.title='仅发送一次固定问题，不带工程资料，不执行工具，可能计费';
    test.onclick=async()=>{
      test.disabled=true;test.textContent='检测中…';output.textContent='';
      try {
        const r=await invoke('model_probe',selectedProject,'project',name);
        const tool=r.native?'原生工具已响应':profile.tool_mode==='native'?'未观察到工具调用':'未请求原生工具';
        const transport=r.streamed?'SSE 流式响应':'JSON 响应';
        output.textContent=`${r.latency_ms} ms · ${transport} · ${tool}\n输入 ${r.usage.prompt??'未上报'} / 输出 ${r.usage.completion??'未上报'} tokens`;
      } catch(e) { output.textContent=String(e); }
      finally {
        test.textContent='重新检测';test.disabled=false;
        invoke('model_health').then(updateHealth).catch(()=>{});
      }
    };
    if (!active) {
      const use = el('button','设为默认',actions);
      use.onclick = async () => {
        use.disabled = true;
        try { config = await invoke('activate',name); showProviders(); render(); }
        catch (e) { $('#model-error').textContent = String(e); use.disabled = false; }
      };
    }
  }
}
$('#models').onclick = async () => {
  try { config = await invoke('providers'); showProviders(); $('#model-dialog').showModal(); }
  catch (e) { error(e); }
};
$('#add-provider').onclick = () => editProvider();
$('#cancel-provider').onclick = showProviders;
$('#dismiss').onclick = () => $('#model-dialog').close();
providerForm.onsubmit = async event => {
  event.preventDefault();
  const {name, ...fields} = Object.fromEntries(new FormData(providerForm));
  fields.stream=fields.stream==='true';
  fields.batch_reads=fields.tool_mode==='native' && fields.batch_reads==='true';
  if (!editingProfile && Object.hasOwn(config.profiles, name.trim())) {
    $('#model-error').textContent = '已有同名配置，请从列表中编辑。'; return;
  }
  try {
    config = await invoke('save_profile',name.trim(),'',JSON.stringify(fields));
    showProviders(); render();
  } catch (e) { $('#model-error').textContent = String(e); }
};
const traceToolNames={board_query:'工程查询',read_input:'读取输入',lookup_record:'查询记录',shared_status:'共享状态',
  find_lessons:'检索经验',memory_search:'检索记忆',delegate:'派工',delegate_background:'后台派工',move_candidate:'移动副本器件',
  check_netlist:'网表检查',check_drc:'设计规则检查',check_review:'工序审查',publish_record:'发布共享记录',
  verify_voltage:'核验电压',verify_placement:'核验布局',verify_footprint:'核验封装',verify_power:'核验功耗',verify_fabrication:'核验制造包'};
const toolStates={error:'失败',completed:'完成',pass:'通过',passed:'通过',fail:'未通过',failed:'未通过',unverified:'证据不足',queued:'已排队',no_match:'无匹配',select_board:'需指定板文件',stale:'快照已失效',
  invalid_arguments:'参数待修正',unknown_board:'未找到指定板',missing_input:'缺少输入',approval_required:'等待审批',access_denied:'未获授权',transient_read:'暂时无法读取',busy:'工程占用中',
  snapshot_changed:'快照已失效',reconcile_pending:'副本待核对',write_failed:'写入未确认',dispatch_failed:'派工未完成'};
const needsReview=s=>['error','fail','failed','unverified','select_board','stale'].includes(s.status);
const toolLabel=s=>toolStates[s.status==='stale'?'stale':s.code]||toolStates[s.status]||s.status;

function showLiveTools(box,run) {
  const steps=Array.from(run.steps.values()).sort((a,b)=>a.number-b.number);
  box.replaceChildren();
  box.hidden=!steps.length;
  if(!steps.length)return;
  const active=steps.filter(s=>s.phase!=='finished').length;
  const stop=steps.find(s=>s.status==='stale'||['approval_required','snapshot_changed','reconcile_pending','write_failed','dispatch_failed'].includes(s.code));
  const headline=run.error?'本轮已中断':stop?toolLabel(stop):active?`${active} 项处理中`:'等待模型回复';
  el('div',`本轮工具 ${steps.length} 次 · ${headline}`,box).setAttribute('role','status');
  for(const s of steps){
    const row=el('div','',box);row.className='live-row';
    const working=s.phase==='running'||s.phase==='retrying';
    row.dataset.active=String(working&&!run.error);
    row.dataset.error=String(needsReview(s));
    el('b',[traceToolNames[s.tool]||s.tool,s.target].filter(Boolean).join(' · '),row);
    const clock=el('time',s.ms==null?'':`${s.ms} ms`,row);
    if(working&&!run.error)clock.dataset.start=s.started;
    const phase=run.error&&s.phase!=='finished'?'已中断':({running:'执行中',returned:'已返回，等待同批核对',retrying:'正在重试'})[s.phase]||toolLabel(s);
    const page=s.total_bytes!=null?`${s.end_byte} / ${s.total_bytes} 字节`:s.page?`已读 ${s.page.end} / ${s.page.total} 项`:'';
    const hint=s.status==='stale'?'':s.more?'可续读':page?'已读完':'';
    el('small',[phase,s.parallel?'并发读取':'',s.continuation?'续读':'',s.attempts>1&&!working?'已重试':'',page,hint].filter(Boolean).join(' · '),row);
  }
  updateClocks(box);
}
function updateClocks(box){
  for(const clock of box.querySelectorAll('time[data-start]'))clock.textContent=`${((performance.now()-Number(clock.dataset.start))/1000).toFixed(1)} 秒`;
}
function renderToolTrace(parent,steps) {
  const trace=el('details','',parent);
  trace.className='tool-trace';
  const failures=steps.filter(needsReview).length;
  const title=el('summary',`工具调用 ${steps.length} 次${failures?`，${failures} 项需查看`:''}`,trace);
  title.dataset.error=String(failures>0);
  for (const s of steps) {
    const row=el('details','',trace);
    const version=s.result?.boards?.[0]?.snapshot;
    const label=toolLabel(s);
    const result=s.result||{}, page=result.page, fragment=result.fragment;
    const fields={boards:'板文件',matches:'焊盘',links:'关联',placements:'位置',related:'相关器件',pages:'原理图页',warnings:'提示',connections:'引脚连接',topology:'拓扑'};
    let range='',progress=s.truncated?'结果已截断':'';
    if(s.tool==='read_input' && result.total_bytes!=null) {
      range=result.end_byte>result.start_byte?`${result.start_byte+1}–${result.end_byte} / ${result.total_bytes} 字节`:'空文件';
    } else if(s.tool==='board_query' && page) {
      range=`${fields[page.field]||page.field} ${page.start+1}${fragment?'（分片）':`–${page.end}`} / ${page.total}`;
    }
    if(s.status==='stale')progress='';
    else if(result.next)progress='可续读';
    else if(page)progress='本项已读完';
    else if(range && !s.truncated)progress='已读完';
    else if(result.boards?.[0]?.topology_limited)progress='';
    const text=[traceToolNames[s.tool]||s.tool,s.query||s.file,label,s.parallel?'并发读取':'',s.attempts>1?`已重试 ${s.attempts-1} 次`:'',`${s.ms} ms`,
      version?`快照 ${version.slice(0,10)}`:'',range,progress,result.boards?.[0]?.topology_limited?'拓扑仅展示部分记录':''].filter(Boolean).join(' · ');
    el('summary',text,row).dataset.error=String(needsReview(s));
    if(s.code && s.result?.hint)el('p',s.result.hint,row);
    el('pre',JSON.stringify(s.result,null,2),row);
  }
}
function renderAssistant(box,project,stage,options) {
  const panel = el('section','',box), key = JSON.stringify([project,stage]);
  const master = stage === 'project';
  panel.className='chat-panel';
  const messages=el('div','',panel);messages.className='chat-messages';
  const composer=el('div','',panel);composer.className='chat-composer';
  const settings=el('details','',options);el('summary','代理配置',settings);
  const auto=el('label','跟随已核对的工程查询',settings);
  const checked=el('input','',auto);checked.type='checkbox';checked.checked=!!workbench.state(project).follow;
  checked.setAttribute('aria-label','跟随工程查询');
  checked.onchange=()=>{workbench.state(project).follow=checked.checked;workbench.save();};
  const choice=el('select','',settings);choice.setAttribute('aria-label','代理模型');
  el('option',master?'使用全局默认模型':'继承项目模型',choice).value='';
  for(const name of Object.keys(config.profiles))el('option',name,choice).value=name;
  const role=el('textarea','',settings);role.placeholder='这个代理负责什么？';role.maxLength=2000;
  const apply=el('button','保存代理配置',settings);apply.disabled=true;
  let provider=config.active;
  const section = el('details','',options), heading=el('summary','会话分段',section);
  const handoffText=el('textarea','',section); handoffText.placeholder='交给下一段的目标、依据和下一步'; handoffText.maxLength=1500;
  const compress=el('button','压缩上下文',section), rotate=el('button','交接并新开',section);
  const archives=el('div','',section), opening=el('pre','',messages);
  let token;
  async function changeSegment(action){
    if(!token)return;
    try{await invoke(action,project,stage,JSON.stringify({...token,next:handoffText.value}));handoffText.value='';await refreshThread();status.textContent=action==='compress'?'已检查压缩范围':'已开始新段';}
    catch(e){status.textContent=String(e);}
  }
  compress.onclick=()=>changeSegment('compress'); rotate.onclick=()=>changeSegment('handoff');
  const transcript = el('div','',messages), memory = el('details','',options);
  el('summary',master?'项目主代理记忆':'工序记忆',memory);
  const notes = el('textarea','',memory), save = el('button','保存记忆',memory);
  notes.maxLength=8000; notes.setAttribute('aria-label','工序记忆');
  const question = el('textarea','',composer); question.placeholder=master?'与项目主代理对话…':'与工序代理对话…'; question.maxLength=8000;
  question.value=drafts.get(key)||'';
  question.oninput=()=>drafts.set(key,question.value);
  question.setAttribute('aria-label',master?'项目消息':'工序消息');
  const liveTools=el('section','',messages);
  liveTools.className='live-tools';liveTools.hidden=true;
  const send = el('button','发送给 '+provider,composer), status = el('pre','',messages);
  const once=el('select','',composer);
  once.setAttribute('aria-label','仅本次使用模型');
  once.add(new Option('本次跟随代理',''));
  for(const name of Object.keys(config.profiles))once.add(new Option(name,name));
  composer.insertBefore(once,send);
  function updateRoute(){
    const route=once.value||provider;
    send.textContent=route?'发送给 '+route:'请先选择模型';
    once.disabled=!token||pendingThreads.has(key);
    send.disabled=!route||once.disabled;
  }
  once.onchange=updateRoute;
  const binding=workbench.bindComposer(key,question,composer);
  function attach(run){
    run.paint=(toolsChanged=true)=>{
      if(!panel.isConnected)return;
      const atBottom=messages.scrollHeight-messages.clientHeight-messages.scrollTop<50;
      if(toolsChanged)showLiveTools(liveTools,run);
      status.textContent=run.error||run.text||(run.steps.size?'':'等待模型回复…');
      if(atBottom)messages.scrollTop=messages.scrollHeight;
    };
    run.tick=()=>{if(panel.isConnected)updateClocks(liveTools);};
    run.paint();
  }
  if(pendingThreads.has(key))attach(pendingThreads.get(key));
  let version;
  const follow = master ? null : el('button','跟随主代理模型（Ctrl+Shift+M）',options);
  if (follow) {
    follow.id='follow-project-model'; follow.disabled=true;
    follow.setAttribute('aria-keyshortcuts','Control+Shift+M');
    follow.onclick=async()=>{
      follow.disabled=true;
      try {
        const thread=await invoke('agent',project,stage,JSON.stringify({inherit_only:true}));
        provider=thread.agent.effective; choice.value=''; send.textContent=provider?'发送给 '+provider:'请先在模型设置中选择默认配置';
        updateRoute();status.textContent='已跟随项目主代理模型：'+provider;
      } catch(e){status.textContent=String(e);} finally {follow.disabled=false;}
    };
  }
  async function refreshThread() {
    const thread=await invoke('thread',project,stage);
    if(!panel.isConnected)return;
    provider=thread.agent.effective; choice.value=thread.agent.profile; role.value=thread.agent.role;
    send.textContent=provider?'发送给 '+provider:'请先在模型设置中选择默认配置'; apply.disabled=false;
    if (follow) follow.disabled=false;
    const seg=thread.segment;
    token={number:seg.number,last:thread.turns.at(-1)?.id??seg.start_id};
    heading.textContent=`当前第 ${seg.number} 段 · 历史 ${seg.number-1} 段`;
    const lines=[];
    if(seg.handoff){const h=JSON.parse(seg.handoff);lines.push('交接下一步　'+h.next,h.summary);}
    if(thread.updated_since?.length)lines.push('交接后已更新：'+thread.updated_since.join('、'));
    if(seg.checkpoint)lines.push('压缩检查点',seg.checkpoint);
    for(const r of thread.receipts)lines.push(`第 ${r.origin} 段派单 ${r.id} · ${displayStage(folders.get(project)?.data,r.target)}`,JSON.parse(r.result).answer);
    opening.textContent=lines.join('\n');archives.replaceChildren();
    for(let n=seg.number-1;n>0;n--){
      const group=el('details','',archives);
      el('summary','归档第 '+n+' 段',group);
      const history=el('div','',group);
      group.ontoggle=async()=>{
        if(!group.open)return;
        try{
          const archive=await invoke('archive',project,stage,JSON.stringify({number:n}));
          history.textContent=archive.turns.length?'':'本段无已完成问答';
          for(const t of archive.turns){
            el('pre',`#${t.id} 你：${t.question}\n${t.provider}：${t.answer}`,history);
            if(t.steps?.length)renderToolTrace(history,t.steps);
          }
        }catch(e){history.textContent=String(e);}
      };
    }
    transcript.replaceChildren();
    for(const turn of thread.turns){
      el('strong','你',transcript); el('pre',turn.question,transcript);
      el('strong',turn.provider+' · '+turn.model,transcript);
      workbench.answer(el('pre','',transcript),turn);
      if(turn.steps?.length)renderToolTrace(transcript,turn.steps);
      const u=turn.usage||{}, p=u.prompt, c=u.cached;
      const size=p==null?'未上报':`${p} tokens${u.window?' / '+u.window+' ('+(100*p/u.window).toFixed(1)+'%)':''}`;
      el('small',`末次请求上下文 ${size} · 缓存命中 ${c==null?'未上报':c+' tokens'+(p?' ('+(100*c/p).toFixed(1)+'%)':'')}`,transcript);
      if(u.run_tokens!=null)el('small',` · 本轮 ${u.run_tokens} tokens`,transcript);
      if(u.estimated_cost!=null)el('small',` · 估算费用 ${u.estimated_cost.toFixed(6)}`,transcript);
    }
    messages.scrollTop=messages.scrollHeight;
    notes.placeholder=thread.sections.map(s=>'## '+s).join('\n');
    notes.value=thread.memory; version=thread.version; save.disabled=false;
    updateRoute();
  }
  save.disabled=send.disabled=once.disabled=true;
  refreshThread().catch(e=>status.textContent=String(e));
  apply.onclick=async()=>{
    apply.disabled=true;
    try {
      const thread=await invoke('agent',project,stage,JSON.stringify({profile:choice.value,role:role.value}));
      provider=thread.agent.effective;updateRoute();status.textContent='代理配置已保存';
    } catch(e){status.textContent=String(e);} finally {apply.disabled=false;}
  };
  save.onclick=async()=>{
    save.disabled=true;
    try {const thread=await invoke('memory',project,stage,JSON.stringify({text:notes.value,version}));version=thread.version;status.textContent='记忆已保存';}
    catch(e){status.textContent=String(e);}finally{save.disabled=false;}
  };
  send.onclick=async()=>{
    if(!question.value.trim()||pendingThreads.has(key))return;
    const sent=question.value, run={steps:new Map(),text:''};
    pendingThreads.set(key,run);
    const request={provider,question:sent,...(once.value?{once:once.value}:{}),...binding.request()};
    once.value='';once.disabled=true;
    workbench.tabs();
    send.disabled=true;
    attach(run);
    messages.scrollTop=messages.scrollHeight;
    const timer=setInterval(()=>run.tick(),250);
    try {
      const updates=new window.__TAURI__.core.Channel();
      updates.onmessage=frame=>{
        if(pendingThreads.get(key)!==run)return;
        const event=frame.tool_progress;
        if(event){
          const previous=run.steps.get(event.number);
          run.steps.set(event.number,{started:performance.now(),...previous,...event});
          run.text='';
        } else if(typeof frame.delta==='string')run.text+=frame.delta;
        run.paint(Boolean(event));
      };
      const reply=await window.__TAURI__.core.invoke('ask_stream',{project,stage,artifact:JSON.stringify(request),updates});
      binding.sent(request.drawing);
      workbench.follow(key,reply.steps||[]);
      if(drafts.get(key)===sent)drafts.delete(key);
      if(question.value===sent)question.value='';
      status.textContent='';
      liveTools.replaceChildren();liveTools.hidden=true;
    } catch(e){
      run.error=String(e);run.paint();
    } finally {
      clearInterval(timer);
      pendingThreads.delete(key);
      workbench.complete(key,run.error);
      if(panel.isConnected)await refreshThread().catch(e=>{status.textContent=String(e);updateRoute();});
      else if(selectedProject===project&&(selectedStage||'project')===stage)render();
    }
  };
}
document.addEventListener('keydown',event=>{
  if(event.ctrlKey && event.shiftKey && !event.altKey && !event.metaKey && event.code==='KeyM' && !event.repeat && !event.isComposing && !document.querySelector('dialog:modal')) {
    const button=document.getElementById('follow-project-model');
    if(button && !button.disabled){event.preventDefault();button.click();}
  }
});
window.addEventListener('DOMContentLoaded',()=>invoke('providers').then(value=>{config=value;return start();}).catch(error));
