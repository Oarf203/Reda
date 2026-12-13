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
  const field = el('input','',search);
  field.placeholder = '位号、引脚或网络，如 U2.3';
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
      details(`${event.time} UTC · ${displayStage(data,event.stage)} · ${title} ${label} ${states[d.status]||d.status||''}`,d,status);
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
    } else if (action==='resume_checks') {
      el('p',result.complete?'项目只读检查结束，不替代工序签认。':`请修正 checks/${result.blocked}.json 或其引用文件，再点「断点检查」。`,content);
      for (const [name,check] of Object.entries(result.results)) {
        const title = `${toolNames['verify_'+name]||name} · ${states[check.status]}${result.reused.includes(name)?' · 复用':''}`;
        details(title,check,check.status).open = name===result.blocked;
      }
    } else if (action==='project_index') {
      if (!result.boards.length) el('p','没有 PCB 文件。输入工程清单路径即可导入副本。',content);
      for (const b of result.boards) {
        line(b.file,`${b.components} 器件 · ${b.nets} 网络 · ${b.pins} 焊盘\n${b.cached?'复用索引':'已更新索引'}`);
        if (b.manifest) line('工程清单',b.manifest);
        if (arg) line('关联器件',b.related.join('、')||(!b.placements.length?'无匹配':'无关联网络'));
        for (const p of b.placements) line(p.ref,`(${p.x}, ${p.y}) mil · ${p.angle}°`);
        for (const pad of b.matches) line(`${pad.ref}.${pad.pin}`,pad.net||'未连接');
        if (b.match_count>b.matches.length) el('p',`显示前 ${b.matches.length} 个焊盘，共 ${b.match_count} 个。`,content);
      }
    } else {
      line('已导入',result.manifest);
      path.value = field.value = '';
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
      const result = await invoke(action,project,stage,arg);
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
