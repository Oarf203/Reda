// Historical pages are immutable. Only the visible tail receives live updates.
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
    for(const note of data.messages||[]){
      const item=el('details','',parent);
      item.className='chat-receipt';
      const from=note.sender==='project'?'主代理':displayStage(folders.get(project)?.data,note.sender);
      el('summary',`来自 ${from} · ${note.received?'已送入 #'+note.received:note.missed?'原任务已结束，未送达':'待接收'}`,item);
      el('pre',note.body,item);
    }
    if(segment.handoff){
      const h=chatRecord(segment.handoff);
      lines.push(h.next&&'交接下一步　'+h.next,h.summary||h.answer);
    }
    if(data.updated_since?.length)lines.push('交接后已更新：'+data.updated_since.join('、'));
    if(segment.checkpoint)lines.push('压缩检查点',segment.checkpoint);
    if(lines.length)el('pre',readableChatText(lines.filter(Boolean).join('\n')),parent);
    // Older archive responses contain just turns. Keep receipts seen before handoff in memory.
    const number=segment.number;
    if(!data.history_id&&data.receipts?.length)session.receipts.set(number,data.receipts);
    const box=el('div','',parent);
    const scope=scopeFor(data.history_id,number);
    function receipt(r,box){
      const item=el('section','',box), result=chatRecord(r.result);
      item.className='chat-receipt';
      el('b',`第 ${r.origin} 段派单 ${r.id} · ${displayStage(folders.get(project)?.data,r.target)}${r.resumed?' · 续跑回执':''}`,item);
      if(r.task)el('pre',r.task,item);
      workbench.answer(el('pre','',item),result,false);
      if(result.steps?.length)renderToolTrace(item,result.steps);
      if(scope)turnInspector.receipt(item,r,scope);
    }
    for(const r of data.receipts??session.receipts.get(number)??[])receipt(r,box);
    if(!data.receipt_before)return;
    const more=el('button','查看更早回执',parent),notice=el('small','',parent);
    parent.insertBefore(more,box);
    let cursor=data.receipt_before;
    more.onclick=async()=>{
      if(more.disabled||!cursor||!active())return;
      more.disabled=true;notice.textContent='';
      try{
        const page=await fetchPage(number,{receipt_before:cursor},data.history_id);
        if(!more.isConnected||!active())return;
        const older=document.createDocumentFragment();
        for(const r of page.receipts)receipt(r,older);
        const top=messages.scrollTop,height=messages.scrollHeight;
        box.prepend(older);
        cursor=page.receipt_before;more.hidden=!cursor;
        messages.scrollTop=top+Math.max(0,messages.scrollHeight-height);
      }catch(e){if(active()&&more.isConnected)notice.textContent=String(e);}
      finally{more.disabled=false;}
    };
  }
  function scopeFor(history_id,number){
    return history_id?{project,stage,number,history_id,active:()=>active()&&current?.history_id===history_id}:null;
  }
  function prependPage(view,data){
    const page=document.createDocumentFragment();
    let older;
    if(data){
      older=data.turns;
      view.before=data.before;
    }else{
      const end=view.offset;
      view.offset=Math.max(0,end-pageSize);
      older=view.turns.slice(view.offset,end);
    }
    for(const t of older)showChatTurn(page,t,view.scope);
    view.body.prepend(page);
  }
  function createView(data,number,live=false){
    const root=document.createElement('section');
    root.className='chat-segment';
    const title=el('div',`${live?'当前':'归档'}第 ${number} 段`,root);
    title.className='chat-segment-title';
    if(data.history_id)turnInspector.directory(title,scopeFor(data.history_id,number));
    const intro=el('div','',root),body=el('div','',root);
    opening(intro,data.segment||data,data);
    const view={root,intro,body,number,turns:data.turns,offset:data.turns.length,
      history_id:data.history_id,before:data.before,through:data.through,scope:scopeFor(data.history_id,number)};
    prependPage(view);
    if(!live&&!data.turns.length)el('small','本段无已完成问答',body);
    return view;
  }
  async function fetchPage(number,args={},history_id=current.history_id){
    const data=await invoke(history_id?'turn_page':'archive',project,stage,JSON.stringify({number,history_id,...args}));
    if(data.number!==number||!Array.isArray(data.turns)||(data.segment?.stage&&data.segment.stage!==stage)||
       (data.project&&data.project!==project)||(history_id&&data.history_id!==history_id))
      throw Error('归档段不匹配，请重新加载');
    if(args.before&&(data.through!==args.through||data.before&&data.before>=args.before||
        data.turns.some(t=>t.id>=args.before)))throw Error('对话分页位置不匹配，请重新加载');
    return data;
  }
  const hasMore=view=>!!(view.offset||view.before);
  const olderPage=view=>fetchPage(view.number,{before:view.before,through:view.through},view.history_id);
  function updateControls(){
    controls.hidden=!hasMore(first)&&first.number===1;
    earlier.disabled=false;
    if(controls.hidden)return;
    earlier.textContent=first.before?'查看更早消息（本段）':first.offset?'查看更早消息（本段还有 '+first.offset+' 轮）':
      '查看更早消息（第 '+(first.number-1)+' 段）';
  }
  earlier.onclick=async()=>{
    if(!active()||earlier.disabled||controls.hidden)return;
    const view=first;
    earlier.disabled=true;info.textContent='读取中…';
    try{
      const previous=!hasMore(view);
      const data=previous?await fetchPage(view.number-1):view.before?await olderPage(view):null;
      if(!active()||view!==first)return;
      const height=messages.scrollHeight,top=messages.scrollTop;
      if(previous){
        first=createView(data,data.number);
        list.prepend(first.root);
      }else prependPage(view,data);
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
          const data=await fetchPage(n);
          if(!active()||!group.isConnected)return;
          const view=createView(data,n);
          history.replaceChildren(view.root);
          const more=el('button','查看更早消息',history);
          history.prepend(more);more.hidden=!hasMore(view);
          const status=el('small','',history);
          more.onclick=async()=>{
            if(more.disabled||!active())return;
            more.disabled=true;status.textContent='';
            try{
              const page=view.before?await olderPage(view):null;
              if(!active()||!more.isConnected)return;
              prependPage(view,page);more.hidden=!hasMore(view);
            }catch(e){if(active())status.textContent=String(e);}
            finally{more.disabled=false;}
          };
        }catch(e){group.loaded=false;history.textContent='读取失败，重新展开可重试。'+String(e);}
      };
    }
  }
  return data=>{
    const number=data.segment.number;
    const last=current?.turns.at(-1);
    const gap=data.history_id&&(last?!data.turns.some(t=>t.id===last.id):data.before);
    if(current?.number!==number||current.history_id!==data.history_id||gap){
      if(current?.history_id!==data.history_id)session.receipts.clear();
      first=current=createView(data,number,true);
      list.replaceChildren(current.root);
      archiveIndex(number);
      info.textContent='';updateControls();
      return;
    }
    // Compare permanent IDs: a sliding 20-turn window stays the same length on append.
    opening(current.intro,data.segment,data);
    for(const turn of data.turns){
      if(!last||turn.id>last.id)showChatTurn(current.body,turn,current.scope);
    }
    const turns=new Map(data.turns.map(t=>[String(t.id),t]));
    for(const node of current.body.querySelectorAll('.chat-turn')){
      const label=node.querySelector('.team-tokens'),turn=turns.get(node.dataset.turn);
      if(label&&turn?.usage)label.textContent=teamUsage(turn.usage);
      if(turn)chatAnswer(node.querySelector('.chat-answer'),turn);
    }
    current.turns=data.turns;
  };
}
