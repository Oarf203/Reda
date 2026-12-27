// Only the local dashboard's live checkpoint projection creates interactive controls.
// Tool text, archived turns and model-provided labels are always plain text.
const activeChatActions=new Map();

function chatActions(messages,project,stage,session,active,run){
  const box=el('div','',messages);
  box.className='chat-actions';
  box.setAttribute('aria-label','待你处理');
  const drafts=session.questions??=new Map();
  let items=[],locked=false;
  const paused=new Set();
  function busy(value){
    locked=value;
    box.setAttribute('aria-busy',String(value));
    if(!value){
      for(const control of paused)control.disabled=false;
      paused.clear();
      return;
    }
    for(const tag of ['button','textarea'])for(const node of box.querySelectorAll(tag)){
      if(!node.disabled){paused.add(node);node.disabled=true;}
    }
  }
  function details(panel,label){
    const group=el('details','',panel);
    el('summary',label,group);
    group.ontoggle=()=>{
      if(group.open&&panel.isConnected)
        panel.scrollIntoView({block:panel.offsetHeight<=messages.clientHeight?'nearest':'start'});
    };
    return group;
  }
  function action(parent,label,fn,style=''){
    const b=el('button',label,parent);
    b.type='button';b.className=style;
    b.onclick=()=>{if(!b.disabled&&active()&&b.isConnected)return fn();};
    return b;
  }
  function line(parent){
    const row=el('div','',parent);row.className='chat-action-row';return row;
  }
  function ask(panel,item,send,header){
    const state=drafts.get(item.id)??{page:0,values:{},custom:{},folded:false};
    drafts.set(item.id,state);
    const qs=item.questions;
    const last=state.page===qs.length-1;
    const q=qs[state.page], id=q.id;
    if(qs.length>1)el('b',(state.page+1)+' / '+qs.length,header);
    if(state.folded){
      el('span',q.question,header);
      action(header,'继续回答',()=>{state.folded=false;paint();},'primary');
      return;
    }
    action(header,'稍后再答',()=>{state.folded=true;paint();},'link');
    el('h3',q.question,panel);
    const note=[q.impact,q.reason&&(q.recommended?'推荐「'+q.recommended+'」 · ':'')+q.reason].filter(Boolean);
    if(note.length)el('p',note.join(/[。！？]$/.test(note[0])?' ':'。'),panel);
    const options=q.options||[];
    if(options.some(o=>o.description)){
      const compare=details(panel,'对比方案');
      for(const o of options){
        const row=el('div','',compare);
        el('b',o.label,row);el('span',o.description||'未提供说明',row);
      }
    }
    const row=line(panel);
    const chosen=state.values[id]?.selected||[];
    const custom=state.custom[id]!=null||!options.length;
    function next(value){
      state.values[id]=value;
      if(last)return send({answers:state.values});
      state.page++;paint();
    }
    for(const [i,option] of options.entries()){
      const selected=chosen.includes(i);
      const label=(selected?'✓ ':'')+option.label+(option.label===q.recommended?' · 推荐':'');
      const b=action(row,label,()=>{
        delete state.custom[id];
        if(!q.multi)return next({selected:[i]});
        state.values[id]={selected:selected?chosen.filter(n=>n!==i):[...chosen,i]};
        paint();
      },option.label===q.recommended&&!q.multi?'primary':'');
      b.setAttribute('aria-pressed',String(selected));
      if(option.label===q.recommended&&!q.multi&&!custom){
        b.setAttribute('aria-keyshortcuts','Control+Enter');
        b.title='在这张问题卡片内按 Ctrl+Enter 选择推荐项';
        panel.onkeydown=e=>{
          if(e.key==='Enter'&&e.ctrlKey&&!e.isComposing&&!e.repeat&&!b.disabled){
            e.preventDefault();e.stopPropagation();b.click();
          }
        };
      }
    }
    if(options.length)action(row,'自定义',()=>{
      state.custom[id]??='';delete state.values[id];paint();
      box.querySelectorAll('textarea').forEach(node=>{if(node.dataset.question===item.id)node.focus();});
    });
    let field;
    if(custom){
      field=el('textarea','',panel);field.value=state.custom[id]??'';
      field.rows=2;field.maxLength=500;field.dataset.question=item.id;
      field.placeholder='输入你的要求';field.setAttribute('aria-label',q.question);
    }
    const nav=state.page||custom||q.multi?line(panel):row;
    if(state.page)action(nav,'上一题',()=>{state.page--;paint();});
    if(custom||q.multi){
      const submit=action(nav,last?'提交并继续':'下一题',()=>{
        if(custom)return next({text:field.value.trim()});
        return next({selected:chosen});
      },'primary');
      submit.disabled=custom?!field.value.trim():!chosen.length;
      if(field){
        field.oninput=()=>{state.custom[id]=field.value;submit.disabled=!field.value.trim();};
        field.onkeydown=e=>{
          if(e.key==='Enter'&&e.ctrlKey&&!e.isComposing&&!e.repeat&&!submit.disabled){e.preventDefault();submit.click();}
        };
      }else el('small','可多选',nav);
    }
    action(nav,'此项待定',()=>{delete state.custom[id];return next({defer:true});},'link');
    action(nav,'取消询问',()=>{
      if(field)field.onkeydown=null;
      nav.replaceChildren();
      panel.onkeydown=null;
      el('span','放弃这组问题？取消后无法从这里继续。',nav);
      action(nav,'确认取消',()=>send({choice:'dismiss'}));
      action(nav,'返回',paint);
    },'link');
  }
  function approve(panel,item,send){
    const preview=item.preview,waiting=item.state==='pending';
    const label=typeof actionNames==='undefined'?item.action:actionNames[item.action]||item.action;
    const title=preview?.kind==='record'?'允许发布记录并更新 '+preview.path+' 草稿吗？':
      preview?.kind==='draft'?'允许修改独立草稿 '+preview.path+' 吗？':label+' · '+item.resource;
    el('h3',title,panel);
    const scoped=waiting&&item.action==='cloud'&&item.task_allowed===true;
    el('p',item.policy,panel);
    if(scoped){
      el('p','工具返回结果或你答复后，模型可能再次请求。按任务允许仅覆盖本项目当前代理、上述模型和数据范围，至任务结束或下方到期时间。',panel);
      el('small','可在安全中心撤销。新消息、其他代理和项目写入不在授权范围内。',panel);
    }
    if(preview){
      const length=Array.from(preview.content).length;
      const detail=details(panel,'查看拟写入内容 · '+length+' 字符');
      if(preview.record)el('p','记录编号 '+preview.record,detail);
      if(preview.expected)el('p','基于版本 '+preview.expected,detail);
      el('pre',preview.content,detail);
      if(preview.evidence)el('p','依据 · '+preview.evidence,detail);
      if(preview.alternate)el('small','已有手工文件将保留，备用路径 '+preview.alternate+'。写入后仍需人工签认。',detail);
    }
    el('small','指纹 '+item.digest.slice(0,12)+' · 到期 '+new Date(item.expires*1000).toLocaleString(),panel);
    const row=line(panel);
    if(waiting){
      action(row,scoped?'仅允许这次请求':'仅允许本次并继续',()=>send({choice:'once',digest:item.digest}),'primary');
      if(scoped)action(row,'允许本次任务并继续',()=>send({choice:'task',digest:item.digest}));
      action(row,'拒绝',()=>send({choice:'rejected',digest:item.digest}));
    }else action(row,'已批准，继续此任务',()=>send(null),'primary');
    action(row,'安全中心',()=>securityCenter('审批'),'link');
  }
  function paint(reveal=true){
    paused.clear();
    box.replaceChildren();
    const data=folders.get(project)?.data;
    for(const item of items){
      const panel=el('section','',box);panel.className='chat-action';
      panel.dataset.kind=item.kind;
      const name=displayStage(data,item.agent);
      const header=line(panel);
      el('small',name+' · #'+item.turn+' · '+item.route+' · '+(item.kind==='question'?'需求答复':'操作审批'),header);
      if(item.delegated)el('p','派工 · '+item.task,panel).className='chat-task';
      const send=payload=>run(item,payload);
      if(item.kind==='question')ask(panel,item,send,header);
      else approve(panel,item,send);
    }
    const review=(data?.deliverables||[]).find(d=>['P0','P1','P2','P3'].includes(d.stage)&&
      (stage==='project'||stage===d.stage)&&!d.alternate&&d.verification!=='current'&&
      data.stages.some(s=>s.id===d.stage&&s.rule?.files?.[0]===d.path&&
        (s.requires||[]).every(id=>data.stages.some(p=>p.id===id&&p.status==='passed'))));
    if(review&&!items.some(i=>i.agent===review.stage)){
      const panel=el('section','',box);panel.className='chat-action';panel.dataset.kind='review';
      el('small',displayStage(data,review.stage)+' · 人工评审',panel);
      el('h3',review.path+' 等待核对',panel);
      const row=line(panel);
      action(row,'查看全文与签认',()=>reviewDocument(project,review.stage));
      action(row,'提出修改',()=>{
        const composer=messages.parentElement.querySelector('.chat-composer textarea');
        if(!composer.value){composer.value='请修改 '+review.path+'，要求如下\n';composer.oninput();}
        composer.focus();
      },'link');
    }
    box.hidden=!box.children.length;
    busy(locked);
    if(reveal&&!box.hidden)messages.scrollTop=messages.scrollHeight;
  }
  function refresh(pending){
    items=pending||[];
    for(const id of drafts.keys())if(!items.some(item=>item.id===id))drafts.delete(id);
    paint(false);
  }
  refresh.busy=busy;
  refresh.reveal=()=>{
    const card=box.querySelector('.chat-action');
    if(card&&card.offsetHeight)card.scrollIntoView({block:card.offsetHeight<=messages.clientHeight?'nearest':'start'});
  };
  return refresh;
}
