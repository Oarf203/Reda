function renderAssistant(box,project,stage,options) {
  const panel = el('section','',box), key = threadKey(project,stage);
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
  let provider=config.active, missingProfile=false;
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
    send.textContent=route?'发送给 '+route:missingProfile?'请重选代理模型':'请先选择模型';
    send.title=route?'':missingProfile?'原绑定配置已删除，请在代理配置中重选，或在左侧下拉框选择本次模型。':'可在左侧下拉框选择本次模型，或在模型设置中设为默认。';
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
        provider=thread.agent.effective; missingProfile=!!thread.agent.missing_profile; choice.value='';
        updateRoute();status.textContent='已跟随项目主代理模型：'+provider;
      } catch(e){status.textContent=String(e);} finally {follow.disabled=false;}
    };
  }
  async function refreshThread() {
    const thread=await invoke('thread',project,stage);
    if(!panel.isConnected)return;
    provider=thread.agent.effective; missingProfile=!!thread.agent.missing_profile; choice.value=thread.agent.profile; role.value=thread.agent.role;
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
      provider=thread.agent.effective;missingProfile=!!thread.agent.missing_profile;updateRoute();status.textContent='代理配置已保存';
    } catch(e){status.textContent=String(e);} finally {apply.disabled=false;}
  };
  save.onclick=async()=>{
    save.disabled=true;
    try {const thread=await invoke('memory',project,stage,JSON.stringify({text:notes.value,version}));version=thread.version;status.textContent='记忆已保存';}
    catch(e){status.textContent=String(e);}finally{save.disabled=false;}
  };
  send.onclick=async()=>{
    if(!question.value.trim()||pendingThreads.has(key))return;
    const sent=question.value;
    const request={provider,question:sent,...(once.value?{once:once.value}:{}),...binding.request()};
    once.value='';once.disabled=true;
    const run=beginThread(key);
    send.disabled=true;
    attach(run);
    messages.scrollTop=messages.scrollHeight;
    const timer=setInterval(()=>run.tick(),250);
    try {
      const updates=new window.__TAURI__.core.Channel();
      updates.onmessage=frame=>receiveFrame(key,run,frame);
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
      finishThread(key,run);
      if(panel.isConnected)await refreshThread().catch(e=>{status.textContent=String(e);updateRoute();});
      else if(selectedProject===project&&(selectedStage||'project')===stage)render();
    }
  };
}
