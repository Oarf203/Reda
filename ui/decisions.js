// Drafts and previews are local/read-only. Only explicit session controls can advance a run.
function engineeringDecisions(parent,project) {
  const panel=el('details','',parent);
  panel.className='decisions';
  el('summary','待决定 · 查证与修复',panel);
  const tools=el('div','',panel);
  tools.className='record-tools';
  const mode=el('select','',tools);
  mode.setAttribute('aria-label','决策类型');
  for(const [key,name] of Object.entries({project:'当前工程',knowledge:'工程预审',propose:'决策中心 · 查证与修复',wish:'许愿与参考',decision:'证据与预算',
    parts:'器件与订单',strategy:'层叠与布线',copper:'铺铜、回流与孔',assembly:'3D 与装配',study:'扫参试验'})){
    el('option',name,mode).value=key;
  }
  const demo=el('button','载入示例',tools);
  const form=el('div','',panel), actions=el('div','',panel), body=el('div','',panel);
  actions.className='record-tools';
  const run=el('button','',actions), local=el('button','查本地参考',actions);
  const precheck=el('button','带入工程预审',actions);
  const recent=el('button','最近会话',actions);
  const drafts=new Map();
  let ticket=0, input, partInput, boardInput, revision, answers={}, example=false, review;
  const reviewGoals={blocker:'查阻断',feasible:'找可行候选',compare:'比方案',acceptance:'完整验收'};
  const reviewPolicies={full:'全量',shadow:'影子调度',adaptive:'按需调度'};
  const reviewDomains={design:'设计需求',power:'供电',production:'生产制造',experience:'工程经验'};
  const budgetNames={steps:'搜索步数',external_calls:'外部调用次数',money:'费用'};
  const statuses={DRAFT:'需求草稿',BLOCKED:'阻断',FAIL:'发现违规',PASS:'本项检查通过',BASELINE_CHANGED:'判据基线变化',
    SCREENED:'已筛查',STALE:'版本已变化',INVALID:'输入无效',UNVERIFIED:'未核实',
    CONFLICT:'条件冲突',PENDING_REVIEW:'待人工复核',SUPPORTED:'判据有依据',
    COUNTEREXAMPLE:'发现反例',GRID_SUPPORTED:'离散点符合',BUDGET_EXHAUSTED:'预算用尽',
    PROPOSED:'已有建议',PENDING_EVIDENCE:'待补证据'};
  const reasons={attempt_limit:'次数已用尽',budget_exhausted:'预算耗尽',no_new_evidence:'连续两轮无新增证据',
    timeout:'时间已用尽',approval_required:'待批准',missing_evidence:'缺少证据',manual_review:'需人工复核',
    no_gain:'无增益',tool_failed:'工具失败',cancelled:'已中止',repeated_state:'状态重复',
    complete:'已完成精算',local_match:'已有本地待审候选',queries_exhausted:'已查完本轮关键词',
    satisfied:'当前判据已有支持',counterexample:'已有反例，需调整候选',criteria_removed:'原判据被移除，不能比较覆盖率',
    snapshot_changed:'工程版本变化，旧结果作废',no_candidates:'暂无候选',no_proposals:'暂无提案',
    paused:'已暂停',pending_approval:'等待审批',awaiting_approval:'等待副本审批',reconciliation_required:'待对账',
    applied:'副本已生成，按回执复验',pending_evidence:'待补证据',
    eligible:'满足排位条件',blocked:'上游阻断',already_supported:'已有支持',already_checked:'本轮已查',
    missing_budget:'缺少预算',missing_scale:'缺少成本换算依据',missing_cost:'缺少成本'};
  function disclosure(target,name,renderContent){
    const details=el('details','',target);
    el('summary',name,details);
    if(!['propose','knowledge'].includes(mode.value))renderContent(details);
    else details.ontoggle=()=>{
      if(!details.open)return;
      details.ontoggle=null;
      renderContent(details);
    };
  }
  function showData(target,name,value){
    disclosure(target,name,details=>el('pre',JSON.stringify(value,null,2),details));
  }
  function card(title,detail){
    const node=el('article','',body);
    el('strong',title,node);
    if(detail)el('p',detail,node);
    return node;
  }
  function busy(value){
    run.disabled=local.disabled=precheck.disabled=demo.disabled=recent.disabled=value;
  }
  function invalidate(){
    ++ticket;
    body.replaceChildren();
    busy(false);
  }
  function reviewForm(saved){
    const box=el('div','',form);
    box.className='knowledge-options';
    const values=saved??{};
    function control(parent,key,title,choices){
      const label=el('label',title,parent);
      const field=el(choices?'select':'input','',label);
      field.setAttribute('aria-label',title);
      if(choices){
        el('option',{goal:'沿用请求',policy:'沿用请求（默认全量）',focus:'不限定'}[key],field).value='';
        for(const [id,name] of Object.entries(choices))el('option',name,field).value=id;
      }else{
        field.type='number';
        field.min='0';
        field.step=key==='money'?'any':'1';
        field.placeholder='可选';
      }
      field.value=values[key]??'';
      field[choices?'onchange':'oninput']=()=>{
        if(!field.isConnected)return;
        values[key]=field.validity?.badInput?'无效':field.value;
        if(key==='goal')syncFocus();
        input.oninput();
      };
      return field;
    }
    control(box,'goal','预审目标',reviewGoals);
    control(box,'policy','调度策略',reviewPolicies);
    const focus=control(box,'focus','限定领域',reviewDomains);
    function syncFocus(){
      focus.disabled=values.goal==='acceptance';
      if(focus.disabled)values.focus=focus.value='';
    }
    syncFocus();
    const budget=el('div','',box);
    budget.className='knowledge-budget';
    for(const [key,name] of Object.entries(budgetNames))control(budget,key,name);
    el('small','留空沿用请求。完整验收覆盖全部领域，影子调度按全量结果判断。预算只限制本次分析，不授予联网、付费或写入权限。',box);
    return values;
  }
  function reviewRequest(raw,parsed,page){
    const options={},budget={};
    for(const key of ['goal','policy','focus'])if(review[key])options[key]=review[key];
    if((options.goal??parsed.adaptive?.goal)==='acceptance'&&(options.focus||parsed.adaptive?.focus!=null)){
      throw Error('完整验收不能限定领域，请移除请求中的 focus 或取消领域选择。');
    }
    for(const [key,name] of Object.entries(budgetNames)){
      const text=review[key];
      if(!text)continue;
      const value=Number(text),integer=key!=='money';
      if(!text.trim()||!Number.isFinite(value)||value<0||(integer&&!Number.isSafeInteger(value))){
        throw Error(name+'请填写非负'+(integer?'整数':'数值')+'，或留空。');
      }
      budget[key]=value;
    }
    if(Object.keys(budget).length)options.budget=budget;
    if(page!=null)options.offset=page;
    else if(review.offset>0||review.offset===0&&parsed.adaptive?.offset!=null)options.offset=review.offset;
    else if(Object.keys(options).length&&parsed.adaptive?.offset!=null)options.offset=0;
    if(!Object.keys(options).length)return raw;
    if(!Object.hasOwn(parsed,'adaptive')){
      return '{"adaptive":'+JSON.stringify(options)+(raw.slice(1,-1).trim()?',':'')+raw.slice(1);
    }
    return mergeReviewFields(raw,{adaptive:options});
  }
  function change(){
    invalidate();
    form.replaceChildren();
    input=partInput=boardInput=null;
    review=null;
    const key=mode.value, wish=key==='wish', current=key==='project', propose=key==='propose', knowledge=key==='knowledge';
    const draft=drafts.get(key);
    example=!!draft?.example;
    run.textContent=current?'重新核对':wish?'更新问题':propose?'只读预览':'只读分析';
    recent.hidden=!propose;
    body.className=propose?'decision-center':knowledge?'knowledge-review':'';
    local.hidden=precheck.hidden=!wish;
    demo.hidden=current;
    if(current){
      el('small','查看本版阻断项，按工序查看证据或回到历史版本。',form);
      el('button','工程预审',form).onclick=()=>{mode.value='knowledge';change();};
      el('button','进入决策中心',form).onclick=()=>{mode.value='propose';change();};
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
    if(propose){
      el('small','载入离线试验示例、填写测板或粘贴请求。只读预览不会创建会话。',form);
      if(drafts.get('knowledge')?.review?.offset!=null){
        const back=el('button','返回预审本页',form);
        back.onclick=()=>{
          if(!back.isConnected||run.disabled||!panel.open||selectedProject!==project)return;
          mode.value='knowledge';
          change();
          return submit();
        };
      }
      decisionBoardForm(form,project,request=>{
        example=false;
        input.value=JSON.stringify(request,null,2);
        input.oninput();
      });
    }else if(knowledge){
      el('small','载入示例、从「许愿与参考」带入需求原话，或填写设计 JSON。仅预审输入内容，不改工程。',form);
      review=reviewForm(draft?.review);
      const details=el('details','',form);
      el('summary','使用已导入的测板',details);
      const source=el('input','',details),snapshot=el('input','',details);
      source.setAttribute('aria-label','预审工程相对路径');
      source.placeholder='engineering/…/…eprj3';
      snapshot.setAttribute('aria-label','预审工程快照');
      snapshot.placeholder='工程视图中的完整快照';
      const fill=el('button','填入测板并替换预审草稿',details);
      fill.onclick=()=>{
        if(!fill.isConnected||!panel.open||selectedProject!==project||mode.value!=='knowledge')return;
        invalidate();
        const board={source:source.value.trim(),snapshot:snapshot.value.trim()};
        if(!board.source||!board.snapshot){
          body.textContent='请提供相对路径和快照，不自动使用最近工程。';
          return;
        }
        example=false;
        input.value=JSON.stringify({board},null,2);
        input.oninput();
        details.open=false;
        input.focus();
      };
    }else el('small',wish?'输入原话。回答只作草稿，需另行确认需求。':'载入合成示例，或粘贴本次复核的 JSON 数据。',form);
    input=el('textarea','',form);
    input.setAttribute('aria-label',wish?'需求原话':knowledge?'预审请求 JSON':propose?'决策请求 JSON':'复核参数 JSON');
    input.rows=wish?4:propose||knowledge?6:10;
    input.placeholder=wish?'例如：想做一块 Type-C 供电的呼吸灯…':knowledge?'{"design":{"text":"需求原话"}}':
      propose?'可包含 "mode":"propose"':'不需要写 mode 字段';
    input.value=draft?.text||'';
    if(['study','strategy','copper','assembly'].includes(key)){
      el('small','按需分析可在 JSON 顶层填写 "adaptive":{"goal":"blocker","policy":"adaptive","budget":{"steps":20}}。'+
        (key==='study'?'扫参使用此对象时，拟合开关请改填 "fit":true。':''),form);
    }
    if(wish){
      partInput=el('input','',form);
      partInput.placeholder='可选：完整料号，以空格或逗号分隔';
      partInput.setAttribute('aria-label','指定完整料号');
      partInput.value=draft?.parts||'';
    }
    function edit(event){
      if((propose||knowledge)&&event)example=false;
      invalidate();
      if(review)delete review.offset;
      drafts.set(key,{text:input.value,parts:partInput?.value,example,review});
    }
    input.oninput=edit;
    if(partInput)partInput.oninput=edit;
  }
  // Transfer a draft, never an approval, a session operation or the review itself.
  function bringDraft(request){
    const sample=example;
    if(request.mode==='knowledge')drafts.delete('knowledge');
    mode.value=request.mode;
    change();
    example=sample;
    input.value=JSON.stringify(request,null,2);
    input.oninput();
  }
  precheck.onclick=()=>{
    if(mode.value!=='wish'||precheck.disabled||!panel.open||!panel.isConnected||selectedProject!==project)return;
    const text=input.value;
    if(!text.trim()){
      body.textContent='请先填写需求原话。';
      input.focus();
      return;
    }
    bringDraft({mode:'knowledge',design:{text}});
    return submit();
  };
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
  const actionNames={ask_requirement:'澄清需求',derive_constraints:'提取约束',search_reference:'查找参考',
    select_topology:'选择拓扑',inspect_part_fit:'核对器件适配',plan_schematic:'规划原理图',
    choose_process:'选择工艺',place_near:'调整器件间距',plan_route:'规划布线',inspect_local_copper:'核对局部铜皮',
    check_assembly:'检查装配',run_study:'离线试验',repair_claim:'修复判据',combine_candidates:'组合候选'};
  const verdicts={refuted:'已有反例',unknown:'待查证',conflict:'证据冲突',supported:'已有依据'};
  function schedulingView(schedule,findings){
    const {goal,policy,reason,stats={},tasks=[],offset,next_offset,previous_offset}=schedule;
    const title=(names,key)=>Object.hasOwn(names,key)?names[key]:key||'未提供';
    const scope=[title(reviewGoals,goal),title(reviewPolicies,policy)];
    if(schedule.focus)scope.push(title(reviewDomains,schedule.focus));
    const row=card(scope.join(' · '),describe(reason));
    row.className='knowledge-schedule';
    const counts=el('div','',row);
    counts.className='knowledge-counts';
    for(const [key,name] of Object.entries({total:'任务总数',computed:'已计算',hits:'已复用',deferred:'已延期'})){
      el('span',name+' '+(stats[key]??'未提供'),counts);
    }
    if(stats.skipped)el('span','已跳过 '+stats.skipped,counts);
    if(schedule.pending?.length)el('p','待复核 · '+schedule.pending.join('、'),row);
    if(schedule.shadow_missed?.length)el('p','影子计划可能遗漏 · '+schedule.shadow_missed.join('、'),row);
    el('small',policy==='shadow'?'影子计划仅供对照，以全量结果为准。':'执行状态与判据结论分开，延期和未运行项仍待验证。',row);
    disclosure(row,'查看执行明细',box=>{
      const names={computed:'已计算',hit:'已复用',cached:'已复用',reused:'已复用',deferred:'已延期',
        skipped:'已跳过',not_run:'未运行',pending:'待执行',failed:'执行失败'};
      const byId=new Map(findings.map(f=>[f.id,f]));
      if(Object.keys(schedule.limits||{}).length)el('p','本次预算 · '+cost(schedule.limits),box);
      el('p','预估成本 · '+cost(schedule.estimated_cost)+' / 实际成本 · '+cost(schedule.actual_cost),box);
      if(!tasks.length)el('p','未提供逐项执行记录。',box);
      for(const task of tasks){
        const item=el('article','',box);
        const level=typeof task.level==='number'?'L'+task.level:task.level;
        el('strong',[task.id,level,title(names,task.status)].filter(Boolean).join(' · '),item);
        if(task.planned)el('small','影子计划 · '+title(names,task.planned),item);
        el('p',describe(task.reason)||'未提供原因',item);
        const next=byId.get(task.id)?.next;
        if(next)el('small','待核实 · '+next,item);
      }
      el('small','所需证据见风险明细中的下一步和反问。',box);
    });
    const valid=n=>Number.isSafeInteger(n)&&n>=0;
    if(valid(offset)){
      review.offset=offset;
      const total=valid(schedule.eligible)?'可处理项共 '+schedule.eligible+' 项。':'';
      if(schedule.eligible!==0)el('p',total+'本页从第 '+(offset+1)+' 项开始，仅转交本页提案。',row);
    }
    const bar=el('div','',row);
    bar.className='record-tools';
    function page(label,target){
      if(!valid(target))return;
      const button=el('button',label,bar);
      button.onclick=()=>{
        if(!button.isConnected||run.disabled||!panel.open||selectedProject!==project||mode.value!=='knowledge')return;
        return submit(false,false,target);
      };
    }
    page('上一页',previous_offset);
    page('下一页',next_offset);
  }
  function knowledgeView(v){
    // An engineering review can only block or leave a question open, never certify a board.
    if(!['BLOCKED','UNVERIFIED'].includes(v.status)||v.authorized!==false||v.production!=='BLOCKED'||
      (v.mode!=null&&v.mode!=='knowledge')||!Array.isArray(v.findings)||!Array.isArray(v.questions)){
      throw Error('预审回执不符合只读约定，禁止放行。请核对输入后重试。');
    }
    const states={refuted:'反例',conflict:'冲突',unknown:'未决',conditional:'有条件',advice:'建议'};
    const levels={hard:'强制约束',conditional:'条件约束',objective:'优化目标',experience:'工程经验',
      verification:'验证义务',decision:'决策规则'};
    const risks={high:'高风险',medium:'中风险',low:'低风险'};
    const label=(names,key)=>Object.hasOwn(names,key)?names[key]:'未标明';
    const {findings,questions,summary,stats,graph}=v;
    const header=el('p','',body);
    header.setAttribute('role','status');
    badge(header,statuses[v.status],v.status,example?'合成示例':'只读预审');
    el('strong','未授权 · 禁止生产放行',header);
    const scope=v.scope||'仅限本次输入，不代表整板验收';
    el('small','范围 · '+(typeof scope==='string'?scope:JSON.stringify(scope)),body);
    const counts=el('div','',body);
    counts.className='knowledge-counts';
    for(const [key,name] of Object.entries(states))el('span',name+' '+summary[key],counts);
    const selected=findings.find(f=>f.id===v.selected);
    function finding(parent,f,primary){
      const row=el('article','',parent);
      if(primary)row.className='knowledge-focus';
      const risk=label(risks,f.risk);
      badge(row,risk,f.risk==='high'?'fail':f.risk==='medium'?'blocked':'idle',label(states,f.status));
      el('strong',(primary?'主要风险 · ':'')+f.title,row);
      el('p',f.reason,row);
      el('p','下一步：'+f.next,row).className='knowledge-next';
      if(primary)return;
      el('small',[label(levels,f.level),'规则 '+(f.rules.join('、')||'未关联'),f.id].join(' · '),row);
      if(f.subjects.length)el('p','涉及：'+f.subjects.join('、'),row);
      if(f.source)el('p','来源：'+f.source,row);
      if(f.question)el('p','反问：'+f.question,row);
      if(f.cost!=null)el('small','成本级别 L'+f.cost,row);
      if(f.action&&Object.hasOwn(actionNames,f.action))el('p','建议动作：'+actionNames[f.action]+'（仅提示）',row);
      if(f.bounds)showData(row,'条件与边界',f.bounds);
    }
    if(selected)finding(body,selected,true);
    else el('p',findings.length?'未指定优先项，请查看风险明细。':'暂无发现，不代表已通过验证。',body);
    const asks=questions.length?questions:selected?.question?[selected.question]:[];
    if(asks.length){
      const row=card('优先反问',asks[0]);
      if(asks.length>1)disclosure(row,'其余问题（'+(asks.length-1)+'）',box=>{
        for(const q of asks.slice(1))el('p',q,box);
      });
    }
    el('small','已激活 '+stats.active+' · 缓存命中 '+stats.cache_hits,body);
    if(stats.deferred)el('p','成本上限外 '+stats.deferred+' 项仍保留；不视为完成。',body);
    if(v.scheduling)schedulingView(v.scheduling,findings);
    if(v.board)el('p','本版工程：'+v.board.components+' 个器件 · '+v.board.nets+' 个网络 · '+v.board.source,body);
    if(v.comparison){
      const state={frontier:'非劣',blocked:'阻断',pending:'待补证',dominated:'存在更优方案'};
      disclosure(body,'同口径方案比较',box=>{
        el('p',v.comparison.scope,box);
        for(const [name,r] of Object.entries(v.comparison.options)){
          const values=Object.entries(r.values).map(([k,x])=>k+' '+x+' '+v.comparison.objectives[k]);
          el('p',name+' · '+label(state,r.state)+' · '+values.join(' / '),box);
        }
      });
    }
    disclosure(body,'依赖与影响范围 · '+(graph.full?'全量':'增量'),box=>{
      if(graph.full)el('p','需全量复核，不应仅检查已列出的节点。',box);
      el('p','受影响节点：'+(graph.impacted.join('、')||'未列出'),box);
    });
    if(v.scheduling){
      const {page_ids,offset=0,next_offset}=v.scheduling;
      const byId=new Map(findings.map(f=>[f.id,f]));
      // Use the host's ordered window. Older hosts page eligible drafts in groups of 12.
      const ids=Array.isArray(page_ids)?page_ids:findings.filter(f=>!f.deferred&&f.status!=='conditional')
        .slice(offset,next_offset??offset+12).map(f=>f.id);
      if(ids.length)disclosure(body,'本页风险明细（'+ids.length+'）',box=>{
        for(const id of ids){
          if(byId.has(id))finding(box,byId.get(id),false);
          else el('p',id+' · 未提供风险明细，待核实',box);
        }
      });
      else el('p','本页无可处理项，其余风险仍需核实。',body);
    }
    if(findings.length)disclosure(body,(v.scheduling?'全部':'')+'风险明细（'+findings.length+'）',box=>{
      for(const f of findings)finding(box,f,false);
    });
    showData(body,'完整预审回执',v);
    el('p','预审不改变审批，不授权采购、投板或上电。',body).className='notice';
    if(v.scheduling){
      const restore=el('button','恢复已有会话',body);
      restore.onclick=()=>{
        if(!restore.isConnected||run.disabled||!panel.open||selectedProject!==project||mode.value!=='knowledge')return;
        mode.value='propose';
        change();
        return session(recent,'recent');
      };
      el('small','仅列出本工程会话，打开后可手动继续。',body);
    }
    const request=v.proposal_request;
    if(request?.mode==='propose'&&v.scheduling?.page_ids?.length!==0){
      const transfer=el('button','带入决策中心',body);
      transfer.onclick=()=>{
        if(!transfer.isConnected||!panel.open||selectedProject!==project||mode.value!=='knowledge')return;
        bringDraft(request);
        el('small','已带入提案草稿，尚未保存或执行。请核对后只读预览。',body);
      };
    }
  }
  const sessionStates={running:'进行中',active:'进行中',ready:'待执行',paused:'已暂停',completed:'已完成',
    done:'已结束',failed:'失败',stopped:'已停止',pending_approval:'待审批',approval_required:'待审批',
    awaiting_approval:'等待副本审批',pending_evidence:'待补证据',
    stale:'快照过期',applied:'已生成副本',cancelled:'已取消',reconciliation_required:'待对账'};
  const stateName=status=>sessionStates[String(status).toLowerCase()]||status;
  const short=id=>id.length>20?id.slice(0,12)+'…':id;
  function describe(value){
    if(Array.isArray(value))return value.map(describe).join('、');
    if(value&&typeof value==='object')return Object.entries(value).map(([k,v])=>k+' · '+describe(v)).join(' / ');
    return Object.hasOwn(reasons,value)?reasons[value]:String(value??'');
  }
  function cost(values){
    const units={...budgetNames,compute:'计算量',minutes:'分钟',delay_s:'等待秒数',tokens:'Token'};
    return Object.entries(values||{}).map(([k,v])=>(units[k]||k)+' '+v).join(' · ')||'未提供';
  }
  function proposalView(v,request){
    const {review,plan,proposals}=v;
    const {cards,coverage}=review;
    const roots=plan.root_causes??review.root_causes,blockers=plan.blockers??review.blockers;
    const source=request?(example?'合成示例':'只读预览'):'会话复核';
    const head=el('p','',body);
    badge(head,statuses[v.status]||v.status,v.status,source);
    el('small','快照 '+v.snapshot,body);
    const hard=plan.hard_failure_count??Object.values(cards).filter(c=>c.hard&&c.verdict==='refuted').length;
    const focus=card('主要矛盾','硬反例 '+hard+' · 硬阻断 '+blockers.length+' · 未决负担 '+coverage.unresolved+' / '+coverage.total);
    for(const id of roots){
      const c=cards[id],claim=c?.claim;
      const condition=typeof claim?.condition==='object'?'工况见判据详情':claim?.condition;
      el('p',[id,verdicts[c?.verdict],claim?.target,claim?.criterion,condition].filter(Boolean).join(' · '),focus);
    }
    if(!roots.length)el('p','暂无阻断根因',focus);
    if(blockers.length)el('small','阻断判据 · '+blockers.join('、'),focus);
    showData(focus,'判据、依赖与证据',cards);
    const byId=new Map(proposals.map(p=>[p.id,p]));
    const actionLabel=p=>p.actions.map(a=>actionNames[a.type]||a.type).join(' → ');
    const selected=byId.get(plan.selected);
    const next=card(selected?'建议下一步 · '+actionLabel(selected):'暂未选中候选');
    next.className='decision-next';
    if(plan.stop)el('p','停止原因 · '+describe(plan.stop),next);
    const perCandidate=proposals.some(p=>Object.hasOwn(plan.reasons||{},p.id));
    if(!perCandidate&&describe(plan.reasons))el('p','选择依据 · '+describe(plan.reasons),next);
    if(Object.keys(plan.remaining||{}).length)el('p','剩余预算 · '+cost(plan.remaining),next);
    el('p','查证 · '+(plan.verify.join('、')||'暂无'),next);
    el('p','修复 · '+(plan.repair.join('、')||'暂无'),next);
    el('small','保留原板可随时停止。选中候选不代表已获授权。',next);
    const ids=new Set([...plan.ranked,...byId.keys()]);
    for(const id of ids){
      const p=byId.get(id);
      if(!p)continue;
      const rank=plan.ranked.indexOf(id);
      const label=(rank<0?'未排位':(rank+1)+'.')+' '+(p.intent==='verify'?'查证':'修复')+' · '+actionLabel(p);
      const item=card(label,(plan.selected===id?'本轮建议 · ':'')+short(id));
      if(plan.selected===id)item.className='decision-pick';
      const why=perCandidate&&plan.reasons[id];
      if(why){
        const basis=[describe(why.reason||why)];
        if(why.hard_blockers?.length)basis.push('影响硬阻断 '+why.hard_blockers.join('、'));
        if(why.gain?.length)basis.push('可能减少未决负担 '+why.gain.join('–'));
        el('p','选择依据 · '+basis.join(' · '),item);
      }
      el('p','关联判据 · '+p.claim_ids.join('、'),item);
      if(p.needs_input)el('p','缺少输入 · '+p.input_kind,item);
      const risk={low:'低',medium:'中',high:'高'}[p.risk]||p.risk;
      el('p',(p.access==='read'?'只读':'副本需审批')+' · 风险 '+risk+' · 预估 '+cost(p.cost),item);
      if(p.expected_effects?.length)el('p','预期 · '+describe(p.expected_effects),item);
      if(p.assumptions?.length)el('p','假设 · '+describe(p.assumptions),item);
      el('p','必验项（待核实） · '+(describe(p.contract?.required)||'尚未提供'),item);
      showData(item,'动作参数与检查契约',p);
    }
    if(!ids.size)el('p','暂无候选，请核对输入和缺失证据。',body);
    for(const item of v.rejected||[])el('p','未采纳 · '+describe(item),body);
    if(request){
      el('p','开始后保存会话，每次只执行一步。不会改动源板。',body).className='notice';
      const other=el('details','',body);
      el('summary','可选：从另一项目校准方法排序',other);
      el('p','仅在来源项目单次批准后读取最多 128 条同方法统计，不导入原始证据或授权。留空只用本项目。',other);
      const prior=el('input','',other);
      prior.placeholder='同一工作区内的来源项目名';
      prior.setAttribute('aria-label','校准来源项目');
      const start=el('button','保存并开始本轮',body);
      start.className='primary';
      start.onclick=()=>session(start,'start',request,prior.value.trim());
      showData(body,'完整结果与版本',v);
    }
  }
  function sessionButton(parent,label,op,value){
    const button=el('button',label,parent);
    button.onclick=()=>session(button,op,value);
    return button;
  }
  function sessionView(data){
    const {run_id:id,status,preview,receipts,pending,spent}=data;
    const state=status.toLowerCase(), last=receipts.at(-1);
    const header=card('本轮 · '+id);
    badge(header,stateName(status),status,'会话');
    el('p','实际支出 · '+cost(spent),header);
    const interrupted=pending?.execution_id;
    if(interrupted)el('p','执行待对账 · '+interrupted,header);
    else if(describe(pending))el('p','未决 · '+describe(pending),header);
    const bar=el('div','',header);
    bar.className='record-tools';
    sessionButton(bar,'刷新会话','get',id);
    const stopped=['completed','done','cancelled','failed','stale','applied','reconciliation_required'].includes(state);
    const paused=state==='paused'||state==='stopped';
    const plan=last?.board_plan;
    if(interrupted){
      sessionButton(bar,'核对中断结果','resume',id);
      el('small','仅核对已有记录，不会重写副本或重跑检查。',header);
    }else if(paused)sessionButton(bar,'继续本轮','resume',id);
    else if(!stopped){
      sessionButton(bar,'暂停本轮','pause',id);
      if(!plan?.can_apply&&preview.plan.selected){
        sessionButton(bar,'执行下一步','step',id).className='primary';
        el('small','只执行下一项只读检查或生成 PCB 计划。',header);
      }
    }
    if(plan)boardDiff(id,plan,!interrupted&&!paused&&!stopped&&['running','awaiting_approval'].includes(state)
                    &&plan.snapshot===preview.snapshot);
    if(last){
      const receipt=card('最近回执 · 共 '+(data.receipt_count??receipts.length)+' 条',
        [actionNames[last.tool]||last.tool,statuses[last.status]||last.status].filter(Boolean).join(' · '));
      const brief=value=>{
        const text=typeof value==='string'?value:JSON.stringify(value);
        return text.length>200?text.slice(0,200)+'…':text;
      };
      if(last.message)el('p',brief(last.message),receipt);
      if(last.summary&&last.summary!==last.message)el('p','摘要 · '+brief(last.summary),receipt);
      if(last.feedback!=null)el('p','反馈 · '+brief(last.feedback),receipt);
      if(last.actual_cost)el('p','本步支出 · '+cost(last.actual_cost),receipt);
      for(const [key,label] of Object.entries({changes:'实际差异',diff:'实际差异',source:'来源',snapshot:'回读快照',
        invalidated:'已失效',recovery:'恢复点',native_drc:'原生 DRC',gaps:'检查缺口',missing:'缺失检查',
        passed:'已核实',failures:'未通过'})){
        const value=last[key]??last.feedback?.[key];
        if(value?.schema==='reda.pcb.diff.v1'&&value.view?.after&&value.counts){
          el('strong',label,receipt);
          boardInsight.diff(receipt,value);
        }else if(value!=null){
          const detail=describe(value);
          if(detail)el('p',label+' · '+brief(detail),receipt);
        }
      }
      if(plan||last.recovery||last.native_drc)el('small','副本回读不代表原生 DRC 通过。未核实项仍需复验。',receipt);
      showData(receipt,data.truncated?'最近回执详情（历史已截断）':'全部回执',receipts);
    }
    proposalView(preview);
    showData(body,'完整会话与版本',data);
  }
  function boardDiff(run_id,plan,active){
    const row=card('原板 → 候选副本 · 预期差异',plan.source);
    row.className='decision-diff';
    el('small','快照 '+plan.snapshot+' · 计划 '+plan.id,row);
    const s=plan.summary;
    if(s?.operations!=null){
      el('p','移动位号 · '+(s.moved?.join('、')||'无')+' / 涉及网络 · '+(s.nets?.join('、')||'无'),row);
      el('p','操作 '+s.operations+' 项 · 拆线 '+s.removals+' 项',row);
      el('p','几何检查 · '+s.before+' → '+s.after+' / 原生 DRC · '+describe(s.native_drc),row);
      if(s.blockers?.length)el('p','阻断 · '+describe(s.blockers),row);
      showData(row,'完整差异摘要',s);
    }else el('pre',describe(s)?JSON.stringify(s,null,2):'缺少差异摘要',row);
    if(plan.cost)el('p','预估成本 · '+cost(plan.cost),row);
    showData(row,'计划参数与规则',plan.options);
    if(!active||plan.can_apply!==true||!describe(s).trim()||s.operations===0||s.blockers?.length||
      ![run_id,plan.id,plan.source,plan.snapshot].every(v=>typeof v==='string'&&v.trim())){
      el('p','当前计划不可申请副本。',row);
      return;
    }
    el('strong','请先确认差异，再到安全中心批准「仅一次」，返回此处再点一次「确认申请副本」。',row);
    const bar=el('div','',row);
    bar.className='record-tools';
    function reset(){
      bar.replaceChildren();
      el('button','申请副本',bar).onclick=()=>{
        bar.replaceChildren();
        el('p','确认仅为本次计划生成副本？源板保持不变。',bar);
        const cancel=el('button','取消',bar);
        cancel.onclick=reset;
        sessionButton(bar,'确认申请副本','apply',{run_id,plan_id:plan.id}).className='primary';
        cancel.focus();
      };
    }
    reset();
  }
  async function session(button,op,value,prior=''){
    const alive=()=>panel.open&&panel.isConnected&&selectedProject===project&&mode.value==='propose';
    if(!alive()||run.disabled||!button.isConnected)return;
    const seq=++ticket;
    const current=()=>alive()&&seq===ticket;
    const apply=op==='apply';
    // Reuse exactly the JSON that passed preview, including numeric literals and duplicate keys.
    const artifact=op==='start'?'{"op":"start","request":'+value+
      (prior?',"calibrate_from":'+JSON.stringify(prior):'')+'}':
      JSON.stringify(apply?value:op==='recent'?{op}:{op,run_id:value});
    const controls=body.querySelectorAll('button');
    busy(true);
    for(const node of controls)node.disabled=true;
    const area=button===recent?body:button.parentElement;
    area.querySelector('[role=status]')?.remove();
    const message=el('p','正在处理…',area);
    message.setAttribute('role','status');
    try{
      const data=await invoke(apply?'engineering_apply_candidate':'engineering_session',project,'',artifact);
      if(!current())return;
      body.replaceChildren();
      if(op==='recent'){
        el('strong','最近会话',body);
        if(!data.runs.length)el('p','本工程暂无会话',body);
        for(const row of data.runs){
          const item=card(row.run_id,stateName(row.status));
          sessionButton(item,'打开会话','get',row.run_id);
        }
      }else sessionView(data);
    }catch(e){
      if(!current())return;
      if(!message.isConnected){body.textContent=String(e);return;}
      message.textContent=String(e);
      if(/安全中心|待审批|approval.required/i.test(String(e))){
        if(prior)el('small','请在来源项目的安全中心核对统计共享，再回本项目发起。',message);
        el('span',' 在安全中心核对并批准「仅一次」，然后返回再点一次「'+button.textContent+'」。',message);
        el('button','打开安全中心',message).onclick=()=>securityCenter('审批');
      }else if(apply||op==='step'){
        body.replaceChildren();
        el('p',String(e)+' · 请刷新会话核对回执。快照或计划已变化时需重新预览。',body);
        sessionButton(body,'刷新会话','get',apply?value.run_id:value);
      }
    }finally{
      if(current()){
        busy(false);
        for(const node of controls)node.disabled=false;
      }
    }
  }
  function render(v){
    const heading=el('p','',body);
    badge(heading,statuses[v.status]||v.status,v.status,example?'合成示例':'只读复核');
    if(v.scope)el('small',v.scope,body);
    if(v.scheduling){
      const s=v.scheduling, stats=s.stats||{};
      const row=card((reviewGoals[s.goal]||s.goal)+' · '+(reviewPolicies[s.policy]||s.policy),
        reasons[s.reason]||s.reason);
      el('p','本轮步数 '+(stats.steps??'未计')+' · 外部调用 '+(s.external_calls??'未计')+
          ' · 复用 '+(stats.reused??0),row);
      if(s.deferred?.length)el('small','仍有 '+s.deferred.length+' 项未执行，不能视为通过。',row);
      showData(row,'查看调度与复核范围',s);
    }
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
      const stats=v.scheduling?.stats, archive=v.scheduling?.method==='archive';
      card((archive?'归档读取 ':'精算 ')+(stats?.checked??v.cost.exact)+' / '+v.cost.full,
        '已见反例 '+v.failures.length+' · 未知 '+v.unknown.length+(archive?' · 未重跑仿真':''));
      if(v.counterexample)showData(body,'首个反例和适用工况',v.counterexample);
      if(v.scheduling?.resume){
        const resume=el('button','按本轮预算继续核对',body);
        resume.disabled=v.scheduling.limits?.steps===0;
        el('small','恢复点仅在同一分析进程、模型和目标内生效。进程更换后请从原始输入重算。',body);
        resume.onclick=()=>{
          if(!resume.isConnected||resume.disabled||run.disabled||!panel.open||
             selectedProject!==project||mode.value!=='study')return;
          input.value=mergeReviewFields(input.value.trim(),{resume:v.scheduling.resume});
          input.oninput();
          return submit();
        };
      }
      if(v.fallback)el('p','回退直接计算 · '+v.fallback,body);
    }else {
      if(v.mode==='assembly'&&v.coverage)el('p','真实模型 '+v.coverage.real+' / '+v.coverage.total,body);
      for(const p of v.processes||[]){
        const row=card(p.id+' · '+p.layers+' 层 · '+p.status,[p.currency,p.price,...p.conflicts,...p.gaps].join(' '));
        showData(row,'工艺与余量',p);
      }
      if(v.mode==='strategy'&&v.rollback&&v.placement){
        if(v.solver){
          const s=v.solver;
          const row=card('分级求解 · '+s.status,'试算 '+s.candidates+'/'+s.budget.candidates+
            ' · 保护检查 '+s.assurance.status+' · 仅供复核，未放行');
          showData(row,'可信边界与未决项',s.bounds);
          showData(row,'分项证据',s.assurance);
          showData(row,'拓扑建议',s.references);
          showData(row,'后续实验与费用',s.next);
        }
        const trial=el('button','分级求解预览',body);
        trial.onclick=()=>{
          const data=JSON.parse(input.value);
          data.options??={};
          data.options.solver={mode:'auto',...data.options.solver};
          input.value=JSON.stringify(data,null,2);
          input.oninput();
          return submit();
        };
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
  async function submit(search=false,sample=false,page){
    const key=mode.value, seq=++ticket;
    const current=()=>seq===ticket&&panel.isConnected&&selectedProject===project;
    busy(true);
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
        let raw=input.value.trim();
        if(!raw.startsWith('{')||!raw.endsWith('}'))throw Error('需要 JSON 对象，请先载入示例');
        const parsed=JSON.parse(raw);
        if(key==='knowledge')raw=reviewRequest(raw,parsed,page);
        if((key==='propose'||key==='knowledge')&&Object.hasOwn(parsed,'mode')){
          if(parsed.mode!==key)throw Error(key==='propose'?'决策中心只接受 propose 请求':'工程预审只接受 knowledge 请求');
          args=raw;
        }else args='{"mode":'+JSON.stringify(key)+(raw.slice(1,-1).trim()?',':'')+raw.slice(1);
      }
      const v=await invoke('engineering_decide',project,'',typeof args==='string'?args:JSON.stringify(args));
      if(!current())return;
      body.replaceChildren();
      if(sample){
        example=true;
        if(key==='wish'){input.value=v.example.text;partInput.value='';answers={};}
        else input.value=JSON.stringify(v.example,null,2);
        input.oninput();
        el('p','合成示例，非本项目证据。'+(key==='propose'?'请只读预览。':'请运行分析。'),body);
      }else if(key==='knowledge')knowledgeView(v);
      else if(key==='propose')proposalView(v,args);
      else {
        render(v);
        if(key==='study'&&(v.scheduling?.method==='archive'||v.scheduling?.resume||
            v.scheduling?.stats?.reused)){
          el('small','归档和恢复点不作为新实验的证据；转交时请另用原始模型。',body);
          return;
        }
        if(['wish','parts','strategy','assembly','copper','study'].includes(key)){
          const task=typeof args==='string'?args:JSON.stringify(args);
          el('button','带入决策中心',body).onclick=()=>{
            mode.value='propose';
            change();
            // Transfer only the original input, not the tool's conclusion.
            input.value='{"mode":"propose","task":'+task+'}';
            input.oninput(true);
            el('small','已带入本次输入，尚未开始执行。原回执不作为新证据。',body);
          };
        }
      }
    }catch(e){
      if(!current())return;
      body.textContent=String(e);
      if(key==='knowledge'&&!sample&&(page>0||review.offset>0||String(e).includes('当前页已失效'))){
        const first=el('button','从首页重新预审',body);
        first.onclick=()=>{
          if(!first.isConnected||run.disabled||!panel.open||selectedProject!==project)return;
          return submit(false,false,0);
        };
      }
    }
    finally{if(current())busy(false);}
  }
  mode.onchange=change;
  run.onclick=()=>submit();
  demo.onclick=()=>submit(false,true);
  local.onclick=()=>submit(true);
  recent.onclick=()=>session(recent,'recent');
  panel.ontoggle=()=>{
    if(!panel.open){
      if(mode.value==='propose'&&run.disabled)invalidate();
      else {++ticket;busy(false);}
    }
    else if(mode.value==='project')submit();
  };
  change();
}

// Overlay controls on already parsed JSON. Keep duplicate keys for host validation
// and retain exact numeric literals outside the fields explicitly changed.
function mergeReviewFields(raw,fields){
  if(!raw.startsWith('{'))throw Error('预审 adaptive 和 budget 需要 JSON 对象。');
  const pending=new Map(Object.entries(fields)),parts=[];
  let depth=0,start=1;
  for(const {0:token,index} of raw.matchAll(/"(?:\\.|[^"\\])*"|[{}\[\],]/g)){
    if(depth===1&&(token===','||token==='}')){
      const pair=raw.slice(start,index).trim();
      start=index+1;
      if(pair){
        const name=pair.match(/^"(?:\\.|[^"\\])*"/)[0],key=JSON.parse(name);
        if(!pending.has(key))parts.push(pair);
        else{
          const value=pending.get(key);
          const old=pair.slice(pair.indexOf(':',name.length)+1).trim();
          parts.push(name+':'+(value&&typeof value==='object'&&!Array.isArray(value)?
            mergeReviewFields(old,value):JSON.stringify(value)));
          pending.delete(key);
        }
      }
    }
    if(token==='{'||token==='[')depth++;
    if(token==='}'||token===']')depth--;
  }
  for(const [key,value] of pending)parts.push(JSON.stringify(key)+':'+JSON.stringify(value));
  return '{'+parts.join(',')+'}';
}

