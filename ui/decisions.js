// T series. Never submit draft answers, follow URLs or modify a design automatically.
function engineeringDecisions(parent,project) {
  const panel=el('details','',parent);
  panel.className='decisions';
  el('summary','待决定 · 下一步查什么',panel);
  const tools=el('div','',panel);
  tools.className='record-tools';
  const mode=el('select','',tools);
  mode.setAttribute('aria-label','决策类型');
  for(const [key,name] of Object.entries({project:'当前工程',wish:'许愿与参考',decision:'证据与预算',
    parts:'器件与订单',strategy:'层叠与布线',copper:'铺铜、回流与孔',assembly:'3D 与装配',study:'扫参试验'})){
    el('option',name,mode).value=key;
  }
  const demo=el('button','载入示例',tools);
  const form=el('div','',panel), actions=el('div','',panel), body=el('div','',panel);
  actions.className='record-tools';
  const run=el('button','',actions), local=el('button','查本地参考',actions);
  const drafts=new Map();
  let ticket=0, input, partInput, boardInput, revision, answers={}, example=false;
  const statuses={DRAFT:'需求草稿',BLOCKED:'阻断',FAIL:'发现违规',PASS:'本项检查通过',BASELINE_CHANGED:'判据基线变化',
    SCREENED:'已筛查',STALE:'版本已变化',INVALID:'输入无效',UNVERIFIED:'未核实',
    CONFLICT:'条件冲突',PENDING_REVIEW:'待人工复核',SUPPORTED:'判据有依据',
    COUNTEREXAMPLE:'发现反例',GRID_SUPPORTED:'离散点符合',BUDGET_EXHAUSTED:'预算用尽'};
  const reasons={attempt_limit:'次数已用尽',budget_exhausted:'预算耗尽',no_new_evidence:'连续两轮无新增证据',
    timeout:'时间已用尽',approval_required:'待批准',missing_evidence:'缺少证据',manual_review:'需人工复核',
    no_gain:'无增益',tool_failed:'工具失败',cancelled:'已中止',repeated_state:'状态重复',
    complete:'已完成精算',local_match:'已有本地待审候选',queries_exhausted:'已查完本轮关键词',
    satisfied:'当前判据已有支持',counterexample:'已有反例，需调整候选',criteria_removed:'原判据被移除，不能比较覆盖率',
    snapshot_changed:'工程版本变化，旧结果作废'};
  function showData(target,name,value){
    const details=el('details','',target);
    el('summary',name,details);
    el('pre',JSON.stringify(value,null,2),details);
  }
  function card(title,detail){
    const node=el('article','',body);
    el('strong',title,node);
    if(detail)el('p',detail,node);
    return node;
  }
  function invalidate(){
    ++ticket;
    body.replaceChildren();
    run.disabled=local.disabled=demo.disabled=false;
  }
  function change(){
    invalidate();
    form.replaceChildren();
    input=partInput=boardInput=null;
    const key=mode.value, wish=key==='wish', current=key==='project';
    const draft=drafts.get(key);
    example=!!draft?.example;
    run.textContent=current?'重新核对':wish?'更新问题':'只读分析';
    local.hidden=!wish;
    demo.hidden=current;
    if(current){
      el('small','查看本版阻断项，按工序查看证据或回到历史版本。',form);
      const details=el('details','',form);
      el('summary','绑定板级 DRC 回执（可选）',details);
      boardInput=el('textarea','',details);
      boardInput.setAttribute('aria-label','板级回执 JSON');
      boardInput.placeholder='{"source":"engineering/…/…eprj3","snapshot":"…","drc":"pcb-reports/…json"}';
      boardInput.value=draft?.text||'';
      boardInput.oninput=()=>{
        invalidate();
        revision=undefined;
        drafts.set(key,{text:boardInput.value});
      };
      if(panel.open)submit();
      return;
    }
    el('small',wish?'输入原话。回答只作草稿，需另行确认需求。':'载入合成示例，或粘贴本次复核的 JSON 数据。',form);
    input=el('textarea','',form);
    input.setAttribute('aria-label',wish?'需求原话':'复核参数 JSON');
    input.rows=wish?4:10;
    input.placeholder=wish?'例如：想做一块 Type-C 供电的呼吸灯…':'不需要写 mode 字段';
    input.value=draft?.text||'';
    if(wish){
      partInput=el('input','',form);
      partInput.placeholder='可选：完整料号，以空格或逗号分隔';
      partInput.setAttribute('aria-label','指定完整料号');
      partInput.value=draft?.parts||'';
    }
    function edit(){
      invalidate();
      drafts.set(key,{text:input.value,parts:partInput?.value,example});
    }
    input.oninput=edit;
    if(partInput)partInput.oninput=edit;
  }
  function wishes(v){
    answers={...v.replies};
    for(const [name,item] of Object.entries(v.fields)){
      el('p',name+' · '+item.evidence.map(e=>e.quote).join(' / '),body);
    }
    for(const [name,item] of Object.entries(answers)){
      const row=card(name+' · '+(item.status==='unknown'?'暂不决定':'答复草稿'),item.text);
      el('button','重新回答',row).onclick=()=>{delete answers[name];submit();};
    }
    for(const q of v.questions){
      const item=card(q.question,q.impact);
      if(q.quotes.length)el('p',q.quotes.join(' ↔ '),item);
      const field=el('input','',item);
      field.setAttribute('aria-label',q.question);
      field.placeholder='输入答复，点击「更新问题」';
      field.maxLength=500;
      field.oninput=()=>{answers[q.field]={text:field.value,token:q.token};};
      el('button','以后决定',item).onclick=()=>{field.value='以后决定';field.oninput();};
    }
    if(v.unknown.length)el('small','仍未明确：'+v.unknown.join('、'),body);
    if(v.queries.length)showData(body,'本地检索词 · 对外发送 0 次',v.queries);
    if(v.gap)el('p',v.gap,body);
    const scopes={system_review:'整机待审',module_review:'仅供模块复核',research_only:'仅限研究'};
    for(const c of v.candidates||[]){
      const row=card(c.title,scopes[c.scope]+' · '+c.license+' · '+(c.measured?'有实测记录':'未见实测'));
      if(c.conflicts.length)el('p',c.conflicts.join('；'),row);
      if(c.source==='local'||c.cached){
        const analyze=el('button','复核本地资料',row);
        analyze.onclick=async()=>{
          const seq=ticket;
          analyze.disabled=true;
          try{
            await invoke('reference_analyze',project,'project',JSON.stringify({id:c.id}));
            if(seq===ticket&&panel.isConnected&&selectedProject===project)await submit(true);
          }catch(e){if(seq===ticket)el('p',String(e),row);}
          finally{analyze.disabled=false;}
        };
      }
      showData(row,'来源与限制',c);
    }
  }
  function render(v){
    const heading=el('p','',body);
    badge(heading,statuses[v.status]||v.status,v.status,example?'合成示例':'只读复核');
    if(v.scope)el('small',v.scope,body);
    if(v.stop)el('p','停止条件 · '+(reasons[v.stop]||v.stop),body);
    if(v.mode==='project'){
      revision=v.revision;
      el('small','工程版本 '+v.revision.slice(0,12),body);
      el('p','原生 DRC · '+(statuses[v.native_drc]||v.native_drc)+' / 首件签认 · '+
        (statuses[v.first_article]||v.first_article),body);
      for(const warning of v.warnings)el('p',warning,body);
      for(const c of v.cards){
        const row=card(c.number+' '+c.title,c.reason);
        el('p','下一步：'+c.next,row);
        if(c.affects.length)el('small','影响 '+c.affects.join('、'),row);
        if(c.missing.length||c.changed.length)showData(row,'待核文件',[...c.missing,...c.changed]);
        el('button','查看工序',row).onclick=()=>select(project,c.key);
      }
      el('button','查看恢复点',body).onclick=()=>{
        switchPanel('files');
        const versions=$('#versions');
        versions.open=true;
        versions.scrollIntoView({block:'nearest'});
      };
    }else if(v.mode==='wish'){
      wishes(v);
    }else if(v.mode==='decision'){
      el('p','未决负担 '+v.coverage.unresolved+' / '+v.coverage.total,body);
      for(const a of v.actions){
        const row=card(a.id,'可能减少 '+a.gain.join('–')+' · '+a.cells.join('、'));
        showData(row,'成本与依据',a);
      }
      for(const key of v.blockers)showData(body,'阻断 · '+key,v.cards[key]);
    }else if(v.mode==='study'){
      card('精算 '+v.cost.exact+' / '+v.cost.full,'反例 '+v.failures.length+' · 未知 '+v.unknown.length);
      if(v.fallback)el('p','回退直接计算 · '+v.fallback,body);
    }else {
      if(v.mode==='assembly'&&v.coverage)el('p','真实模型 '+v.coverage.real+' / '+v.coverage.total,body);
      for(const p of v.processes||[]){
        const row=card(p.id+' · '+p.layers+' 层 · '+p.status,[p.currency,p.price,...p.conflicts,...p.gaps].join(' '));
        showData(row,'工艺与余量',p);
      }
      if(v.mode==='strategy'&&v.rollback&&v.placement){
        const rollback=el('button','预览回到基线',body);
        rollback.onclick=()=>{
          const data=JSON.parse(input.value);
          data.options??={};
          data.options.strategy={...data.options.strategy,...v.rollback};
          input.value=JSON.stringify(data,null,2);
          input.oninput();
          submit();
        };
      }
      for(const s of v.scenarios||[]){
        const row=card(s.process+' · '+s.boards+' 块',s.complete?'非劣订单':'预算耗尽，不能确认最优');
        for(const idx of s.frontier.slice(0,6)){
          const o=s.orders[idx];
          showData(row,v.currency+' '+(o.cash_fen/100).toFixed(2)+' · '+o.lead_days+' 天 · 余 '+o.surplus+' 件',o);
        }
      }
      if(v.checks){
        for(const [ref,parts] of Object.entries(v.checks)){
          for(const [part,proof] of Object.entries(parts)){
            const locator=proof.manual?.evidence;
            if(locator)showData(body,ref+' · '+part+' · 手册原文与表格行',locator);
          }
        }
        showData(body,'全部核对依据',v.checks);
      }
      for(const f of [...(v.findings||[]),...(v.issues||[]),...(v.unknown||[]),...(v.gaps||[])].slice(0,20)){
        if(typeof f==='string'){el('p',f,body);continue;}
        const row=card([f.ref||f.subject,f.code,f.other].filter(Boolean).join(' · '),f.message||f.reason||f.detail);
        showData(row,'定位与依据',f);
      }
    }
    el('p','不改变审批，不授权采购、投板或上电。',body).className='notice';
    showData(body,'完整结果与版本',v);
  }
  async function submit(search=false,sample=false){
    const key=mode.value, seq=++ticket;
    const current=()=>seq===ticket&&panel.isConnected&&selectedProject===project;
    run.disabled=demo.disabled=local.disabled=true;
    body.textContent='正在核对…';
    try{
      let args;
      if(sample)args={mode:key,example:true};
      else if(key==='project'){
        const board=boardInput.value.trim();
        if(board&&(!board.startsWith('{')||!board.endsWith('}')||!JSON.parse(board)))throw Error('需要板级回执 JSON 对象');
        args=board?'{"mode":"project","board":'+board+(revision?',"revision":'+JSON.stringify(revision):'')+'}':{mode:key,revision};
      }
      else if(key==='wish')args={mode:key,text:input.value,answers,local:search,
        parts:partInput.value.split(/[\s,，]+/).filter(Boolean)};
      else {
        // Send the raw object: duplicate evidence keys must be rejected in Python.
        const raw=input.value.trim();
        if(!raw.startsWith('{')||!raw.endsWith('}'))throw Error('需要 JSON 对象，请先载入示例');
        JSON.parse(raw);
        args='{"mode":'+JSON.stringify(key)+(raw.slice(1,-1).trim()?',':'')+raw.slice(1);
      }
      const v=await invoke('engineering_decide',project,'',typeof args==='string'?args:JSON.stringify(args));
      if(!current())return;
      body.replaceChildren();
      if(sample){
        example=true;
        if(key==='wish'){input.value=v.example.text;partInput.value='';answers={};}
        else input.value=JSON.stringify(v.example,null,2);
        input.oninput();
        el('p','合成示例，非本项目证据。请运行分析。',body);
      }else render(v);
    }catch(e){if(current())body.textContent=String(e);}
    finally{if(current())run.disabled=local.disabled=demo.disabled=false;}
  }
  mode.onchange=change;
  run.onclick=()=>submit();
  demo.onclick=()=>submit(false,true);
  local.onclick=()=>submit(true);
  panel.ontoggle=()=>{
    if(!panel.open){++ticket;run.disabled=local.disabled=demo.disabled=false;}
    else if(mode.value==='project')submit();
  };
  change();
}
