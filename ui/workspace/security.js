const policyModes={read:'只读',plan:'规划',standard:'标准',auto:'自主',custom:'自定义'};
const modeImpact={
  read:'可读取、分析和派工，禁止写入项目。',
  plan:'可规划和记笔记，禁止修改副本、恢复、归档、验收、快照和共享。',
  standard:'代理修改项目时需审批，已授权的操作除外。',
  auto:'允许代理直接变更项目，包括写入草稿和运行仿真。副本、恢复、归档和共享仍需审批。',
  custom:'未指定的操作默认询问。全局、项目和代理中更严格的限制优先。'
};
const assistanceChoices={
  guided:['新手引导','用通俗语言解释取舍，集中询问关键需求。'],
  autonomous:['自主拟案','把可逆的选择列为假设，按授权继续。关键安全条件仍须核对。'],
  expert:['专业协作','优先给出指标、计算条件、版本依据和风险。'],
  standard:['常规协作','沿用原有的问答与工序引导。']
};
function describeAssistance(button,style){
  button.title=assistanceChoices[style][0]+' · 查看协作方式和授权';
}
function assistanceSelector(container,value,id){
  const label=el('label','设计协作方式',container);
  label.htmlFor=id;
  const field=el('select','',container);
  field.id=id;field.ariaLabel='设计协作方式';
  for(const [key,[name]] of Object.entries(assistanceChoices))el('option',name,field).value=key;
  field.value=Object.hasOwn(assistanceChoices,value)?value:'standard';
  const note=el('small','',container);
  note.setAttribute('role','status');
  const update=()=>{note.textContent=assistanceChoices[field.value][1]+' 协作方式不增加权限。';};
  update();
  return {field,update};
}
function assistancePanel(body,project,state,current,feedback){
  const previous=state.assistance||'standard';
  const {field,update}=assistanceSelector(body,previous,'project-assistance');
  const save=el('button','保存协作方式',body);
  const notice=el('p',feedback||'对新任务生效，已暂停的问答保留原设置。',body);
  notice.setAttribute('role','status');
  const active=state.approvals.filter(item=>item.state==='project'&&!item.covered_by);
  el('h3','项目级授权 · '+active.length,body);
  for(const item of active){
    const who=item.agent==='*'?'已授权的代理和工序':item.agent==='project'?'项目主代理':displayStage(folders.get(project)?.data,item.agent);
    el('p',[actionNames[item.action]||item.action,item.resource,who,new Date(item.expires*1000).toLocaleDateString()+' 到期'].join(' · '),body);
  }
  el('p','可在审批页核对或撤销授权。原生绘图、人工签认和生产放行仍需分别核对。',body);
  el('button','查看审批与授权',body).onclick=()=>{if(current())securityCenter('审批');};
  save.disabled=true;
  field.onchange=()=>{update();save.disabled=state.stopped||field.value===previous;};
  save.onclick=async()=>{
    if(!current()||save.disabled||!save.isConnected)return;
    const style=field.value;
    save.disabled=field.disabled=true;
    try{
      const result=await invoke('set_assistance',project,'project',JSON.stringify({style,previous}));
      if(!current())return;
      const data=folders.get(project)?.data;
      if(data)data.assistance=result.assistance;
      const button=$('#assistance-open');
      if(button&&selectedProject===project)describeAssistance(button,result.assistance);
      await securityCenter('协作',false,'已保存，下一次新任务使用'+assistanceChoices[result.assistance][0]+'。');
    }catch(e){
      if(current()){field.disabled=save.disabled=false;notice.textContent=String(e);}
    }
  };
}
const createSecurityForms=new WeakMap();
function installCreateSecurity(container=$('#create-security'),providers=config){
  container.replaceChildren();
  container.style.cssText='grid-column:1/-1;display:grid;gap:5px;min-width:0;font-size:13px;overflow-wrap:anywhere;max-height:38vh;overflow:auto';
  const assistance=assistanceSelector(container,'guided','create-assistance');
  const securityLabel=el('label','操作权限',container);
  securityLabel.htmlFor='create-security-mode';
  const mode=el('select','',container);
  mode.id='create-security-mode';mode.ariaLabel='新项目安全模式';
  for(const [key,label] of Object.entries(policyModes)){
    if(key!=='custom')el('option',label+'模式',mode).value=key;
  }
  mode.value='standard';
  const impact=el('small','',container);
  impact.setAttribute('role','status');
  function check(id,text){
    const label=el('label','',container);
    const input=el('input','',label);
    input.id=id;input.type='checkbox';input.autocomplete='off';input.style.width='auto';
    el('span',text,label);
    return input;
  }
  const drafts=check('create-drafts','允许常规项目草稿');
  const draftInfo=el('small','限发布和引用项目内记录、记录引脚意图、准备设计及绘制草稿。',container);
  const cloud=el('select','',container);
  cloud.id='create-cloud-model';cloud.ariaLabel='新项目云端授权模型';
  el('option','不预授权云端',cloud).value='';
  const profiles=new Map();
  const scopes={question:'仅当前问题',stage:'当前问题和工序上下文',full:'历史、记忆、工序上下文和问题'};
  for(const [name,p] of Object.entries(providers?.profiles||{})){
    let url;
    try{url=new URL(p.base_url);}catch{continue;}
    if(url.protocol!=='https:'||url.username||url.password||url.search||url.hash||
       ['localhost','127.0.0.1','[::1]'].includes(url.hostname))continue;
    const spec={name,model:p.model,base_url:p.base_url,protocol:p.protocol||'chat',
                data_scope:p.data_scope||'full',binding:p.binding??name};
    if(!spec.model||!Object.hasOwn(scopes,spec.data_scope))continue;
    profiles.set(name,spec);
    el('option',name+' · '+spec.model,cloud).value=name;
  }
  cloud.disabled=!profiles.size;
  const details=el('small','',container);
  details.setAttribute('role','status');
  const consent=check('create-cloud-confirm','同意向上述模型外发，可能产生费用');
  const summary=el('small','',container);
  summary.setAttribute('role','status');
  function describe(){
    const chosen=[];
    if(drafts.checked&&!drafts.disabled)chosen.push('常规草稿');
    if(consent.checked&&!consent.disabled)chosen.push('向 '+cloud.value+' 外发');
    summary.textContent=(chosen.length?
      '预授权'+chosen.join('、')+'。适用于主代理和创建时的全部工序，有效 30 天，可在安全中心撤销。':
      '没有额外预授权。')+(mode.value==='auto'?' 自主权限允许直接变更项目。':'')+' 原生绘图需单独批准，签认和投板由人决定。';
  }
  function updateCloud(){
    const p=profiles.get(cloud.value);
    consent.checked=false;
    consent.parentElement.hidden=consent.disabled=!p;
    details.textContent=p?[`${p.name} · ${p.model}`,p.base_url,p.protocol,'外发'+scopes[p.data_scope]].join(' · '):
      (profiles.size?'选择模型后可单独授权，不改变模型方案。':'尚无可授权的云端模型。');
    describe();
  }
  function updateMode(){
    impact.textContent=modeImpact[mode.value];
    drafts.checked=false;
    drafts.parentElement.hidden=draftInfo.hidden=drafts.disabled=mode.value!=='standard';
    updateCloud();
  }
  drafts.onchange=consent.onchange=describe;
  assistance.field.onchange=()=>{assistance.update();cloud.value='';updateMode();};
  cloud.onchange=updateCloud;mode.onchange=updateMode;
  updateMode();
  createSecurityForms.set(container,()=>{
    const profile=profiles.get(cloud.value);
    if(consent.checked&&(!profile||consent.disabled))throw new Error('请重新确认云端授权');
    return {mode:mode.value,drafts:!drafts.disabled&&drafts.checked,cloud:consent.checked?{...profile}:null};
  });
}
function readCreateSecurity(container=$('#create-security')){
  const read=createSecurityForms.get(container);
  if(!read)throw new Error('新项目安全设置尚未就绪');
  return read();
}

