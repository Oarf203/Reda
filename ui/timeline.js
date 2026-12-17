function renderTimeline(result,{project,stage,data,content,line,details,run,states}) {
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
      const operation = d.ref && d.target ? `${d.ref} → (${d.target.x}, ${d.target.y}) mil`
        : (Array.isArray(d.skills) && d.skills.length ? d.skills.join(' → ') : d.operation_id);
      const row = details(`副本待核对 · ${operation}`,d,'error');
      el('p','请先确认编辑器已停止写入，核对候选文件和备份。解除拦截不会发布或重试。',row);
      const label = el('label','',row);
      const checked = el('input','',label);
      checked.type = 'checkbox';
      label.append(`已核对 ${d.manifest} 的 ${operation} 操作`);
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