// Build an editable draft only. A remembered view can be stale, so expose both fields.
function decisionBoardForm(form,project,fill){
  const box=el('details','',form);
  box.className='decision-board';
  el('summary','填写已有测板 · 间距或布线',box);
  function field(parent,title,hint){
    const label=el('label',title,parent);
    const input=el('input','',label);
    input.placeholder=hint;
    input.setAttribute('aria-label',title);
    return input;
  }
  const file=field(box,'PCB 工程相对路径','engineering/…/board.eprj3');
  const revision=field(box,'PCB 完整快照','与判据绑定同一快照');
  const view=workbench.state(project).views?.[workbench.scope()];
  if(view?.file&&view.snapshot){
    file.value=view.file;
    revision.value=view.snapshot;
    el('small','取自上次工程视图，请核实路径和快照。',box);
  }
  const kind=el('select','',box);
  kind.setAttribute('aria-label','PCB 目标');
  el('option','调整间距 · place_near',kind).value='place_near';
  el('option','规划布线 · plan_route',kind).value='plan_route';
  const place=el('div','',box), route=el('div','',box);
  const target=field(place,'移动位号','R1'), reference=field(place,'参考位号','J1');
  const max=field(place,'最大中心距 (mil)','按该板规则填写');
  max.type='number';
  max.step='any';
  const basis=field(place,'规则依据','已核实的规则来源');
  const net=field(route,'网络名','SIG');
  kind.onchange=()=>{place.hidden=kind.value==='plan_route';route.hidden=!place.hidden;};
  kind.onchange();
  const message=el('small','',box);
  message.setAttribute('role','status');
  el('button','填入并替换请求 JSON',box).onclick=()=>{
    const source=file.value.trim().replaceAll('\\','/'),snapshot=revision.value.trim();
    if(!snapshot||!source||source.startsWith('/')||source.includes(':')||source.split('/').includes('..')){
      message.textContent='请填写工程内相对路径和完整快照。';
      return;
    }
    const spacing=kind.value==='place_near';
    const object=(spacing?target:net).value.trim(),ref=reference.value.trim();
    const rule=basis.value.trim(),limit=Number(max.value);
    if(!object||spacing&&(!ref||ref===object||!rule||!Number.isFinite(limit)||limit<=0)){
      message.textContent=spacing?'请填写不同位号、正数中心距和规则依据。':'请填写网络名。';
      return;
    }
    const options={budget:400,iterations:1};
    if(spacing)options.electrical=[{kind:'bypass',refs:[ref,object],source:rule,max_mil:limit}];
    const params=spacing?{target:object,reference:ref,constraint_ref:'spacing'}:{net:object};
    const claim={id:'layout',target:object,criterion:spacing?'位置约束':'网络布线',condition:'本版'};
    fill({mode:'propose',decision:{snapshot,claims:[claim]},goals:[{kind:kind.value,claim_ids:[claim.id],params}],
      inputs:{board:{source,snapshot,options}}});
    message.textContent='';
    box.open=false;
  };
}
