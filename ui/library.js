const manager = $('#manager');
const toolNames = {
  pcb_quality:'PCB 几何与布线质量',
  workflow_plan:'需求与验收规划',workflow_find:'项目经验',workflow_preview:'修改预览',
  workflow_verify:'候选复验',workflow_check:'交付复核',workflow_capabilities:'能力目录',
  reference_search:'检索参考',reference_inspect:'查看来源',reference_fetch:'缓存资料',
  reference_analyze:'分析参考',reference_compare:'对比参考',reference_select:'生成参考交接材料',
  board_query:'查询位号、引脚与网络',move_candidate:'在候选副本移动器件',
  delegate:'同步派工',delegate_background:'后台分析',memory_search:'记忆检索',lookup_record:'查询共享记录',
  read_input:'读取检查输入',check_review:'签认核验',check_netlist:'网表核验',check_drc:'电气规则检查',
  verify_voltage:'电压兼容性',verify_power:'功耗预算',verify_placement:'布局距离',verify_footprint:'封装核验',
  verify_fabrication:'制造包检查',save_lesson:'保存经验',find_lessons:'检索经验',publish_record:'发布记录',
  cite_record:'引用记录',request_change:'提出变更',review_output:'提交复核',resume_change:'恢复工序',shared_status:'共享状态'
};
$('#manager-close').onclick=()=>manager.close();
function modal(title){
  $('#manager-title').textContent=title;
  $('#manager-error').textContent='';
  const body=$('#manager-body');body.replaceChildren();
  if(!manager.open)manager.showModal();
  return el('section','',body);
}
function reportError(e){$('#manager-error').textContent=String(e);}
async function openLibrary(project,stage,tab){
  const scope=stage||'project';
  const box=modal((tab==='skills'?'技能库':'插件库')+' · '+displayStage(folders.get(project).data,scope));
  const request=args=>invoke('library_save',project,scope,JSON.stringify(args));
  try {
    const view=await invoke('library',project,scope);
    if(!box.isConnected)return;
    const search=el('input','',box);search.placeholder='搜索名称或内容';search.type='search';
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
      for(const [id,[name,body]] of Object.entries(view.skills)){
        const row=option(id,name,body,view.prefs.skills.includes(id));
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
