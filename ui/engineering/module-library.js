// Reuse is always scoped to the project and actor that opened this panel.
const moduleLibrary=(()=>{
  const {issues,json,input}=moduleFields;
  const short=id=>id.slice(0,10);
  const fail=parent=>e=>{if(parent.isConnected)el('p',String(e),parent);};
  const portText=ports=>Object.entries(ports||{}).map(([net,p])=>
    net+' '+(p.direction==='in'?'输入':'输出')+' '+p.type+' '+[...new Set(p.voltage)].join('–')+' V / '+p.ma+' mA').join(' · ');
  function gapText(g){
    const name=g.slot+(g.port?'.'+g.port:'');
    if(g.code==='missing')return name+' 未找到模块';
    if(g.code==='capacity')return name+' 负载 '+g.load_ma+' mA，输出能力 '+g.capacity_ma+' mA';
    if(g.code==='voltage')return name+' 输出 '+g.actual.join('–')+' V，接入范围 '+g.required.join('–')+' V';
    if(g.code==='interface')return name+' 需要 '+g.required+' 接口';
    if(g.code==='missing_output')return name+' 缺少 '+g.required+' 输出，无法连接 '+g.target;
    return name+' 未连接输入 · '+g.type;
  }
  function result(parent,plan,save,search){
    if(!parent.isConnected)return;
    el('strong',plan.status+' · '+plan.scope,parent);
    if(plan.search_limited)el('p','搜索范围已达上限，可缩小关键词、指定版本或调整尝试次数。',parent);
    const seen=new Set();
    for(const gap of plan.gaps||[]){
      const row=container(parent,'module-row');
      el('span',gapText(gap),row);
      if(search&&!seen.has(gap.slot)&&!plan.search_limited&&gap.code!=='unconnected'&&
         !plan.attempts.some(t=>t.inputs_ready===false||t.status==='BLOCKED')){
        seen.add(gap.slot);
        actionButton(row,'查找参考方案',()=>search(gap),{failure:fail(row)});
      }
    }
    for(const t of plan.attempts){
      const detail=t.score==null?[...t.failures,...t.blocked,...t.unknown].join('，'):
        t.score+' 分 · '+(t.total_fen==null?'报价不全':(t.total_fen/100).toFixed(2)+' 元');
      json(parent,'方案 '+t.iteration+' · '+t.status+' · '+detail,t);
    }
    const best=plan.candidate;
    if(!best)return;
    el('p','优选方案 '+best.choice.iteration+' · '+best.verification.pins+' 个引脚 · 采购 '+best.materials.status,parent);
    json(parent,'位号映射、连接和来源',{refs:best.refs,links:best.choice.connections,sources:best.sources});
    actionButton(parent,'保存候选网表',async()=>{
      const receipt=await save(plan.plan_id);
      el('p',receipt.source+' · 工程基线 '+receipt.baseline.status,parent);
    },{once:true,failure:fail(parent)});
  }
  function saved(parent,call,id){
    const area=el('div','',parent);
    const button=actionButton(parent,'复核并预览网表',async()=>{
      area.textContent='复核两个来源、接口和物料…';
      const view=await call('reuse_preview',{id});
      area.replaceChildren();
      result(area,view,plan_id=>call('reuse_apply',{id,plan_id}));
    },{failure:e=>{area.textContent=String(e);}});
    parent.insertBefore(button,area);
  }
  function local(parent,call,item,refresh){
    const box=detailBox(parent,item.name+' · '+short(item.id));
    const area=el('div','',box);
    loadPanel(box,()=>call('module_inspect',{key:item.id}),info=>{
      area.replaceChildren();
      el('strong',[info.status,info.level,info.license,info.origin?.project||info.origin?.provider||'本项目']
        .filter(Boolean).join(' · '),area);
      issues(area,info);
      el('p',portText(info.ports),area);
      json(area,'来源与验证记录',info);
      if(!info.shareable)return;
      actionButton(area,'预览共享范围',async()=>{
        const view=await call('module_share_preview',{key:item.id});
        if(!area.isConnected||!box.open)return;
        const preview=container(area,'module-confirm');
        el('p','同一工作区的其他项目将能查看和导入这个版本。请核对下方内容，尤其是报告和物料。',preview);
        json(preview,'查看模块包全部内容',view.contents);
        const send=()=>call('module_share',{key:item.id,package:view.package});
        const done=async receipt=>{
          if(receipt.package!==view.package)throw new Error('共享未完成，请重新预览');
          await refresh('已共享 '+item.name+' · '+short(view.package));
        };
        actionButton(preview,'申请本机共享',async()=>{
          const request=await send();
          if(!request.approval)return done(request);
          if(!preview.isConnected)return;
          el('p',request.approval.resource,preview);
          const row=container(preview,'module-row');
          for(const [choice,label] of [['once','仅允许本次共享'],['rejected','拒绝共享']]){
            actionButton(row,label,async()=>{
              if(!row.isConnected)return;
              await call('security_decide',{id:request.approval.id,choice});
              if(choice==='once')await done(await send());
              else row.textContent='已拒绝，未共享。';
            },{once:true,lock:()=>row.querySelectorAll('button'),failure:fail(row)});
          }
        },{once:true,failure:fail(preview)});
      },{failure:fail(area)});
    },{reset:()=>{area.textContent='按当前来源复核…';},failure:e=>{area.textContent=String(e);}});
  }
  function shared(parent,call,item,project,refresh){
    if(item.status==='BLOCKED'){
      const issue=detailBox(parent,'无法导入 · '+short(item.package));
      issues(issue,item);
      return;
    }
    const box=detailBox(parent,item.name+' · '+item.project+' · '+item.license+' · '+short(item.package));
    const own=item.project===project;
    el('p',portText(item.ports),box);
    el('small',item.refs.join('、')+' · '+item.source+' · '+item.snapshot,box);
    el('p',own?'撤回只影响今后导入，其他项目已导入的副本会保留。':
      '导入前会重查来源，导入后本项目使用固定的逻辑副本。',box);
    actionButton(box,own?'撤回共享':'导入本项目',async()=>{
      const receipt=await call(own?'module_withdraw':'module_import',{package:item.package});
      if(!box.isConnected)return;
      if(own)await refresh('已撤回 '+item.name);
      else await refresh('已导入 '+receipt.name+' · '+short(receipt.id),'module_list',receipt);
    },{once:true,failure:fail(box)});
  }
  function mount(parent,project,stage,{state={},search,tab='module_list'}={}){
    const call=(action,params={})=>invoke(action,project,stage,JSON.stringify(params));
    const root=container(parent,'module-library');
    const tabs=container(root,'module-row');
    const status=statusLine(root);
    const filter=input(root,'按模块名筛选',{type:'search'});
    const entries=container(root,'module-entries');
    const form=container(root,'module-assembly');
    const offer=el('div','',form);
    const output=el('div','',root);
    const requests=panelRequests(root);
    const labels={module_list:'项目模块',module_library:'工作区共享',module_drafts:'参考待核',reuse_list:'已存计划'};
    const buttons={};
    const slots=[];
    let registered=[];
    function pin(select,current=select.value){
      select.replaceChildren();
      el('option','按关键词匹配',select).value='';
      for(const m of registered)el('option',m.name+' · '+short(m.id),select).value=m.id;
      if(current&&!registered.some(m=>m.id===current))el('option','固定版本 · '+short(current),select).value=current;
      select.value=current;
    }
    function add(initial={}){
      const alias='M'+(slots.length+1);
      const row=container(positions,'module-row');
      el('span',alias,row);
      const name=input(row,'模块名称关键词',{value:initial.name||'',maxLength:160});
      const select=formField(row,alias+' 固定版本',{tag:'select'});
      pin(select,initial.id||'');
      name.disabled=!!select.value;
      select.onchange=()=>{name.disabled=!!select.value;remember();};
      slots.push({alias,name,select,row});
      more.disabled=slots.length>=12;
      less.disabled=slots.length<=2;
    }
    function remember(){
      output.replaceChildren();
      offer.replaceChildren();
      delete state.gap;
      state.slots=slots.map(s=>({name:s.name.value,id:s.select.value}));
      state.budget=budget.value;state.cost=cost.value;
    }
    function suggest(item){
      const slot=slots.find(s=>s.alias===state.gap?.slot);
      if(!slot||!item?.id)return;
      offer.replaceChildren();
      el('p',state.gap.issue+'。可尝试 '+item.name+' · '+short(item.id)+'。其余位置保持不变。',offer);
      actionButton(offer,'填入 '+slot.alias+' 并重新比较',async()=>{
        if(!offer.isConnected||state.gap?.slot!==slot.alias)return;
        if(!registered.some(m=>m.id===item.id))el('option',item.name+' · '+short(item.id),slot.select).value=item.id;
        slot.select.value=item.id;slot.name.disabled=true;
        await compare();
      },{failure:fail(offer)});
    }
    async function refresh(message='',next=tab,added){
      if(!root.isConnected)return;
      clearTimeout(debounce);
      const current=requests.begin();
      if(next!==tab)filter.value='';
      tab=next;
      filter.hidden=!['module_list','module_library'].includes(tab);
      form.hidden=output.hidden=tab!=='module_list';
      status.textContent=message;
      const registeredRefs=tab==='module_registered';
      const action=registeredRefs?'module_drafts':tab;
      for(const [id,b] of Object.entries(buttons))b.setAttribute('aria-pressed',String(id===action));
      entries.textContent='读取中…';
      if(message)output.replaceChildren();
      try{
        const rows=await call(action,registeredRefs?{registered:true}:filter.hidden?{}:{query:filter.value.trim()});
        if(!current())return;
        entries.replaceChildren();
        if(action==='module_drafts')actionButton(entries,registeredRefs?'返回待核列表':'重新核对已登记参考',
          ()=>refresh('',registeredRefs?'module_drafts':'module_registered'));
        if(!rows.length)el('p',({module_list:filter.value?'暂无匹配模块。':'当前项目暂无模块。可从工程对比中提取，或从工作区共享导入。',
          module_library:'没有匹配的共享模块。请先在来源项目预览共享范围。',
          module_drafts:'没有待核模块。可在参考检索中分析电路，对比评分后提取。',
          module_registered:'暂无已登记的参考模块。',
          reuse_list:'本工序没有已保存的复用计划。'})[tab],entries);
        if(tab==='module_list'){
          registered=rows;
          for(const slot of slots)pin(slot.select);
          for(const item of rows)local(entries,call,item,refresh);
          if(added)suggest(added);
        }else if(tab==='module_library'){
          for(const item of rows)shared(entries,call,item,project,refresh);
        }else if(action==='module_drafts'){
          for(const draft of rows)moduleFields.review(entries,call,draft,(msg,saved)=>refresh(msg,'module_list',saved));
        }else for(const item of rows){
          const box=detailBox(entries,item.project+' · 保存时 '+item.status+' · '+short(item.id));
          el('small',item.file,box);saved(box,call,item.id);
        }
      }catch(e){if(current())entries.textContent=String(e);}
    }
    for(const [key,title] of Object.entries(labels))buttons[key]=actionButton(tabs,title,()=>refresh('',key));
    let debounce;
    filter.oninput=()=>{
      clearTimeout(debounce);
      requests.invalidate();
      debounce=setTimeout(()=>refresh(),220);
    };
    el('strong','自动组合',form);
    el('p','每个位置填一个功能词或指定版本。仅生成逻辑候选，不改源板。',form);
    const positions=el('div','',form),bar=container(form,'module-row');
    const more=el('button','增加模块',bar),less=el('button','移除末位',bar);
    more.type=less.type='button';
    more.onclick=()=>{if(slots.length<12)add();remember();};
    less.onclick=()=>{
      if(slots.length>2)slots.pop().row.remove();
      more.disabled=false;less.disabled=slots.length<=2;remember();
    };
    const budget=input(bar,'最多尝试次数',{type:'number',min:1,max:100,value:state.budget??24});
    el('span','次以内',bar);
    const cost=input(bar,'物料上限（分，可选）',{type:'number',min:0,value:state.cost??''});
    form.oninput=remember;
    for(const item of state.slots||[{},{}])add(item);
    async function compare(){
      remember();
      const target=el('div','核对来源和连接…',output);
      const args={budget:budget.valueAsNumber,slots:Object.fromEntries(slots.map(s=>
        [s.alias,s.select.value?[s.select.value]:s.name.value.trim()]))};
      if(cost.value)args.max_fen=cost.valueAsNumber;
      try{
        const plan=await call('synthesis_plan',args);
        if(!target.isConnected)return;
        target.replaceChildren();
        result(target,plan,plan_id=>call('synthesis_publish',{...args,plan_id}),search&&((gap)=>{
          const value=args.slots[gap.slot];
          const query=Array.isArray(value)?registered.find(m=>m.id===value[0])?.name:value;
          state.gap={slot:gap.slot,issue:gapText(gap)};
          search(query||'',gapText(gap));
        }));
      }catch(e){target.textContent=String(e);}
    }
    actionButton(bar,'比较组合方案',compare,{failure:fail(output)});
    refresh();
    return refresh;
  }
  return {mount,saved,gapText};
})();
