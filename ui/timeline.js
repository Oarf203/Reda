const turnActions={reuse:'复用',redirect:'重定向',stop:'停止本轮',complete:'本轮收尾',refresh:'刷新',suppress:'抑制重复请求'};
const turnKinds={snapshot:'快照读取',compute:'计算',live:'实时读取',dispatch:'派工',write:'写入',guarded:'受控操作'};
const turnMetrics={new_evidence:'新增证据',evidence_count:'本轮证据',unresolved:'待解决项',
  stagnant:'连续无进展步数',cycle_length:'循环长度'};

// The project history, drawing history and full timeline use the same decision text.
function timelineAuditLabel({kind,detail:d}){
  if(kind==='request_retry')return ['模型重试',d.summary,'第 '+d.attempt+' 次请求',
    d.non_stream?'改用非流式':d.wait_ms+' ms 后重试'].join(' · ');
  if(kind==='model_resume')return '从中断处继续 · 沿用 '+d.steps+' 步执行回执';
  if(kind==='protocol_recovery')return '工具格式纠正 · 第 '+(d.correction||1)+' 次';
  if(kind==='tool_diagnostic'){
    const reason={invalid_arguments:'参数不符合声明',mixed:'正文与调用混用',batch_overflow:'调用数量超限',
      call_id:'调用 ID 重复或缺失',batch_scope:'批量调用包含非只读操作',
      text_format:'文本调用格式错误',native_format:'原生调用变成了正文',native_arguments:'原生工具参数格式错误'};
    return ['工具诊断',stepLabel(d.step),toolNames[d.tool]||traceToolNames[d.tool]||d.tool,
            turnCodeLabel(reason,d.reason)].filter(Boolean).join(' · ');
  }
  if(kind==='tool'&&d.reused===true){
    return ['工具',stepLabel(d.step),toolNames[d.name]||traceToolNames[d.name]||d.name,
            reuseLabel(d.reused_from,d.reuse_reason,d.step)].filter(Boolean).join(' · ');
  }
  if(kind!=='turn_control')return '';
  const source=stepLabel(d.source);
  const action=Object.hasOwn(turnActions,d.action)?turnActions[d.action]:'其他决定';
  const decision=d.action==='reuse'?reuseLabel(d.source,d.reason,d.step):
    [action,source?'关联'+source:'',turnCodeLabel(turnReasons,d.reason)].filter(Boolean).join(' · ');
  return ['本轮控制',stepLabel(d.step),toolNames[d.tool]||traceToolNames[d.tool]||d.tool,decision].filter(Boolean).join(' · ');
}

function renderTimeline(result,{project,stage,data,content,line,details,run,states}) {
  el('p',stage==='project'?'全部工序 · 最近 80 条事件，用量按全部记录汇总':displayStage(data,stage)+' · 当前工序',content);
  for (const t of result.totals) {
    const hit = t.reported ? `${(100*t.cached/t.reported).toFixed(1)}%` : '未上报';
    const cost = t.priced ? `估算 ${t.cost.toFixed(6)}（${t.priced} 次）` : '未计价';
    line(`${t.provider} · ${t.model} · ${t.requests} 次\n已报输入 ${t.prompt} / 输出 ${t.completion}，用量不全 ${t.unknown} 次`,
         `缓存命中 ${hit}\n${cost}`);
  }
  // A reused tool may also have a control event. Count only the decisions in this window.
  const controls=result.events.filter(e=>e.kind==='turn_control');
  if(controls.length){
    const counts=[];
    for(const [action,label] of Object.entries(turnActions)){
      const count=controls.filter(e=>e.detail.action===action).length;
      if(count)counts.push(`${label} ${count} 次`);
    }
    if(counts.length)line('当前列表中的控制记录',counts.join(' · '));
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
    const audit=timelineAuditLabel(event);
    if(audit){
      const summary=`${event.time} UTC · ${displayStage(data,event.stage)} · ${audit}`;
      if(['request_retry','model_resume','protocol_recovery'].includes(event.kind)){
        line(summary,event.kind==='request_retry'?'未重新执行工具，模型请求可能计费':'');
      }else if(event.kind==='tool_diagnostic'){
        const info=[d.mode==='native'?'原生调用':'文本 JSON'];
        const shape={dsml:'DSML',xml:'XML 类文本',json_like:'JSON 类文本',other:'其他文本',structured:'结构化参数',empty:'无正文'};
        if(Object.hasOwn(shape,d.shape))info.push(shape[d.shape]);
        if(d.missing?.length)info.push('缺少字段 '+d.missing.join('、'));
        if(d.extra)info.push('额外字段 '+d.extra+' 个');
        for(const [field,type] of Object.entries(d.types||{}))info.push(field+': '+type);
        line(summary,info.join(' · '));
      }else if(event.kind==='turn_control'){
        const info=[];
        for(const [key,label] of Object.entries(turnMetrics)){
          if(Number.isSafeInteger(d[key])&&d[key]>=0)info.push(`${label} ${d[key]}`);
        }
        const category=turnCodeLabel(turnKinds,d.kind);
        if(category)info.push('分类 '+category);
        if(typeof d.signature==='string'&&/^[0-9a-f]{8,16}$/i.test(d.signature))info.push('参数指纹 '+d.signature);
        line(summary,info.join(' · '));
      }else{
        line(summary,[states[d.status]||d.status,'未再次执行'].filter(Boolean).join(' · '));
      }
      continue;
    }
    const title = {model:'模型',request_error:'请求失败',check:'复核',tool:'工具',import_board:'导入',evaluate:'评测',probe:'模型检测',ack_edit:'已人工核对副本'}[event.kind] || event.kind;
    const status = event.kind==='request_error' ? 'error' : d.status;
    const label = toolNames[d.name] || d.name || d.model || d.provider || '';
    const cause = event.kind==='request_error' && d.summary ? ' · '+d.summary : '';
    const retry = d.attempts>1 ? ` · 已重试 ${d.attempts-1} 次` : '';
    details(`${event.time} UTC · ${displayStage(data,event.stage)} · ${title} ${label} ${states[d.status]||d.status||''}${cause}${retry}`,d,status);
  }
  if (!result.events.length) el('p','暂无执行记录。可运行离线评测，再回到时间线查看结果。',content);
}