const actionNames={read:'读取',analysis:'分析',dispatch:'派工',note:'记忆与配置',check:'工序验收',project:'项目变更',snapshot:'版本快照',copy:'修改工程副本',restore:'恢复副本',archive:'归档与变更决定',share:'共享经验',cloud:'云端模型',local:'本机模型',publish:'外部发布',unknown:'未登记操作'};
function securityCall(cmd,args={}){
  return invoke('security_'+cmd,selectedProject,selectedStage||'project',JSON.stringify(args));
}
const runControl=(()=>{
  const button=$('#stop-all'),status=el('small','已停止',button.parentElement);
  status.id='stop-status';status.setAttribute('role','status');
  status.style.cssText='align-self:center;margin-right:6px';
  button.parentElement.style.flexWrap='wrap';button.style.minWidth='max-content';
  button.before(status);
  let stopped=false,pending='',stopQueued=false,version=0;
  function paint(){
    status.hidden=!stopped;
    button.textContent=stopped?'恢复运行':'停止';
    button.title=stopped?'全局已停止，点击确认恢复新任务':'全局停止 Ctrl+Alt+Esc';
    button.classList.toggle('danger',!stopped);
    button.classList.toggle('primary',stopped);
    button.disabled=!!pending;
    const resume=$('#security-resume');
    if(resume){resume.hidden=!stopped;resume.disabled=!!pending;}
  }
  async function view(call){
    const request=++version,state=await call('view');
    // A late startup or security-center read must not undo a newer change.
    if(request===version&&!pending){stopped=state.stopped;paint();}
    return state;
  }
  async function change(cmd,call){
    pending=cmd;paint();
    try{
      await call(cmd);
      stopped=cmd==='stop';
      if(!stopQueued)error(stopped?'已停止新任务及后续工具调用':'已恢复运行，已中断的任务不会自动重试');
      return true;
    }catch(e){
      error(e);
      if(manager.open&&$('#resume-confirm'))reportError(e);
      return false;
    }finally{
      ++version;pending='';
      // Serialize an emergency stop behind a resume already sent to the backend.
      if(stopQueued){stopQueued=false;await change('stop',securityCall);}
      else paint();
    }
  }
  function stop(){
    if(manager.open&&$('#resume-confirm'))manager.close();
    if(pending==='resume'){stopQueued=true;return;}
    if(!stopped&&!pending)return change('stop',securityCall);
  }
  function confirmResume(call=securityCall,back=()=>manager.close()){
    if(!stopped||pending)return;
    const box=modal('恢复运行');
    el('p','全局已停止。确认允许所有项目启动新任务并调用工具？已中断的任务不会自动重试。',box);
    const actions=el('footer','',box);
    const cancel=el('button','取消',actions),confirm=el('button','确认恢复运行',actions);
    cancel.id='resume-cancel';cancel.onclick=back;cancel.focus();
    confirm.id='resume-confirm';confirm.className='primary';
    confirm.onclick=async()=>{
      if(!box.isConnected||!manager.open||!stopped||pending)return;
      cancel.disabled=confirm.disabled=true;
      const ok=await change('resume',call);
      if(!box.isConnected||!manager.open)return;
      if(ok)back();
      else cancel.disabled=confirm.disabled=false;
    };
  }
  button.onclick=event=>{
    if(!stopped)return stop();
    if(event.detail<2)confirmResume();
  };
  window.addEventListener('keydown',event=>{
    if(!event.ctrlKey||!event.altKey||event.key!=='Escape')return;
    event.preventDefault();event.stopPropagation();
    if(!event.repeat){stop();$('#palette')?.close();}
  },true);
  paint();
  view(securityCall).catch(error);
  return {view,paint,stop,confirmResume,canStop:()=>!stopped&&!pending};
})();
async function refreshApprovalChat(project){
  if(project&&typeof visibleChat!=='undefined'&&visibleChat?.active()&&visibleChat.project===project)
    await visibleChat.refresh();
}
function projectGrantForm(body,project,state,call){
  const panel=el('details','',body);
  el('summary','项目限时授权 · 减少重复审批',panel);
  const box=el('div','',panel);
  box.style.cssText='display:grid;gap:8px;overflow-wrap:anywhere';
  const current=()=>box.isConnected&&manager.open&&selectedProject===project;
  let ticket=0;
  panel.ontoggle=async()=>{
    const request=++ticket;
    box.replaceChildren();
    if(!panel.open||!current())return;
    try{
      const view=await call('grant_preview');
      if(!current()||request!==ticket)return;
      el('small','仅本项目主代理和当前已有工序，新增工序不继承。只在调用时核对，不会自动续跑。联网检索、其他模型、修改副本和签核不包含在内。',box);
      if(!view.offers.length){
        el('p','没有新的可授权资源。请核对已授权项目、模型配置和上级策略。',box);
        return;
      }
      function checkbox(label){
        const row=el('label','',el('article','',box));
        const input=el('input','',row);
        input.type='checkbox';input.autocomplete='off';input.checked=false;
        el('span',label,row);
        return input;
      }
      const drafts=view.offers.filter(o=>o.action==='project');
      const models=view.offers.filter(o=>o.action==='cloud');
      const draft=checkbox('允许常规项目草稿（仅下方列出的工具）');
      draft.disabled=!drafts.length;
      const model=el('select','',box);model.ariaLabel='项目云端资源';
      el('option','不授权云端模型',model).value='';
      for(const item of models)el('option',item.resource,model).value=item.resource;
      model.value='';model.disabled=!models.length;
      const ttl=el('select','',box);ttl.ariaLabel='项目授权期限';
      el('option','仅一次（在请求旁批准，不添加项目授权）',ttl).value='';
      for(const n of view.days)el('option','本项目 '+n+' 天',ttl).value=String(n);
      ttl.value='';
      const scope=el('div','',box);scope.setAttribute('role','status');
      const consent=checkbox('已核对以上范围、期限及待审请求，确认授权');
      const save=el('button','确认项目授权',box);
      const names={publish_record:'发布项目记录',cite_record:'引用项目记录',record_intent:'记录引脚意图',
                   prepare_design:'准备设计',draw_draft:'绘制预审草图'};
      let selection;
      function update(){
        consent.checked=false;save.disabled=consent.disabled=true;
        scope.replaceChildren();
        const chosen=[...(draft.checked?drafts:[]),...models.filter(m=>m.resource===model.value)];
        const groups=new Map(),covered=[];
        for(const item of chosen){
          const ids=item.agents.join(',');
          if(!groups.has(ids))groups.set(ids,[]);
          groups.get(ids).push(names[item.resource]||item.resource);
          covered.push(...item.pending);
        }
        for(const [ids,resources] of groups){
          el('strong',resources.join('、'),scope);
          el('p',ids.split(',').map(id=>view.agents[id]).join('、'),scope);
        }
        if(model.value)el('p','允许按上述范围多次外发数据，可能产生费用。',scope);
        if(covered.length){
          const pending=state.approvals.filter(a=>a.state==='pending'&&covered.includes(a.id));
          if(pending.length!==covered.length){
            el('p','待审请求已变化，请重新打开安全中心核对。',scope);
            return;
          }
          el('p','同时批准 '+covered.length+' 条待审请求：'+pending.map(a=>view.agents[a.agent]+' · '+a.digest.slice(0,12)).join('、'),scope);
        }
        selection={snapshot:view.snapshot,days:Number(ttl.value),cloud:model.value||null,drafts:draft.checked};
        consent.disabled=!chosen.length||!selection.days;
        if(!consent.disabled)el('small','有效 '+ttl.value+' 天。可在审批列表按资源撤销；已授权的范围不重复授予、不延期。',scope);
      }
      model.onchange=draft.onchange=ttl.onchange=update;
      consent.onchange=()=>{save.disabled=consent.disabled||!consent.checked;};
      update();
      save.onclick=async()=>{
        if(!current()||request!==ticket||save.disabled||consent.disabled||!consent.checked)return;
        save.disabled=consent.disabled=ttl.disabled=draft.disabled=model.disabled=true;
        try{
          await call('grant',{...selection,confirm:true});
          await refreshApprovalChat(project);
          if(current())await securityCenter();
        }catch(e){
          if(current())reportError(String(e)+' 请折叠后重新展开核对。');
        }
      };
    }catch(e){if(current()&&request===ticket)reportError(e);}
  };
}
function approvalList(body,project,state,who,change){
  const items=state.approvals.filter(item=>!item.covered_by||item.resumable);
  if(!items.length)el('p','暂无待审批或已授权操作',body);
  const groups=['需要你决定','已批准，等待继续','生效中的授权','无法从原处继续'];
  const rank=item=>item.state==='pending'?(item.superseded?3:0):item.resumable?1:2;
  const current=()=>body.isConnected&&manager.open&&(!project||selectedProject===project);
  function decisions(parent,item,later=false){
    const buttons=el('div','',parent);buttons.className='chat-action-row';
    const choices=item.state==='pending'?{once:'仅一次',task:'本任务',project:'本项目当前代理 30 天',rejected:'拒绝'}:
      {revoked:item.covered_by?'取消此断点':'撤销'};
    for(const [choice,label] of Object.entries(choices)){
      if(choice==='task'&&!item.task)continue;
      if(['task','project'].includes(choice)&&item.once_only)continue;
      if(later&&choice==='rejected'||item.superseded&&item.state==='pending'&&choice!=='rejected')continue;
      const b=el('button',label,buttons);
      b.onclick=async()=>{
        if(b.disabled||!current()||!b.isConnected)return;
        b.disabled=true;
        try{await change('decide',{id:item.id,choice});}
        finally{if(b.isConnected)b.disabled=false;}
      };
    }
  }
  for(const [i,title] of groups.entries()){
    const rows=items.filter(item=>rank(item)===i);
    if(!rows.length)continue;
    const holder=i===3?el('details','',body):body;
    el(i===3?'summary':'h3',title+' · '+rows.length,holder).className='approval-group';
    for(const item of rows){
      const row=el('section','',holder);
      row.className='security-approval';
      if(item.inline&&item.state==='pending'&&project&&!state.stopped){
        const card=item.inline;
        row.className+=' chat-action';
        row.setAttribute('data-kind','approval');
        el('small',who(item.agent)+' · #'+card.turn+(card.delegated?' · 主代理派工':''),row);
        el('p',card.task,row).className='chat-task';
        approvalCard(row,card,payload=>resolveApproval(row,project,card,payload),{active:current});
        const later=el('details','',row);
        el('summary','仅批准，稍后继续',later);
        el('p','以下操作只保存授权。选择 30 天会覆盖当前代理此后对同一资源的请求。',later);
        decisions(later,item,true);
        continue;
      }
      const label=item.agents?'项目授权 · '+item.agents.length+' 个代理':
        who(item.agent)+({once:item.covered_by?' · 已覆盖断点':' · 已批一次',task:' · 本任务',project:' · 本项目当前代理'}[item.state]||'');
      el('strong',label+' · '+(actionNames[item.action]||item.action),row);
      el('p',item.resource,row);
      if(item.agents){
        const details=el('details','',row);
        el('summary','查看授权范围',details);
        el('p',item.agents.map(who).join('、'),details);
      }
      if(item.superseded)el('small','对话或模型已变化，原断点不能继续。请核对已执行的步骤后重新发起。',row);
      if(item.once_only)el('small','仅限此次请求，内容变化须重新审批。',row);
      if(item.action==='cloud'){
        el('small','授权后可外发以上范围的数据，可能产生费用。',row);
        if(item.delegates?.length)
          el('p','本次主代理直接派工时也允许 '+item.delegates.map(m=>m.label).join('、')+'。不含后台任务或独立续跑。',row);
        else if(item.task?.startsWith('chat:')&&['pending','task'].includes(item.state))
          el('small','本任务仅限当前代理按上述范围多次调用模型，最长 30 分钟。新消息需要另行授权。',row);
      }
      if(item.covered_by)el('small','由同资源项目授权覆盖。撤销项目授权也会取消此断点。',row);
      else if(item.state!=='pending')el('small','撤销会中断运行中的任务，其他有效授权保留。',row);
      el('small','到期 '+new Date(item.expires*1000).toLocaleString()+' · 指纹 '+item.digest.slice(0,12),row);
      decisions(row,item);
      if(item.resumable)resumeControl(row,project,item);
    }
  }
}
async function securityCenter(page='审批',workspace=false,feedback=''){
  const project=workspace?'':selectedProject;
  const agent=project?selectedStage||'project':'project';
  const call=(cmd,args={})=>invoke('security_'+cmd,project,agent,JSON.stringify(args));
  const who=id=>displayStage(folders.get(project)?.data,id);
  const body=modal('安全中心 · '+(project||'工作区'));
  body.className='security-center';
  try{
    const state=await runControl.view(call);
    const current=()=>body.isConnected&&manager.open&&(!project||selectedProject===project);
    if(!current())return;
    const change=async(cmd,args)=>{
      if(!current())return;
      try{
        await call(cmd,args);
        await refreshApprovalChat(project);
        if(current())await securityCenter(page,workspace);
      }catch(e){if(current())reportError(e);}
    };
    const tabs=el('div','',body);
    for(const name of (project?['审批','协作','策略','记录']:['审批','策略','记录'])){
      const btn=el('button',name,tabs);btn.disabled=name===page;btn.onclick=()=>securityCenter(name,workspace);
    }
    if(selectedProject)el('button',workspace?'当前项目':'工作区审批',tabs).onclick=()=>securityCenter('审批',!workspace);
    const resume=el('button','恢复运行',tabs);resume.id='security-resume';
    resume.onclick=()=>runControl.confirmResume(call,()=>securityCenter(page,workspace));
    runControl.paint();
    if(page==='审批'){
      if(feedback)el('p',feedback,body).setAttribute('role','status');
      approvalList(body,project,state,who,change);
      if(project&&!state.stopped)projectGrantForm(body,project,state,call);
    }else if(page==='协作'&&project){
      assistancePanel(body,project,state,current,feedback);
    }else if(page==='记录'){
      for(const row of state.audit){
        const line=el('article','',body);
        el('span',`${new Date(row.at*1000).toLocaleString()} · ${row.agent==='*'?(row.project==='*'?'全局':'项目'):who(row.agent)}\n${actionNames[row.action]||row.action} · ${row.resource} · ${row.outcome}`,line);
      }
    }else{
      const scope=el('select','',body);scope.ariaLabel='策略范围';
      if(project){el('option','当前项目',scope).value='project';el('option','当前代理',scope).value='agent';}
      el('option','全局',scope).value='global';
      const mode=el('select','',body);mode.ariaLabel='安全模式';
      for(const [id,name] of Object.entries(policyModes))el('option',name,mode).value=id;
      const help=el('p','',body);
      const rules=el('section','',body);
      const impact=el('p','',body);
      impact.setAttribute('role','status');
      const save=el('button','保存策略',body);
      let version=0;
      function values(){
        return {scope:scope.value,mode:mode.value,rules:mode.value==='custom'?
          Object.fromEntries([...rules.querySelectorAll('select')].map(s=>[s.name,s.value])):{}};
      }
      async function preview(){
        const request=++version,args=values();
        save.disabled=true;
        impact.textContent='正在核对审批影响…';
        try{
          const result=await call('policy_preview',args);
          if(request!==version||!body.isConnected)return;
          const target={global:'所有项目',project:'当前项目',agent:who(agent)}[args.scope];
          impact.textContent=result.changed?
            `保存会中断${target}内的在途任务。${result.affected} 项代理审批或授权将失效，其余保留。`:
            '策略未变。运行中的任务、待审批和有效授权均保留。';
          save.disabled=!result.changed;
          save.onclick=()=>{if(request===version)return change('policy',args);};
        }catch(e){
          if(request===version&&body.isConnected)impact.textContent='无法核对影响，请重新选择策略。'+e;
        }
      }
      function fill(){
        const match=state.policies.find(p=>scope.value==='global'?p.project==='*':p.project!=='*'&&p.agent===(scope.value==='project'?'*':agent));
        mode.value=match?.mode||'standard';rules.replaceChildren();
        const values=JSON.parse(match?.rules||'{}');
        for(const [key,name] of Object.entries(actionNames)){
          if(['unknown','publish'].includes(key))continue;
          const row=el('article','',rules);el('span',`L${state.levels[key]} · ${name}`,row);
          const select=el('select','',row);select.name=key;select.ariaLabel=name;
          for(const [v,label] of Object.entries({ask:'询问',allow:'允许',deny:'拒绝'})){
            if(v==='allow'&&['share','cloud'].includes(key))continue;
            el('option',label,select).value=v;
          }
          select.value=values[key]||'ask';
          if(!select.value)select.value='ask';
        }
        mode.onchange();
      }
      rules.onchange=preview;
      mode.onchange=()=>{
        rules.hidden=mode.value!=='custom';
        help.textContent=modeImpact[mode.value]+' 云端外发须单独授权，候选副本仍按版本单次审批。';
        const global=state.policies.find(p=>p.project==='*'&&p.agent==='*');
        if(scope.value!=='global'&&mode.value==='auto'&&global&&global.mode!=='auto'){
          const effect=global.mode==='custom'?JSON.parse(global.rules||'{}').project||'ask':
            global.mode==='read'?'deny':'ask';
          if(effect!=='allow')help.textContent='全局'+policyModes[global.mode]+'策略优先。项目变更'+
            (effect==='deny'?'已被禁止。':'仍需审批，已有授权除外。')+' 保存为自主模式不会解除该限制。';
        }
        preview();
      };
      scope.onchange=fill;fill();
    }
  }catch(e){reportError(e);}
}
// Discard private previews and checkbox state as soon as this dialog closes.
manager.addEventListener?.('close',()=>{
  if(!manager.open)$('#manager-body .security-center')?.remove();
});
$('#security').onclick=()=>securityCenter();
