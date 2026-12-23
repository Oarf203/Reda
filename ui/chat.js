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

function showChatTurn(parent,turn){
  const row=el('article','',parent);
  row.className='chat-turn';
  el('strong',turn.id==null?'你':'你 · #'+turn.id,row);
  el('pre',turn.question,row);
  el('strong',[turn.provider,turn.model].filter(Boolean).join(' · ')||'代理',row);
  workbench.answer(el('pre','',row),turn);
  if(turn.steps?.length)renderToolTrace(row,turn.steps);
  const u=turn.usage;
  if(!u)return;
  const p=u.prompt,c=u.cached;
  const size=p==null?'未上报':`${p} tokens${u.window?' / '+u.window+' ('+(100*p/u.window).toFixed(1)+'%)':''}`;
  const cached=c==null?'未上报':c+' tokens'+(p?' ('+(100*c/p).toFixed(1)+'%)':'');
  el('small',`末次请求上下文 ${size} · 缓存命中 ${cached}`,row);
  if(u.run_tokens!=null)el('small',` · 本轮 ${u.run_tokens} tokens`,row);
  if(Number.isFinite(u.estimated_cost))el('small',` · 估算费用 ${u.estimated_cost.toFixed(6)}`,row);
}

function chatRecord(raw){
  if(typeof raw!=='string')return raw||{};
  try{return JSON.parse(raw)||{};}catch{return {answer:raw};}
}

