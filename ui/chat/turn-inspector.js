// A separate, read-only dialog. Following an edge never selects another chat or invokes a tool.
const turnInspector=(()=>{
  const relations={answered_turn:['答复了','收到答复'],approved_turn:['批准后接续','获批后续跑'],
    resumed_from:['从中断处接续','中断后重试'],reused_from_turn:['引用已有计划'],
    sent:['发起委托'],received:['工序处理'],resumed:['续跑回传'],message:['消息已送入']};
  const states={input_required:'当时等答复',approval_required:'当时等审批',completed:'已返回',
    queued:'当时已排队',dispatch_failed:'委托未完成',error:'未完成',busy:'工序忙碌'};
  const warnings={partial:'已达本次查找上限，尚有记录未查完。',
    unavailable:'部分来源暂不可用。',incomplete:'部分历史记录无法解读。'};
  const titleFor=(scope,stage)=>displayStage(folders.get(scope.project)?.data,stage);
  const location=row=>({stage:row.stage,turn_id:row.id,number:row.number});
  function open(anchor,scope,start){
    if(!anchor.isConnected||!scope.active())return;
    const dialog=el('dialog','',document.body);dialog.className='turn-panel';
    dialog.setAttribute('aria-label','查看来路');
    const head=el('div','',dialog);head.className='turn-head';
    const back=el('button','返回',head);back.hidden=true;
    el('strong','查看来路',head);
    const close=el('button','关闭',head);
    const body=el('div','',dialog);body.className='turn-body';
    const stack=[];
    let current,seq=0;
    const active=()=>dialog.isConnected&&dialog.open&&scope.active();
    const observer=typeof MutationObserver==='undefined'?null:new MutationObserver(()=>{
      if(dialog.open&&!scope.active())dismiss();
    });
    function dispose(){
      if(!dialog.isConnected)return;
      seq++;observer?.disconnect();dialog.onclose=null;dialog.remove();
      if(anchor.isConnected&&scope.active())anchor.focus({preventScroll:true});
    }
    function dismiss(){dialog.close();dispose();}
    close.onclick=dismiss;
    // A nested modal may share a browser close request with the search dialog.
    dialog.onkeydown=event=>{
      if(event.key!=='Escape'||event.isComposing||event.defaultPrevented||
         event.ctrlKey||event.altKey||event.metaKey||event.shiftKey)return;
      event.preventDefault();event.stopPropagation();
      if(!event.repeat)dismiss();
    };
    dialog.onclose=dispose;
    dialog.showModal();
    observer?.observe(document.body,{childList:true,subtree:true});
    back.onclick=()=>{
      if(!stack.length||!active())return;
      const previous=stack.pop();
      return visit(previous.ref,false,previous.scroll);
    };
    function link(parent,item){
      const selected=item.stage===current.stage&&item.id===current.turn_id;
      const node=el(selected?'div':'button','',parent);node.className='turn-link';
      const label=item.role==='directory'?(item.has_steps?'含工具回执':'问答'):
        relations[item.role]?.[item.reverse?1:0]||'关联记录';
      const context=[label,item.step?'步骤 '+item.step:'',states[item.status],
        item.delivered?'送达第 '+item.delivered+' 段':''].filter(Boolean).join(' · ');
      el('small',context,node);
      el('b',titleFor(scope,item.stage)+' · 第 '+item.number+' 段 · #'+item.id,node);
      el('span',item.question||'查看原文',node);
      if(selected)node.setAttribute('aria-current','true');
      else node.onclick=()=>visit(location(item));
    }
    function group(task,fold){
      const box=el('section','',body);box.className='turn-task';
      const background=!!task.state;
      const panel=el('details','',box);panel.open=!fold;
      el('summary',(background?'后台任务':'同步委托')+' · '+titleFor(scope,task.target),panel);
      el('p',titleFor(scope,task.parent)+' → '+titleFor(scope,task.target),panel);
      const destination=task.delivered?'投递至第 '+task.delivered+' 段':task.retired?'旧暂停已结束':'尚无投递记录';
      el('small','来源第 '+task.origin+' 段 · '+destination,panel);
      if(background)el('p','任务状态 · '+(jobLabels[task.state]||task.state),panel);
      el('code',task.id,panel);
      if(task.origin_only)el('p','仅定位到来源段，尚未核实发起轮次。',panel);
      const pages=el('div','',panel);pages.className='turn-pages';
      const sections=new Set([task.origin,task.delivered,...task.links.map(t=>t.delivered)]);
      for(const number of sections)if(number>0){
        const owner=task.parent==='project'?'主代理':titleFor(scope,task.parent);
        el('button','浏览'+owner+'第 '+number+' 段',pages).onclick=()=>visit({stage:task.parent,number,directory:true});
      }
      for(const row of task.links)link(panel,row);
      for(const other of task.attempts||[]){
        const text=(other.previous?'上一次尝试':'后续尝试')+' · '+(jobLabels[other.state]||other.state);
        el('button',text,panel).onclick=()=>visit({stage:current.stage,dispatch_id:other.id});
      }
    }
    function directoryPage(data,scroll){
      body.replaceChildren();
      const title=el('h2',titleFor(scope,data.stage)+' · 第 '+data.number+' 段',body);
      title.tabIndex=-1;
      el('small',scope.project+' · 只读目录，按新到旧排列',body);
      if(!data.items.length)el('p','本段无已完成问答。',body);
      for(const item of data.items)link(body,{...item,role:'directory',stage:data.stage,number:data.number,
        question:item.question+(item.clipped?'…':'')});
      if(data.before)el('button','更早的问答',body).onclick=()=>visit({stage:data.stage,number:data.number,
        directory:true,through:data.through,before:data.before});
      body.scrollTop=scroll;title.focus({preventScroll:true});
    }
    function original(turn,step,valid){
      const name=titleFor(scope,turn.stage)+' · 第 '+turn.number+' 段 · #'+turn.id;
      const title=el('h2',name,body);title.tabIndex=-1;
      const date=new Date(turn.created);
      const when=Number.isFinite(date.getTime())?date.toLocaleString('zh-CN',{hour12:false}):'';
      el('small',[when,turn.provider,turn.model].filter(Boolean).join(' · '),body);
      el('p',turn.question,body).className='turn-question';
      turnDeliveries.detail(body,turn,scope,step,valid);
      const note=chatHistoryNotes[turn.history_flag];
      if(note)el('p',note,body).className='history-note';
      const details=el('details','',body);
      el('summary','当时的回复与回执',details);
      el('pre',turn.answer,details).className='turn-answer';
      if(turn.inherited)el('small','前 '+turn.inherited+' 步沿用既有回执。',details);
      if(turn.steps?.length)renderToolTrace(details,turn.steps);
      if(turn.usage?.run_tokens!=null)el('small','本轮 '+turn.usage.run_tokens+' tokens',details);
      return title;
    }
    async function visit(ref,push=true,scroll=0){
      if(!active())return;
      if(push&&current){
        stack.push({ref:current,scroll:body.scrollTop});
        if(stack.length>32)stack.shift();
      }
      current=ref;
      const ticket=++seq,valid=()=>ticket===seq&&active();
      back.hidden=!stack.length;
      const previous=stack.at(-1)?.ref;
      back.textContent=previous?.turn_id?'返回 #'+previous.turn_id:'返回';
      body.replaceChildren();
      const wait=el('p','正在读取原始记录…',body);
      wait.setAttribute('role','status');
      try{
        const {stage,step,...target}=ref;
        const data=await invoke(ref.directory?'turn_page':'turn_trace',scope.project,stage,
          JSON.stringify({...target,history_id:scope.history_id}));
        if(!valid())return;
        if(data.history_id!==scope.history_id||data.stage!==stage||
           (ref.directory&&(data.number!==ref.number||!Array.isArray(data.items)||
             (ref.before&&(data.through!==ref.through||data.items.some(t=>t.id>=ref.before)))))||
           (ref.turn_id&&(data.turn?.id!==ref.turn_id||data.turn.stage!==stage||data.turn.number!==ref.number))||
           (ref.dispatch_id&&data.tasks[0]?.id!==ref.dispatch_id))
          throw Error('来源位置不匹配，请重新打开');
        if(ref.directory){directoryPage(data,scroll);return;}
        body.replaceChildren();
        el('small',scope.project+' · 只读历史',body).className='turn-context';
        const title=data.turn?original(data.turn,step,valid):null;
        if(data.links.length)el('h3','关联问答',body);
        for(const row of data.links)link(body,row);
        data.tasks.forEach((item,index)=>group(item,index>0));
        if(data.messages.length)el('h3','代理消息',body);
        for(const row of data.messages){
          if(row.id)link(body,row);
          else el('p',row.incoming?'已接收来自 '+titleFor(scope,row.stage)+' 的消息':
            '已发往 '+titleFor(scope,row.stage)+'，尚无接收记录。',body);
        }
        if(!data.links.length&&!data.tasks.length&&!data.messages.length&&!data.warnings.length)
          el('p','没有可核实的关联轮次。',body);
        for(const key of data.warnings)el('p',warnings[key]||'部分来源暂不可用。',body).className='history-note';
        el('small','历史审批仅供查阅。当前待办与签认请在工作台核对。',body).className='turn-foot';
        body.scrollTop=scroll;
        (title||close).focus({preventScroll:true});
      }catch(e){
        if(!valid())return;
        body.replaceChildren();
        el('p','无法读取来源，'+String(e),body).setAttribute('role','alert');
        el('button','重新读取',body).onclick=()=>visit(ref,false);
      }
    }
    return visit(start);
  }
  function entry(parent,turn,scope){
    if(!scope||!scope.history_id||!turn.id)return;
    const ref={stage:scope.stage,number:scope.number,turn_id:turn.id};
    for(const item of turn.deliveries||[]){
      const box=turnDeliveries.card(parent,item);
      if(item.kind!=='preview'){
        const check=el('button','核对本版',box);
        check.onclick=()=>open(check,scope,{...ref,step:item.step});
      }
    }
    const button=el('button','查看来路',parent);button.className='turn-origin';
    button.setAttribute('aria-label','查看来路 · #'+turn.id);
    button.onclick=()=>open(button,scope,ref);
  }
  function receipt(parent,row,scope){
    const button=el('button','查看来路',parent);button.className='turn-origin';
    button.onclick=()=>open(button,scope,{stage:scope.stage,dispatch_id:row.id});
  }
  function directory(parent,scope){
    const button=el('button','本段目录',parent);button.className='turn-directory';
    button.onclick=()=>open(button,scope,{stage:scope.stage,number:scope.number,directory:true});
  }
  return {entry,receipt,directory};
})();
