const jobLabels={queued:'排队中',running:'运行中',failed:'分析失败',done:'分析完成 · 非工序通过',
  interrupted:'已中断',cancelled:'已取消',approval_required:'等待审批',ready_to_resume:'已批准 · 待续跑',
  rejected:'审批已拒绝',expired:'审批已失效'};
// The stage key stays immutable across renumbering. Store only view preferences on disk.
class WorkspaceManager {
  constructor(){
    this.key='reda.workspace.v1';
    this.states=new Map();
    this.open=[];
    this.notices=new Map();
    this.activity=new Map();
    this.citations=new Map();
    this.composers=new Map();
    this.chatSessions=new Map();
    this.checkedSessions=new Set();
    this.scope=()=>threadKey(selectedProject,selectedStage);
    designEvents.addEventListener('progress',({detail})=>{
      if(detail.phase==='started')this.tabs();
      if(detail.phase==='finished')this.complete(detail.key,detail.failed);
    });
    $('#all-projects').onclick=()=>this.center('projects');
    $('#all-jobs').onclick=()=>this.center('jobs');
    window.addEventListener('pagehide',()=>this.leave());
  }
  state(project=selectedProject){
    if(!this.states.has(project)) this.states.set(project,{});
    return this.states.get(project);
  }
  save(){
    try {
      localStorage.setItem(this.key,JSON.stringify({current:selectedProject,open:this.open,states:[...this.states]}));
    } catch {error('无法保存工作区布局');}
  }
  start(projects){
    let initial=projects[0];
    try {
      const data=JSON.parse(localStorage.getItem(this.key)||'{}');
      for(const [name,view] of data.states||[]) if(folders.has(name)&&view&&typeof view==='object')this.states.set(name,view);
      this.open=[...new Set((data.open||[]).filter(name=>folders.has(name)))];
      if(folders.has(data.current))initial=data.current;
    } catch {this.open=[];this.states.clear();}
    if(selectedProject)this.tabs();
    else if(initial)this.go(initial);
    else render();
    this.poll();
    this.interval=setInterval(()=>{if(!document.hidden)this.poll();},12000);
  }
  leave(){
    if(!selectedProject)return;
    const state=this.state();
    state.panel=activeTab;
    state.visible=document.body.classList.contains('docked');
    state.width=document.body.style.getPropertyValue('--view-width');
    if(!folders.has(selectedProject)){
      this.states.delete(selectedProject);
      this.open=this.open.filter(p=>p!==selectedProject);
      this.notices.delete(selectedProject);
      this.activity.delete(selectedProject);
      for(const map of [drafts,this.citations,this.composers,this.chatSessions]){
        for(const key of map.keys())if(JSON.parse(key)[0]===selectedProject)map.delete(key);
      }
    }
    this.save();
  }
  enter(project,stage){
    if(project){
      const state=this.state(project);
      state.stage=stage;
      state.last=Date.now();
      if(!this.open.includes(project))this.open.push(project);
      if(/^\d+(\.\d+)?vw$/.test(state.width))document.body.style.setProperty('--view-width',state.width);
      else document.body.style.removeProperty('--view-width');
      activeTab=['files','proof','activity','learning'].includes(state.panel)?state.panel:['tasks','changes'].includes(state.panel)?'activity':'files';
      this.notices.delete(project);
      const key=this.scope();
      if(!this.checkedSessions.has(key)){
        this.checkedSessions.add(key);
        invoke('canvas_sessions',project,stage||'project','{}').then(({sessions})=>{
          if(this.scope()!==key){this.checkedSessions.delete(key);return;}
          if(sessions.some(item=>!item.current))error('检测到其他实例的立创查看会话，可在工程视图中核对并断开。');
        }).catch(()=>this.checkedSessions.delete(key));
      }
    }
    this.tabs();
    this.save();
  }
  go(project,stage=this.state(project).stage||''){
    const folder=folders.get(project);
    if(!folder)return;
    if(manager.open)manager.close();
    if(!folder.node.open){folder.activated=true;folder.node.open=true;}
    select(project,stage);
    load(project).catch(e=>{if(selectedProject===project)error(e);});
  }
  tabs(){
    const strip=$('#open-projects');
    strip.replaceChildren();
    for(const project of this.open){
      const group=el('div','',strip);
      const run=[...pendingThreads.keys()].some(key=>JSON.parse(key)[0]===project)||
        this.activity.get(project)?.jobs?.some(job=>['queued','running'].includes(job.state));
      const label=(run?'● ':this.notices.has(project)?'◆ ':'')+project;
      const tab=el('button',label,group);
      tab.title=this.notices.get(project)||project;
      tab.setAttribute('aria-current',String(project===selectedProject));
      tab.onclick=()=>this.go(project);
      const close=el('button','×',group);
      close.title='关闭标签 '+project;
      close.setAttribute('aria-label',close.title);
      close.onclick=()=>{
        this.open=this.open.filter(p=>p!==project);
        if(selectedProject===project){
          if(this.open.length)this.go(this.open.at(-1));else select('');
        }else {this.tabs();this.save();}
      };
    }
    const selected=strip.querySelector('[aria-current=true]');
    if(selected)strip.scrollLeft=selected.parentElement.offsetLeft-strip.offsetLeft;
    const count=this.notices.size;
    $('#all-jobs').textContent='全部任务'+(count?` · ${count}`:'');
  }
  complete(key,problem){
    const [name,stage]=JSON.parse(key);
    if(this.scope()!==key)this.notices.set(name,`${stage} ${problem?'请求中断':'已回复'}`);
    this.tabs();
    this.poll([name]);
  }
  async poll(names=this.open){
    for(const name of [...names]){
      if(this.pending?.has(name)||!folders.has(name))continue;
      (this.pending??=new Set()).add(name);
      try{
        const data=await invoke('workbench_status',name,'project');
        if(!folders.has(name))continue;
        const before=this.activity.get(name)?.jobs||[];
        const done=data.jobs.find(j=>!['running','queued'].includes(j.state)&&
          before.some(prior=>prior.id===j.id&&prior.state!==j.state));
        if(done)this.notices.set(name,`${done.target} · ${jobLabels[done.state]||done.state}`);
        this.activity.set(name,data);
      } catch(e){this.activity.set(name,{error:String(e)});}
      finally{this.pending.delete(name);}
    }
    this.tabs();
    if(manager.open && this.centerBody?.isConnected&&this.page==='jobs')this.paintCenter();
  }
  center(page){
    const body=modal('工作区');
    body.className='hub';
    this.centerBody=body;
    const bar=el('div','',body);
    for(const [value,label] of [['projects','项目'],['jobs','后台任务'],['models','模型分配与费用']]){
      const b=el('button',label,bar);
      b.setAttribute('aria-pressed',String(page===value));
      b.onclick=()=>this.center(value);
    }
    this.page=page;
    if(page==='models')el('button','管理模型供应商…',bar).onclick=()=>{manager.close();$('#models').click();};
    this.filter=el('input','',body);this.filter.placeholder='项目或分组';
    this.filter.oninput=()=>this.paintCenter();
    this.rows=el('div','',body);
    this.paintCenter();
    this.poll([...folders.keys()]).then(()=>{
      if(body.isConnected&&!body.querySelector('details[open],input:focus'))this.paintCenter();
    });
  }
  paintCenter(){
    if(!this.rows?.isConnected)return;
    const list=this.rows;
    list.replaceChildren();
    const query=this.filter.value.trim().toLowerCase();
    const ordered=[...folders.keys()].sort((a,b)=>Number(!!this.state(b).pin)-Number(!!this.state(a).pin)||
      (this.state(b).last||0)-(this.state(a).last||0));
    for(const name of ordered){
      const data=this.activity.get(name),view=this.state(name);
      if(!`${name} ${view.group||''}`.toLowerCase().includes(query))continue;
      const row=el('section','',list),bar=el('div','',row);
      el('button',name,bar).onclick=()=>this.go(name);
      if(view.group)el('small',view.group,bar);
      if(this.notices.has(name))el('strong',this.notices.get(name),row);
      if(this.page==='projects'){
        el('button',view.pin?'取消置顶':'置顶',bar).onclick=()=>{view.pin=!view.pin;this.save();this.paintCenter();};
        const group=el('input','',bar);group.value=view.group||'';group.placeholder='分组';group.maxLength=32;
        group.onchange=()=>{view.group=group.value.trim();this.save();};
        const stages=folders.get(name).data?.stages||[];
        el('small',`${displayStage(folders.get(name).data,view.stage||'project')} · ${stages.length?stages.filter(s=>s.status==='passed').length+'/'+stages.length+' 通过':'未展开'} · ${data?.jobs?.filter(j=>['running','queued'].includes(j.state)).length||0} 个后台任务`,row);
      }else if(!data||data.error)el('p',data?.error||'读取中…',row);
      else if(this.page==='jobs'){
        for(const key of pendingThreads.keys())if(JSON.parse(key)[0]===name){
          const stage=JSON.parse(key)[1];
          el('button',`${stage} · 正在回复`,row).onclick=()=>this.go(name,stage==='project'?'':stage);
        }
        if(!data.jobs.length)el('small','暂无后台派工',row);
        for(const job of data.jobs){
          const task=el('div','',row);
          el('button',`${displayStage(folders.get(name).data,job.target)} · ${job.provider} · ${jobLabels[job.state]||job.state}`,task).onclick=()=>this.go(name,job.target);
          el('span',job.task,task);
          const waiting=['approval_required','ready_to_resume'].includes(job.state);
          if(waiting)el('button','核对审批与续跑',task).onclick=()=>{
            this.go(name,job.target);
            if(selectedProject===name)securityCenter('审批');
          };
          if(!['done','rejected','expired'].includes(job.state)){
            const cancel=waiting||['running','queued'].includes(job.state);
            const btn=el('button',cancel?'取消':'重试',task);
            btn.onclick=async()=>{
              btn.disabled=true;
              try {await invoke(cancel?'cancel_job':'retry_job',name,'',job.id);await this.poll([name]);}
              catch(e){reportError(e);btn.disabled=false;}
            };
          }
        }
      }else{
        const agents=el('details','',row);el('summary','分配项目和工序模型',agents);
        agents.ontoggle=async()=>{
          if(!agents.open||agents.childElementCount>1)return;
          try {
            const stages=await invoke('stage_list',name);
            for(const s of [{id:'project',name:'主代理'},...stages]){
              const field=el('label',s.name,agents), dropdown=el('select','',field);
              dropdown.add(new Option(s.id==='project'?'全局默认':'跟随主代理',''));
              for(const profile of Object.keys(config.profiles))dropdown.add(new Option(profile,profile));
              dropdown.value=data.agents[s.id]||'';
              dropdown.onchange=async()=>{
                dropdown.disabled=true;
                try{
                  const {agent}=await invoke('thread',name,s.id);
                  await invoke('agent',name,s.id,JSON.stringify({profile:dropdown.value,role:agent.role}));
                  data.agents[s.id]=dropdown.value;
                  if(selectedProject===name)render();
                }catch(e){dropdown.value=data.agents[s.id]||'';reportError(e);}
                finally{dropdown.disabled=false;}
              };
            }
          }catch(e){reportError(e);}
        };
        for(const t of data.totals)el('p',`${t.provider} · ${t.model} · ${t.requests} 次 · ${t.prompt+t.completion} tokens · ${t.priced?'估算 '+t.cost.toFixed(5):'价格未知'} · ${t.requests-t.priced} 次未计价`,row);
      }
    }
    if(!list.childElementCount)el('p','没有匹配项目',list);
  }
  // Keep unsynchronised replies and legacy segment receipts out of saved layout preferences.
  chatSession(key){
    if(!this.chatSessions.has(key))this.chatSessions.set(key,{receipts:new Map()});
    return this.chatSessions.get(key);
  }
  bindComposer(key,question,composer){
    const holder=document.createElement('div');holder.className='citation';composer.prepend(holder);
    this.composers.clear();
    const paint=()=>{
      holder.replaceChildren();
      const ref=this.citations.get(key);
      if(!ref)return;
      el('span',`引用 ${ref.ref} · ${ref.snapshot.slice(0,8)}`,holder);
      const remove=el('button','×',holder);remove.title='移除器件引用';
      remove.onclick=()=>{if(remove.isConnected&&this.citations.get(key)===ref){this.citations.delete(key);paint();}};
    };
    this.composers.set(key,()=>{paint();question.focus();});
    paint();
    return {request:()=>this.citations.has(key)?{drawing:this.citations.get(key)}:{},sent:item=>{
      if(item&&item===this.citations.get(key)){this.citations.delete(key);paint();}
    }};
  }
  quote(item){
    const key=this.scope();
    this.citations.set(key,item);
    this.composers.get(key)?.();
  }
  answer(node,turn,rich=true){
    const key=this.scope();
    const results=(turn.steps||[]).filter(step=>step.tool==='board_query'&&step.status!=='stale');
    const boards=new Map();
    for(const step of results)for(const board of step.result?.boards||[]){
      if(board.file&&board.snapshot)boards.set(board.file+'#'+board.snapshot,board);
    }
    const board=boards.size===1?[...boards.values()][0]:null;
    const appendText=(target,value)=>{
      for(const text of readableChatText(value).split(/(\b[A-Za-z]{1,6}\d{1,6}(?:\.\d+)?\b)/g)){
        if(!/^[A-Za-z]{1,6}\d{1,6}(?:\.\d+)?$/.test(text)){target.append(text);continue;}
        const link=el('button',text,target);link.className='ref-link';
        link.title=board?'定位到本轮工程快照':'在当前工程查找';
        link.onclick=()=>{if(link.isConnected&&this.scope()===key)drawingTools.locate(text,board);};
      }
    };
    if(rich&&typeof archify!=='undefined')archify.answer(node,turn.answer,key,appendText);
    else appendText(node,turn.answer);
  }
  follow(key,steps){
    if(this.scope()!==key||!this.state().follow||(manager.open&&!manager.classList.contains('sheet'))||!document.body.classList.contains('docked'))return;
    const step=steps.find(s=>s.tool==='board_query'&&s.status==='completed'&&s.query&&s.result?.boards?.length===1);
    if(step)drawingTools.locate(step.query,step.result.boards[0],true);
  }
}
const workbench=new WorkspaceManager();
