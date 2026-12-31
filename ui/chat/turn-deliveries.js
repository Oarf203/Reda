// Only the engine decides which tool steps produced a delivery and which files still match.
const turnDeliveries=(()=>{
  const kinds={draft:'交付草稿',preview:'方案预览',board:'候选 PCB'};
  const parts={draft:'查看草稿',board:'PCB 原文',review:'审查报告',drc:'原生 DRC',cam:'CAM 报告'};
  const problems={
    changed:'文件或检查资料已变化，请重新核对。',
    inputs_changed:'上游依据已变化或缺失，请重新核对。',
    missing:'交付文件或检查资料缺失。',
    unbound:'缺少版本凭据，仅保留原回执。',
    too_large:'文件超过核对上限。',
    inconsistent:'发布记录与检查资料无法相互印证。'
  };
  const short=value=>value?value.slice(0,12)+'…':'未记录';
  function card(parent,item){
    const box=el('section','',parent);box.className='turn-delivery';box.dataset.kind=item.kind;
    const head=el('div','',box);head.className='turn-delivery-head';
    el('b',kinds[item.kind],head);
    el('small','步骤 '+item.steps.join('、'),head);
    if(item.path)el('code',item.path,box);
    const line=item.kind==='draft'?item.key+' · v'+item.version+' · 保存时为草稿':
      item.kind==='preview'?'方案 '+short(item.plan)+' · 此步仅预览':
      '快照 '+short(item.snapshot)+' · 当时 DRC '+(item.native_drc==='PASS'?'通过':'待核对')+
      ' · CAM '+(item.cam==='PASS'?'通过':'待核对');
    el('span',line,box);
    if(item.kind==='board')el('strong','生产未授权',box);
    return box;
  }

  function detail(parent,turn,scope,step,active){
    for(const item of turn.deliveries||[]){
      const box=card(parent,item);
      const details=el('details','',box);
      el('summary','版本与来源',details);
      if(item.kind==='board'){
        const learn=el('button','读懂 DRC 和 CAM',box.querySelector('.turn-delivery-head'));learn.className='link';
        learn.onclick=()=>{if(active())hardwareStudy.open(learn,{label:'候选 PCB'},'cam');};
      }
      const ids=[['方案',item.plan],['临时快照',item.preview],
        [item.kind==='preview'?'输入快照':'候选快照',item.snapshot],['文件 SHA-256',item.sha256]];
      for(const [label,value] of ids)if(value)el('p',label+'　'+value,details);
      if(item.kind==='preview')continue;
      const check=el('button','核对当前版本',box);
      const note=el('div','',box);note.className='turn-check';note.setAttribute('role','status');
      const actions=el('div','',box),output=el('div','',box);
      actions.className='turn-parts';
      let seq=0;
      async function verify(part){
        const ticket=++seq;
        const valid=()=>ticket===seq&&active()&&box.isConnected;
        if(!valid())return;
        check.disabled=true;note.dataset.state='pending';note.textContent='正在核对本地文件…';
        output.replaceChildren();actions.replaceChildren();
        try{
          const data=await invoke('turn_delivery',scope.project,turn.stage,JSON.stringify({
            history_id:scope.history_id,turn_id:turn.id,number:turn.number,step:item.step,part
          }));
          if(!valid())return;
          if(data.stage!==turn.stage||data.history_id!==scope.history_id||data.turn_id!==turn.id||data.step!==item.step)
            throw Error('交付位置已变化，请重新打开');
          if(data.status!=='current'){
            note.dataset.state='warning';
            note.textContent=problems[data.status]||'当前版本暂不可用。';
            return;
          }
          note.dataset.state='current';
          note.textContent=item.kind==='draft'?'文件与记录同版 · '+(data.signed?'已签认':'未签认'):
            '候选、源工程与报告同版 · 原生 DRC、CAM 记录通过 · 生产未授权';
          for(const key of data.files){
            if(!Object.hasOwn(parts,key))continue;
            const open=el('button',parts[key],actions);
            open.setAttribute('aria-pressed',String(part===key));
            open.onclick=()=>verify(key);
          }
          if(data.preview){
            const file=data.preview;
            el('small',file.path+' · '+file.bytes.toLocaleString()+' 字节'+(file.truncated?' · 仅预览前 32 KiB':''),output);
            el('pre',file.text,output).className='turn-file';
            output.tabIndex=-1;output.focus({preventScroll:true});
            output.scrollIntoView?.({block:'nearest'});
          }
        }catch(e){
          if(valid()){note.dataset.state='warning';note.textContent='核对失败，'+String(e);}
        }finally{
          if(valid()){check.disabled=false;check.textContent='重新核对';}
        }
      }
      check.onclick=()=>verify();
      if(step===item.step)verify();
    }
  }
  return {card,detail};
})();
