// Display formatting only. Keep user input, identifiers, formulas and tool JSON intact.
function readableChatText(value){
  let fence='';
  return String(value??'').split(/\r?\n/).map(line=>{
    if(fence){
      if(line.trim()!==fence)return line;
      fence='';return '';
    }
    const start=line.match(/^\s*(`{3,}|~{3,})[\w.+-]*\s*$/);
    if(start){fence=start[1];return '';}
    if(/^\s*(?:-{3,}|_{3,}|\*{3,})\s*$/.test(line))return '';
    return line.replace(/^\s*>\s+(?![\d.+\s-])/,'').replace(/^\s*#{1,6}\s+/,'')
      .replace(/^(\s*)[-*+]\s+(?![\d.\s])/,'$1• ')
      .split(/(`[^`]+`)/g).map((part,index)=>index%2?part.slice(1,-1):part
        .replace(/(?<![\w*])\*\*(?!\s)([^*]+?)(?<!\s)\*\*(?![\w*])/g,'$1')
        .replace(/(?<!\w)__([^_]+)__(?!\w)/g,'$1')
        .replace(/(?<![\w*])\*([^\s*](?:[^*]*[^\s*])?)\*(?![\w*])/g,'$1')
        .replace(/!?\[([^[\]]+)\]\(([^()\s]+)\)/g,'$1（$2）')
      ).join('');
  }).join('\n').trim();
}

const chatHistoryNotes={
    approval_record:'当时操作暂停。当前待办请看审批卡片或安全中心。',
    unverified_approval:'这条历史回复没有对应的审批凭据，无需按原文操作。',
    unverified_dispatch:'这条历史回复没有派工回执，任务进度请看「全部任务」。',
    no_retry:'这轮没有执行工具，也没有继续前一轮操作。可取回原问题，核对后再发。',
    progress_changed:'项目进度已有变化，当前步骤请看项目顶部。'
};

function chatAnswer(box,turn){
  const notes=chatHistoryNotes;
  const flag=turn.history_flag||'';
  if(box.dataset.flag===flag)return;
  box.dataset.flag=flag;
  box.replaceChildren();
  if(notes[flag]){
    el('p',notes[flag],box).className='history-note';
    const detail=el('details','',box);
    el('summary','查看当时的回复',detail);
    workbench.answer(el('pre','',detail),turn);
  }else if(turn.provider==='Reda'&&turn.outcome?.progress_marker){
    // Display P1, P2... as workflow stages, not as PCB reference links.
    el('pre',turn.answer,box);
  }else workbench.answer(el('pre','',box),turn);
}

function streamingText(value,interrupted=false){
  const text=readableChatText(value);
  if(/待审批|等待审批|approval_required|已(?:经)?(?:入队|派工|派发|委派)|派了\s*P\d+|状态\s*[:：]?\s*queued/i.test(text))
    return interrupted?'回复已中断，相关操作未核实。':'正在核对操作记录…';
  return text;
}

function showChatTurn(parent,turn,scope=null){
  const row=el('article','',parent);
  row.className='chat-turn';row.dataset.turn=String(turn.id);
  const sender=turn.inferred_source?'历史派工匹配 · 待核对':
    ({background:'主代理派工 · 后台只读',delegate:'主代理派工'})[turn.outcome?.source]||'你';
  const author=el('div','',row);author.className='chat-author';
  el('strong',turn.id==null?sender:sender+' · #'+turn.id,author);
  if(turn.created){
    const date=new Date(turn.created);
    if(Number.isFinite(date.getTime()))el('small',date.toLocaleString('zh-CN',{hour12:false})+' · 当时记录',author);
  }
  el('pre',turn.outcome?.approved_turn?'已批准操作，接续 #'+turn.outcome.approved_turn:turn.question,row).className='chat-question';
  if(turn.outcome?.resumed_from)el('small','接续 #'+turn.outcome.resumed_from+'，沿用前 '+turn.outcome.prior_steps+' 步回执',row);
  if(turn.outcome?.answered_turn)el('small','答复 #'+turn.outcome.answered_turn+' · 当时的需求草稿，签认状态见工序',row);
  const title=turn.history_flag==='approval_record'?'Reda · 审批记录':[turn.provider,turn.model].filter(Boolean).join(' · ');
  el('strong',title||'代理',row).className='chat-provider';
  const box=el('div','',row);box.className='chat-answer';
  chatAnswer(box,turn);
  if(turn.incomplete)el('small','部分历史记录无法解读，请核对原始资料。',row);
  turnInspector.entry(row,turn,scope);
  if(turn.steps?.length)renderToolTrace(row,turn.steps);
  const u=turn.usage;
  if(!u)return;
  const p=u.prompt,c=u.cached;
  const size=p==null?'未上报':`${p} tokens${u.window?' / '+u.window+' ('+(100*p/u.window).toFixed(1)+'%)':''}`;
  const cached=c==null?'未上报':c+' tokens'+(p?' ('+(100*c/p).toFixed(1)+'%)':'');
  el('small',`末次请求上下文 ${size} · 缓存命中 ${cached}`,row);
  if(u.run_tokens!=null)el('small',` · 本轮 ${u.run_tokens} tokens`,row);
  if('team_tokens' in u){
    const total=el('small','',row);
    total.className='team-tokens';
    total.textContent=teamUsage(u);
  }
  if(Number.isFinite(u.estimated_cost))el('small',` · 估算费用 ${u.estimated_cost.toFixed(6)}`,row);
}

function teamUsage(u){
  return u.team_tokens==null?' · 团队用量不完整':
    u.team_tokens>u.run_tokens?` · 含派工共 ${u.team_tokens} tokens`:'';
}

function chatRecord(raw){
  if(typeof raw!=='string')return raw||{};
  try{return JSON.parse(raw)||{};}catch{return {answer:raw};}
}

function renderAssistant(box,project,stage,options) {
  const panel = el('section','',box), key = threadKey(project,stage);
  const master = stage === 'project';
  const session=workbench.chatSession(key), folder=folders.get(project);
  const active=()=>panel.isConnected&&workbench.scope()===key&&folders.get(project)===folder;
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
  let provider=config.active, missingProfile=false;
  const section = el('details','',options), heading=el('summary','会话分段',section);
  const handoffText=el('textarea','',section); handoffText.placeholder='交给下一段的目标、依据和下一步'; handoffText.maxLength=1500;
  const compress=el('button','压缩上下文',section), rotate=el('button','交接并新开',section);
  const archives=el('div','',section);
  const history=chatHistory(messages,archives,project,stage,session,active);
  const activity=el('small','',messages);
  activity.setAttribute('role','status');
  activity.hidden=true;
  let token,loading=false,changing=false,refreshId=0,jobTimer;
  function watchJobs(thread){
    if(jobTimer)clearTimeout(jobTimer);
    const states={queued:'排队中',running:'分析中',approval_required:'等待授权，请打开后台任务',ready_to_resume:'已获授权，等待继续'};
    const pending=(thread.active_jobs||[]).filter(row=>states[row.state]);
    activity.hidden=!pending.length;
    activity.textContent=pending.map(r=>displayStage(folder?.data,r.target)+' · '+states[r.state]).join('　');
    if(!pending.length)return;
    // Read local task states only. Never re-submit a model request to poll a worker.
    const check=async()=>{
      if(!active())return;
      if(!changing&&!loading&&!pendingThreads.has(key)&&!activeChatActions.has(key)){
        try{
          const rows=await invoke('jobs',project);
          if(!active())return;
          if(!changing&&!loading&&!pendingThreads.has(key)&&pending.some(r=>
             !rows.some(j=>j.id===r.id&&j.state===r.state))){
            await refreshThread();return;
          }
        }catch(e){activity.textContent='后台状态暂不可用，稍后重试';}
      }
      jobTimer=setTimeout(check,3000);
    };
    jobTimer=setTimeout(check,3000);
  }
  async function changeSegment(action){
    if(!active()||compress.disabled)return;
    const next=handoffText.value;
    changing=true;updateRoute();
    try{
      await invoke(action,project,stage,JSON.stringify({...token,next}));
      if(!active())return;
      if(action==='handoff'&&handoffText.value===next)handoffText.value='';
      status.textContent=action==='compress'?'已检查压缩范围':'已开始新段';
      await refreshThread();
    }
    catch(e){status.textContent=String(e);}
    finally{changing=false;updateRoute();}
  }
  compress.onclick=()=>changeSegment('compress'); rotate.onclick=()=>changeSegment('handoff');
  const memory = el('details','',options);
  el('summary',master?'项目主代理记忆':'工序记忆',memory);
  const notes = el('textarea','',memory), save = el('button','保存记忆',memory);
  notes.maxLength=8000; notes.setAttribute('aria-label','工序记忆');
  const question = el('textarea','',composer); question.placeholder=master?'与项目主代理对话…':'与工序代理对话…'; question.maxLength=8000;
  question.value=drafts.get(key)||'';
  question.oninput=()=>{if(active())drafts.set(key,question.value);};
  question.setAttribute('aria-label',master?'项目消息':'工序消息');
  const outgoing=el('article','',messages);
  outgoing.className='chat-outgoing';outgoing.hidden=true;
  el('strong','你',outgoing);
  const sentText=el('pre','',outgoing), routeText=el('strong','',outgoing);
  const liveTools=el('section','',outgoing);
  liveTools.className='live-tools';liveTools.hidden=true;
  const response=el('pre','',outgoing), traces=el('div','',outgoing);
  const problem=el('p','',outgoing), retry=el('button','重试',outgoing);
  problem.setAttribute('role','alert');retry.className='chat-retry';retry.hidden=true;
  const send = el('button','发送给 '+provider,composer), status = el('pre','',messages);
  status.setAttribute('role','status');
  const reload=el('button','重新加载对话',messages);reload.hidden=true;
  const resume=el('button','从中断处继续',messages);resume.hidden=true;
  const restore=el('button','将原问题放回输入框',messages);restore.hidden=true;
  function showRestore(thread){
    const latest=thread.turns.at(-1);
    const turn=thread.restore_question_turn&&thread.turns.slice(-2).find(t=>t.id===thread.restore_question_turn);
    restore.hidden=!turn?.question||!!turn.steps?.length||!!turn.outcome?.source||
      !!turn.outcome?.approved_turn||!!turn.outcome?.answered_turn||!!turn.outcome?.resumed_from;
    restore.onclick=()=>{
      if(restore.hidden||!active()||token?.last!==latest.id||loading||changing||
         pendingThreads.has(key)||activeChatActions.has(key))return;
      if(question.value)status.textContent='输入框已有草稿，已保留。';
      else{
        question.value=turn.question;question.oninput();
        status.textContent='请核对原问题，确认后再发送。';
      }
      question.focus();
    };
  }
  const sharedRecovery=el('article','',messages);sharedRecovery.hidden=true;
  function showSharedRecovery(turn){
    const change=turn?.outcome?.shared_change;
    sharedRecovery.replaceChildren();
    sharedRecovery.hidden=!(turn?.outcome?.reason==='snapshot_changed'&&change);
    if(sharedRecovery.hidden)return;
    const view=el('button','查看变化',sharedRecovery);
    const content=el('div','',sharedRecovery);
    view.onclick=async()=>{
      if(!active()||!view.isConnected||view.disabled)return;
      view.disabled=true;
      try{
        const data=await invoke('shared_status',project,stage);
        if(!active()||!view.isConnected)return;
        content.replaceChildren();
        const current=data.records.find(r=>r.key===change.key);
        if(current)el('p',current.key+'　原 v'+change.previous+' → 当前 v'+current.version+'　'+current.value,content);
        else if(change.key)el('p',change.key+' 原 v'+change.previous+'，请重新查询当前记录。',content);
        const pending=data.changes.filter(c=>c.status==='review').flatMap(c=>c.pending)
          .filter(([s])=>master||s===stage).map(([s,k])=>displayStage(folder?.data,s)+' / '+k);
        el('p','当前待复核　'+([...new Set(pending)].join('、')||'无'),content);
      }catch(e){content.textContent=String(e);}
      finally{view.disabled=false;}
    };
    if(turn.outcome.source)return;
    const retryNew=el('button','按新版重新生成',sharedRecovery);
    el('small','先准备新消息，核对后发送。已完成的操作不会自动重放。',sharedRecovery);
    retryNew.onclick=()=>{
      if(!active()||!retryNew.isConnected||token?.last!==turn.id||loading||changing||
         pendingThreads.has(key)||activeChatActions.has(key))return;
      if(question.value){
        status.textContent='输入框已有草稿，请先处理这份草稿。';question.focus();return;
      }
      const hint='请重新查询并核对当前生效的共享输入，更新已过期的引用，再按新版重新生成。先核对已有回执，勿重复写入或代签。';
      const original=turn.outcome.resumed_from||turn.outcome.answered_turn?'':turn.question;
      const request=hint+'\n原任务（旧版参数以当前生效记录为准）\n'+original;
      question.value=original&&request.length<=question.maxLength?request:hint+'请接续第 '+turn.id+' 轮的任务。';
      question.oninput();question.focus();
    };
  }
  resume.className='chat-resume';
  resume.onclick=async()=>{
    const previous=token;
    if(resume.hidden||resume.disabled||!previous?.retry)return;
    if(!await refreshThread()||!active()||resume.hidden||token.retry!==previous.retry||
       token.number!==previous.number||token.last!==previous.last)return;
    return submit({provider,question:'重试',retry_turn:previous.retry},true);
  };
  reload.onclick=()=>refreshThread();
  const once=el('select','',composer);
  once.setAttribute('aria-label','仅本次使用模型');
  once.add(new Option('本次跟随代理',''));
  for(const name of Object.keys(config.profiles))once.add(new Option(name,name));
  composer.insertBefore(once,send);
  if(typeof archify!=='undefined')archify.bind(box.querySelector('.chat-toolbar')||composer,key,active);
  const atBottom=()=>messages.scrollHeight-messages.clientHeight-messages.scrollTop<50;
  function routeSnapshot(request){
    const profile=config.profiles[request.once||request.provider];
    if(!profile)return null;
    const {binding,model,base_url,protocol,data_scope,tool_mode,fallback}=profile;
    return JSON.stringify([binding,model,base_url,protocol,data_scope,tool_mode,fallback]);
  }
  function canRetry(result){
    return result?.error&&!result.steps.size&&!result.request.retry_turn&&token&&result.token.number===token.number&&result.token.last===token.last&&
      result.request.provider===provider&&result.route&&result.route===routeSnapshot(result.request);
  }
  function updateRoute(){
    const route=once.value||provider;
    send.textContent=route?'发送给 '+route:missingProfile?'请重选代理模型':'请先选择模型';
    send.title=route?'':missingProfile?'原绑定配置已删除，请在代理配置中重选，或在左侧下拉框选择本次模型。':'可在左侧下拉框选择本次模型，或在模型设置中设为默认。';
    once.disabled=!token||loading||changing||pendingThreads.has(key)||activeChatActions.has(key);
    actions.busy(once.disabled);
    compress.disabled=rotate.disabled=apply.disabled=once.disabled;
    if(follow)follow.disabled=once.disabled;
    retry.disabled=once.disabled||!canRetry(session.result);
    resume.disabled=once.disabled;
    send.disabled=!route||once.disabled;
  }
  once.onchange=updateRoute;
  const binding=workbench.bindComposer(key,question,composer);
  const actions=chatActions(messages,project,stage,session,active,respond);
  function ready(item){
    const owner=threadKey(project,item.agent);
    return active()&&token&&!loading&&!changing&&!pendingThreads.has(key)&&!pendingThreads.has(owner)&&
      !activeChatActions.has(key)&&!activeChatActions.has(owner);
  }
  visibleChat={project,stage,active,ready,respond,refresh:()=>refreshThread(true)};
  async function respond(item,payload){
    const owner=threadKey(project,item.agent);
    if(!ready(item))return;
    const busy={};
    activeChatActions.set(key,busy);activeChatActions.set(owner,busy);
    changing=true;updateRoute();
    status.textContent=payload?.choice==='rejected'?'正在拒绝操作…':
      payload?.choice==='dismiss'?'正在取消询问…':'正在核对版本并继续任务…';
    let message='',run,timer;
    try{
      let result;
      if(['rejected','dismiss'].includes(payload?.choice)){
        result=await invoke('chat_respond',project,item.agent,JSON.stringify({id:item.id,...payload}));
      }else{
        const started=performance.now();
        run=beginThread(key);
        run.request={provider:item.route||provider,question:payload?.answers?'已答复，继续任务':'继续已批准的任务'};
        run.started=started;
        attach(run);
        timer=setInterval(()=>run.tick(),250);
        const updates=new window.__TAURI__.core.Channel();
        updates.onmessage=frame=>{
          if(item.agent===stage||frame.tool_progress)receiveFrame(key,run,frame);
        };
        result=await window.__TAURI__.core.invoke('ask_stream',{project,stage:item.agent,updates,
          action:payload?'chat_respond':'continue_run',artifact:payload?JSON.stringify({id:item.id,...payload}):item.id});
      }
      message=result.rejected?'已拒绝，未执行该操作。':result.dismissed?'已取消询问。':
        item.agent!==stage&&!result.awaiting_input&&!result.resumable?'工序已返回，请查看续跑回执。':'';
      if(project===selectedProject&&typeof refreshDeliverables==='function')
        await refreshDeliverables(project,result).catch(error);
    }catch(e){message=String(e);if(run)run.error=message;}
    finally{
      if(run){
        clearInterval(timer);finishThread(key,run);
        if(active())outgoing.hidden=true;
      }
      activeChatActions.delete(key);activeChatActions.delete(owner);
      changing=false;
      if(active()){
        status.textContent=message;
        await refreshThread(true);
      }
      if(busy.refresh)await busy.refresh();
      updateRoute();
    }
  }
  if(activeChatActions.has(key))activeChatActions.get(key).refresh=()=>refreshThread(true);
  function showRequest(request){
    outgoing.hidden=false;
    sentText.textContent=request.question;
    routeText.textContent=(request.once||request.provider)+(request.drawing?' · 引用 '+request.drawing.ref:'');
    response.textContent='';problem.textContent='';traces.replaceChildren();
    retry.hidden=true;liveTools.hidden=true;liveTools.replaceChildren();
  }
  function showResult(){
    const result=session.result;
    if(!result){
      outgoing.hidden=true;liveTools.hidden=true;liveTools.replaceChildren();
      response.textContent=sentText.textContent=problem.textContent='';traces.replaceChildren();
      retry.hidden=true;
      return;
    }
    showRequest(result.request);
    if(result.error){
      showLiveTools(liveTools,result);
      response.textContent=streamingText(result.text,true);
      problem.textContent='请求中断，'+result.error;
      if(result.steps.size)problem.textContent+='。请先核对已执行的工具，避免重复写入。';
      else if(token&&!result.request.retry_turn&&!canRetry(result))problem.textContent+='。对话或模型已变化，请核对后再发。';
      retry.hidden=!canRetry(result);
    }else{
      if(result.reply.preserved_turn){
        routeText.textContent=result.reply.model+' · 临时显示，原任务仍可处理';
        response.textContent=result.reply.answer;
      }else workbench.answer(response,result.reply);
      if(result.reply.steps?.length)renderToolTrace(traces,result.reply.steps);
    }
  }
  function attach(run){
    showRequest(run.request);
    run.paint=(toolsChanged=true)=>{
      if(!active())return;
      const scroll=atBottom();
      if(toolsChanged)showLiveTools(liveTools,run);
      response.textContent=run.text?streamingText(run.text):run.steps.size?'':'等待模型回复…';
      if(scroll)messages.scrollTop=messages.scrollHeight;
    };
    run.tick=()=>{
      if(!active())return;
      updateClocks(liveTools);
      if(run.started!=null){
        const working=[...run.steps.values()].some(s=>s.phase!=='finished');
        status.textContent=(working?'正在执行工具':run.text?'正在接收回复':'正在等待模型')+
          ' · '+Math.floor((performance.now()-run.started)/1000)+' 秒';
      }
    };
    // A re-mounted panel owns completion, even if the original panel has been removed.
    run.refresh=()=>{
      if(!active())return;
      if(run.error){
        const scroll=atBottom();
        showResult();
        if(scroll)messages.scrollTop=messages.scrollHeight;
      }
      return refreshThread();
    };
    run.paint();
  }
  if(pendingThreads.has(key))attach(pendingThreads.get(key));
  else showResult();
  let version,notesEdited=false,roleEdited=false,modelEdited=false;
  notes.oninput=()=>{notesEdited=true;};
  role.oninput=()=>{roleEdited=true;};
  choice.onchange=()=>{modelEdited=true;};
  const follow = master ? null : el('button','跟随主代理模型（Ctrl+Shift+M）',options);
  if(follow){
    follow.id='follow-project-model';
    follow.setAttribute('aria-keyshortcuts','Control+Shift+M');
    follow.onclick=()=>configure({inherit_only:true});
  }
  function setAgent(agent){
    provider=agent.effective;missingProfile=!!agent.missing_profile;
    if(!modelEdited)choice.value=agent.profile;
    if(!roleEdited)role.value=agent.role;
  }
  async function configure(payload){
    if(!active()||apply.disabled)return;
    changing=true;updateRoute();
    try{
      const {agent}=await invoke('agent',project,stage,JSON.stringify(payload));
      if(!active())return;
      if(payload.inherit_only||choice.value===payload.profile)modelEdited=false;
      if(role.value===payload.role)roleEdited=false;
      const changed=provider!==agent.effective||missingProfile!==!!agent.missing_profile;
      setAgent(agent);
      if(changed&&(!await refreshThread()||!active()))return;
      status.textContent=payload.inherit_only?'已跟随项目主代理模型：'+provider:'代理配置已保存';
    }catch(e){status.textContent=String(e);}
    finally{changing=false;updateRoute();}
  }
  apply.onclick=()=>configure({profile:choice.value,role:role.value});
  save.onclick=async()=>{
    if(!active()||save.disabled)return;
    const text=notes.value;
    save.disabled=true;
    try{
      const thread=await invoke('memory',project,stage,JSON.stringify({text,version}));
      version=thread.version;notesEdited=notes.value!==text;
      status.textContent=notesEdited?'已保存提交的记忆，后续修改尚未保存':'记忆已保存';
    }catch(e){status.textContent=String(e);}finally{save.disabled=false;}
  };
  async function refreshThread(reveal=false){
    if(!active())return false;
    const id=++refreshId;
    loading=true;reload.disabled=true;updateRoute();
    try{
      const thread=await invoke('thread',project,stage,JSON.stringify({page:true}));
      if(!active()||id!==refreshId)return false;
      const seg=thread.segment;
      if((seg.stage&&seg.stage!==stage)||(thread.project&&thread.project!==project))throw Error('会话项目或工序不匹配');
      const scroll=reveal||!token||seg.number!==token.number||atBottom();
      setAgent(thread.agent);
      history(thread);
      watchJobs(thread);
      actions(thread.pending);
      token={number:seg.number,last:thread.turns.at(-1)?.id??seg.start_id,retry:thread.retry_turn};
      resume.hidden=!token.retry||token.retry!==token.last;
      showRestore(thread);
      showSharedRecovery(thread.turns.at(-1));
      heading.textContent=`当前第 ${seg.number} 段 · 历史 ${seg.number-1} 段`;
      notes.placeholder=thread.sections.join('\n');
      if(!notesEdited)notes.value=thread.memory;
      if(!notesEdited||version==null)version=thread.version;
      save.disabled=false;
      if(!reload.hidden)status.textContent='';
      reload.hidden=true;
      if(!pendingThreads.has(key)){
        const result=session.result;
        // The transport can fail after the new turn was committed. Never replay a saved reply.
        if(result?.reply?.preserved_turn){
          const last=result.reply.preserved_turn;
          if(token.number!==result.token.number||token.last!==last||
             (token.retry!==last&&!thread.pending?.some(p=>p.kind==='approval'&&p.agent===stage&&p.turn===last)))
            delete session.result;
        }else if(result&&thread.turns.some(t=>t.id>result.token.last&&t.question===result.request.question)){
          delete session.result;
        }else if(result?.reply){
          status.textContent='已收到回复，历史记录尚未同步。';
          reload.hidden=false;
        }
        showResult();
      }
      if(scroll){
        messages.scrollTop=messages.scrollHeight;
        if(session.result?.reply?.preserved_turn)outgoing.scrollIntoView?.({block:'nearest'});
        else actions.reveal();
      }
      return true;
    }catch(e){
      if(!active()||id!==refreshId)return false;
      const scroll=atBottom();
      token=null;
      if(!pendingThreads.has(key))showResult();
      status.textContent='对话加载失败，'+String(e);
      reload.hidden=false;
      if(scroll)messages.scrollTop=messages.scrollHeight;
      return false;
    }finally{
      if(id===refreshId){loading=false;reload.disabled=false;updateRoute();}
    }
  }
  async function submit(request,retrying=false){
    if(!active()||!token||loading||changing||pendingThreads.has(key)||activeChatActions.has(key))return;
    const route=routeSnapshot(request),run=beginThread(key);
    run.request=request;run.token=token;
    delete session.result;
    if(!retrying){
      // Consume this draft synchronously. A later input, even the same string, is a new draft.
      drafts.delete(key);question.value='';once.value='';
      binding.sent(request.drawing);
    }
    status.textContent='';
    updateRoute();attach(run);
    messages.scrollTop=messages.scrollHeight;
    question.focus();
    const timer=setInterval(()=>run.tick(),250);
    let reply;
    try{
      const updates=new window.__TAURI__.core.Channel();
      updates.onmessage=frame=>receiveFrame(key,run,frame);
      reply=await window.__TAURI__.core.invoke('ask_stream',{project,stage,artifact:JSON.stringify(request),updates});
    }catch(e){
      run.error=String(e)||'未收到回复';
    }finally{
      clearInterval(timer);
      if(pendingThreads.get(key)===run){
        session.result={request,route,token:run.token,reply,error:run.error,text:run.text,steps:run.steps};
        try{
          if(reply&&folders.get(project)===folder){
            workbench.follow(key,reply.steps||[]);
            if((reply.steps?.length||reply.resumable)&&typeof refreshDeliverables==='function')
              await refreshDeliverables(project,reply);
          }
        }catch(e){error(e);}
        finally{
          finishThread(key,run);
          await run.refresh();
        }
      }
    }
  }
  send.onclick=()=>{
    if(send.disabled||!question.value.trim())return;
    return submit({provider,question:question.value,...(once.value?{once:once.value}:{}),...binding.request()});
  };
  retry.onclick=async()=>{
    const failed=session.result;
    if(!active()||retry.disabled||!canRetry(failed))return;
    if(!await refreshThread()||!active()||session.result!==failed||!canRetry(failed))return;
    return submit(failed.request,true);
  };
  save.disabled=true;
  refreshThread();
}
