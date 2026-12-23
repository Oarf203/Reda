const policyModes={read:'只读',plan:'规划',standard:'标准',auto:'自主',custom:'自定义'};
const modeImpact={
  read:'可读取、分析和派工，禁止写入项目。',
  plan:'可规划和记笔记，禁止修改副本、恢复、归档、验收、快照和共享。',
  standard:'代理修改项目时需审批，已授权的操作除外。',
  auto:'允许代理直接变更项目，包括写入草稿和运行仿真。副本、恢复、归档和共享仍需审批。',
  custom:'未指定的操作默认询问。全局、项目和代理中更严格的限制优先。'
};
const createSecurityForms=new WeakMap();
function installCreateSecurity(container=$('#create-security'),providers=config){
  container.replaceChildren();
  container.style.cssText='grid-column:1/-1;display:grid;gap:5px;min-width:0;font-size:13px;overflow-wrap:anywhere;max-height:38vh;overflow:auto';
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
    summary.textContent=drafts.checked||consent.checked?
      '本次勾选适用于主代理和创建时的全部工序，有效 30 天，可在安全中心撤销。':
      '未勾选的项目不会获得预授权。云端模型、联网检索和共享分别审批。';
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
async function securityCenter(page='审批',workspace=false){
  const project=workspace?'':selectedProject;
  const agent=project?selectedStage||'project':'project';
  const call=(cmd,args={})=>invoke('security_'+cmd,project,agent,JSON.stringify(args));
  const who=id=>displayStage(folders.get(project)?.data,id);
  const body=modal('安全中心 · '+(project||'工作区'));
  try{
    const state=await runControl.view(call);
    if(!body.isConnected)return;
    const change=async(cmd,args)=>{try{await call(cmd,args);await securityCenter(page,workspace);}catch(e){reportError(e);}};
    const tabs=el('div','',body);
    for(const name of ['审批','策略','记录']){
      const btn=el('button',name,tabs);btn.disabled=name===page;btn.onclick=()=>securityCenter(name,workspace);
    }
    if(selectedProject)el('button',workspace?'当前项目':'工作区审批',tabs).onclick=()=>securityCenter('审批',!workspace);
    const resume=el('button','恢复运行',tabs);resume.id='security-resume';
    resume.onclick=()=>runControl.confirmResume(call,()=>securityCenter(page,workspace));
    runControl.paint();
    if(page==='审批'){
      if(!state.approvals.length)el('p','暂无待审批或已授权操作',body);
      for(const item of state.approvals){
        const row=el('section','',body);
        const label=item.agents?'项目授权 · '+item.agents.length+' 个代理':who(item.agent);
        el('h3',`${label} · ${actionNames[item.action]}`,row);
        el('p',item.resource,row);
        if(item.agents){
          const details=el('details','',row);
          el('summary','查看授权范围',details);
          el('p',item.agents.map(who).join('、'),details);
        }
        if(item.once_only)el('small','仅限此次请求，内容变化须重新审批。',row);
        if(item.action==='cloud')el('small','授权后可外发以上范围的数据，可能产生费用。',row);
        if(item.state!=='pending')el('small','撤销会中断运行中的任务，其他有效授权保留。',row);
        el('small',`指纹 ${item.digest.slice(0,12)} · 到期 ${new Date(item.expires*1000).toLocaleString()}`,row);
        const buttons=el('div','',row);
        const choices=item.state==='pending'?{once:'仅一次',task:'本任务',project:'本项目当前代理 30 天',rejected:'拒绝'}:{revoked:'撤销'};
        for(const [choice,label] of Object.entries(choices)){
          if(choice==='task'&&!item.task)continue;
          if(['task','project'].includes(choice)&&item.once_only)continue;
          el('button',label,buttons).onclick=()=>change('decide',{id:item.id,choice});
        }
        if(item.resumable) resumeControl(row,project,item);
      }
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
        preview();
      };
      scope.onchange=fill;fill();
    }
  }catch(e){reportError(e);}
}
$('#security').onclick=()=>securityCenter();
