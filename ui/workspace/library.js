const manager = $('#manager');
const toolNames = {
  activate_tools:'加载本轮专用工具',schedule_stages:'按依赖调度工序',find_devices:'批量查料',
  draw_draft:'绘制预审草图',engineering_search:'工程联合检索',verify_part_evidence:'器件证据核查',query_detail:'读取本轮检索详情',
  skill_discover:'推荐匹配技能',skill_read:'读取技能与附件',skill_run:'运行技能数值公式',
  pcb_quality:'PCB 几何与布线质量',pcb_build:'生成并复核四层 PCB 候选',
  engineering_decide:'待决定与证据复核',
  workflow_plan:'需求与验收规划',workflow_find:'项目经验',workflow_preview:'修改预览',
  workflow_verify:'候选复验',workflow_check:'交付复核',workflow_capabilities:'能力目录',
  module_preview:'预览模块组合',reference_search:'检索参考',reference_inspect:'查看来源',reference_fetch:'缓存资料',
  reference_analyze:'分析参考',reference_compare:'对比参考',reference_select:'生成参考交接材料',
  find_device:'查询嘉立创真实器件',record_intent:'记录独立引脚意图',prepare_design:'选料并展开模块',
  draw_native:'绘制工程原理图并同步 PCB',audit_native:'复核原理图、BOM 和焊盘',
  board_query:'查询位号、引脚与网络',move_candidate:'在候选副本移动器件',generate_schematic:'生成原理图并导出网表',
  delegate:'同步派工',delegate_background:'后台分析',memory_search:'记忆检索',lookup_record:'查询共享记录',
  read_input:'读取检查输入',check_review:'签认核验',check_handoff:'查询调研交接状态',check_netlist:'网表核验',check_drc:'电气规则检查',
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
const KIND_LABELS={builtin:'内置指令',custom:'自定义',extension:'文件扩展',pack:'技能包'};
const STATUS_LABELS={new:'新技能',update:'可更新',same:'已导入'};
function stamp(seconds){return seconds?new Date(seconds*1000).toLocaleString():'';}
function textTime(seconds){return seconds?new Date(seconds*1000).toLocaleString():'';}
function badges(parent,items){
  for(const [text,tone] of items){
    if(!text)continue;
    const span=el('span',text,parent);span.className='cap-badge'+(tone?' '+tone:'');
  }
}
function showPreview(row,entry,read){
  const button=el('button','查看',row);
  button.onclick=async()=>{
    const panel=row.querySelector('.skill-preview');
    if(panel){panel.remove();button.textContent='查看';return;}
    button.disabled=true;
    try{
      const body=el('div','',row);body.className='skill-preview';
      button.textContent='收起';
      if(entry.kind!=='pack'){
        el('small',KIND_LABELS[entry.kind]+' · '+(entry.source||''),body);
        el('pre',entry.body||'',body);
        return;
      }
      const data=await read({action:'preview',id:entry.id});
      el('small',[data.chain.join(' → '),data.source||'',data.meta.version?('v'+data.meta.version):'','SHA-256 '+data.digest].filter(Boolean).join('\n'),body);
      const risk=data.risk||{};
      if(risk.warnings&&risk.warnings.length)el('p','提示：'+risk.warnings.join('；'),body);
      if(risk.suspicious&&risk.suspicious.length){
        const warn=el('details','',body);el('summary','需要人工确认的指令式文本 ('+risk.suspicious.length+')',warn);
        for(const item of risk.suspicious)el('small',item.file+':'+item.line+' · '+item.text,warn);
      }
      if(data.blocked&&data.blocked.length)el('p','已隔离 '+data.blocked.join('、'),body);
      const files=el('select','',body);files.setAttribute('aria-label','技能文件');
      for(const file of data.files)el('option',file,files).value=file;
      files.value='SKILL.md';
      const text=el('pre',data.text,body);
      const test=el('button','运行自测',body);const testOut=el('pre','',body);testOut.hidden=true;
      files.onchange=async()=>{
        files.disabled=true;
        try{text.textContent=(await read({action:'preview',id:entry.id,file:files.value})).text;}
        catch(e){text.textContent='读取失败';reportError(e);}
        finally{files.disabled=false;}
      };
      test.onclick=async()=>{
        test.disabled=true;testOut.hidden=false;testOut.textContent='正在运行…';
        try{
          const result=await read({action:'test',name:data.meta.name,digest:data.digest});
          testOut.textContent=result.status+' · '+(result.reason||'')+'\n'+(result.cases||[]).map(c=>
            `${c.case||''} ${c.status} ${c.file||''} ${c.reason||('期望 '+c.expected+' 实际 '+c.actual)}`).join('\n');
        }catch(e){testOut.textContent='自测失败';reportError(e);}
        finally{test.disabled=false;}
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
        el('summary',item.name+' · '+item.status+' · '+stamp(item.at),row);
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
  const box=modal('能力管理 · '+displayStage(folders.get(project).data,scope));
  const read=args=>invoke('library',project,scope,JSON.stringify(args));
  const request=args=>invoke('library_save',project,scope,JSON.stringify(args));
  let view, selected, disabled, targets=new Set(), active=tab==='plugins'?'plugins':'skills';
  const content=el('div','',box);content.className='cap-content';
  const tabs=el('nav','',box);tabs.className='cap-tabs';tabs.setAttribute('aria-label','能力管理分类');
  const tabDefs=[['skills','技能'],['plugins','插件'],['presets','预设'],['records','记录']];
  const tabButtons={};
  for(const [id,label] of tabDefs){
    const button=el('button',label,tabs);button.type='button';tabButtons[id]=button;
    button.onclick=()=>{active=id;render();};
  }
  function sync(){
    selected=new Set(view.prefs.skills.filter(id=>Object.hasOwn(view.skills,id)));
    disabled=new Set(view.prefs.disabled);
  }
  async function reload(){
    view=await invoke('library',project,scope);
    sync();render();
  }
  async function saveConfig(){
    return request({action:'set',skills:[...selected].filter(id=>Object.hasOwn(view.skills,id)),
      disabled:[...disabled],targets:[...targets]});
  }
  function render(){for(const [id,button] of Object.entries(tabButtons))button.setAttribute('aria-pressed',String(id===active));
    content.replaceChildren();
    if(active==='skills')renderSkills();else if(active==='plugins')renderPlugins();
    else if(active==='presets')renderPresets().catch(reportError);else renderRecords().catch(reportError);}
  function searchBox(parent,placeholder,onInput){
    const input=el('input','',parent);input.type='search';input.placeholder=placeholder;
    input.setAttribute('aria-label',placeholder);input.oninput=()=>onInput(input.value.trim().toLowerCase());
    return input;
  }
  function renderSkills(){
    const note=el('p','每个代理最多启用 4 项。技能包按版本绑定，更新后需重新勾选。仅手动技能以 /技能名 开始提问。',content);
    note.className='cap-note';
    if(view.stale.length){
      const stale=el('div','',content);stale.className='cap-stale';
      el('strong','部分技能包或依赖版本已变化，原选择已失效：',stale);
      for(const item of view.stale){
        const row=el('div','',stale);
        el('span',item.slug,row);
        if(item.current){
          const fix=el('button','改用新版本',row);
          fix.onclick=()=>{selected.add(item.current);render();};
        }
      }
    }
    skillFeedback(content,read,request);
    const filterBox=el('div','',content);filterBox.className='cap-filter';
    const search=searchBox(filterBox,'搜索名称、说明或来源','');
    const rows=el('div','',content);rows.className='cap-list';
    for(const entry of view.entries){
      const row=el('article','',rows);row.className='cap-row';
      const label=el('label','',row),check=el('input','',label);
      check.type='checkbox';check.checked=selected.has(entry.id);
      check.onchange=()=>{if(check.checked)selected.add(entry.id);else selected.delete(entry.id);};
      const title=el('span','',label);
      el('strong',entry.title,title);
      const badgeRow=el('span','',title);badgeRow.className='cap-badges';
      badges(badgeRow,[[KIND_LABELS[entry.kind]||entry.kind,entry.kind==='pack'?'pack':''],
        [entry.version?'v'+entry.version:'', ''], [entry.manual?'仅手动 /'+entry.slug:'','warn'],
        [entry.selected?'当前已选':'','']]);
      el('small',entry.description||entry.body||'',title);
      const meta=el('span','',row);meta.className='cap-meta';
      const parts=[entry.kind==='pack'?entry.slug:'',entry.source,entry.license,entry.deps.length?'依赖 '+entry.deps.join(' → '):'',
        entry.stages.length?'工序 '+entry.stages.join(','):'',entry.blocked.length?'隔离 '+entry.blocked.length+' 个附件':''].filter(Boolean);
      if(parts.length)el('small',parts.join(' · '),meta);
      if(entry.risk&&entry.risk.warnings&&entry.risk.warnings.length)el('small','提示：'+entry.risk.warnings.join('；'),meta);
      if(entry.kind==='pack')showPreview(row,entry,read);
      if(entry.kind==='custom'||entry.kind==='extension'){
        const del=el('button','删除',row);del.className='danger';
        del.onclick=async()=>{
          if(del.textContent==='删除'){del.textContent='确认删除';return;}
          try{await request({action:'remove',id:entry.id});selected.delete(entry.id);await reload();}
          catch(e){reportError(e);}
        };
      }
      row.dataset.search=[entry.title,entry.description,entry.body,entry.source,entry.license,entry.slug].join(' ').toLowerCase();
    }
    search.oninput=()=>{const q=search.value.trim().toLowerCase();
      for(const row of rows.children)row.style.display=!q||row.dataset.search.includes(q)?'':'none';};
    renderInstalled(content);
    renderImport(content);
    const add=el('details','',content);el('summary','＋ 新建技能',add);
    const form=el('form','',add),name=el('input','',form),body=el('textarea','',form);
    name.placeholder='技能名称';name.maxLength=60;name.required=true;
    body.placeholder='技能指令';body.maxLength=1500;body.required=true;
    const create=el('button','添加到技能库',form);
    form.onsubmit=async e=>{
      e.preventDefault();create.disabled=true;
      try{await request({action:'add',name:name.value,body:body.value});await reload();}
      catch(err){reportError(err);}finally{create.disabled=false;}
    };
    const footer=el('footer','',content),save=el('button','保存到当前代理',footer);save.className='primary';
    save.onclick=async()=>{save.disabled=true;
      try{await request({action:'set',skills:[...selected].filter(id=>Object.hasOwn(view.skills,id)),
        disabled:[...disabled],targets:[...targets]});manager.close();}
      catch(e){reportError(e);save.disabled=false;}};
  }
  function renderInstalled(parent){
    const external=view.installed_packs||[];
    if(!external.length)return;
    const section=el('details','',parent);section.className='cap-installed';
    el('summary','已导入技能包 ('+external.length+')',section);
    for(const pack of external){
      const row=el('article','',section);row.className='cap-row';
      const head=el('div','',row);head.className='cap-pack-head';
      el('strong',pack.title||pack.name,head);
      badges(head,[[pack.active?'已激活 v'+(pack.versions.find(v=>v.digest===pack.active)||{}).version:'未激活',pack.active?'':'warn'],
        ['版本 '+pack.versions.length,'']]);
      if(pack.description)el('small',pack.description,row);
      const actions=el('div','',row);actions.className='cap-actions';
      const versionsBox=el('div','',row);versionsBox.className='skill-preview';versionsBox.hidden=true;
      const toggle=el('button','版本与回滚',actions);
      toggle.onclick=async()=>{
        if(!versionsBox.hidden){versionsBox.hidden=true;return;}
        versionsBox.hidden=false;versionsBox.textContent='正在读取…';
        try{
          const data=await read({action:'versions',name:pack.name});
          versionsBox.replaceChildren();
          el('small','当前：'+(data.active?data.active.slice(0,12):'未激活'),versionsBox);
          for(const version of data.versions){
            const line=el('div','',versionsBox);line.className='cap-version';
            const activeVersion=data.active===version.digest;
            el('span',(version.version||'')+' · '+version.digest.slice(0,12)+' · '+(activeVersion?'当前激活':'未激活'),line);
            if(!activeVersion){
              const act=el('button','激活',line);
              act.onclick=async()=>{try{await request({action:'activate',digest:version.digest});await reload();}catch(e){reportError(e);}};
              if(data.active){
                const compare=el('button','与当前对比',line);
                compare.onclick=async()=>{
                  try{const diff=await read({action:'diff',name:pack.name,old:data.active,new:version.digest});
                    const out=el('pre','',line);
                    const metaKeys=Object.keys(diff.meta);
                    out.textContent=[metaKeys.length?'元数据变化：'+metaKeys.join('、'):'',
                      '新增文件：'+(diff.files.added.join('、')||'无'),'删除文件：'+(diff.files.removed.join('、')||'无'),
                      '修改文件：'+(diff.files.changed.join('、')||'无'),
                      ...Object.entries(diff.diff).map(([f,t])=>'--- '+f+'\n'+t)].filter(Boolean).join('\n');
                  }catch(e){reportError(e);}
                };
              }
              const del=el('button','卸载',line);del.className='danger';
              del.onclick=async()=>{
                if(del.textContent==='卸载'){del.textContent='确认卸载';return;}
                try{await request({action:'uninstall',name:pack.name,digest:version.digest});await reload();}catch(e){reportError(e);}
              };
            }
            const test=el('button','自测',line);
            test.onclick=async()=>{try{const result=await read({action:'test',name:pack.name,digest:version.digest});
              el('pre',result.status+' · '+(result.reason||'')+'\n'+(result.cases||[]).map(c=>`${c.case} ${c.status} ${c.reason||''}`).join('\n'),line);
            }catch(e){reportError(e);}};
          }
        }catch(e){versionsBox.textContent='读取失败';reportError(e);}
      };
      if(pack.active){
        const rb=el('button','回滚上一版',actions);
        rb.onclick=async()=>{try{await request({action:'rollback',name:pack.name});await reload();}catch(e){reportError(e);}};
      }
    }
  }
  function renderImport(parent){
    const section=el('details','',parent);el('summary','＋ 导入技能包目录',section);
    const form=el('form','',section),input=el('input','',form);
    input.placeholder='技能库根目录路径';input.required=true;input.setAttribute('aria-label','技能库根目录路径');
    const scan=el('button','扫描',form);const result=el('div','',section);
    form.onsubmit=async e=>{
      e.preventDefault();scan.disabled=true;result.textContent='正在扫描…';
      try{
        const report=await read({action:'scan',root:input.value.trim()});
        result.replaceChildren();
        const checks=[];
        for(const item of report.items){
          const row=el('article','',result);row.className='cap-row';
          const label=el('label','',row),check=el('input','',label);check.type='checkbox';
          check.checked=item.status!=='same';checks.push([item.name,check]);
          const title=el('span','',label);el('strong',item.title||item.name,title);
          const badgeRow=el('span','',title);badgeRow.className='cap-badges';
          badges(badgeRow,[[STATUS_LABELS[item.status]||item.status,item.status==='same'?'':'warn'],
            [item.version?'v'+item.version:'',''], [item.active?'当前激活':'','']]);
          el('small',item.name+' · '+item.license,title);
        }
        for(const error of report.errors||[]){
          const row=el('p','✗ '+error.name+' · '+error.error,result);row.className='danger';
        }
        if(report.items.length){
          const apply=el('button','导入所选',result);apply.className='primary';
          apply.onclick=async()=>{
            apply.disabled=true;
            const names=checks.filter(([,c])=>c.checked).map(([name])=>name);
            try{
              const done=await request({action:'import',root:input.value.trim(),names});
              el('p','已导入 '+done.count+' 个技能包'+(done.errors.length?'，另有 '+done.errors.length+' 个问题':''),result);
              await reload();
            }catch(e){reportError(e);apply.disabled=false;}
          };
        }
      }catch(e){result.textContent='扫描失败';reportError(e);}
      finally{scan.disabled=false;}
    };
  }
  function renderPlugins(){
    const note=el('p','勾选表示允许当前代理使用。停用只影响当前代理；检查类工具被停用会阻止对应复核。',content);
    note.className='cap-note';
    const filterBox=el('div','',content);filterBox.className='cap-filter';
    const search=searchBox(filterBox,'搜索工具名称或说明','');
    const reset=el('button','恢复默认',filterBox);
    const groups=[];
    const rows=el('div','',content);rows.className='cap-list';
    const order=['read','write','check','flow'];
    const labels={read:'只读',write:'写入',check:'检查',flow:'流程'};
    for(const category of order){
      const names=view.tools.filter(id=>((view.tool_info[id]||{}).category||'write')===category);
      if(!names.length)continue;
      const section=el('section','',rows);section.className='cap-group';
      const head=el('h3',(labels[category]||category)+' ('+names.length+')',section);head.className='cap-group-title';
      for(const id of names){
        const info=view.tool_info[id]||{name:id,label:toolNames[id]||id,description:'',category:category,
          category_label:labels[category]||category,readonly:false,group_label:''};
        const row=el('article','',section);row.className='cap-row';
        const label=el('label','',row),check=el('input','',label);
        check.type='checkbox';check.checked=!disabled.has(id);
        check.onchange=()=>{if(check.checked)disabled.delete(id);else disabled.add(id);};
        const title=el('span','',label);el('strong',info.label,title);
        const badgeRow=el('span','',title);badgeRow.className='cap-badges';
        badges(badgeRow,[[info.category_label,info.readonly?'':'warn'],[info.group_label,''],
          [info.batch?'可批量读取':'','']]);
        el('small',info.description||id,title);
        el('small',id,row);
        row.dataset.search=[id,info.label,info.description,info.group_label].join(' ').toLowerCase();
      }
    }
    reset.onclick=()=>{disabled.clear();render();};
    search.oninput=()=>{const q=search.value.trim().toLowerCase();
      for(const group of rows.children)for(const row of group.querySelectorAll('.cap-row'))
        row.style.display=!q||row.dataset.search.includes(q)?'':'none';};
    const targetsBox=el('details','',content);targetsBox.className='cap-targets';
    el('summary','同时应用到其他代理',targetsBox);
    for(const agent of view.agents){
      if(agent.id===scope)continue;
      const label=el('label','',targetsBox),check=el('input','',label);
      check.type='checkbox';check.checked=targets.has(agent.id);
      check.onchange=()=>{if(check.checked)targets.add(agent.id);else targets.delete(agent.id);};
      el('span',agent.label,label);
    }
    const footer=el('footer','',content),save=el('button','保存到当前代理',footer);save.className='primary';
    save.onclick=async()=>{save.disabled=true;
      try{await saveConfig();manager.close();}catch(e){reportError(e);save.disabled=false;}};
  }
  async function renderPresets(){
    const note=el('p','预设保存一组代理的技能与插件开关，可应用到当前项目。全局默认用于之后新建的项目。',content);
    note.className='cap-note';
    const saveBox=el('form','',content);saveBox.className='cap-inline';
    const nameInput=el('input','',saveBox);nameInput.placeholder='预设名称';nameInput.maxLength=60;nameInput.required=true;
    const saveBtn=el('button','保存当前代理为预设',saveBox);
    saveBox.onsubmit=async e=>{
      e.preventDefault();saveBtn.disabled=true;
      try{await request({action:'preset_save',name:nameInput.value,
        stages:{[scope]:{skills:[...selected],disabled:[...disabled]}}});await renderPresets();}
      catch(err){reportError(err);}finally{saveBtn.disabled=false;}
    };
    const defaults=el('div','',content);defaults.className='cap-inline';
    const dprefs=view.defaults||{skills:[],disabled:[]};
    el('span','当前工序全局默认：'+(dprefs.skills.length?dprefs.skills.length+' 个技能':'未设置')+'，停用 '+(dprefs.disabled||[]).length+' 个插件',defaults);
    const setDefault=el('button','设为新项目默认',defaults);
    setDefault.onclick=async()=>{try{await request({action:'defaults_set',skills:[...selected],disabled:[...disabled]});await reload();}catch(e){reportError(e);}};
    if(scope!=='project'){
      const resetDefault=el('button','恢复模板默认',defaults);
      resetDefault.onclick=async()=>{try{await request({action:'defaults_reset'});await reload();}catch(e){reportError(e);}};
    }
    const presets=await read({action:'presets'});
    const names=Object.keys(presets);
    if(!names.length)el('p','暂无预设。',content);
    for(const name of names){
      const preset=presets[name]||{};
      const row=el('article','',content);row.className='cap-row';
      const info=el('div','',row);
      el('strong',name,info);el('small','代理：'+Object.keys(preset.stages||{}).join('、')+(preset.created?' · '+textTime(preset.created):''),info);
      const apply=el('button','应用到当前项目',row);
      apply.onclick=async()=>{apply.disabled=true;try{await request({action:'preset_apply',name});await reload();}catch(e){reportError(e);apply.disabled=false;}};
      const del=el('button','删除',row);del.className='danger';
      del.onclick=async()=>{if(del.textContent==='删除'){del.textContent='确认删除';return;}
        try{await request({action:'preset_delete',name});await renderPresets();}catch(e){reportError(e);}};
    }
  }
  async function renderRecords(){
    const report=await read({action:'report'});
    const summary=await read({action:'summary'});
    const audit=await read({action:'audit'});
    const totals=summary.totals||{};
    el('p',`当前代理调用 ${totals.calls||0} 次，完成 ${totals.completed||0} 次，人工评价 ${totals.rated||0} 条（有帮助 ${totals.useful||0}，需改进 ${totals.needs_work||0}，有错误 ${totals.incorrect||0}）。`,content);
    const versions=el('details','',content);el('summary','按技能与版本汇总',versions);
    if(!(summary.versions||[]).length)el('p','暂无汇总数据。',versions);
    for(const item of summary.versions||[]){
      const row=el('article','',versions);row.className='cap-row';
      el('strong',item.name,row);
      el('small',`${item.digest.slice(0,12)} · 调用 ${item.calls} · 完成 ${item.completed} · 有帮助 ${item.useful} / 需改进 ${item.needs_work} / 有错误 ${item.incorrect}`+(item.flagged?' · 待复核':''),row);
    }
    const log=el('details','',content);el('summary','管理变更记录',log);
    const entries=[...(audit.project||[]).map(item=>({...item,source:'项目'})),
      ...((audit.global_||[]).map(item=>({...item,source:'全局'})))].sort((a,b)=>(b.at||0)-(a.at||0));
    if(!entries.length)el('p','暂无变更记录。',log);
    for(const item of entries.slice(0,80)){
      const row=el('article','',log);row.className='cap-row';
      el('strong',(item.action||'')+' '+(item.name||item.stage||''),row);
      el('small',`${item.source} · ${stamp(item.at)} · ${typeof item.detail==='string'?item.detail:JSON.stringify(item.detail||{})}`,row);
    }
    skillFeedback(content,read,request);
  }
  try{
    view=await invoke('library',project,scope);
    if(!box.isConnected)return;
    sync();render();
  }catch(e){reportError(e);}
}
async function editStage(project,stage){
  const folder=folders.get(project),data=folder?.data;
  const s=data?.stages.find(item=>item.id===stage);
  if(!s)return;
  const templates=folder.templates||await invoke('stage_templates',project);
  const builtin=!s.custom;
  const box=modal(`编辑工序 · ${s.number} ${s.name}`);
  const form=el('form','',box);form.className='stage-edit';
  const name=el('input','',form);name.value=s.name;name.required=true;name.maxLength=80;name.disabled=builtin;
  name.setAttribute('aria-label','工序名称');
  const template=el('select','',form);template.setAttribute('aria-label','工序模板');template.disabled=builtin;
  for(const t of templates.filter(item=>!item.builtin))el('option',t.name,template).value=t.id;
  template.value=s.template||'review';
  const anchor=el('select','',form);anchor.setAttribute('aria-label','参考工序');
  el('option','排在最后',anchor).value='';
  for(const item of data.stages)if(item.id!==stage)el('option',`${item.number} ${item.name}`,anchor).value=item.id;
  anchor.value=s.anchor||'';
  const side=el('select','',form);side.setAttribute('aria-label','插入位置');
  el('option','在该工序后面',side).value='after';el('option','在该工序前面',side).value='before';
  side.value=s.side||'after';
  const reset=el('label','',form);reset.className='stage-reset';
  const resetCheck=el('input','',reset);resetCheck.type='checkbox';
  el('span','恢复模板默认技能与插件',reset);
  const save=el('button','保存修改',form);save.className='primary';
  form.onsubmit=async e=>{
    e.preventDefault();save.disabled=true;
    const options=builtin?{anchor:anchor.value||null,side:side.value}
      :{name:name.value,template:template.value,anchor:anchor.value||null,side:side.value,reset_defaults:resetCheck.checked};
    try{await invoke('edit_stage',project,stage,JSON.stringify(options));await load(project);manager.close();}
    catch(err){reportError(err);save.disabled=false;}
  };
  const del=el('button',builtin?'停用内置工序':'删除工序',box);del.className='danger';
  del.onclick=()=>{manager.close();confirmArchive(project,stage,`${s.number} ${s.name}`,builtin);};
}
function confirmArchive(project,stage,name,builtin=false){
  const body=modal(builtin?'停用内置工序':'移入回收站');
  el('p',builtin?`确认停用「${name}」？检查记录与输出会保留，可从回收站恢复。`:`确认移除「${name}」？工程文件、对话和记忆将保留。`,body);
  const btn=el('button',builtin?'停用':'移入回收站',body);btn.className='danger';
  btn.onclick=async()=>{
    btn.disabled=true;
    try{
      if([...pendingThreads].some(k=>JSON.parse(k)[0]===project))throw Error('请等待对话完成');
      if ($('#drawing').open && $('#dv-connect').dataset.linked==='true') throw Error('请先在工程视图断开立创查看副本');
      await invoke('archive_item',project,stage,builtin?JSON.stringify({confirm:true}):'');
      if(stage){if(selectedStage===stage)select(project);await load(project);}
      else{folders.get(project).node.remove();folders.delete(project);const next=folders.keys().next().value||'';select(next);if(next)folders.get(project).node.open=true;}
      manager.close();
    }catch(e){reportError(e);btn.disabled=false;}
  };
}
function recyclePath(parent,path){
  const line=el('div','',parent);line.className='recycle-path';
  el('code',path,line);
  const copy=el('button','复制路径',line);
  copy.onclick=async()=>{
    try{
      await navigator.clipboard.writeText(path);
      copy.textContent='已复制';
      setTimeout(()=>copy.textContent='复制路径',1600);
    }catch{
      const range=document.createRange();range.selectNodeContents(line.querySelector('code'));
      const selection=window.getSelection();selection.removeAllRanges();selection.addRange(range);
      reportError('已选中路径，请按 Ctrl+C 复制');
    }
  };
}
$('#trash').onclick=async()=>{
  const box=modal('回收站');box.className='recycle-panel';
  const active=()=>manager.open&&box.isConnected;
  async function refresh(message='',errors=[]){
    box.replaceChildren();reportError('');
    el('p','正在读取回收站…',box);
    try{
      const view=await invoke('recycle_view');
      if(active())renderItems(view,message,errors);
    }catch(e){if(active()){box.replaceChildren();reportError(e);}}
  }
  function renderItems(view,message='',errors=[],confirming=false){
    box.replaceChildren();reportError('');
    const {items,root,snapshot}=view;
    const eligible=items.filter(item=>!item.retained);
    const projects=eligible.filter(item=>!item.stage).length;
    const count=[projects&&projects+' 个项目',eligible.length>projects&&(eligible.length-projects)+' 道自定义工序'].filter(Boolean).join('、');
    const kept=items.length-eligible.length;
    const bar=el('div','',box);bar.className='recycle-bar';
    el('strong',confirming?'确认永久删除？':items.length?'共 '+items.length+' 项':'回收站为空',bar);
    if(confirming){
      const warning=el('div','',box);warning.className='recycle-warning';
      el('strong','将永久删除下列 '+count+'，此操作不可恢复。',warning);
      if(projects)el('div','整个项目目录都会被删除，包括其中的工程文件、对话、快照和其他文件。不会移入系统回收站。',warning);
      const controls=el('footer','',warning);
      const cancel=el('button','取消',controls);cancel.id='cancel-empty';
      const submit=el('button','确认永久删除',controls);submit.className='danger';submit.id='confirm-empty';
      cancel.onclick=()=>{renderItems(view);$('#empty-trash').focus();};
      cancel.focus();
      submit.onclick=async()=>{
        if(submit.disabled)return;
        cancel.disabled=submit.disabled=true;submit.textContent='正在清空…';
        try{
          const result=await invoke('recycle_empty','','',JSON.stringify({confirm:true,snapshot}));
          for(const {project,stage} of result.removed){
            if(!stage&&folders.has(project)){
              folders.get(project).node.remove();folders.delete(project);
              if(selectedProject===project)select(folders.keys().next().value||'');
            }
          }
          const failures=result.errors.map(({project,stage,reason})=>[project,stage].filter(Boolean).join(' / ')+'：'+reason);
          if(active())await refresh('已永久删除 '+result.removed.length+' 项。',failures);
        }catch(e){if(active())await refresh('',[String(e)]);}
      };
    }else{
      const empty=el('button','清空回收站',bar);empty.id='empty-trash';empty.className='danger';
      empty.disabled=!eligible.length;
      empty.onclick=()=>renderItems(view,'',[],true);
      if(message)el('p',message,box).setAttribute('role','status');
      if(errors.length)el('p','未能清空，请核对后重试：\n'+errors.join('\n'),box).className='danger';
      el('small','项目根目录 · 移入回收站不会移动文件，以下均为原路径。',box);
      recyclePath(box,root);
    }
    if(kept)el('p','有 '+kept+' 项受保护，清空时将保留。',box);
    const list=el('div','',box);list.className='recycle-list';
    for(const {project,stage,name,kind,evidence,path,retained} of items){
      if(confirming&&retained)continue;
      const row=el('article','',list);
      const info=el('div','',row);info.className='recycle-info';
      el('strong',stage?[project,name].join(' / '):project,info);
      if(stage)el('small',(kind==='builtin'?'内置工序':'自定义工序')+(evidence?' · 有历史证据':''),info);
      recyclePath(info,path);
      if(retained)el('small','保留 · '+retained,info);
      if(confirming)continue;
      const actions=el('div','',row);actions.className='recycle-actions';
      const restore=el('button','恢复',actions);
      restore.onclick=async()=>{
        restore.disabled=true;
        try{await invoke('restore_item',project,stage);const folder=folders.get(project)||addFolder(project);
          if(folder.node.open){await load(project);select(project,stage);}
          else {folder.resume=stage;folder.node.open=true;}
          if(active())manager.close();
        }catch(e){if(active())reportError(e);restore.disabled=false;}
      };
      if(kind==='custom'&&!retained){
        const purge=el('button','彻底删除',actions);purge.className='danger';
        purge.onclick=async()=>{
          if(purge.textContent==='彻底删除'){purge.textContent='确认彻底删除';return;}
          purge.disabled=true;
          try{await invoke('purge_stage',project,stage);if(folders.has(project))await load(project);if(active())await refresh();}
          catch(e){if(active())reportError(e);purge.textContent='彻底删除';purge.disabled=false;}
        };
      }
    }
  }
  await refresh();
};
