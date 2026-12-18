const manager = $('#manager');
const toolNames = {
  skill_discover:'推荐匹配技能',skill_read:'读取技能与附件',skill_run:'运行技能数值公式',
  pcb_quality:'PCB 几何与布线质量',
  workflow_plan:'需求与验收规划',workflow_find:'项目经验',workflow_preview:'修改预览',
  workflow_verify:'候选复验',workflow_check:'交付复核',workflow_capabilities:'能力目录',
  module_preview:'预览模块组合',reference_search:'检索参考',reference_inspect:'查看来源',reference_fetch:'缓存资料',
  reference_analyze:'分析参考',reference_compare:'对比参考',reference_select:'生成参考交接材料',
  find_device:'查询嘉立创真实器件',record_intent:'记录独立引脚意图',prepare_design:'选料并展开模块',
  draw_native:'绘制工程原理图并同步 PCB',audit_native:'复核原理图、BOM 和焊盘',
  board_query:'查询位号、引脚与网络',move_candidate:'在候选副本移动器件',generate_schematic:'生成原理图并导出网表',
  delegate:'同步派工',delegate_background:'后台分析',memory_search:'记忆检索',lookup_record:'查询共享记录',
  read_input:'读取检查输入',check_review:'签认核验',check_netlist:'网表核验',check_drc:'电气规则检查',
  verify_voltage:'电压兼容性',verify_power:'功耗预算',verify_placement:'布局距离',verify_footprint:'封装核验',
  verify_fabrication:'制造包检查',save_lesson:'保存经验',find_lessons:'检索经验',publish_record:'发布记录',
  cite_record:'引用记录',request_change:'提出变更',review_output:'提交复核',resume_change:'恢复工序',shared_status:'共享状态'
};
$('#manager-close').onclick=()=>manager.close();
function resetSheet(){manager.classList.remove('sheet');manager.removeAttribute('style');}
manager.addEventListener('close',()=>{if(!manager.open)resetSheet();});
function modal(title){
  if(manager.open&&manager.classList.contains('sheet'))manager.close();
  resetSheet();
  $('#manager-title').textContent=title;
  $('#manager-error').textContent='';
  const body=$('#manager-body');body.replaceChildren();
  if(!manager.open)manager.showModal();
  return el('section','',body);
}
// While the drawing is docked, analysis opens as a non-modal sheet over the chat column,
// so the drawing stays visible and clickable. Otherwise it falls back to the modal.
function placeSheet(){
  if(!manager.classList.contains('sheet')||!manager.open)return;
  const area=document.querySelector('body > main').getBoundingClientRect(),style=manager.style;
  if(area.width>=360&&area.height>0){
    Object.assign(style,{left:area.left+'px',top:area.top+'px',width:area.width+'px',height:area.height+'px'});
  }else{
    const width=Math.min(560,Math.round(innerWidth*.46));
    Object.assign(style,{left:(innerWidth-width-12)+'px',top:'12px',width:width+'px',height:(innerHeight-24)+'px'});
  }
}
function sheet(title){
  if(!(document.body.classList.contains('docked')&&$('#drawing').open))return modal(title);
  if(manager.open&&!manager.classList.contains('sheet'))manager.close();
  manager.classList.add('sheet');
  $('#manager-title').textContent=title;
  $('#manager-error').textContent='';
  const body=$('#manager-body');body.replaceChildren();
  if(!manager.open)manager.show();
  placeSheet();
  return el('section','',body);
}
window.addEventListener('resize',placeSheet);
new ResizeObserver(placeSheet).observe(document.querySelector('body > main'));
window.addEventListener('keydown',event=>{
  if(event.key==='Escape'&&!event.isComposing&&manager.open&&manager.classList.contains('sheet')&&!document.querySelector(':modal')){
    event.preventDefault();event.stopPropagation();manager.close();
  }
},true);
function reportError(e){$('#manager-error').textContent=String(e);}
function skillPreview(row,id,read){
  const button=el('button','查看',row);
  button.onclick=async()=>{
    const panel=row.querySelector('.skill-preview');
    if(panel){panel.remove();button.textContent='查看';return;}
    button.disabled=true;
    try{
      const data=await read({action:'preview',id});
      const body=el('div','',row);body.className='skill-preview';
      button.textContent='收起';
      el('small',[data.chain.join(' → '),data.origin||data.source,'SHA-256 '+data.digest].join('\n'),body);
      if(data.blocked.length)el('p','已隔离 '+data.blocked.join('、'),body);
      const files=el('select','',body);files.setAttribute('aria-label','技能文件');
      for(const file of data.files)el('option',file,files).value=file;
      files.value='SKILL.md';
      const text=el('pre',data.text,body);
      files.onchange=async()=>{
        files.disabled=true;
        try{text.textContent=(await read({action:'preview',id,file:files.value})).text;}
        catch(e){text.textContent='读取失败';reportError(e);}
        finally{files.disabled=false;}
      };
    }catch(e){reportError(e);}finally{button.disabled=false;}
  };
}
function skillFeedback(box,read,save){
  const section=el('details','',box);el('summary','技能调用记录与反馈',section);
  const body=el('div','',section);
  section.ontoggle=async()=>{
    if(!section.open)return;
    body.textContent='正在读取…';
    try{
      const data=await read({action:'report'});
      body.replaceChildren();
      if(!data.runs.length){el('p','当前代理暂无技能调用记录。',body);return;}
      el('small','显示最近 100 次调用。读取或计算成功只代表工具运行完成。',body);
      for(const item of data.runs){
        const row=el('details','',body);
        el('summary',item.name+' · '+item.status+' · '+new Date(item.at*1000).toLocaleString(),row);
        el('small',item.action+' · '+item.digest.slice(0,12),row);
        const form=el('form','',row),rating=el('select','',form);
        rating.setAttribute('aria-label','技能效果');
        for(const [key,label] of [['','请选择评价'],['useful','有帮助'],['needs_work','需改进'],['incorrect','有错误']])
          el('option',label,rating).value=key;
        rating.required=true;rating.value=item.feedback||'';
        const note=el('textarea','',form);note.required=true;note.maxLength=1000;note.value=item.note||'';
        note.placeholder='说明适用条件、问题或待补充的反例';
        const submit=el('button','保存反馈',form);
        form.onsubmit=async e=>{
          e.preventDefault();submit.disabled=true;
          try{await save({action:'feedback',run:item.id,outcome:rating.value,note:note.value});submit.textContent='已保存';}
          catch(err){reportError(err);}finally{submit.disabled=false;}
        };
        form.oninput=()=>{submit.textContent='保存反馈';};
      }
    }catch(e){body.textContent='读取失败';reportError(e);}
  };
}
async function openLibrary(project,stage,tab){
  const scope=stage||'project';
  const box=modal((tab==='skills'?'技能库':'插件库')+' · '+displayStage(folders.get(project).data,scope));
  const request=args=>invoke('library_save',project,scope,JSON.stringify(args));
  const read=args=>invoke('library',project,scope,JSON.stringify(args));
  try {
    const view=await invoke('library',project,scope);
    if(!box.isConnected)return;
    const search=el('input','',box);search.placeholder='搜索名称或内容';search.type='search';
    if(tab==='skills')skillFeedback(box,read,request);
    const rows=el('div','',box);
    search.oninput=()=>{for(const row of rows.children)row.style.display=row.textContent.toLowerCase().includes(search.value.trim().toLowerCase())?'':'none';};
    const checks=new Map();
    function option(id,title,description,checked){
      const row=el('article','',rows), label=el('label','',row),check=el('input','',label);
      check.type='checkbox';check.checked=checked;checks.set(id,check);
      const text=el('span',title+'\n',label);el('small',description,text);
      return row;
    }
    if(tab==='skills'){
      el('small','每个代理最多启用 4 项。技能包按版本绑定，更新后需重新勾选。仅手动技能以 /技能名 开始提问。',box);
      if(view.prefs.skills.some(id=>id.startsWith('pack:')&&!Object.hasOwn(view.skills,id)))
        el('p','部分技能包或依赖版本已变化，原选择已失效。请核对后重新勾选。',box);
      for(const [id,[name,body]] of Object.entries(view.skills)){
        const row=option(id,name,body,view.prefs.skills.includes(id));
        if(id.startsWith('pack:'))skillPreview(row,id,read);
        if(view.builtin.includes(id))continue;
        const del=el('button','删除',row);del.className='danger';
        del.onclick=async()=>{
          if(del.textContent==='删除'){del.textContent='确认从所有项目删除';return;}
          try{await request({action:'remove',id});checks.delete(id);row.remove();}catch(e){reportError(e);}
        };
      }
      const add=el('details','',box);el('summary','＋ 新建技能',add);
      const form=el('form','',add),name=el('input','',form),body=el('textarea','',form);
      name.placeholder='技能名称';name.maxLength=60;name.required=true;
      body.placeholder='技能指令';body.maxLength=1500;body.required=true;
      const create=el('button','添加到技能库',form);
      form.onsubmit=async e=>{
        e.preventDefault();create.disabled=true;
        try{
          const result=await request({action:'add',name:name.value,body:body.value});
          const [id,[title,content]]=Object.entries(result.skills).find(([,v])=>v[0]===name.value.trim());
          option(id,title,content,true);add.open=false;form.reset();search.value='';search.oninput();
        }catch(err){reportError(err);}finally{create.disabled=false;}
      };
    }else{
      for(const id of view.tools)option(id,toolNames[id]||id,id,!view.prefs.disabled.includes(id));
    }
    const footer=el('footer','',box),save=el('button','保存到当前代理',footer);save.className='primary';
    save.onclick=async()=>{
      save.disabled=true;
      const prefs={...view.prefs,action:'set'};
      if(tab==='skills')prefs.skills=[...checks].filter(([,c])=>c.checked).map(([k])=>k);
      else {prefs.skills=prefs.skills.filter(id=>Object.hasOwn(view.skills,id));prefs.disabled=[...checks].filter(([,c])=>!c.checked).map(([k])=>k);}
      try{await request(prefs);manager.close();}catch(e){reportError(e);save.disabled=false;}
    };
  }catch(e){reportError(e);}
}
function confirmArchive(project,stage,name){
  const body=modal('移入回收站');
  el('p',`确认移除「${name}」？工程文件、对话和记忆将保留。`,body);
  const btn=el('button','移入回收站',body);btn.className='danger';
  btn.onclick=async()=>{
    btn.disabled=true;
    try{
      if([...pendingThreads].some(k=>JSON.parse(k)[0]===project))throw Error('请等待对话完成');
      if ($('#drawing').open && $('#dv-connect').dataset.linked==='true') throw Error('请先在工程视图断开立创查看副本');
      await invoke('archive_item',project,stage);
      if(stage){select(project);await load(project);}
      else{folders.get(project).node.remove();folders.delete(project);const next=folders.keys().next().value||'';select(next);if(next)folders.get(next).node.open=true;}
      manager.close();
    }catch(e){reportError(e);btn.disabled=false;}
  };
}
$('#trash').onclick=async()=>{
  const box=modal('回收站');
  try{
    const items=await invoke('recycle_list');
    if(!items.length)el('p','回收站为空',box);
    for(const {project,stage,name} of items){
      const row=el('article','',box);el('span',stage?`${project} / ${name}`:project,row);
      const restore=el('button','恢复',row);
      restore.onclick=async()=>{
        restore.disabled=true;
        try{await invoke('restore_item',project,stage);const folder=folders.get(project)||addFolder(project);
          if(folder.node.open){await load(project);select(project,stage);}
          else {folder.resume=stage;folder.node.open=true;}
          manager.close();
        }catch(e){reportError(e);restore.disabled=false;}
      };
    }
  }catch(e){reportError(e);}
};