function chatHistory(messages,archives,project,stage,session,active){
  const pageSize=20;
  const controls=el('div','',messages), earlier=el('button','查看更早消息',controls);
  const info=el('small','',controls), list=el('div','',messages);
  controls.className='chat-history';controls.hidden=true;
  info.setAttribute('role','status');
  let first,current;

  function opening(parent,segment,data){
    parent.replaceChildren();
    const lines=[];
    if(segment.handoff){
      const h=chatRecord(segment.handoff);
      lines.push(h.next&&'交接下一步　'+h.next,h.summary||h.answer);
    }
    if(data.updated_since?.length)lines.push('交接后已更新：'+data.updated_since.join('、'));
    if(segment.checkpoint)lines.push('压缩检查点',segment.checkpoint);
    if(lines.length)el('pre',readableChatText(lines.filter(Boolean).join('\n')),parent);
    // Older archive responses contain just turns. Keep receipts seen before handoff in memory.
    const number=segment.number;
    if(data.receipts?.length)session.receipts.set(number,data.receipts);
    for(const r of data.receipts??session.receipts.get(number)??[]){
      const item=el('section','',parent), result=chatRecord(r.result);
      item.className='chat-receipt';
      el('b',`第 ${r.origin} 段派单 ${r.id} · ${displayStage(folders.get(project)?.data,r.target)}${r.resumed?' · 续跑回执':''}`,item);
      if(r.task)el('pre',r.task,item);
      workbench.answer(el('pre','',item),result,false);
      if(result.steps?.length)renderToolTrace(item,result.steps);
    }
  }
  function prependPage(view){
    const end=view.offset;
    view.offset=Math.max(0,end-pageSize);
    const page=document.createDocumentFragment();
    for(const t of view.turns.slice(view.offset,end))showChatTurn(page,t);
    view.body.prepend(page);
  }
  function createView(data,number,live=false){
    const root=document.createElement('section');
    root.className='chat-segment';
    const title=el('div',`${live?'当前':'归档'}第 ${number} 段`,root);
    title.className='chat-segment-title';
    const intro=el('div','',root),body=el('div','',root);
    opening(intro,data.segment||data,data);
    const view={root,intro,body,number,turns:data.turns,offset:data.turns.length};
    prependPage(view);
    if(!live&&!data.turns.length)el('small','本段无已完成问答',body);
    return view;
  }
  async function archive(number){
    const data=await invoke('archive',project,stage,JSON.stringify({number}));
    if(data.number!==number||!Array.isArray(data.turns)||(data.segment?.stage&&data.segment.stage!==stage)||
      (data.project&&data.project!==project))throw Error('归档段不匹配，请重新加载');
    return data;
  }
  function updateControls(){
    controls.hidden=!first.offset&&first.number===1;
    earlier.disabled=false;
    if(controls.hidden)return;
    earlier.textContent=first.offset?`查看更早消息（本段还有 ${first.offset} 轮）`:`查看更早消息（第 ${first.number-1} 段）`;
  }
  earlier.onclick=async()=>{
    if(!active()||earlier.disabled||controls.hidden)return;
    const view=first;
    earlier.disabled=true;info.textContent='读取中…';
    try{
      const data=view.offset?null:await archive(view.number-1);
      if(!active()||view!==first)return;
      const height=messages.scrollHeight,top=messages.scrollTop;
      if(data){
        first=createView(data,data.number);
        list.prepend(first.root);
      }else prependPage(view);
      info.textContent='';updateControls();
      // Reveal one viewport of older text, retaining the reading position if the user moved on.
      const shift=top<50?messages.clientHeight*0.8:0;
      messages.scrollTop=top+Math.max(0,messages.scrollHeight-height-shift);
    }catch(e){
      if(active()&&view===first){info.textContent=String(e);updateControls();}
    }
  };
  function archiveIndex(number){
    archives.replaceChildren();
    for(let n=number-1;n>0;n--){
      const group=el('details','',archives);
      el('summary','归档第 '+n+' 段',group);
      const history=el('div','',group);
      group.ontoggle=async()=>{
        if(!group.open||!active()||group.loaded)return;
        group.loaded=true;history.textContent='读取中…';
        try{
          const data=await archive(n);
          if(!active()||!group.isConnected)return;
          const view=createView(data,n);
          history.replaceChildren(view.root);
          const more=el('button','查看更早消息',history);
          history.prepend(more);more.hidden=!view.offset;
          more.onclick=()=>{prependPage(view);more.hidden=!view.offset;};
        }catch(e){group.loaded=false;history.textContent='读取失败，重新展开可重试。'+String(e);}
      };
    }
  }
  return data=>{
    const number=data.segment.number;
    if(current?.number!==number){
      first=current=createView(data,number,true);
      list.replaceChildren(current.root);
      archiveIndex(number);
      info.textContent='';updateControls();
      return;
    }
    // Completed turns are immutable. Append only new ones to preserve expanded traces and old pages.
    opening(current.intro,data.segment,data);
    for(const turn of data.turns.slice(current.turns.length))showChatTurn(current.body,turn);
    current.turns=data.turns;
  };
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
  let token,loading=false,changing=false,refreshId=0;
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
    return result?.error&&token&&result.token.number===token.number&&result.token.last===token.last&&
      result.request.provider===provider&&result.route&&result.route===routeSnapshot(result.request);
  }
  function updateRoute(){
    const route=once.value||provider;
    send.textContent=route?'发送给 '+route:missingProfile?'请重选代理模型':'请先选择模型';
    send.title=route?'':missingProfile?'原绑定配置已删除，请在代理配置中重选，或在左侧下拉框选择本次模型。':'可在左侧下拉框选择本次模型，或在模型设置中设为默认。';
    once.disabled=!token||loading||changing||pendingThreads.has(key);
    compress.disabled=rotate.disabled=apply.disabled=once.disabled;
    if(follow)follow.disabled=once.disabled;
    retry.disabled=once.disabled||!canRetry(session.result);
    send.disabled=!route||once.disabled;
  }
  once.onchange=updateRoute;
  const binding=workbench.bindComposer(key,question,composer);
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
      response.textContent=readableChatText(result.text);
      problem.textContent='请求中断，'+result.error;
      if(result.steps.size)problem.textContent+='。请先核对已执行的工具，再决定是否重试。';
      if(token&&!canRetry(result))problem.textContent+='。对话或模型已变化，请核对后再发。';
      retry.hidden=!canRetry(result);
    }else{
      workbench.answer(response,result.reply);
      if(result.reply.steps?.length)renderToolTrace(traces,result.reply.steps);
    }
  }
  function attach(run){
    showRequest(run.request);
    run.paint=(toolsChanged=true)=>{
      if(!active())return;
      const scroll=atBottom();
      if(toolsChanged)showLiveTools(liveTools,run);
      response.textContent=run.text?readableChatText(run.text):run.steps.size?'':'等待模型回复…';
      if(scroll)messages.scrollTop=messages.scrollHeight;
    };
    run.tick=()=>{if(active())updateClocks(liveTools);};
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
      setAgent(agent);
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
  async function refreshThread(){
    if(!active())return false;
    const id=++refreshId;
    loading=true;reload.disabled=true;updateRoute();
    try{
      const thread=await invoke('thread',project,stage);
      if(!active()||id!==refreshId)return false;
      const seg=thread.segment;
      if((seg.stage&&seg.stage!==stage)||(thread.project&&thread.project!==project))throw Error('会话项目或工序不匹配');
      const scroll=!token||seg.number!==token.number||atBottom();
      setAgent(thread.agent);
      history(thread);
      token={number:seg.number,last:thread.turns.at(-1)?.id??seg.start_id};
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
        if(result&&thread.turns.some(t=>t.id>result.token.last&&t.question===result.request.question)){
          delete session.result;
        }else if(result?.reply){
          status.textContent='已收到回复，历史记录尚未同步。';
          reload.hidden=false;
        }
        showResult();
      }
      if(scroll)messages.scrollTop=messages.scrollHeight;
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
    if(!active()||!token||loading||changing||pendingThreads.has(key))return;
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
        finishThread(key,run);
        await run.refresh();
      }
    }
    if(reply&&folders.get(project)===folder){
      workbench.follow(key,reply.steps||[]);
      if(reply.steps?.length||reply.resumable){
        if(typeof refreshDeliverables==='function')refreshDeliverables(project,reply).catch(error);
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
