// Only the local dashboard's live checkpoint projection creates interactive controls.
// Tool text, archived turns and model-provided labels are always plain text.
const activeChatActions=new Map();
let visibleChat;

// Both views use the same local checkpoint and emit the same explicit decision.
function approvalCard(panel,item,send,{active,messages}){
  const waiting=item.state==='pending',preview=item.preview;
  const scoped=waiting&&item.action==='cloud'&&item.task_allowed===true;
  const search=waiting&&item.action==='cloud'&&!scoped&&/^(自动检索|GitHub|research (brave|crossref)) · /.test(item.resource);
  const label=typeof actionNames==='undefined'?item.action:actionNames[item.action]||item.action;
  const title=!waiting&&preview?'已批准 · '+(preview.path||preview.record):
    preview?.kind==='pcb_build'?'允许生成并复验四层候选副本吗？':
    preview?.kind==='record'?'允许发布记录并更新 '+preview.path+' 草稿吗？':
    preview?.kind==='draft'?'允许修改独立草稿 '+preview.path+' 吗？':
    preview?.kind==='proposal'?'允许提交记录 '+preview.record+' 的变更建议吗？':
    scoped?'允许使用云端模型吗？':search?'允许用这个公开词联网检索吗？':label+' · '+item.resource;
  el('h3',title,panel);
  function details(text){
    const group=el('details','',panel);
    el('summary',text,group);
    group.ontoggle=()=>{
      if(!group.open||!panel.isConnected)return;
      const tall=messages&&panel.offsetHeight>messages.clientHeight;
      panel.scrollIntoView({block:tall?(group.className==='approval-team'?'end':'start'):'nearest'});
    };
    return group;
  }
  if(scoped){
    const parts=item.resource.split(' · ');
    if(parts.length===4){
      const [profile,model,url,scope]=parts;
      const info=el('div','',panel);info.className='approval-model';
      el('strong',profile+' · '+model,info);
      el('small',url,info);
      el('span','发送内容 · '+scope,info);
    }else el('p',item.resource,panel);
    el('p','按任务允许当前代理多次调用，至任务结束或到期。仅允许一次时，下次会再问。每次调用可能收费。',panel);
  }else if(search){
    const parts=item.resource.split(' · ');
    el('strong','公开词 · '+parts.pop(),panel);
    el('p',parts.join(' · '),panel);
    el('p','只发送上面的公开词。自动检索按列出的顺序尝试，找到线索后停止。此授权不包含模型调用或下载。',panel);
  }else if(!waiting){
    const risk=item.action==='cloud'?'继续会按上方范围发送数据，可能产生费用。':'继续前会重新核对工程输入。';
    el('p','已经批准，正在等你继续。'+risk,panel);
  }else el('p',item.policy,panel);
  if(preview){
    const detail=details(preview.kind==='pcb_build'?'查看源板与方案编号':'查看拟写入内容 · '+Array.from(preview.content).length+' 字符');
    if(preview.kind==='pcb_build'){
      el('p','源板 · '+preview.path,detail);
      el('p','方案 · '+preview.plan_id,detail);
    }
    if(preview.record)el('p','记录编号 '+preview.record,detail);
    if(preview.expected)el('p','基于版本 '+preview.expected,detail);
    el('pre',preview.content,detail);
    if(preview.evidence)el('p','依据 · '+preview.evidence,detail);
    if(preview.alternate)el('small','已有手工文件将保留，备用路径 '+preview.alternate+'。写入后仍需人工签认。',detail);
  }
  const selected=new Set();
  let task;
  if(scoped&&item.agent==='project'&&item.team?.members?.length){
    const group=details('同时允许指定工序 · 可选');
    group.className='approval-team';
    el('p','所选工序仅在本次直接派工时可发送各自的数据。后台任务、独立续跑和写入另行核对。',group);
    const grid=el('div','',group);grid.className='approval-members';
    for(const member of item.team.members){
      const label=el('label','',grid),check=el('input','',label);
      check.type='checkbox';check.checked=false;check.autocomplete='off';
      el('span',member.label,label);
      check.onchange=()=>{
        if(check.disabled||!panel.isConnected||!active())return;
        if(check.checked)selected.add(member.agent);else selected.delete(member.agent);
        task.textContent=selected.size?'允许主代理和所选 '+selected.size+' 个工序并继续':'允许本次任务并继续';
        group.querySelector('summary').textContent=selected.size?'已选工序 · '+item.team.members
          .filter(m=>selected.has(m.agent)).map(m=>m.label).join('、'):'同时允许指定工序 · 可选';
      };
    }
  }
  const expiry=new Date(item.expires*1000).toLocaleString();
  el('small','到期 '+expiry+' · 指纹 '+item.digest.slice(0,12),panel);
  const row=el('div','',panel);row.className='chat-action-row';
  function button(text,fn,style=''){
    const b=el('button',text,row);b.type='button';b.className=style;
    b.onclick=()=>{if(!b.disabled&&active()&&b.isConnected)return fn();};
    return b;
  }
  const decide=choice=>send({choice,digest:item.digest});
  if(waiting){
    if(scoped)task=button('允许本次任务并继续',()=>selected.size?
      send({choice:'team',digest:item.digest,team:{snapshot:item.team.snapshot,agents:[...selected]}}):
      decide('task'),'primary');
    button(scoped?'仅允许这次请求':'仅允许本次并继续',()=>decide('once'),scoped?'':'primary');
    button('拒绝',()=>decide('rejected'));
  }else button('已批准，继续此任务',()=>send(null),'primary');
  if(messages)button('安全中心',()=>securityCenter('审批'),'link');
}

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
    for(const tag of ['button','textarea','input'])for(const node of box.querySelectorAll(tag)){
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
    const more=item.group<item.groups;
    if(item.groups>1)el('b','第 '+item.group+' / '+item.groups+' 组',header);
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
      const submit=action(nav,last?(more?'下一组':'提交并继续'):'下一题',()=>{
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
    if(item.assistance==='autonomous'){
      const proposal=action(nav,'请 Reda 拟案',()=>{delete state.custom[id];return next({propose:true});},'link');
      proposal.title='按假设继续，保留为待定，不作为用户确认或授权';
    }
    action(nav,'此项待定',()=>{delete state.custom[id];return next({defer:true});},'link');
    action(nav,'取消询问',()=>{
      if(field)field.onkeydown=null;
      nav.replaceChildren();
      panel.onkeydown=null;
      el('span',item.groups>1?'放弃全部问题和已暂存的答复？':'放弃这组问题？取消后无法从这里继续。',nav);
      action(nav,'确认取消',()=>send({choice:'dismiss'}));
      action(nav,'返回',paint);
    },'link');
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
      else approvalCard(panel,item,send,{active,messages});
    }
    // Older progress payloads may still offer a standalone review for the
    // research handoff. Only the requirements step signs that report.
    const review=(data?.deliverables||[]).find(d=>
      d.stage!=='P1'&&d.path!=='refs/refs.md'&&
      (stage==='project'||stage===d.stage)&&!d.alternate&&d.verification!=='current'&&
      data.stages.some(s=>s.id===d.stage&&(s.engineering?.document?.file||s.rule?.files?.[0])===d.path&&
        !s.engineering?.document?.handoff_to&&s.rule?.kind!=='handoff'&&s.engineering?.next_action?.action==='human_review'));
    if(review&&!items.some(i=>i.agent===review.stage)){
      const panel=el('section','',box);panel.className='chat-action';panel.dataset.kind='review';
      const joint=review.stage==='P0';
      el('small',displayStage(data,review.stage)+(joint?' · 两份文档，一次签认':' · 人工评审'),panel);
      el('h3',joint?'调研报告和需求规格已备好':review.path+' 等待核对',panel);
      const row=line(panel);
      action(row,joint?'核对调研和需求':'查看全文与签认',()=>reviewDocument(project,review.stage));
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
