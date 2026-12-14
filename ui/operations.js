// Keep the project and permanent stage key fixed for the lifetime of the dialog.
$('#workbench-tools').onclick = () => {
  const project = selectedProject, stage = selectedStage || 'project';
  if (!project) return error('请先选择项目');
  const data = folders.get(project).data;
  const body = modal(`工程与时间线 · ${project}`);
  body.className = 'operations';
  const controls = el('nav','',body);
  const search = el('div','',body), form = el('div','',body);
  search.className = form.className = 'query';
  const scope = el('select','',search);
  scope.ariaLabel = '查询板文件';
  scope.add(new Option('全部板文件',''));
  const field = el('input','',search);
  field.placeholder = '位号、引脚、网络、料号、封装或 U1.2 -> GND';
  field.ariaLabel = '工程查询';
  const path = el('input','',form);
  path.placeholder = '本机 .eprj3 文件路径（只复制工程文件）';
  path.ariaLabel = '工程清单路径';
  const content = el('section','',body);
  content.setAttribute('aria-live','polite');
  const actions = {timeline:'时间线',project_index:'工程索引',resume_checks:'断点检查',doctor:'环境体检',evaluate:'离线评测'};
  const states = {pass:'通过',fail:'未通过',unverified:'缺少有效证据',error:'失败',completed:'完成'};
  let sequence = 0;
  function line(text, detail) {
    const item = el('article','',content);
    el('span',text,item);
    if (detail) el('small',detail,item);
  }
  function details(text, value, status) {
    const row = el('details','',content);
    row.dataset.status = ['error','fail','unverified'].includes(status) ? 'error' : status || '';
    el('summary',text,row);
    el('pre',JSON.stringify(value,null,2),row);
    return row;
  }
  function timeline(result) {
    el('p',stage==='project'?'全部工序 · 最近 80 条事件，用量按全部记录汇总':displayStage(data,stage)+' · 当前工序',content);
    for (const t of result.totals) {
      const hit = t.reported ? `${(100*t.cached/t.reported).toFixed(1)}%` : '未上报';
      const cost = t.priced ? `估算 ${t.cost.toFixed(6)}（${t.priced} 次）` : '未计价';
      line(`${t.provider} · ${t.model} · ${t.requests} 次\n已报输入 ${t.prompt} / 输出 ${t.completion}，用量不全 ${t.unknown} 次`,
           `缓存命中 ${hit}\n${cost}`);
    }
    for (const event of result.events) {
      const d = event.detail;
      if (event.kind==='edit' && d.status==='reconcile_pending') {
        const row = details(`副本待核对 · ${d.ref} → (${d.target.x}, ${d.target.y}) mil`,d,'error');
        el('p','请先确认编辑器已停止写入，核对候选文件和备份。解除拦截不会发布或重试。',row);
        const label = el('label','',row);
        const checked = el('input','',label);
        checked.type = 'checkbox';
        label.append(`已核对 ${d.manifest} 的 ${d.ref} 操作`);
        const ack = el('button','解除编辑拦截',row);
        ack.disabled = true;
        checked.onchange = () => { ack.disabled = !checked.checked; };
        ack.onclick = async () => {
          if (!checked.checked) return;
          ack.disabled = true;
          try {
            await invoke('ack_edit',project,event.stage,d.operation_id);
            if (row.isConnected) await run('timeline');
          } catch (e) { ack.disabled = false; el('p',String(e),row); }
        };
        continue;
      }
      const title = {model:'模型',request_error:'请求失败',check:'复核',tool:'工具',import_board:'导入',evaluate:'评测',probe:'模型检测',ack_edit:'已人工核对副本'}[event.kind] || event.kind;
      const status = event.kind==='request_error' ? 'error' : d.status;
      const label = toolNames[d.name] || d.name || d.model || d.provider || '';
      const retry = d.attempts>1 ? ` · 已重试 ${d.attempts-1} 次` : '';
      details(`${event.time} UTC · ${displayStage(data,event.stage)} · ${title} ${label} ${states[d.status]||d.status||''}${retry}`,d,status);
    }
    if (!result.events.length) el('p','暂无执行记录。可运行离线评测，再回到时间线查看结果。',content);
  }
  function render(action, result, arg) {
    if (action==='timeline') return timeline(result);
    if (action==='doctor') {
      for (const [k,v] of Object.entries(result)) line(k,Array.isArray(v)?v.join('、')||'暂无':String(v));
    } else if (action==='evaluate') {
      el('p',`离线样例：${result.cases.filter(c=>c.ok).length} / ${result.cases.length} 符合预期，不代表当前工程已通过。`,content);
      for (const c of result.cases) line(`${c.case} · ${c.ok?'符合预期':'结果异常'}`,`预期 ${c.expected} / 实际 ${c.actual}`);
      const audit = result.schematic;
      const group = el('details','',content);
      const count = audit.cases.filter(c=>c.ok).length;
      el('summary',`原理图只读评测：${count} / ${audit.total} 符合预期`,group);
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
        for (const b of result.boards) scope.add(new Option(b.file,b.file));
      }
      if (!result.boards.length) el('p','没有 PCB 文件。输入工程清单路径即可导入副本。',content);
      const links = {matched:'实例匹配',candidate:'仅位号候选',ambiguous:'关联不唯一',missing:'缺少关联',conflict:'属性冲突'};
      const names = {ref:'位号',device:'器件库',instance:'实例',mpn:'型号',supplier_part:'供应商料号',package:'封装',footprint:'封装 ID',footprint_name:'封装名称'};
      for (const b of result.boards) {
        const origin = b.file.startsWith('candidates/') ? '候选副本' : b.file.startsWith('engineering/') ? '导入副本' : '项目文件';
        el('h3',`${origin} · ${b.file}`,content).className = 'board-title';
        const counts = Object.entries(b.link_counts).map(([k,n])=>`${links[k]} ${n}`).join('，');
        el('p',`${b.components} 器件 · ${b.nets} 网络 · ${b.pins} 焊盘　${counts}`,content).className = 'source';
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
              const row = el('details','',content);
              el('summary',branch.summary,row);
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
  async function run(action,arg='') {
    const seq = ++sequence;
    const indexing = action==='project_index' || action==='import_board';
    for (const btn of controls.children) {
      btn.setAttribute('aria-pressed',String(btn.dataset.id===(indexing?'project_index':action)));
      btn.disabled = btn.dataset.id===action || action==='import_board';
    }
    search.hidden = form.hidden = !indexing;
    for (const input of body.querySelectorAll('.query > *')) input.disabled = action==='import_board';
    content.textContent = '读取中…';
    try {
      const payload = action==='project_index' ? 'index:'+JSON.stringify({query:arg,board_file:scope.value}) : arg;
      const result = await invoke(action,project,stage,payload);
      if (!body.isConnected || seq!==sequence) return;
      content.replaceChildren();
      render(action,result,arg);
    } catch (e) {
      if (seq===sequence) content.textContent = String(e);
    } finally {
      if (seq===sequence) for (const node of body.querySelectorAll('nav button,.query > *')) node.disabled = false;
    }
  }
  for (const [id,title] of Object.entries(actions)) {
    const btn = el('button',title,controls);
    btn.dataset.id = id;
    btn.onclick = () => run(id,id==='project_index'?field.value.trim():'');
  }
  const query = () => run('project_index',field.value.trim());
  el('button','查询',search).onclick = query;
  el('button','导入副本',form).onclick = () => run('import_board',path.value.trim());
  field.onkeydown = e => {if (e.key==='Enter' && !e.isComposing) query();};
  run('timeline');
};
