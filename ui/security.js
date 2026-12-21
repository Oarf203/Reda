const policyModes={read:'只读',plan:'规划',standard:'标准',auto:'自主',custom:'自定义'};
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
  const call=(cmd,args={})=>invoke('security_'+cmd,project,project?selectedStage||'project':'project',JSON.stringify(args));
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
        el('h3',`${displayStage(folders.get(selectedProject)?.data,item.agent)} · ${actionNames[item.action]}`,row);
        el('p',item.resource,row);
        el('small',`指纹 ${item.digest.slice(0,12)} · 到期 ${new Date(item.expires*1000).toLocaleString()}`,row);
        const buttons=el('div','',row);
        const choices=item.state==='pending'?{once:'仅一次',task:'本任务',project:'本项目 30 天',rejected:'拒绝'}:{revoked:'撤销'};
        for(const [choice,label] of Object.entries(choices)){
          if(choice==='task'&&!item.task)continue;
          if(['task','project'].includes(choice)&&item.action==='copy'&&item.resource?.startsWith('VW '))continue;
          if(['task','project'].includes(choice)&&['archive','share','publish'].includes(item.action))continue;
          el('button',label,buttons).onclick=()=>change('decide',{id:item.id,choice});
        }
      }
    }else if(page==='记录'){
      for(const row of state.audit){
        const line=el('article','',body);
        el('span',`${new Date(row.at*1000).toLocaleString()} · ${displayStage(folders.get(selectedProject)?.data,row.agent)}\n${actionNames[row.action]||row.action} · ${row.resource} · ${row.outcome}`,line);
      }
    }else{
      const scope=el('select','',body);scope.ariaLabel='策略范围';
      if(project){el('option','当前项目',scope).value='project';el('option','当前代理',scope).value='agent';}
      el('option','全局',scope).value='global';
      const mode=el('select','',body);mode.ariaLabel='安全模式';
      for(const [id,name] of Object.entries(policyModes))el('option',name,mode).value=id;
      const rules=el('section','',body);
      function fill(){
        const match=state.policies.find(p=>scope.value==='global'?p.project==='*':p.project!=='*'&&p.agent===(scope.value==='project'?'*':selectedStage||'project'));
        mode.value=match?.mode||'standard';rules.replaceChildren();
        const values=JSON.parse(match?.rules||'{}');
        for(const [key,name] of Object.entries(actionNames)){
          if(['unknown','publish'].includes(key))continue;
          const row=el('article','',rules);el('span',`L${state.levels[key]} · ${name}`,row);
          const select=el('select','',row);select.name=key;
          for(const [v,label] of Object.entries({ask:'询问',allow:'允许',deny:'拒绝'})){
            if(v==='allow'&&['share','cloud'].includes(key))continue;
            el('option',label,select).value=v;
          }
          select.value=values[key]||'ask';
        }
        mode.onchange();
      }
      mode.onchange=()=>{rules.hidden=mode.value!=='custom';};scope.onchange=fill;fill();
      el('button','保存策略',body).onclick=()=>change('policy',{scope:scope.value,mode:mode.value,rules:mode.value==='custom'?Object.fromEntries([...rules.querySelectorAll('select')].map(s=>[s.name,s.value])):{}});
    }
  }catch(e){reportError(e);}
}
$('#security').onclick=()=>securityCenter();
