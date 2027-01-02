// Explicit port declarations. Pins define a boundary, never a direction or a current rating.
const moduleFields=(()=>{
  const parts=text=>text.split(/[,，\s]+/).filter(Boolean);
  function boundary(nets,refs){
    const chosen=new Set(refs),names=[],external=[];
    for(const [name,pins] of Object.entries(nets)){
      const count=pins.filter(pin=>chosen.has(pin.slice(0,pin.lastIndexOf('.')))).length;
      if(count)names.push(name);
      if(count&&count<pins.length)external.push(name);
    }
    return {names,external};
  }
  function input(parent,label,props={}){
    return formField(parent,label,{placeholder:label,...props});
  }
  function reports(text,snapshot){
    if(!text.trim())return [];
    const items=text.trim().startsWith('[')?JSON.parse(text):parts(text);
    if(!Array.isArray(items))throw new Error('请输入报告路径或记录数组');
    return items.map(r=>typeof r==='string'||!snapshot?r:{snapshot,...r});
  }
  function ports(parent,snapshot='',initial={}){
    const box=container(parent,'module-fields');
    const hint=el('p','',box),bar=container(box,'module-row');
    const net=formField(bar,'端口网络',{tag:'select'});
    const direction=formField(bar,'端口方向',{choices:{'':'方向',in:'输入',out:'输出'}});
    const type=input(bar,'类型，如 power');
    const number=label=>input(bar,label,{type:'number',step:'any'});
    const lo=number('最低 V'),hi=number('最高 V'),ma=number('电流 mA');
    ma.min='0';
    const message=statusLine(box);
    const value=input(box,'端口 JSON',{tag:'textarea',rows:3,spellcheck:false,
      placeholder:'填好上方各项后点「记录端口」，也可直接粘贴端口 JSON'});
    const records=input(box,'接口报告',{tag:'textarea',rows:2,spellcheck:false,
      placeholder:'checks/ports.json，可用多个报告路径或验证记录数组'});
    if(initial.ports)value.value=JSON.stringify(initial.ports,null,2);
    if(initial.records?.length)records.value=JSON.stringify(initial.records);
    el('small','输出填可供电流，输入填最大负载。报告须绑定快照、所选位号及端口。',box);
    if(snapshot)el('small',snapshot,box);
    function object(){
      const data=JSON.parse(value.value.trim()||'{}');
      if(!data||Array.isArray(data)||typeof data!=='object')throw new Error('端口须为网络名到声明的 JSON 对象');
      return data;
    }
    function update(remove){
      if(!net.value)throw new Error('请先选择位号和端口网络');
      const map=object();
      if(remove)delete map[net.value];
      else{
        if(!direction.value||!type.value.trim()||![lo,hi,ma].every(f=>Number.isFinite(f.valueAsNumber))
           ||lo.valueAsNumber>hi.valueAsNumber||ma.valueAsNumber<0)throw new Error('请核对方向、类型、电压区间和非负电流');
        Object.defineProperty(map,net.value,{value:{direction:direction.value,type:type.value.trim(),
          voltage:[lo.valueAsNumber,hi.valueAsNumber],ma:ma.valueAsNumber},enumerable:true,configurable:true});
      }
      value.value=JSON.stringify(map,null,2);
      value.dispatchEvent(new Event('input',{bubbles:true}));
      message.textContent=(remove?'已移除 ':'已记录 ')+net.value;
    }
    const failure=e=>{message.textContent=String(e);};
    actionButton(bar,'记录端口',()=>update(false),{failure});
    actionButton(bar,'移除端口',()=>update(true),{failure});
    net.onchange=()=>{
      try{
        const item=object()[net.value];
        direction.value=item?.direction||'';type.value=item?.type||'';
        lo.value=item?.voltage?.[0]??'';hi.value=item?.voltage?.[1]??'';ma.value=item?.ma??'';
        message.textContent='';
      }catch(e){failure(e);}
    };
    function set({names,external}){
      const previous=net.value;
      net.replaceChildren();
      for(const name of names)el('option',(external.includes(name)?'边界 · ':'')+name,net).value=name;
      if(names.includes(previous))net.value=previous;
      hint.textContent=!names.length?'请选择元件以列出网络':external.length?'须声明边界网络 · '+external.join('、'):
        '未检测到跨选区网络，请指定实际输入和输出';
      if(previous!==net.value)net.onchange();
    }
    return {set,read:()=>({ports:object(),records:reports(records.value,snapshot)})};
  }
  function issues(parent,data){
    const lines=['failures','blocked','unknown','gates','conflicts','pending'].flatMap(k=>data[k]||[]);
    for(const text of new Set(lines))el('p',text,parent).className='scope-note';
  }
  function json(parent,title,data){
    el('pre',JSON.stringify(data,null,2),detailBox(parent,title));
  }
  function reference(parent,call,candidate,comparison,openLibrary){
    const section=container(parent,'module-reference');
    const output=el('div','',section);
    const start=actionButton(parent,'提取参考模块',async()=>{
      output.textContent='读取已分析电路…';
      const detail=await call('reference_inspect',{id:candidate.id});
      if(!output.isConnected)return;
      const boards=detail.analysis?.boards||[];
      if(!boards.length){output.textContent='无可解析电路，仅作调研线索。';return;}
      output.replaceChildren();
      const fields=container(output,'module-row');
      const file=formField(fields,'参考电路',{choices:boards.map(b=>[b.file,b.file])});
      const name=input(fields,'参考模块名称',{value:candidate.title,maxLength:160});
      const refs=input(fields,'位号，留空选全电路');
      const result=el('div','',output);
      fields.oninput=()=>result.replaceChildren();
      actionButton(fields,'预览选区',async()=>{
        result.replaceChildren();
        const box=el('div','',result);
        const args={comparison,id:candidate.id,file:file.value,name:name.value.trim()};
        if(refs.value.trim())args.refs=parts(refs.value);
        const view=await call('module_reference_preview',args);
        if(!box.isConnected)return;
        el('strong',view.level+' · '+(view.can_stage?'仅保存到待核区':'仅作研究线索'),box);
        issues(box,view);
        if(!view.can_stage)return;
        el('p',view.refs.length+' 个器件 · '+view.nets.length+' 个网络',box);
        if(view.boundary.length)el('p','边界网络 · '+view.boundary.join('、'),box);
        json(box,'位号、支路与来源',{refs:view.refs,branches:view.branches,origin:view.origin});
        actionButton(box,'存入待核区',async()=>{
          const saved=await call('module_reference_stage',{...args,preview_id:view.preview_id});
          if(!box.isConnected)return;
          el('p',saved.name+(saved.registered?' 已登记。证据更新后可重新核对。':' 已保存，复核通过前不会参与自动组合。'),box);
          actionButton(box,'去复核',()=>openLibrary(saved.registered));
        },{once:true,failure:e=>el('p',String(e),box)});
      },{failure:e=>{result.textContent=String(e);}});
    },{failure:e=>{output.textContent=String(e);}});
    start.className='module-extract';
    parent.insertBefore(start,section);
  }
  function review(parent,call,draft,refresh){
    const box=detailBox(parent,draft.name+' · '+draft.origin.provider+' · '+draft.origin.license,'module-review');
    const previous=draft.registered;
    el('p',(previous?'上次登记 '+previous.id.slice(0,10):'待核')+' · '+draft.refs.join('、'),box);
    if(previous)el('p','已填入上次的端口和文件路径。请核对当前报告，更新后登记会保留旧版本。',box);
    else issues(box,draft);
    json(box,'复核文件须绑定的 reference',draft.binding);
    const form=container(box,'module-form');
    const supplement=input(form,'本地补充复核文件',{placeholder:'可选，填写 checks/ 下的复核 JSON 路径',
      value:previous?.review||''});
    const editor=ports(form,'',previous);
    editor.set({names:draft.nets,external:draft.boundary});
    const result=el('div','',box);
    form.oninput=()=>result.replaceChildren();
    const check=actionButton(box,'核对参考与接口',async()=>{
      result.replaceChildren();
      const area=el('div','',result);
      const args={draft_id:draft.draft_id,...editor.read(),review:supplement.value.trim()};
      const view=await call('module_review',args);
      if(!area.isConnected)return;
      el('strong',view.status+' · '+(view.eligible?'可以登记逻辑模块':'仍须复核'),area);
      issues(area,view);
      el('p','本次接口报告快照 · '+view.snapshot,area);
      json(area,'核对来源和接口',{origin:view.origin,ports:view.ports,refs:view.refs});
      if(!view.eligible)return;
      const consent=consentField(area,'已核对 '+view.origin.license+' 许可、署名要求和本项目使用范围');
      const submit=actionButton(area,'登记为项目模块',async()=>{
        if(!consent.checked||!area.isConnected)return;
        const saved=await call('module_promote',{...args,review_id:view.review_id,license_confirmed:true});
        if(area.isConnected)await refresh(saved.name+' 已入库 · 仅通过逻辑接口核验',saved);
      },{once:true,lock:()=>[consent],failure:e=>el('p',String(e),area)});
      submit.disabled=true;
      consent.onchange=()=>{submit.disabled=!consent.checked;};
    },{failure:e=>{result.textContent=String(e);}});
    box.insertBefore(check,result);
  }
  return {boundary,ports,reports,issues,json,reference,review,input};
})();
