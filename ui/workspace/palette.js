// Ctrl+K: search every action by name. The list is rebuilt from the current selection each time it opens.
const palette=(()=>{
  const dialog=document.createElement('dialog');
  dialog.id='palette';dialog.setAttribute('aria-label','命令面板');
  document.body.append(dialog);
  const input=el('input','',dialog);
  input.type='search';input.placeholder='输入命令、工序或项目名称…';
  input.setAttribute('aria-label','搜索命令');input.setAttribute('role','combobox');
  input.setAttribute('aria-controls','palette-list');input.setAttribute('aria-expanded','true');
  const list=el('ul','',dialog);list.id='palette-list';list.setAttribute('role','listbox');
  const empty=el('p','没有匹配的命令',dialog);empty.hidden=true;
  let items=[],shown=[],at=0;
  const click=selector=>()=>document.querySelector(selector)?.click();
  function commands(){
    const out=[],add=(label,group,run,danger=false,keys='')=>out.push({label,group,run,danger,keys});
    const project=selectedProject,stage=selectedStage,data=folders.get(project)?.data;
    const docked=document.body.classList.contains('docked')&&$('#drawing').open;
    if(project&&data){
      const run=document.querySelector('.stage-head .stage-run');
      if(run&&!run.disabled)add(run.textContent,'当前工序',()=>run.click());
      for(const button of document.querySelectorAll('.stage-head .stage-nav button:not(:disabled)'))
        if(button.title)add(button.title,'当前工序',()=>button.click());
      add(docked?'关闭工程视图':'打开工程视图','工程视图',click(docked?'#dv-close':'#open-drawing'));
      if(docked){
        for(const option of $('#dv-more').querySelectorAll('option[value]:not([value=""])')){
          add(option.textContent,'分析',()=>{const more=$('#dv-more');more.value=option.value;more.dispatchEvent(new Event('change'));});
        }
      }
      for(const [id,label] of [['workflow','设计流程'],['reference_search','参考检索'],['modules','模块库'],['project_index','工程索引']])
        add(label,'设计工具',()=>openOperations(id));
      add('时间线','记录',()=>openOperations('timeline'));
      for(const [id,label] of [['resume_checks','断点检查'],['doctor','环境体检'],['evaluate','离线评测']])
        add(label,'诊断',()=>openOperations(id));
      add('能力管理 · 技能','代理',()=>openLibrary(project,stage,'skills'));
      add('能力管理 · 插件','代理',()=>openLibrary(project,stage,'plugins'));
      add('代理配置、记忆与会话分段','代理',click('.agent-toggle'));
      for(const [page,label] of [['files','文件'],['proof','证据'],['activity','动态'],['learning','学习']])
        add('右栏 · '+label,'面板',click(`#tabs [data-page=${page}]`));
      add('P0 项目主代理','跳转工序',()=>select(project));
      for(const s of data.stages)add(`${s.number} ${s.name}`,'跳转工序',()=>select(project,s.id),false,labels[s.status]);
    }
    for(const name of folders.keys())if(name!==project)add(name,'切换项目',()=>workbench.go(name));
    add('新建项目','工作区',()=>{const box=$('#create-box');box.open=true;box.querySelector('input').focus();});
    add('硬件学堂 · 离线课程与实验','学习',()=>hardwareStudy.open(document.activeElement,learningScope()));
    add('全部项目','工作区',click('#all-projects'));
    add('全部任务','工作区',click('#all-jobs'));
    add('模型设置','工作区',click('#models'));
    add('安全中心','工作区',click('#security'));
    add('回收站','工作区',click('#trash'));
    for(const option of wallpaper.options)if(option.value!==wallpaper.value)add('壁纸切换为'+option.textContent,'工作区',()=>{
      wallpaper.value=option.value;wallpaper.onchange();
    });
    if(runControl.canStop())add('停止所有新任务和工具调用','工作区',runControl.stop,true,'Ctrl Alt Esc');
    return out;
  }
  function mark(){
    list.querySelectorAll('li').forEach((li,i)=>li.setAttribute('aria-selected',String(i===at)));
    input.setAttribute('aria-activedescendant',shown.length?'palette-'+at:'');
    list.children[at]?.scrollIntoView({block:'nearest'});
  }
  function paint(){
    const terms=input.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    shown=items.filter(c=>{const text=`${c.label} ${c.group}`.toLowerCase();return terms.every(t=>text.includes(t));}).slice(0,60);
    at=Math.min(at,Math.max(shown.length-1,0));
    list.replaceChildren();
    empty.hidden=!!shown.length;
    shown.forEach((c,i)=>{
      const li=el('li',c.label,list);
      li.id='palette-'+i;li.setAttribute('role','option');
      if(c.danger)li.className='danger';
      el('small',c.keys||c.group,li);
      li.onmousemove=()=>{if(at!==i){at=i;mark();}};
      li.onclick=()=>execute(c);
    });
    mark();
  }
  function execute(command){
    dialog.close();
    try{command.run();}catch(e){error(e);}
  }
  input.oninput=()=>{at=0;paint();};
  input.onkeydown=e=>{
    if(e.isComposing)return;
    if(e.key==='ArrowDown'||e.key==='ArrowUp'){
      e.preventDefault();
      if(shown.length){at=(at+(e.key==='ArrowDown'?1:shown.length-1))%shown.length;mark();}
    }else if(e.key==='Enter'&&shown[at]){e.preventDefault();execute(shown[at]);}
  };
  dialog.addEventListener('click',e=>{if(e.target===dialog)dialog.close();});
  function open(){
    if(dialog.open||document.querySelector(':modal'))return;
    items=commands();input.value='';at=0;paint();
    dialog.showModal();input.focus();
  }
  document.addEventListener('keydown',e=>{
    if((e.ctrlKey||e.metaKey)&&!e.altKey&&!e.shiftKey&&e.key.toLowerCase()==='k'&&!e.isComposing&&!e.repeat){
      e.preventDefault();
      if(dialog.open)dialog.close();else open();
    }
  });
  $('#palette-open').onclick=open;
  return {open,commands};
})();
