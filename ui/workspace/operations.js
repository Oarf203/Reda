// A synced PCB and its routed revision can have identical part, pin and net counts.
// Show what the native records contain without inferring connectivity or sign-off.
function boardInventoryLabels({file,inventory:f}) {
  const count = n => Number.isSafeInteger(n) && n >= 0;
  if (!f || ![f.enabled_copper,f.lines,f.vias,f.pours].every(count)) return {option:file,detail:''};
  const order = f.physical_order;
  const known = Array.isArray(order) && order.length >= 2 && order.length === f.enabled_copper
    && order.every(count) && new Set(order).size === order.length;
  const layers = known ? `${order.length} 层` : f.enabled_copper ? `启用 ${f.enabled_copper} 层` : '层数待核';
  const size = f.outline_mm;
  const outline = Array.isArray(size) && size.length===2 && size.every(n=>Number.isFinite(n)&&n>0)
    ? size.join(' × ')+' mm' : f.outline_polys===0 ? '未识别到板框' : '板框尺寸待核';
  const stack = known ? `${layers}铜 · 自顶向下 ${order.join(' / ')}` : layers+' · 物理顺序待核';
  return {
    option:`${layers} · ${f.lines} 段 · ${file}`,
    detail:`${outline}　${stack}　${f.lines} 段线 · ${f.vias} 个过孔 · ${f.pours} 个铺铜区`
  };
}

