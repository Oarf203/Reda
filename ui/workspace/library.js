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
function modal(title,asSheet=false){
  if(manager.open&&manager.classList.contains('sheet')!==asSheet)manager.close();
  if(asSheet)manager.classList.add('sheet');
  else resetSheet();
  $('#manager-title').textContent=title;
  $('#manager-error').textContent='';
  const body=$('#manager-body');body.replaceChildren();
  if(!manager.open)asSheet?manager.show():manager.showModal();
  if(asSheet)placeSheet();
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
  return modal(title,document.body.classList.contains('docked')&&$('#drawing').open);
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
function badges(parent,items){
  for(const [text,tone] of items){
    if(!text)continue;
    const span=el('span',text,parent);span.className='cap-badge'+(tone?' '+tone:'');
  }
}
function libraryFailure(parent,clear){
  return e=>{
    if(!parent.isConnected||!manager.open)return;
    if(clear)clear.textContent='读取失败';
    reportError(e);
  };
}
function packTest(parent,read,name,digest,preview=false){
  const test=el('button',preview?'运行自测':'自测',parent);
  const panel=preview?el('pre','',parent):null;
  if(panel)panel.hidden=true;
  test.onclick=buttonAction(test,async()=>{
    if(panel){panel.hidden=false;panel.textContent='正在运行…';}
    const result=await read({action:'test',name,digest});
    const cases=(result.cases||[]).map(c=>preview?
      `${c.case||''} ${c.status} ${c.file||''} ${c.reason||('期望 '+c.expected+' 实际 '+c.actual)}`:
      `${c.case} ${c.status} ${c.reason||''}`);
    const out=panel||el('pre','',parent);
    out.textContent=result.status+' · '+(result.reason||'')+'\n'+cases.join('\n');
  },e=>{if(panel)panel.textContent='自测失败';libraryFailure(parent)(e);});
}
function showPreview(row,entry,read){
  const button=actionButton(row,'查看',async()=>{
    const panel=row.querySelector('.skill-preview');
    if(panel){panel.remove();button.textContent='查看';return;}
    const body=container(row,'skill-preview');
    button.textContent='收起';
    const preview=file=>read({action:'preview',id:entry.id,file});
    const data=await preview();
    if(!body.isConnected||!manager.open)return;
    el('small',[data.chain.join(' → '),data.source||'',data.meta.version?('v'+data.meta.version):'','SHA-256 '+data.digest].filter(Boolean).join('\n'),body);
    const risk=data.risk||{};
    if(risk.warnings?.length)el('p','提示：'+risk.warnings.join('；'),body);
    if(risk.suspicious?.length){
      const warn=detailBox(body,'需要人工确认的指令式文本 ('+risk.suspicious.length+')');
      for(const item of risk.suspicious)el('small',item.file+':'+item.line+' · '+item.text,warn);
    }
    if(data.blocked?.length)el('p','已隔离 '+data.blocked.join('、'),body);
    const files=formField(body,'技能文件',{choices:data.files.map(file=>[file,file]),value:'SKILL.md'});
    const text=el('pre',data.text,body);
    files.onchange=buttonAction(files,async()=>{
      text.textContent=(await preview(files.value)).text;
    },libraryFailure(body,text));
    packTest(body,read,data.meta.name,data.digest,true);
  },{failure:libraryFailure(row)});
}
function skillFeedback(box,read,save){
  const section=detailBox(box,'技能调用记录与反馈');
  const body=el('div','',section);
  loadPanel(section,()=>read({action:'report'}),data=>{
    body.replaceChildren();
    if(!data.runs.length){el('p','当前代理暂无技能调用记录。',body);return;}
    el('small','显示最近 100 次调用。读取或计算成功只代表工具运行完成。',body);
    for(const item of data.runs){
      const row=detailBox(body,item.name+' · '+item.status+' · '+stamp(item.at));
      el('small',item.action+' · '+item.digest.slice(0,12),row);
      const form=el('form','',row);
      const rating=formField(form,'技能效果',{required:true,value:item.feedback||'',
        choices:{'':'请选择评价',useful:'有帮助',needs_work:'需改进',incorrect:'有错误'}});
      const note=formField(form,'说明适用条件、问题或待补充的反例',{
        tag:'textarea',required:true,maxLength:1000,value:item.note||'',placeholder:'说明适用条件、问题或待补充的反例'});
      const submit=el('button','保存反馈',form);
      form.onsubmit=buttonAction(submit,async()=>{
        await save({action:'feedback',run:item.id,outcome:rating.value,note:note.value});
        submit.textContent='已保存';
      },libraryFailure(form));
      form.oninput=()=>{submit.textContent='保存反馈';};
    }
  },{active:()=>manager.open,reset:open=>{if(open)body.textContent='正在读取…';},failure:libraryFailure(section,body)});
}
async function openLibrary(project,stage,tab){
  const scope=stage||'project';
  const box=modal('能力管理 · '+displayStage(folders.get(project).data,scope));
  const read=args=>invoke('library',project,scope,JSON.stringify(args));
  const request=args=>invoke('library_save',project,scope,JSON.stringify(args));
  let view, selected, disabled, targets=new Set(), active=tab==='plugins'?'plugins':'skills';
  const content=container(box,'cap-content');
  const tabs=container(box,'cap-tabs','nav');tabs.setAttribute('aria-label','能力管理分类');
  const tabDefs=[['skills','技能'],['plugins','插件'],['presets','预设'],['records','记录']];
  const tabButtons={};
  for(const [id,label] of tabDefs){
    const button=el('button',label,tabs);button.type='button';tabButtons[id]=button;
    button.onclick=()=>{active=id;render();};
  }
  const requests=panelRequests(box,()=>manager.open), pages=panelRequests(content,()=>manager.open);
  async function reload(){
    const current=requests.begin();
    const data=await invoke('library',project,scope);
    if(!current())return;
    view=data;
    selected=new Set(view.prefs.skills.filter(id=>Object.hasOwn(view.skills,id)));
    disabled=new Set(view.prefs.disabled);
    render();
  }
  function update(parent,label,params,{confirm=false,after=reload}={}){
    const button=el('button',label,parent);
    if(confirm)button.className='danger';
    button.onclick=buttonAction(button,async()=>{
      if(confirm&&button.textContent===label){button.textContent='确认'+label;return;}
      await request(typeof params==='function'?params():params);
      if(box.isConnected&&manager.open)await after();
    },libraryFailure(box));
    return button;
  }
  function render(){
    const current=pages.begin();
    for(const [id,button] of Object.entries(tabButtons))button.setAttribute('aria-pressed',String(id===active));
    content.replaceChildren();
    if(active==='skills'||active==='plugins'){
      if(active==='skills')renderSkills();else renderPlugins();
      const footer=el('footer','',content);
      update(footer,'保存到当前代理',()=>({action:'set',skills:[...selected].filter(id=>Object.hasOwn(view.skills,id)),
        disabled:[...disabled],targets:[...targets]}),{after:()=>manager.close()}).className='primary';
    }else{
      const page=active==='presets'?renderPresets:renderRecords;
      page(current).catch(error=>{if(current())reportError(error);});
    }
  }
  function searchable(placeholder){
    const filter=container(content,'cap-filter');
    const search=formField(filter,placeholder,{type:'search',placeholder});
    const rows=container(content,'cap-list');
    search.oninput=()=>{
      const query=search.value.trim().toLowerCase();
      for(const row of rows.querySelectorAll('.cap-row'))
        row.style.display=row.dataset.search.includes(query)?'':'none';
    };
    return {filter,rows};
  }
  function choice(parent,set,id,inverted=false){
    const label=el('label','',parent),check=el('input','',label);
    check.type='checkbox';check.checked=set.has(id)!==inverted;
    check.onchange=()=>{if(check.checked!==inverted)set.add(id);else set.delete(id);};
    return el('span','',label);
  }
  function capability(parent,set,id,name,description,tags,search){
    const row=container(parent,'cap-row','article');
    const title=choice(row,set,id,set===disabled);
    el('strong',name,title);
    const badgeRow=container(title,'cap-badges','span');
    badges(badgeRow,tags);
    el('small',description,title);
    row.dataset.search=search.join(' ').toLowerCase();
    return row;
  }
  function renderSkills(){
    const note=el('p','每个代理最多启用 4 项。技能包按版本绑定，更新后需重新勾选。仅手动技能以 /技能名 开始提问。',content);
    note.className='cap-note';
    if(view.stale.length){
      const stale=container(content,'cap-stale');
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
    const {rows}=searchable('搜索名称、说明或来源');
    for(const entry of view.entries){
      const row=capability(rows,selected,entry.id,entry.title,entry.description||entry.body||'',[
        [KIND_LABELS[entry.kind]||entry.kind,entry.kind==='pack'?'pack':''],
        [entry.version?'v'+entry.version:'', ''], [entry.manual?'仅手动 /'+entry.slug:'','warn'],
        [entry.selected?'当前已选':'','']],
        [entry.title,entry.description,entry.body,entry.source,entry.license,entry.slug]);
      const meta=container(row,'cap-meta','span');
      const parts=[entry.kind==='pack'?entry.slug:'',entry.source,entry.license,entry.deps.length?'依赖 '+entry.deps.join(' → '):'',
        entry.stages.length?'工序 '+entry.stages.join(','):'',entry.blocked.length?'隔离 '+entry.blocked.length+' 个附件':''].filter(Boolean);
      if(parts.length)el('small',parts.join(' · '),meta);
      if(entry.risk&&entry.risk.warnings&&entry.risk.warnings.length)el('small','提示：'+entry.risk.warnings.join('；'),meta);
      if(entry.kind==='pack')showPreview(row,entry,read);
      if(entry.kind==='custom'||entry.kind==='extension')
        update(row,'删除',{action:'remove',id:entry.id},{confirm:true});
    }
    renderInstalled(content);
    renderImport(content);
    const add=detailBox(content,'＋ 新建技能');
    const form=el('form','',add);
    const name=formField(form,'技能名称',{placeholder:'技能名称',maxLength:60,required:true});
    const body=formField(form,'技能指令',{tag:'textarea',placeholder:'技能指令',maxLength:1500,required:true});
    const create=el('button','添加到技能库',form);
    form.onsubmit=buttonAction(create,async()=>{
      await request({action:'add',name:name.value,body:body.value});
      await reload();
    },libraryFailure(form));
  }
  function renderInstalled(parent){
    const external=view.installed_packs||[];
    if(!external.length)return;
    const section=detailBox(parent,'已导入技能包 ('+external.length+')','cap-installed');
    for(const pack of external){
      const row=container(section,'cap-row','article');
      const head=container(row,'cap-pack-head');
      el('strong',pack.title||pack.name,head);
      badges(head,[[pack.active?'已激活 v'+(pack.versions.find(v=>v.digest===pack.active)||{}).version:'未激活',pack.active?'':'warn'],
        ['版本 '+pack.versions.length,'']]);
      if(pack.description)el('small',pack.description,row);
      const actions=container(row,'cap-actions');
      const versionsBox=container(row,'skill-preview');versionsBox.hidden=true;
      const toggle=el('button','版本与回滚',actions);
      const versions=panelRequests(versionsBox,()=>manager.open&&!versionsBox.hidden);
      toggle.onclick=async()=>{
        const current=versions.begin();
        if(!versionsBox.hidden){versionsBox.hidden=true;return;}
        versionsBox.hidden=false;versionsBox.textContent='正在读取…';
        try{
          const data=await read({action:'versions',name:pack.name});
          if(!current())return;
          versionsBox.replaceChildren();
          el('small','当前：'+(data.active?data.active.slice(0,12):'未激活'),versionsBox);
          for(const version of data.versions){
            const line=container(versionsBox,'cap-version');
            const activeVersion=data.active===version.digest;
            el('span',(version.version||'')+' · '+version.digest.slice(0,12)+' · '+(activeVersion?'当前激活':'未激活'),line);
            if(!activeVersion){
              update(line,'激活',{action:'activate',digest:version.digest});
              if(data.active){
                actionButton(line,'与当前对比',async()=>{
                  const diff=await read({action:'diff',name:pack.name,old:data.active,new:version.digest});
                  if(!current())return;
                  const out=el('pre','',line);
                  const metaKeys=Object.keys(diff.meta);
                  out.textContent=[metaKeys.length?'元数据变化：'+metaKeys.join('、'):'',
                    '新增文件：'+(diff.files.added.join('、')||'无'),'删除文件：'+(diff.files.removed.join('、')||'无'),
                    '修改文件：'+(diff.files.changed.join('、')||'无'),
                    ...Object.entries(diff.diff).map(([f,t])=>'--- '+f+'\n'+t)].filter(Boolean).join('\n');
                },{failure:libraryFailure(line)});
              }
              update(line,'卸载',{action:'uninstall',name:pack.name,digest:version.digest},{confirm:true});
            }
            packTest(line,read,pack.name,version.digest);
          }
        }catch(e){if(current())libraryFailure(versionsBox,versionsBox)(e);}
      };
      if(pack.active)update(actions,'回滚上一版',{action:'rollback',name:pack.name});
    }
  }
  function renderImport(parent){
    const section=detailBox(parent,'＋ 导入技能包目录');
    const form=el('form','',section);
    const input=formField(form,'技能库根目录路径',{placeholder:'技能库根目录路径',required:true});
    const scan=el('button','扫描',form),result=el('div','',section);
    const scans=panelRequests(result,()=>manager.open);
    input.oninput=()=>{scans.invalidate();result.replaceChildren();};
    form.onsubmit=buttonAction(scan,async()=>{
      const root=input.value.trim(),current=scans.begin(()=>input.value.trim()===root);
      result.textContent='正在扫描…';
      try{
        const report=await read({action:'scan',root});
        if(!current())return;
        result.replaceChildren();
        const picked=new Set(report.items.filter(item=>item.status!=='same'));
        for(const item of report.items){
          capability(result,picked,item,item.title||item.name,item.name+' · '+item.license,[
            [STATUS_LABELS[item.status]||item.status,item.status==='same'?'':'warn'],
            [item.version?'v'+item.version:'',''],[item.active?'当前激活':'','']],[]);
        }
        for(const e of report.errors||[])el('p','✗ '+e.name+' · '+e.error,result).className='danger';
        if(report.items.length)actionButton(result,'导入所选',async()=>{
          if(!current())return;
          const names=report.items.filter(item=>picked.has(item)).map(item=>item.name);
          const done=await request({action:'import',root,names});
          if(!current())return;
          el('p','已导入 '+done.count+' 个技能包'+(done.errors.length?'，另有 '+done.errors.length+' 个问题':''),result);
          await reload();
        },{once:true,failure:libraryFailure(result)}).className='primary';
      }catch(e){if(current()){result.textContent='扫描失败';reportError(e);}}
    },libraryFailure(form));
  }
  function renderPlugins(){
    const note=el('p','勾选表示允许当前代理使用。停用只影响当前代理；检查类工具被停用会阻止对应复核。',content);
    note.className='cap-note';
    const {filter,rows}=searchable('搜索工具名称或说明');
    el('button','恢复默认',filter).onclick=()=>{disabled.clear();render();};
    const labels={read:'只读',write:'写入',check:'检查',flow:'流程'};
    for(const category of Object.keys(labels)){
      const names=view.tools.filter(id=>((view.tool_info[id]||{}).category||'write')===category);
      if(!names.length)continue;
      const section=container(rows,'cap-group','section');
      const head=el('h3',(labels[category]||category)+' ('+names.length+')',section);head.className='cap-group-title';
      for(const id of names){
        const info=view.tool_info[id]||{name:id,label:toolNames[id]||id,description:'',category:category,
          category_label:labels[category]||category,readonly:false,group_label:''};
        const row=capability(section,disabled,id,info.label,info.description||id,[
          [info.category_label,info.readonly?'':'warn'],[info.group_label,''],[info.batch?'可批量读取':'','']],
          [id,info.label,info.description,info.group_label]);
        el('small',id,row);
      }
    }
    const targetsBox=detailBox(content,'同时应用到其他代理','cap-targets');
    for(const agent of view.agents){
      if(agent.id!==scope)choice(targetsBox,targets,agent.id).textContent=agent.label;
    }
  }
  async function renderPresets(current){
    const note=el('p','预设保存一组代理的技能与插件开关，可应用到当前项目。全局默认用于之后新建的项目。',content);
    note.className='cap-note';
    const saveBox=container(content,'cap-inline','form');
    const nameInput=formField(saveBox,'预设名称',{placeholder:'预设名称',maxLength:60,required:true});
    const saveBtn=el('button','保存当前代理为预设',saveBox);
    const prefs=()=>({skills:[...selected],disabled:[...disabled]});
    saveBox.onsubmit=buttonAction(saveBtn,async()=>{
      await request({action:'preset_save',name:nameInput.value,stages:{[scope]:prefs()}});
      if(current())render();
    },libraryFailure(saveBox));
    const defaults=container(content,'cap-inline');
    const dprefs=view.defaults||{skills:[],disabled:[]};
    el('span','当前工序全局默认：'+(dprefs.skills.length?dprefs.skills.length+' 个技能':'未设置')+'，停用 '+(dprefs.disabled||[]).length+' 个插件',defaults);
    update(defaults,'设为新项目默认',()=>({action:'defaults_set',...prefs()}));
    if(scope!=='project')update(defaults,'恢复模板默认',{action:'defaults_reset'});
    const presets=await read({action:'presets'});
    if(!current())return;
    const names=Object.keys(presets);
    if(!names.length)el('p','暂无预设。',content);
    for(const name of names){
      const preset=presets[name]||{};
      const row=container(content,'cap-row','article');
      const info=el('div','',row);
      el('strong',name,info);el('small','代理：'+Object.keys(preset.stages||{}).join('、')+(preset.created?' · '+stamp(preset.created):''),info);
      update(row,'应用到当前项目',{action:'preset_apply',name});
      update(row,'删除',{action:'preset_delete',name},{confirm:true,after:()=>{if(current())render();}});
    }
  }
  async function renderRecords(current){
    const [summary,audit]=await Promise.all(['summary','audit'].map(action=>read({action})));
    if(!current())return;
    const totals=summary.totals||{};
    el('p',`当前代理调用 ${totals.calls||0} 次，完成 ${totals.completed||0} 次，人工评价 ${totals.rated||0} 条（有帮助 ${totals.useful||0}，需改进 ${totals.needs_work||0}，有错误 ${totals.incorrect||0}）。`,content);
    const versions=detailBox(content,'按技能与版本汇总');
    if(!(summary.versions||[]).length)el('p','暂无汇总数据。',versions);
    for(const item of summary.versions||[]){
      const row=container(versions,'cap-row','article');
      el('strong',item.name,row);
      el('small',`${item.digest.slice(0,12)} · 调用 ${item.calls} · 完成 ${item.completed} · 有帮助 ${item.useful} / 需改进 ${item.needs_work} / 有错误 ${item.incorrect}`+(item.flagged?' · 待复核':''),row);
    }
    const log=detailBox(content,'管理变更记录');
    const entries=[...(audit.project||[]).map(item=>({...item,source:'项目'})),
      ...((audit.global_||[]).map(item=>({...item,source:'全局'})))].sort((a,b)=>(b.at||0)-(a.at||0));
    if(!entries.length)el('p','暂无变更记录。',log);
    for(const item of entries.slice(0,80)){
      const row=container(log,'cap-row','article');
      el('strong',(item.action||'')+' '+(item.name||item.stage||''),row);
      el('small',`${item.source} · ${stamp(item.at)} · ${typeof item.detail==='string'?item.detail:JSON.stringify(item.detail||{})}`,row);
    }
    skillFeedback(content,read,request);
  }
  await reload().catch(libraryFailure(box));
}
function stageFields(form,templates,stages,current){
  const disabled=!!current&&!current.custom;
  const name=formField(form,'工序名称',{value:current?.name||'',required:true,maxLength:80,disabled});
  const choices=(templates||[]).filter(t=>!t.builtin).map(t=>[t.id,t.name]);
  const template=formField(form,'工序模板',{choices,disabled});
  if(current)template.value=current.template||'review';
  else{
    name.placeholder='工序名称';
    if(choices.some(([key])=>key==='review'))template.value='review';
    const hint=container(form,'stage-template-hint','small');
    template.onchange=()=>{
      const t=templates?.find(item=>item.id===template.value);
      hint.textContent=t?'默认技能：'+((t.skills||[]).join('、')||'无')+'；默认停用插件：'+((t.disabled||[]).join('、')||'无'):'';
    };
    template.onchange();
  }
  const anchors=stages.filter(s=>s.id!==current?.id).map(s=>[s.id,s.number+' '+s.name]);
  if(current)anchors.unshift(['','排在最后']);
  const anchor=formField(form,'参考工序',{choices:anchors,value:current?current.anchor||'':stages.at(-1).id});
  const side=formField(form,'插入位置',{choices:{after:'在该工序后面',before:'在该工序前面'},value:current?.side||'after'});
  return {name,template,anchor,side};
}

async function editStage(project,stage){
  const folder=folders.get(project),data=folder?.data;
  const s=data?.stages.find(item=>item.id===stage);
  if(!s)return;
  const templates=folder.templates||await invoke('stage_templates',project);
  const builtin=!s.custom;
  const box=modal(`编辑工序 · ${s.number} ${s.name}`);
  const form=container(box,'stage-edit','form');
  const {name,template,anchor,side}=stageFields(form,templates,data.stages,s);
  const reset=consentField(form,'恢复模板默认技能与插件',{className:'stage-reset'});
  const save=el('button','保存修改',form);save.className='primary';
  form.onsubmit=buttonAction(save,async()=>{
    const options={anchor:anchor.value||null,side:side.value};
    if(!builtin)Object.assign(options,{name:name.value,template:template.value,reset_defaults:reset.checked});
    await invoke('edit_stage',project,stage,JSON.stringify(options));
    await load(project);
    if(box.isConnected)manager.close();
  },reportError,{once:true});
  const del=el('button',builtin?'停用内置工序':'删除工序',box);del.className='danger';
  del.onclick=()=>{manager.close();confirmArchive(project,stage,`${s.number} ${s.name}`,builtin);};
}
function confirmArchive(project,stage,name,builtin=false){
  const body=modal(builtin?'停用内置工序':'移入回收站');
  el('p',builtin?`确认停用「${name}」？检查记录与输出会保留，可从回收站恢复。`:`确认移除「${name}」？工程文件、对话和记忆将保留。`,body);
  actionButton(body,builtin?'停用':'移入回收站',async()=>{
    if([...pendingThreads].some(k=>JSON.parse(k)[0]===project))throw Error('请等待对话完成');
    if ($('#drawing').open && $('#dv-connect').dataset.linked==='true') throw Error('请先在工程视图断开立创查看副本');
    await invoke('archive_item',project,stage,builtin?JSON.stringify({confirm:true}):'');
    if(stage){if(selectedStage===stage)select(project);await load(project);}
    else{folders.get(project).node.remove();folders.delete(project);const next=folders.keys().next().value||'';select(next);if(next)folders.get(project).node.open=true;}
    if(body.isConnected)manager.close();
  },{once:true,failure:libraryFailure(body)}).className='danger';
}
function recyclePath(parent,path){
  const line=container(parent,'recycle-path');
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
    const bar=container(box,'recycle-bar');
    el('strong',confirming?'确认永久删除？':items.length?'共 '+items.length+' 项':'回收站为空',bar);
    if(confirming){
      const warning=container(box,'recycle-warning');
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
      if(message)statusLine(box,message);
      if(errors.length)el('p','未能清空，请核对后重试：\n'+errors.join('\n'),box).className='danger';
      el('small','项目根目录 · 移入回收站不会移动文件，以下均为原路径。',box);
      recyclePath(box,root);
    }
    if(kept)el('p','有 '+kept+' 项受保护，清空时将保留。',box);
    const list=container(box,'recycle-list');
    for(const {project,stage,name,kind,evidence,path,retained} of items){
      if(confirming&&retained)continue;
      const row=el('article','',list);
      const info=container(row,'recycle-info');
      el('strong',stage?[project,name].join(' / '):project,info);
      if(stage)el('small',(kind==='builtin'?'内置工序':'自定义工序')+(evidence?' · 有历史证据':''),info);
      recyclePath(info,path);
      if(retained)el('small','保留 · '+retained,info);
      if(confirming)continue;
      const actions=container(row,'recycle-actions');
      const lock=()=>box.querySelectorAll('button');
      actionButton(actions,'恢复',async()=>{
        if(!active()||!actions.isConnected)return;
        await invoke('restore_item',project,stage);
        const folder=folders.get(project)||addFolder(project);
        if(folder.node.open){await load(project);select(project,stage);}
        else {folder.resume=stage;folder.node.open=true;}
        if(active())manager.close();
      },{lock,once:true,failure:libraryFailure(actions)});
      if(kind==='custom'&&!retained){
        const purge=el('button','彻底删除',actions);purge.className='danger';
        const confirm=buttonAction(purge,async()=>{
          await invoke('purge_stage',project,stage);
          if(folders.has(project))await load(project);
          if(active())await refresh();
        },e=>{purge.textContent='彻底删除';if(active())reportError(e);},{lock,once:true});
        purge.onclick=()=>{
          if(purge.disabled||!active()||!actions.isConnected)return;
          if(purge.textContent==='彻底删除')purge.textContent='确认彻底删除';
          else return confirm();
        };
      }
    }
  }
  await refresh();
};
