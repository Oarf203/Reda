const $ = s => document.querySelector(s);
const names = ['需求规格','参考与对标','架构选型','电源树','原理图','器件封装','布局','布线','电气检查','可制造性','制造包','首件验证','复盘'];
const labels = {pending:'待开始',running:'运行中',checking:'检查中',passed:'通过',failed:'未通过',blocked:'受阻',skipped:'已跳过'};
const folders = new Map();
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
  el('strong',project+'/'+(here==='.'?'':here),list);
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
  selectedProject=project; selectedStage=stage; error('');
  $('#jump').disabled=!stage;
  if(changed){browse('').catch(error);showVersions().catch(error);}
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
  const node=el('details','',$('#tree'));
  const summary=el('summary','',node);
  el('span','📁',summary).setAttribute('aria-hidden','true');el('span',project,summary);
  const folder={node,children:el('div','',node),generation:0,data:null};
  folders.set(project,folder);
  node.ontoggle=()=>{if(node.open){select(project);load(project).catch(error);}};
  return folder;
}
function displayStage(data,key) {
  const i=data?.stages.findIndex(s=>s.id===key) ?? -1;
  return i<0?key:`${data.stages[i].number}　${data.stages[i].name}`;
}
function render() {
  const center=$('#content');center.replaceChildren();
  const project=selectedProject, stage=selectedStage, data=folders.get(project)?.data;
  $('#crumb').textContent=project?'工作区 / '+project:'工作区';
  $('#title').textContent=stage?displayStage(data,stage):project||'项目工作区';
  if(!data){el('p',project?'正在读取项目…':'从左侧创建或展开项目文件夹。',center);return;}
  const bar=el('div','',center);bar.className='chat-toolbar';
  el('strong',stage?'工序代理':'项目主代理',bar);
  const toggle=el('button','选项',bar);toggle.setAttribute('aria-expanded','false');
  const box=el('section','',center);box.className='chat-options';box.hidden=true;
  toggle.onclick=()=>{box.hidden=!box.hidden;toggle.setAttribute('aria-expanded',String(!box.hidden));};
  renderAssistant(center,project,stage||'project',box);
  if(!stage){
    const changes=el('details','',box);el('summary','共享需求与变更',changes);
    const body=el('div','',changes);
    async function showChanges(){
      const view=await invoke('shared_status',project,'project');body.replaceChildren();
      for(const record of view.records)el('p',`${record.key}@${record.version} · ${record.owner}　${record.value}`,body);
      for(const change of view.changes){
        el('p',`${change.origin} 提议修改 ${change.key}@${change.base} → ${change.value}。${change.reason}　证据：${change.evidence}`,body);
        el('small',`${change.status} · 待复核 ${change.pending.map(p=>p.join('/')).join('、')||'无'} · 返回 ${change.origin}`,body);
        if(change.status==='proposed'){
          const why=el('input','',body);why.placeholder='决定理由';
          for(const [label,accept] of [['采纳','true'],['驳回','false']]){
            const button=el('button',label,body);button.onclick=async()=>{try{await invoke('decide_change',project,'project',JSON.stringify({id:change.id,accept:accept==='true',reason:why.value}));await showChanges();}catch(e){error(e);}};
          }
        }
      }
      if(!view.records.length)el('p','暂无共享记录',body);
      if(view.changes.length && view.untracked_stages.length)el('p','尚无依赖登记，影响待判定：'+view.untracked_stages.join('、'),body);
    }
    changes.ontoggle=()=>{if(changes.open)showChanges().catch(error);};
    el('p',`${data.stages.filter(s=>s.status==='passed').length} / ${data.stages.length} 道工序通过`,box);
    el('h2','工程文件',box);el('p',data.files.join('\n')||'暂无工程文件',box);
    el('h2','决策台账',box);
    if(!data.decisions.length)el('p','暂无记录',box);
    for(const d of data.decisions)el('p',`${d.stage} · ${d.kind} · ${d.owner}　${d.reason}`,box);
    const report=el('details','',box);el('summary','项目检查报告',report);
    for(const s of data.stages.filter(s=>s.evidence||s.requires)){
      const button=el('button',`${s.number}　${labels[s.status]}`,report);button.onclick=()=>select(project,s.id);
    }
    return;
  }
  const index=data.stages.findIndex(item=>item.id===stage);
  const s=data.stages[index];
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
  run.onclick=async()=>{run.disabled=true;try{await invoke('run',project,stage);await load(project);}catch(e){error(e);run.disabled=false;}};
  if(s.evidence){el('h2','检查结果',box);el('pre',JSON.stringify(s.evidence,null,2),box);}
  for(const file of Object.keys(s.artifacts||{})){
    const button=el('button','查看 '+file,box),preview=el('pre','',box);
    button.onclick=async()=>{try{preview.textContent=await invoke('evidence',project,stage,file);}catch(e){error(e);}};
  }
}
$('#create').onsubmit=async e=>{
  e.preventDefault();const input=e.target.querySelector('input'),name=input.value.trim();
  try{await invoke('create',name);addFolder(name).node.open=true;input.value='';}catch(e){error(e);}
};
async function start(){
  await window.__TAURI__.core.invoke('engine_ping');
  const projects=await invoke('list');projects.forEach(addFolder);
  if(projects.length)folders.get(projects[0]).node.open=true;else render();
}
let config;
const pendingThreads = new Set();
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
  for (const key of ['base_url','model','key_env','window']) {
    providerForm.elements.namedItem(key).value = profile[key] || '';
  }
  providerForm.elements.namedItem(name ? 'model' : 'name').focus();
}
function showProviders() {
  $('#model-title').textContent = '模型供应商';
  $('#provider-list').hidden = false;
  providerForm.hidden = true;
  $('#model-error').textContent = '';
  const cards = $('#provider-cards');
  cards.replaceChildren();
  for (const [name, profile] of Object.entries(config.profiles)) {
    const card = el('article','',cards);
    card.className = 'provider-card';
    const active = name === config.active;
    const title = el('div','',card);
    el('strong',name,title);
    if (active) el('small','当前默认',title).className = 'active-provider';
    el('p',profile.model,card);
    el('small',profile.base_url,card);
    const actions = el('footer','',card);
    el('button','编辑',actions).onclick = () => editProvider(name);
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
  if (!editingProfile && Object.hasOwn(config.profiles, name.trim())) {
    $('#model-error').textContent = '已有同名配置，请从列表中编辑。'; return;
  }
  try {
    config = await invoke('save_profile',name.trim(),'',JSON.stringify(fields));
    showProviders(); render();
  } catch (e) { $('#model-error').textContent = String(e); }
};
function renderAssistant(box,project,stage,options) {
  const panel = el('section','',box), key = JSON.stringify([project,stage]);
  const master = stage === 'project';
  panel.className='chat-panel';
  const messages=el('div','',panel);messages.className='chat-messages';
  const composer=el('div','',panel);composer.className='chat-composer';
  const settings=el('details','',options);el('summary','代理配置',settings);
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
  const send = el('button','发送给 '+provider,composer), status = el('pre','',messages);
  let version;
  const follow = master ? null : el('button','跟随主代理模型（Ctrl+Shift+M）',options);
  if (follow) {
    follow.id='follow-project-model'; follow.disabled=true;
    follow.setAttribute('aria-keyshortcuts','Control+Shift+M');
    follow.onclick=async()=>{
      follow.disabled=true;
      try {
        const thread=await invoke('agent',project,stage,JSON.stringify({inherit_only:true}));
        provider=thread.agent.effective; choice.value=''; send.textContent='发送给 '+provider;
        status.textContent='已跟随项目主代理模型：'+provider;
      } catch(e){status.textContent=String(e);} finally {follow.disabled=false;}
    };
  }
  async function refreshThread() {
    const thread=await invoke('thread',project,stage);
    provider=thread.agent.effective; choice.value=thread.agent.profile; role.value=thread.agent.role;
    send.textContent='发送给 '+provider; apply.disabled=false;
    if (follow) follow.disabled=false;
    const seg=thread.segment;
    token={number:seg.number,last:thread.turns.at(-1)?.id??seg.start_id};
    heading.textContent=`当前第 ${seg.number} 段 · 历史 ${seg.number-1} 段`;
    const lines=[];
    if(seg.handoff){const h=JSON.parse(seg.handoff);lines.push('交接下一步　'+h.next,h.summary);}
    if(thread.updated_since?.length)lines.push('交接后已更新：'+thread.updated_since.join('、'));
    if(seg.checkpoint)lines.push('压缩检查点',seg.checkpoint);
    for(const r of thread.receipts)lines.push(`第 ${r.origin} 段派单 ${r.id} · ${r.target}`,JSON.parse(r.result).answer);
    opening.textContent=lines.join('\n');archives.replaceChildren();
    for(let n=seg.number-1;n>0;n--){const group=el('details','',archives);el('summary','归档第 '+n+' 段',group);const pre=el('pre','',group);
      group.ontoggle=async()=>{if(group.open)try{const archive=await invoke('archive',project,stage,JSON.stringify({number:n}));pre.textContent=archive.turns.map(t=>`#${t.id} 你：${t.question}\n${t.provider}：${t.answer}`).join('\n\n')||'本段无已完成问答';}catch(e){pre.textContent=String(e);}};}
    transcript.replaceChildren();
    for(const turn of thread.turns){
      el('strong','你',transcript); el('pre',turn.question,transcript);
      el('strong',turn.provider+' · '+turn.model,transcript); el('pre',turn.answer,transcript);
      const u=turn.usage||{}, p=u.prompt, c=u.cached;
      const size=p==null?'未上报':`${p} tokens${u.window?' / '+u.window+' ('+(100*p/u.window).toFixed(1)+'%)':''}`;
      el('small',`末次请求上下文 ${size} · 缓存命中 ${c==null?'未上报':c+' tokens'+(p?' ('+(100*c/p).toFixed(1)+'%)':'')}`,transcript);
    }
    messages.scrollTop=messages.scrollHeight;
    notes.placeholder=thread.sections.map(s=>'## '+s).join('\n');
    notes.value=thread.memory; version=thread.version; save.disabled=false;
    send.disabled=pendingThreads.has(key);
  }
  save.disabled=send.disabled=true;
  refreshThread().catch(e=>status.textContent=String(e));
  apply.onclick=async()=>{
    apply.disabled=true;
    try {
      const thread=await invoke('agent',project,stage,JSON.stringify({profile:choice.value,role:role.value}));
      provider=thread.agent.effective; send.textContent='发送给 '+provider; status.textContent='代理配置已保存';
    } catch(e){status.textContent=String(e);} finally {apply.disabled=false;}
  };
  save.onclick=async()=>{
    save.disabled=true;
    try {const thread=await invoke('memory',project,stage,JSON.stringify({text:notes.value,version}));version=thread.version;status.textContent='记忆已保存';}
    catch(e){status.textContent=String(e);}finally{save.disabled=false;}
  };
  send.onclick=async()=>{
    if(!question.value.trim()||pendingThreads.has(key))return;
    pendingThreads.add(key);send.disabled=true;status.textContent='等待模型回复…';
    try {
      const updates=new window.__TAURI__.core.Channel();
      let live=''; updates.onmessage=piece=>{live+=piece;status.textContent=live;messages.scrollTop=messages.scrollHeight;};
      await window.__TAURI__.core.invoke('ask_stream',{project,stage,artifact:JSON.stringify({provider,question:question.value}),updates});
      question.value='';status.textContent='';
    }
    catch(e){status.textContent=String(e);}
    finally {pendingThreads.delete(key);if(panel.isConnected)await refreshThread().catch(e=>status.textContent=String(e));else if(selectedProject===project&&selectedStage===stage)render();}
  };
}
document.addEventListener('keydown',event=>{
  if(event.ctrlKey && event.shiftKey && !event.altKey && !event.metaKey && event.code==='KeyM' && !event.repeat && !event.isComposing && !document.querySelector('dialog[open]')) {
    const button=document.getElementById('follow-project-model');
    if(button && !button.disabled){event.preventDefault();button.click();}
  }
});
invoke('providers').then(value=>{config=value;return start();}).catch(error);
