const policyModes={read:'只读',plan:'规划',standard:'标准',auto:'自主',custom:'自定义'};
const actionNames={read:'读取',analysis:'分析',dispatch:'派工',note:'记忆与配置',check:'工序验收',project:'项目变更',snapshot:'版本快照',copy:'修改工程副本',restore:'恢复副本',archive:'归档与变更决定',share:'共享经验',cloud:'云端模型',local:'本机模型',publish:'外部发布',unknown:'未登记操作'};
function securityCall(cmd,args={}){
  return invoke('security_'+cmd,selectedProject,selectedStage||'project',JSON.stringify(args));
}
function stoppedLabel(stopped){
  $('#stop-all').textContent=stopped?'已停止':'停止';
  $('#stop-all').disabled=stopped;
}
async function securityCenter(page='审批',workspace=false){
  const project=workspace?'':selectedProject;
  const call=(cmd,args={})=>invoke('security_'+cmd,project,project?selectedStage||'project':'project',JSON.stringify(args));
  const body=modal('安全中心 · '+(project||'工作区'));
  try{
    const state=await call('view');
    if(!body.isConnected)return;
    stoppedLabel(state.stopped);
    const change=async(cmd,args)=>{try{await call(cmd,args);await securityCenter(page,workspace);}catch(e){reportError(e);}};
    const tabs=el('div','',body);
    for(const name of ['审批','策略','记录']){
      const btn=el('button',name,tabs);btn.disabled=name===page;btn.onclick=()=>securityCenter(name,workspace);
    }
    if(selectedProject)el('button',workspace?'当前项目':'工作区审批',tabs).onclick=()=>securityCenter('审批',!workspace);
    if(state.stopped)el('button','恢复运行',tabs).onclick=()=>change('resume',{});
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
$('#stop-all').onclick=async()=>{
  try{await securityCall('stop');stoppedLabel(true);error('已停止新任务及后续工具调用');}
  catch(e){error(e);}
};
document.addEventListener('keydown',event=>{
  if(event.ctrlKey&&event.altKey&&event.key==='Escape'&&!event.repeat){event.preventDefault();$('#stop-all').click();}
});
securityCall('view').then(s=>stoppedLabel(s.stopped)).catch(error);
