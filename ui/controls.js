// Callers provide the field definitions. Project text always goes through textContent or value.
function formField(parent, label, {tag='input', choices, ...props}={}) {
  const field=el(choices?'select':tag,'',parent);
  field.setAttribute('aria-label',label);
  if(choices){
    const items=Array.isArray(choices)?choices:Object.entries(choices);
    for(const [id,name] of items)el('option',name,field).value=id;
  }
  return Object.assign(field,props);
}

function statusLine(parent,text='',tag='p'){
  const line=el(tag,text,parent);
  line.setAttribute('role','status');
  return line;
}

function consentField(parent,text,{id,className}={}){
  const label=container(parent,className,'label');
  const input=el('input','',label);
  Object.assign(input,{type:'checkbox',autocomplete:'off',checked:false});
  if(id)input.id=id;
  el('span',text,label);
  return input;
}

function requireConsent(field,consent,submit){
  submit.disabled=true;
  field.oninput=()=>{consent.checked=false;submit.disabled=true;};
  consent.onchange=()=>{submit.disabled=!consent.checked||!field.value.trim();};
}

function container(parent,className,tag='div') {
  const node=el(tag,'',parent);
  if(className)node.className=className;
  return node;
}

function detailBox(parent,title,className) {
  const box=container(parent,className,'details');
  el('summary',title,box);
  return box;
}

function recordPreview(parent,item){
  if(item.stale)el('strong','基版已过期，请刷新后核对。',parent);
  if(item.protected||item.unavailable)el('p','当前无法确认导出位置，请检查原文件和备用路径。',parent);
  if(item.sections?.length){
    const action=item.kind==='record'?(item.sections.length>1?'新增后与现有记录并存':'首次发布'):'采纳后替换原节';
    el('p',[action,item.path,...item.sections].filter(Boolean).join(' · '),parent);
  }
  const diff=item.difference;
  if(!diff)return;
  el('strong',diff.summary,parent);
  const {removed=[],added=[]}=diff;
  if(removed.length||added.length){
    const lines=detailBox(parent,'正文差异 · 移除 '+removed.length+' 行，新增 '+added.length+' 行');
    el('pre',[...removed.map(line=>'− '+line),...added.map(line=>'+ '+line)].join('\n'),lines);
  }
  if(diff.evidence_changed&&item.previous_evidence)el('p','原依据 · '+item.previous_evidence,parent);
}

// Each mounted view owns its own generation. An old reply must never repaint a replacement.
function panelRequests(root, active=()=>true) {
  let generation=0;
  const invalidate=()=>{++generation;};
  function capture(eligible=()=>true) {
    const id=generation;
    return ()=>id===generation && root.isConnected && active() && eligible();
  }
  return {invalidate,capture,begin(eligible){invalidate();return capture(eligible);}};
}

// Invalidate outstanding reads on close as well as on an explicit refresh.
function loadPanel(panel,read,paint,{active=()=>true,reset,failure=error}={}){
  const requests=panelRequests(panel,()=>panel.open&&active());
  async function refresh(){
    const current=requests.begin();
    reset?.(current());
    if(!current())return;
    try{
      const view=await read();
      if(current())paint(view,current);
    }catch(e){if(current())failure(e);}
  }
  panel.ontoggle=refresh;
  return refresh;
}

function lockControls(nodes){
  const changed=[];
  for(const node of nodes){
    if(node.disabled)continue;
    node.disabled=true;
    changed.push(node);
  }
  return ()=>{for(const node of changed)node.disabled=false;};
}

// Keep the initiating control locked until its own action settles, including async error handling.
function buttonAction(button, run, failure, {once=false,lock=[]}={}) {
  return async event=>{
    event?.preventDefault();
    if(button.disabled)return;
    const unlock=lockControls([button,...(typeof lock==='function'?lock():lock)]);
    let done=false;
    try {
      await run();
      done=true;
    } catch(error) {
      await failure(error);
    } finally {
      if(!done || !once)unlock();
    }
  };
}


function actionButton(parent,label,run,{failure=error,...options}={}) {
  const button=el('button',label,parent);
  button.onclick=buttonAction(button,run,failure,options);
  return button;
}