// Keep the project and permanent stage key fixed for the lifetime of the dialog.
// Tools are grouped by purpose: design work, records, and diagnostics.
function openOperations(initial = 'workflow', moduleContext = {}) {
  const project = selectedProject, stage = selectedStage || 'project';
  if (!project) return error('请先选择项目');
  const data = folders.get(project).data;
  const body = modal(`工程工具 · ${project}`);
  body.className = 'operations';
  const controls = el('nav','',body);
  const search = el('div','',body), form = el('div','',body);
  search.className = form.className = 'query';
  const scope=formField(search,'查询板文件',{choices:{'':'全部板文件'}});
  const field=formField(search,'工程查询',{placeholder:'位号、引脚、网络、料号、封装或 U1.2 -> GND'});
  const path=formField(form,'工程清单路径',{placeholder:'本机 .eprj3 文件路径（只复制工程文件）'});
  const content = el('section','',body);
  content.setAttribute('aria-live','polite');
  const actions = {timeline:'时间线',workflow:'设计流程',project_index:'工程索引',reference_search:'参考检索',resume_checks:'断点检查',doctor:'环境体检',evaluate:'离线评测',sim_status:'仿真记录',sim_models:'模型库',sim_run:'运行仿真',sim_read:'仿真详情'};
  actions.modules='模块库';
  const groups = [['设计',['workflow','reference_search','modules','project_index']],['仿真',['sim_status','sim_models']],['记录',['timeline']],['诊断',['resume_checks','doctor','evaluate']]];
  const states = {pass:'通过',fail:'未通过',unverified:'缺少有效证据',error:'失败',completed:'完成'};
  const requests=panelRequests(body);
  function insertForm(className) {
    const panel=el('form','',body);
    panel.className=className;
    panel.hidden=true;
    body.insertBefore(panel,content);
    return panel;
  }
  function line(text, detail) {
    const item = el('article','',content);
    el('span',text,item);
    if (detail) el('small',detail,item);
  }
  function details(text, value, status) {
    const row = detailBox(content,text);
    row.dataset.status = ['error','fail','unverified'].includes(status) ? 'error' : status || '';
    el('pre',JSON.stringify(value,null,2),row);
    return row;
  }


  function render(action, result, arg) {
    if (action==='sim_status') {
      el('p','仿真结果为模型计算值，不代表整板验收，也不替代实物首测。',content).className='scope-note';
      if (!result.length) el('p','暂无仿真记录。',content);
      for (const item of result) {
        const row = el('article','',content);
        el('span',`${item.run_id} · ${item.analysis||''} · ${item.status}${item.stale?'（输入已变化，结果失效）':''}`,row);
        const open = el('button','查看结果',row);
        open.onclick = () => run('sim_read',JSON.stringify({run_id:item.run_id,file:'result.json'}));
      }
      const box=detailBox(content,'新建仿真请求');
      const area = el('textarea','',box);
      area.placeholder = JSON.stringify({netlist:'V1 in 0 DC 5\nR1 in out 1k\nR2 out 0 1k\n.end',analysis:{kind:'op'}});
      area.rows = 6;
      const go = el('button','运行仿真',box);
      go.onclick = () => { const text = area.value.trim(); if (!text) return; run('sim_run',text); };
    } else if (action==='sim_run') {
      details(`仿真 ${result.status}`,result,result.status==='FAILED'?'error':result.status==='MEASURED'?'pass':'unverified').open = true;
      el('p',result.note||'模型计算结果，不代表整板验收，也不替代实物首测。',content).className='scope-note';
      if (result.metrics && result.metrics.measures) details('测量值',result.metrics.measures);
    } else if (action==='sim_read') {
      details('仿真结果',result.result||result,result.checked?.stale?'error':'').open = true;
      if (result.checked && result.checked.stale) el('p','输入文件或网表已变化，该结果已失效。',content).className='scope-note';
    } else if (action==='sim_models') {
      if (!result.length) el('p','模型库为空。可在项目 models/ 目录放置 .lib 模型文件，或通过工具导入模型。',content);
      for (const m of result) line(`${m.name} · ${(m.pins||[]).join('、')||'引脚未声明'}`,m.source||'');
    } else if (action==='timeline') return renderTimeline(result,{project,stage,data,content,line,details,run,states});
    else if (action==='doctor') {
      for (const [k,v] of Object.entries(result)) line(k,Array.isArray(v)?v.join('、')||'暂无':String(v));
    } else if (action==='evaluate') {
      el('p',`离线样例：${result.cases.filter(c=>c.ok).length} / ${result.cases.length} 符合预期，不代表当前工程已通过。`,content);
      for (const c of result.cases) line(`${c.case} · ${c.ok?'符合预期':'结果异常'}`,`预期 ${c.expected} / 实际 ${c.actual}`);
      const audit = result.schematic;
      const count = audit.cases.filter(c=>c.ok).length;
      const group=detailBox(content,`原理图只读评测：${count} / ${audit.total} 符合预期`);
      group.dataset.status = audit.ok?'pass':'error';
      group.open = !audit.ok;
      el('p',audit.error || (audit.unchanged?'样例文件未改动。页面结构与引脚网表分开核验。':'样例文件发生变化，结果无效。'),group);
      for (const c of audit.cases) {
        const item = el('details','',group);
        item.dataset.status = c.ok?'pass':'error';
        el('summary',`${c.case} · ${c.ok?'符合预期':'结果异常'} · 预期 ${states[c.expected]} / 实际 ${states[c.actual]}`,item);
        el('pre',JSON.stringify(c,null,2),item);
      }
    } else if (action==='resume_checks') {
      el('p',result.complete?'项目只读检查结束，不替代工序签认。':`请修正 checks/${result.blocked}.json 或其引用文件，再点「断点检查」。`,content);
      for (const [name,check] of Object.entries(result.results)) {
        const title = `${toolNames['verify_'+name]||name} · ${states[check.status]}${result.reused.includes(name)?' · 复用':''}`;
        details(title,check,check.status).open = name===result.blocked;
      }
    } else if (action==='project_index') {
      if (!scope.value) {
        scope.length = 1;
        for (const b of result.boards) scope.add(new Option(boardInventoryLabels(b).option,b.file));
      } else {
        const board = result.boards.find(b=>b.file===scope.value);
        if (board) scope.selectedOptions[0].text = boardInventoryLabels(board).option;
      }
      if (!result.boards.length) el('p','没有 PCB 文件。输入工程清单路径即可导入副本。',content);
      const links = {matched:'实例匹配',candidate:'仅位号候选',ambiguous:'关联不唯一',missing:'缺少关联',conflict:'属性冲突'};
      const names = {ref:'位号',device:'器件库',instance:'实例',mpn:'型号',supplier_part:'供应商料号',package:'封装',footprint:'封装 ID',footprint_name:'封装名称'};
      for (const b of result.boards) {
        const origin = b.file.startsWith('candidates/') ? '候选副本' : b.file.startsWith('engineering/') ? '导入副本' : '项目文件';
        el('h3',`${origin} · ${b.file}`,content).className = 'board-title';
        el('button','打开工程视图',content).onclick = () => openProjectView(b.file,b.snapshot,arg);
        const counts = Object.entries(b.link_counts).map(([k,n])=>`${links[k]} ${n}`).join('，');
        el('p',`${b.components} 器件 · ${b.nets} 网络 · ${b.pins} 焊盘　${counts}`,content).className = 'source';
        const inventory = boardInventoryLabels(b).detail;
        if (inventory) el('p',inventory,content).className = 'source';
        for (const warning of b.warnings) el('p',warning,content).className = 'scope-note';
        const graph = b.topology;
        if (graph) {
          const branches = graph.branches || [];
          if (graph.profile_source) line('参数来源',graph.profile_source);
          if (graph.constraints?.length) {
            el('h4','芯片供电检查',content);
            for (const check of graph.constraints) {
              const label = {pass:'符合',fail:'异常',unverified:'未核实'}[check.status];
              const range = v => v ? `${v.join(' 至 ')} V` : '未知';
              const note = check.recommended_v ? ` · 设计 ${range(check.actual_v)} · 推荐 ${range(check.recommended_v)}` : '';
              const d = details(`${check.ref} ${check.model} · ${label} · ${check.reason}${note}`,check,
                                check.status==='fail'?'error':check.status);
              if (check.status==='fail') d.open = true;
            }
          }
          if (graph.message) line(graph.message,graph.path?.join(' → ') || '');
          if (branches.length || graph.connections?.length) {
            el('h4',`电路拓扑 · ${graph.branch_count} 条支路判断`,content);
            el('p','依据 PCB 焊盘分网推断，未验证实际铜箔导通和波形。',content).className = 'source';
            for (const branch of branches) {
              const row=detailBox(content,branch.summary);
              if (branch.pending) el('p',branch.pending,row);
              if (branch.nominal) {
                el('p',branch.formula,row);
                const units = {ratio:'分压比',upper_ohm:'上臂 Ω',lower_ohm:'下臂 Ω',output_v:'输出 V',
                  current_a:'电流 A',max_power_w:'最大总功耗 W',tau_s:'时间常数 s',cutoff_hz:'截止频率 Hz',
                  ra_ohm:'RA Ω',rb_ohm:'RB Ω',rise_s:'充电 s',fall_s:'放电 s',period_s:'周期 s',frequency_hz:'频率 Hz'};
                for (const [key,value] of Object.entries(branch.nominal))
                  el('p',`${units[key]||key}　${[value].flat().map(v=>Number(v.toPrecision(5))).join(' 至 ')}`,row);
                if (branch.supplemented) el('p',`配置补充值　${branch.supplemented.join('、')}`,row);
              }
              for (const [net,pins] of Object.entries(branch.evidence))
                el('p',`${net}　${pins.join(' ↔ ')}`,row);
            }
            if (graph.branch_count>branches.length) el('p',`已显示前 ${branches.length} 条`,content);
            for (const c of graph.connections) {
              const more = c.peer_count>c.peers.length ? ` 等 ${c.peer_count} 脚` : '';
              line(`${c.pin} · ${c.net||'未连接'}`,c.net ? (c.peers.join('、')||'无其他引脚')+more : '');
            }
            if (graph.pin_count>graph.connections.length)
              el('p',`已显示 ${graph.connections.length} / ${graph.pin_count} 个逻辑引脚`,content);
          }
        }
        for (const r of b.links) {
          const material = p => [p.mpn,p.supplier_part,p.package||p.footprint_name].filter(Boolean).join(' · ');
          const sheet = r.schematic;
          const diff = r.differences?.map(k=>names[k]||k).join('、');
          const tag = `${r.ref}　${links[r.status]}${diff?'：'+diff:''}`;
          const row = details(tag,r,r.status==='matched'?'pass':'error');
          if (r.status==='conflict') row.open = true;
          const pcb = material(r.pcb);
          if (pcb) line('PCB',pcb);
          if (sheet) line(`原理图 ${sheet.file.split('/').pop()} : ${sheet.line}`,material(sheet)||'无料号信息');
        }
        if (b.link_count>b.links.length) el('p',`显示前 ${b.links.length} 个关联，共 ${b.link_count} 个。`,content);
        for (const pad of b.matches) line(`PCB 焊盘 ${pad.ref}.${pad.pin}`,pad.net||'未连接');
        if (b.match_count>b.matches.length) el('p',`显示前 ${b.matches.length} 个焊盘，共 ${b.match_count} 个。`,content);
        for (const p of b.placements) line(p.ref,`(${p.x}, ${p.y}) mil · ${p.angle}°`);
        if (arg && !arg.includes('->')) line('同网器件',b.related.join('、')||(b.placements.length?'无关联网络':b.link_count?'未确认对应 PCB 器件':'无匹配'));
        for (const p of b.pages) {
          const labels = p.net_labels.length ? ` · 同名标签 ${p.net_labels.join('、')}` : '';
          details(`${p.title||p.page} · 页面结构${states[p.audit.status]}${labels}`,p,p.audit.status);
        }
        if (b.pages.length) el('p','页面结构与同名标签不能证明引脚连通。',content).className = 'source';
        details(`板 ${b.board_id||'未标识'} · 快照 ${b.snapshot.slice(0,12)} · ${b.cached?'复用 PCB 索引':'更新 PCB 索引'}`,
                {manifest:b.manifest,pcb:b.file,sha256:b.sha256,snapshot:b.snapshot});
      }
    } else {
      line('已导入',result.manifest);
      path.value = field.value = scope.value = '';
      if (project===selectedProject) browse('engineering').catch(error);
    }
  }
  const refs=insertForm('reference-form');
  const refField=(parent,label,maxLength)=>formField(parent,label,{placeholder:label,maxLength});
  const queryRef=refField(refs,'需求或型号',160);
  queryRef.required=true;
  const voltage=refField(refs,'输入电压 V',24);
  const source=formField(refs,'参考来源',{choices:{
    offline:'离线库与 TI 目录',auto:'本地无结果时自动联网',github:'加搜 GitHub',link:'TI 手册直链'
  }});
  const external=refField(refs,'GitHub 公开关键词',200);
  external.hidden=true;
  source.onchange = () => {
    external.value = '';
    external.hidden = source.value==='offline';
    external.required = !external.hidden;
    external.maxLength=source.value==='link'?200:80;
    external.placeholder = external.ariaLabel = source.value==='auto'?'单独填写公开型号或关键词':
      source.value==='github'?'GitHub 公开关键词':'TI 官方 PDF 链接';
    external.title=source.value==='auto'?'仅发送这里填写的公开词，按授权顺序查找，找到线索即停止':'';
    if(pendingReference)renderRefs();
  };
  el('button','搜索',refs).type = 'submit';
  let results, comparison, pendingReference, notice = '', busy = false;
  const moduleState=moduleContext.state||{};
  function findReference(query,issue){
    results=comparison=pendingReference=null;
    queryRef.value=query;voltage.value='';
    source.value='offline';source.onchange();
    notice=issue+'。先查本地参考，需要联网时另填公开词。';
    return run('reference_search');
  }
  const reasons = new Map();
  async function reference(action,args) {
    if (busy) return;
    busy = true;
    pendingReference=null;
    const fields=JSON.stringify(searchFields());
    const current=requests.begin();
    statusLine(content,`${toolNames[action]}中…`);
    const unlock=lockControls(body.querySelectorAll('input,select,button'));
    try {
      const inline=action==='reference_fetch'||(action==='reference_search'&&!!args.github);
      const response = await invoke(action,project,stage,JSON.stringify(inline?{...args,inline_approval:true}:args));
      if (!current()) return;
      notice = '';
      if(response.approval){
        if(action==='reference_search')results=comparison=null;
        pendingReference={action,args,fields,approval:response.approval};
        return;
      }
      if (action==='reference_search') {
        results = response;
        comparison = null;
      } else if (action==='reference_compare') {
        comparison = response;
      } else if (action==='reference_select') {
        notice = '已生成调研报告，直接交给需求确认。请核对可行性结论和待定项。';
        if(typeof refreshDeliverables==='function')await refreshDeliverables(project,response);
      } else {
        const candidate = results.candidates.find(c=>c.id===args.id);
        candidate.detail = response;
        candidate.open = true;
        if (action!=='reference_inspect') {
          candidate.cached = true;
          comparison = null;
        }
      }
    } catch (e) {
      if(!current())return;
      if(action==='reference_search'){results=null;comparison=null;}
      notice = String(e);
    } finally {
      busy = false;
      unlock();
      if(current())renderRefs();
    }
  }
  function searchFields(){
    const args = {query:queryRef.value.trim()};
    if (voltage.value.trim()) args.voltage = voltage.value.trim();
    if (!external.hidden) args[source.value] = external.value.trim();
    return args;
  }
  refs.oninput=()=>{
    if(pendingReference&&!busy)renderRefs();
  };
  refs.onsubmit = event => {
    event.preventDefault();
    reference('reference_search',searchFields());
  };
  function renderRefs() {
    content.replaceChildren();
    if (notice) el('p',notice,content).className = 'scope-note';
    if(pendingReference){
      const {approval,action,args,fields}=pendingReference;
      const download=action==='reference_fetch';
      const changed=fields!==JSON.stringify(searchFields());
      const prompt=download?'允许下载以下固定版本的参考资料吗？':args.github?'允许用以下公开词检索 GitHub 吗？':
        '本地未匹配，允许用以下公开词联网检索吗？';
      el('strong',changed?'检索条件已修改，请重新搜索。以下为上次请求。':prompt,content);
      el('p',approval.resource,content);
      el('p',download?'只缓存本次选定的资料。导入和复用另行核对。':
        '按上面列出的顺序查找，找到后停止。不会发送本地需求或工程文件。',content).className='scope-note';
      const bar=container(content,'reference-row');
      for(const [label,choice] of [[download?'仅允许本次并下载':'仅允许本次并检索','once'],['拒绝','rejected']]){
        const button=el('button',label,bar);
        button.disabled=changed&&choice==='once';
        button.onclick=async()=>{
          if(busy||!bar.isConnected||approval!==pendingReference?.approval)return;
          if(choice==='once'&&fields!==JSON.stringify(searchFields()))return renderRefs();
          busy=true;
          const unlock=lockControls(body.querySelectorAll('button,input,select'));
          try{
            await invoke('security_decide',project,stage,JSON.stringify({id:approval.id,choice}));
            if(!bar.isConnected||approval!==pendingReference?.approval)return;
            pendingReference=null;
            notice=choice==='once'?'已允许本次操作。':download?'已拒绝，未下载参考资料。':'已拒绝，未发送检索请求。';
          }catch(e){notice=String(e);pendingReference=null;renderRefs();return;}
          finally{busy=false;unlock();}
          renderRefs();
          if(choice==='once')await reference(action,args);
        };
      }
      return;
    }
    if (!results) return;
    if(results.external_status)el('strong',searchLabel(results),content);
    if(results.skipped?.some(a=>a.code==='missing_key'))el('p','Brave 未配置，已自动跳过。',content).className='scope-note';
    if(results.skipped?.some(a=>a.code==='unsupported_term'))el('p','GitHub 不支持这个检索词，已跳过。可改用公开型号或简短关键词。',content).className='scope-note';
    for (const warning of [...results.warnings,...(comparison?.gaps||[])])
      el('p',warning,content).className = 'scope-note';
    if(!results.candidates.length&&results.external?.results?.length){
      el('p','以下资料只作调研线索。请核对原文和许可后再引用。',content).className='scope-note';
      for(const doc of results.external.results){
        const group=container(content,'reference-item');
        el('strong',doc.title,group);
        if(doc.excerpt)el('p',doc.excerpt,group);
        el('p',doc.url,group).className='source';
      }
      return;
    }
    if (!results.candidates.length){
      if(!results.external_status&&!results.warnings.length)el('p','没有匹配的参考资料。可以简化型号，或选择「本地无结果时自动联网」。',content);
      if(['no_match','partial_miss'].includes(results.external_status))
        el('p','试试器件完整型号或英文关键词。联网只使用单独填写的公开词。',content);
      return;
    }
    const head=container(content,'reference-row');
    el('strong',`${results.query} · ${results.candidates.length} 个候选`,head);
    el('button','对比评分',head).onclick = () => reference('reference_compare',{search:results.search});
    for (const lesson of comparison?.lessons||[]) details(`历史经验 · ${lesson.topic}`,lesson);
    for (const row of comparison?.rows||results.candidates) {
      const c = results.candidates.find(item=>item.id===row.id);
      const state = {fail:'硬冲突，已排除',unverified:'待核实',pass:'供电符合'};
      const score = row.score==null?'':` · ${row.score} 分`;
      const group=container(content,'reference-item');
      const label = `${c.title}${score}${row.status?' · '+state[row.status]:''}`;
      el('strong',label,group);
      const weak=(row.relevance||c.relevance)==='weak';
      if(weak)el('p','弱相关 · 仅命中通用词，不能作为适配依据',group).className='scope-note';
      const features=[c.content_hits?.length?'内容命中 '+c.content_hits.join('、'):'',
        c.similarity?'拓扑相似度 '+Math.round(100*c.similarity)+'%':'',c.measured?'有实测通过声明':''].filter(Boolean);
      if(features.length)el('small',features.join(' · '),group);
      if (comparison?.shortlist?.includes(c.id)) el('p','复用候选前三 · 待复核',group).className='source';
      if (row.gates?.length) el('p','暂停直接复用 · '+row.gates.join('，'),group).className='scope-note';
      const policy = c.policy==='research_only'?'仅供研究':'许可待审';
      el('p',`${c.source} · ${c.license} · ${policy}${c.cached?' · 已缓存':''}`,group).className='source';
      for (const issue of row.conflicts||[]) el('p',issue,group).className='scope-note';
      const bar=container(group,'reference-row');
      if(c.source==='local'||c.detail?.boards?.length)
        el('button','搜相似电路',bar).onclick=()=>reference('reference_search',{
          query:results.query,similar:c.id,...(voltage.value.trim()?{voltage:voltage.value.trim()}:{})});
      const button = (title,action) => {
        const btn = el('button',title,bar);
        btn.onclick = () => reference(action,{id:c.id});
        return btn;
      };
      button('查看来源','reference_inspect');
      if (!c.cached) button(c.source==='local'?'缓存':'下载','reference_fetch');
      if (c.cached || c.source==='local') button('分析','reference_analyze');
      if(row.analyzed&&row.status!=='fail'&&!weak&&c.policy==='review_required'){
        moduleFields.reference(group,(action,params)=>invoke(action,project,stage,JSON.stringify(params)),
          c,comparison.comparison,registered=>run('modules',registered?'module_registered':'module_drafts'));
      }
      if (row.analyzed && row.status!=='fail' && !weak) {
        const reason = refField(bar,'拟选理由',600);
        reason.value = reasons.get(c.id)||'';
        const submit = el('button','生成交接材料',bar);
        reason.oninput = () => {
          reasons.set(c.id,reason.value);
          submit.disabled = !reason.value.trim();
        };
        reason.oninput();
        submit.onclick = () => reference('reference_select',{id:c.id,comparison:comparison.comparison,reason:reason.value.trim()});
      }
      if (row.breakdown) details('评分依据与待核实项',row,row.status);
      if (c.detail) {
        const info = details('来源与分析证据',c.detail);
        info.open = c.open;
        info.ontoggle = () => { c.open = info.open; };
      }
    }
  }
  const workflow=insertForm('workflow-form');
  const mode=formField(workflow,'流程步骤',{tag:'select'});
  const modes = {plan:['需求与验收规划','一句话硬件需求'],find:['项目经验','经验关键词'],
    inverter:['逆变器分析','项目内配置 JSON 或 @demo'],
    preview:['修改预览','审查材料目录'],verify:['候选复验','审查材料目录'],
    check:['交付复核','交付目录'],capabilities:['能力目录','']};
  for (const [key,[label]] of Object.entries(modes)) {
    if (stage==='project' || ['plan','find','capabilities'].includes(key)) mode.add(new Option(label,key));
  }
  const entry = refField(workflow,'一句话硬件需求',8000);
  const receipt = refField(workflow,'项目内回执 JSON 路径',256);
  const spiceLabel=el('label','',workflow);
  const spice=el('input','',spiceLabel);
  spice.type='checkbox';
  spiceLabel.append(' ngspice');
  const start = el('button','生成计划',workflow);
  start.type = 'submit';
  const drafts = new Map();
  entry.oninput = () => drafts.set(mode.value,entry.value);
  function switchMode() {
    const [label,hint] = modes[mode.value];
    entry.hidden = !hint;
    entry.required = !!hint && mode.value!=='find';
    entry.placeholder = entry.ariaLabel = hint;
    const power=mode.value==='inverter';
    entry.value = drafts.get(mode.value)??(power?'@demo':'');
    spiceLabel.hidden=!power;
    receipt.hidden = mode.value!=='verify'&&!power;
    receipt.required = mode.value==='verify';
    receipt.placeholder=receipt.ariaLabel=power?'实测 JSON 路径（可选）':'项目内回执 JSON 路径';
    receipt.value=drafts.get(mode.value+'-evidence')||'';
    receipt.oninput=()=>drafts.set(mode.value+'-evidence',receipt.value);
    start.textContent = mode.value==='plan'?'生成计划':label;
  }
  mode.onchange = () => { requests.invalidate(); content.replaceChildren(); switchMode(); };
  switchMode();
  workflow.onsubmit = async event => {
    event.preventDefault();
    if (start.disabled) return;
    const name = mode.value, value = entry.value.trim();
    const params = {plan:{text:value},find:{query:value},preview:{folder:value},check:{folder:value},
      inverter:{file:value,simulate:spice.checked,measurements:receipt.value.trim()||null},
      verify:{folder:value,receipt:receipt.value.trim(),propose:true},capabilities:{}}[name];
    drafts.set(name,value);
    const current=requests.begin();
    const unlock=lockControls([start,mode,entry,receipt,spice]);
    content.textContent = '分析中…';
    try {
      const result = await invoke('workflow',project,stage,JSON.stringify({name,params}));
      if (!current()) return;
      content.replaceChildren();
      if (name==='plan') {
        const {acceptance:a,execution_plan:p} = result;
        if(result.power_budget){
          const b=result.power_budget;
          line('额定点总输入上限',b.input_limit_w.toFixed(3)+' W');
          line('整机损耗上限',b.loss_limit_w.toFixed(3)+' W');
        }
        line(`验收项 ${a.criteria.length} · 待确认 ${a.questions.length}`,`计划任务 ${p.tasks.length}`);
        for (const q of result.suggestions?.questions||[]) line(q.question,q.impact);
        details('全部验收问题',a.questions);
        for (const item of a.criteria) details(`${item.label} · ${item.priority}`,item);
        details('结构化需求',result.requirements);
        details('任务与依赖',p);
        const lookup = result.requirements.reference_search || result.suggestions?.queries.find(q=>q.kind==='module');
        if (lookup) el('button','转到参考检索',content).onclick = () => {
          queryRef.value = lookup.query;
          voltage.value = lookup.voltage||'';
          source.value = 'offline';
          source.onchange();
            results = comparison = pendingReference = null;
          notice = '';
          run('reference_search');
        };
      } else if (name==='inverter') {
        const c=result.checks,t=result.targets;
        line((result.example?'合成示例 · ':'')+t.output_w+' W 全桥逆变器',result.status);
        line('损耗上限',c.selection.loss_limit_w.toFixed(3)+' W');
        for(const r of c.selection.rows)
          line(r.mpn+' · '+r.status,r.total_w.toFixed(3)+' W · 估算 '+r.efficiency_pct.toFixed(2)+'%');
        for(const row of c.sweep.summary||[])
          line(row.bus_v+' V 母线 · 模型调整率',row.regulation_pct.toFixed(5)+'%');
        line('实测记录',c.bench.status);
        const points=c.sweep.points||[];
        if(points.length){
          const select=el('select','',content);
          select.ariaLabel='波形工况';
          points.forEach((p,i)=>select.add(new Option(p.bus_v+' V · '+(100*p.load)+'% 负载',i)));
          const canvas=el('canvas','',content);
          canvas.width=760;canvas.height=220;
          canvas.style.cssText='width:100%;display:block;background:#11232c';
          const caption=el('small','',content);
          select.onchange=()=>{
            const p=points[select.selectedIndex],ctx=canvas.getContext('2d');
            ctx.clearRect(0,0,760,220);
            ctx.lineWidth=1;ctx.strokeStyle='#39505c';
            for(let j=0;j<5;j++){ctx.beginPath();ctx.moveTo(0,15+j*47);ctx.lineTo(760,15+j*47);ctx.stroke();}
            ctx.beginPath();ctx.strokeStyle='#67dfba';ctx.lineWidth=2.5;
            const peak=Math.max(...p.samples.map(Math.abs),t.output_v*Math.SQRT2);
            p.samples.forEach((v,i)=>ctx.lineTo(760*i/(p.samples.length-1),109-v*94/peak));
            ctx.stroke();
            caption.textContent='输出电压 · 1 周期 · '+p.rms_v.toFixed(4)+' Vrms · 2 至 15 次谐波 '+p.thd_2_15_pct.toFixed(3)+'%';
          };
          select.onchange();
        }
        for(const [key,label] of Object.entries({topology:'拓扑',selection:'器件和损耗',control:'调制和 PI',
          sweep:'负载扫描',spice:'ngspice 复算',layout:'PCB 复核',firmware:'控制核心',bench:'实测验收'})){
          const d=details(label+' · '+c[key].status,c[key]);
          if(key==='firmware'&&c[key].code)d.querySelector('pre').textContent=c[key].scope+'\n'+c[key].code;
        }
        details('版本与目标',{revision:result.revision,targets:t,measurements:result.measurement_digest});
      } else if (name==='find') {
        line(`项目经验 ${result.cards.length}`,`已排除过期记录 ${result.excluded}`);
        for (const item of result.cards) details(item.topic,item);
      } else if (name==='capabilities') {
        for (const c of result.capabilities) details(`${c.family} · ${c.name} · ${c.action}`,c);
      } else {
        line(modes[name][0],result.status);
        details('版本与证据',result,result.status==='FAIL'?'error':'').open = true;
      }
    } catch (e) {
      if (current()) content.textContent = String(e);
    } finally {
      unlock();
    }
  };
  async function run(action,arg='') {
    const current=requests.begin();
    const indexing = action==='project_index' || action==='import_board';
    for (const btn of controls.querySelectorAll('button')) {
      btn.setAttribute('aria-pressed',String(btn.dataset.id===(indexing?'project_index':action)));
      btn.disabled = btn.dataset.id===action || action==='import_board';
    }
    search.hidden = form.hidden = !indexing;
    refs.hidden = action!=='reference_search';
    workflow.hidden = action!=='workflow';
    if(action==='modules'){
      content.replaceChildren();
      moduleLibrary.mount(content,project,stage,{state:moduleState,search:findReference,tab:arg||'module_list'});
      return;
    }
    if (!workflow.hidden || !refs.hidden) {
      for (const btn of controls.querySelectorAll('button')) btn.disabled = false;
      if (!refs.hidden) {
        renderRefs();
        queryRef.focus();
      } else {
        content.replaceChildren();
        if (!entry.hidden) entry.focus();
      }
      return;
    }
    for (const input of body.querySelectorAll('.query > *')) input.disabled = action==='import_board';
    content.textContent = '读取中…';
    try {
      const payload = action==='project_index' ? 'index:'+JSON.stringify({query:arg,board_file:scope.value}) : arg;
      const result = await invoke(action,project,stage,payload);
      if (!current()) return;
      content.replaceChildren();
      render(action,result,arg);
    } catch (e) {
      if (current()) content.textContent = String(e);
    } finally {
      if (current()) for (const node of body.querySelectorAll('nav button,.query > *')) node.disabled = false;
    }
  }
  for (const [label,ids] of groups) {
    const group=container(controls,'op-group');
    group.setAttribute('role','group');
    group.setAttribute('aria-label',label);
    el('span',label,group);
    for (const id of ids) {
      const btn = el('button',actions[id],group);
      btn.dataset.id = id;
      btn.onclick = () => run(id,id==='project_index'?field.value.trim():'');
    }
  }
  const query = () => run('project_index',field.value.trim());
  el('button','查询',search).onclick = query;
  el('button','导入副本',form).onclick = () => run('import_board',path.value.trim());
  field.onkeydown = e => {if (e.key==='Enter' && !e.isComposing) query();};
  if(initial==='reference_search'&&moduleContext.issue)findReference(moduleContext.query,moduleContext.issue);
  else run(initial);
}
$('#workbench-tools').onclick = () => openOperations('workflow');
$('#diagnostics').onclick = () => openOperations('doctor');
