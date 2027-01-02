const traceToolNames={board_query:'工程查询',read_input:'读取输入',lookup_record:'查询记录',shared_status:'共享状态',check_handoff:'调研交接状态',
  ask_user_question:'询问需求与方案',send_message:'发送代理消息',followup_task:'追加工序任务',engineering_progress:'核对工程进度',
  python_calc:'数值计算',engineering_sweep:'工程工况扫描',workflow_plan:'需求与验收规划',engineering_decide:'工程决策',
  activate_tools:'加载本轮专用工具',schedule_stages:'按依赖调度工序',find_devices:'批量查料',
  draw_draft:'绘制预审草图',engineering_search:'工程联合检索',verify_part_evidence:'器件证据核查',query_detail:'读取本轮检索详情',
  find_lessons:'检索经验',memory_search:'检索记忆',delegate:'派工',delegate_background:'后台派工',move_candidate:'移动副本器件',
  find_device:'查询真实符号与封装',record_intent:'登记独立验收意图',prepare_design:'展开电路并匹配参数',
  draw_native:'原生绘图、重开验证与 PCB 同步',audit_native:'复核物料和焊盘',
  generate_schematic:'绘制原理图并导出网表',check_netlist:'网表检查',check_drc:'设计规则检查',check_review:'工序审查',publish_record:'发布共享记录',
  request_change:'提出变更',resume_change:'变更收尾',engineering_compare:'候选硬条件比较',
  verify_voltage:'核验电压',verify_placement:'核验布局',verify_footprint:'核验封装',verify_power:'核验功耗',verify_fabrication:'核验制造包'};
const toolStates={blocked:'缺少条件',error:'失败',completed:'完成',pass:'通过',passed:'通过',fail:'未通过',failed:'未通过',unverified:'证据不足',queued:'已排队',no_match:'无匹配',select_board:'需指定板文件',stale:'快照已失效',
  proposed:'待审，未生效',unchanged:'无变化，未提交',closed:'已收尾',input_required:'等待答复',duplicate_task:'已有任务回执',sent:'消息已入箱',
  calc_shape:'计算格式待修正',calc_limit:'超出计算限制',calc_domain:'数值超出定义域',
  invalid_arguments:'参数待修正',unknown_board:'未找到指定板',missing_input:'缺少输入',approval_required:'等待审批',access_denied:'未获授权',transient_read:'暂时无法读取',busy:'工程占用中',
  snapshot_changed:'快照已失效',reconcile_pending:'副本待核对',record_exists:'记录已存在',write_failed:'写入未确认',dispatch_failed:'派工未完成'};
function partLookupLabel(step){
  if(step.tool!=='find_devices'||step.status!=='completed')return '';
  const data=step.lookup||step.result;
  if(!data)return '查询已返回';
  const counts=data.counts||{};
  const count=state=>Number.isSafeInteger(counts[state])?counts[state]:
    (Array.isArray(data.results)?data.results.filter(r=>r.status===state).length:0);
  const timeouts=count('timeout'),skipped=count('skipped');
  const coverage=Number.isSafeInteger(data.matched)&&Number.isSafeInteger(data.unique)&&data.unique>0?
    data.matched+'/'+data.unique+' 命中':'';
  if(data.partial||timeouts||skipped){
    const full=Number.isSafeInteger(data.unique)&&data.unique>0&&timeouts+skipped===data.unique;
    const stage={ready:'编辑器就绪',lookup:'检索器件',open:'打开工程'}[data.stop_phase];
    const absent=count('not_found')+count('no_match');
    return [full?'未取得查询结果':'结果不完整',timeouts?timeouts+' 项超时':'',skipped?skipped+' 项跳过':'',
      coverage,absent?absent+' 项无匹配':'',stage?'停止于'+stage:''].filter(Boolean).join(' · ');
  }
  return coverage?'查询已返回 · '+coverage:'查询已返回';
}
function searchLabel(data){
  const labels={missing_key:'未配置密钥，未发送请求',not_needed:'本地已找到，未联网',local_incomplete:'本地检索不完整，未联网',
    hit:'找到资料线索',no_match:'没有匹配结果',partial:'仅取得部分资料',unavailable:'连接或服务不可用',
    partial_miss:'部分来源不可用，其余未匹配',pending:'等待联网授权'};
  const sources={brave:'Brave',github:'GitHub',crossref:'Crossref'};
  const status=data?.external_status;
  if(!status||status==='not_requested')return {local_hit:'本地已找到',module_gap:'本地组合有缺口，未联网',local_weak:'本地仅有弱相关线索',local_miss:'本地无匹配',local_incomplete:'本地检索不完整'}[data?.reason]||'';
  const route=Array.isArray(data.attempts)?data.attempts.map(a=>sources[a.source]).filter(Boolean).join(' → '):'';
  const failed=data.attempts?.find?.(a=>a.status==='unavailable');
  const issue={timeout:'连接超时',tls_expired:'证书已过期',tls_verify:'证书校验失败',dns:'域名解析失败',http_429:'请求限流',
    http_403:'访问受限',http_401:'认证失败',network:'连接失败'}[failed?.code];
  return [route||sources[data.external_source],labels[status],issue?sources[failed.source]+' '+issue:''].filter(Boolean).join(' · ');
}
const needsReview=s=>['error','fail','failed','unverified','select_board','stale','blocked','partial'].includes(String(s.status).toLowerCase())||
  s.tool==='engineering_search'&&['missing_key','unavailable','local_incomplete','partial','partial_miss'].includes((s.search||s.result)?.external_status)||
  s.tool==='find_devices'&&!!(s.lookup||s.result)?.partial;
const toolLabel=s=>(s.tool==='lookup_record'&&s.status==='completed'&&s.result?.body_source_steps&&'已核对版本，正文沿用文件回执')||
  (s.tool==='engineering_search'&&s.status==='completed'&&searchLabel(s.search||s.result))||
  partLookupLabel(s)||toolStates[s.status==='stale'?'stale':s.code]||toolStates[String(s.status).toLowerCase()]||s.status;

const turnReasons={
  duplicate_call:'重复调用',duplicate_read:'重复读取',duplicate_write:'重复写入',previous_plan:'沿用上轮同版规划',
  no_gain:'没有新进展',repeated_state:'状态重复',goal_met:'本轮目标已达成',
  budget_limit:'达到本轮预算上限',clarification_ready:'已有待确认问题，先向你提问',
  snapshot_changed:'快照已变化',inputs_changed:'输入已变化',approval_required:'需要审批'
};
function turnCodeLabel(labels,code){
  if(typeof code!=='string'||!/^[a-zA-Z][a-zA-Z0-9_]{0,47}$/.test(code))return '';
  return Object.hasOwn(labels,code)?labels[code]:code;
}
function stepLabel(number){
  return Number.isSafeInteger(number)&&number>0?`第 ${number} 步`:'';
}
function reuseLabel(source,reason,step){
  const from=step==null||source<step?stepLabel(source):'';
  return [from?`复用${from}的回执`:'已复用回执',turnCodeLabel(turnReasons,reason)].filter(Boolean).join(' · ');
}
function toolCount(steps,reused){
  return `${steps.length-reused} 次`+(reused?`，复用 ${reused} 次`:'');
}

function showLiveTools(box,run) {
  const steps=Array.from(run.steps.values()).sort((a,b)=>a.number-b.number);
  box.replaceChildren();
  box.hidden=!steps.length;
  if(!steps.length)return;
  const active=steps.filter(s=>s.phase!=='finished').length;
  const stop=steps.find(s=>s.status==='stale'||['approval_required','snapshot_changed','reconcile_pending','record_exists','write_failed','dispatch_failed'].includes(s.code));
  const headline=run.error?'本轮已中断':stop?toolLabel(stop):active?`${active} 项处理中`:'等待模型回复';
  const reused=steps.filter(s=>s.reused===true).length;
  el('div',`本轮工具 ${toolCount(steps,reused)} · ${headline}`,box).setAttribute('role','status');
  for(const s of steps){
    const row=el('div','',box);row.className='live-row';
    const working=s.phase==='running'||s.phase==='retrying';
    row.dataset.active=String(working&&!run.error);
    row.dataset.error=String(needsReview(s));
    el('b',[reused?stepLabel(s.number):'',traceToolNames[s.tool]||s.tool,s.reused===true?'':s.target].filter(Boolean).join(' · '),row);
    if(s.reused===true){
      el('small',[reuseLabel(s.reused_from,s.reuse_reason,s.number),toolLabel(s)].filter(Boolean).join(' · '),row);
      continue;
    }
    const clock=el('time',s.ms==null?'':`${s.ms} ms`,row);
    if(working&&!run.error)clock.dataset.start=s.started;
    const phase=run.error&&s.phase!=='finished'?'已中断':({running:'执行中',returned:'已返回，等待同批核对',retrying:'正在重试'})[s.phase]||toolLabel(s);
    const page=s.total_bytes!=null?`${s.end_byte} / ${s.total_bytes} 字节`:s.page?`已读 ${s.page.end} / ${s.page.total} 项`:'';
    const hint=s.status==='stale'?'':s.more?'可续读':page?'已读完':'';
    el('small',[phase,s.parallel?'并发读取':'',s.continuation?'续读':'',s.attempts>1&&!working?'已重试':'',page,hint].filter(Boolean).join(' · '),row);
  }
  updateClocks(box);
}
function updateClocks(box){
  for(const clock of box.querySelectorAll('time[data-start]'))clock.textContent=`${((performance.now()-Number(clock.dataset.start))/1000).toFixed(1)} 秒`;
}
function selectionDetails(parent,result){
  const light=on=>on===true?'亮':on===false?'灭':'待核对';
  if(Array.isArray(result.states))for(const row of result.states){
    const door=row?.door==='open'?'开门':'关门';
    const path=row?.on===true?'通路':row?.on===false?'断路':'待核对';
    const actual=result.kind==='series'?path:'实际状态'+light(row?.on);
    el('p',door+' · 目标'+light(row?.expected)+' · '+actual,parent);
  }
  const keys={door:'按门控制',hold:'持续照明',immediate:'关门即灭',stick:'可贴装'};
  for(const [name,row] of Object.entries(result.options||{})){
    const failed=row?.status==='FAIL',fields=failed?row.violations:row?.missing;
    const note=row?.status==='PASS'?'满足给定条件':failed?'不满足':'待核对';
    el('p',[name,note,...(Array.isArray(fields)?fields.map(k=>keys[k]||k):[])].join(' · '),parent);
  }
  const totals=[];
  for(const [key,label] of Object.entries({required:'必选',optional:'可选',spare:'备件',all:'合计'})){
    const pair=result.totals?.[key];
    if(Array.isArray(pair)&&pair.length===2&&pair.every(Number.isFinite)&&(pair[1]||key==='all'))
      totals.push(label+' '+[...new Set(pair)].join('–')+' 元');
  }
  if(totals.length)el('p',totals.join(' · '),parent);
  for(const list of [result.failures,result.unknown])if(Array.isArray(list))for(const note of list)el('p',note,parent);
  if(result.scope)el('small',result.scope,parent);
}

function renderToolTrace(parent,steps) {
  const trace=el('details','',parent);
  trace.className='tool-trace';
  const failures=steps.filter(needsReview).length;
  const reused=steps.filter(s=>s.reused===true).length;
  const title=el('summary',`工具调用 ${toolCount(steps,reused)}${failures?`，${failures} 项需查看`:''}`,trace);
  title.dataset.error=String(failures>0);
  for (const [index,s] of steps.entries()) {
    const row=el('details','',trace);
    const name=[reused?stepLabel(index+1):'',traceToolNames[s.tool]||s.tool].filter(Boolean).join(' · ');
    const label=toolLabel(s);
    if(s.reused===true){
      const text=[name,reuseLabel(s.reused_from,s.reuse_reason,index+1),label].filter(Boolean).join(' · ');
      el('summary',text,row).dataset.error=String(needsReview(s));
      el('p','本步沿用已有回执，未再次调用工具。',row);
      continue;
    }
    const version=s.result?.boards?.[0]?.snapshot;
    const result=s.result||{}, page=result.page, fragment=result.fragment;
    const fields={boards:'板文件',matches:'焊盘',links:'关联',placements:'位置',related:'相关器件',pages:'原理图页',warnings:'提示',connections:'引脚连接',topology:'拓扑'};
    let range='',progress=s.truncated?'结果已截断':'';
    if(s.tool==='read_input' && result.total_bytes!=null) {
      range=result.end_byte>result.start_byte?`${result.start_byte+1}–${result.end_byte} / ${result.total_bytes} 字节`:'空文件';
    } else if(s.tool==='board_query' && page) {
      range=`${fields[page.field]||page.field} ${page.start+1}${fragment?'（分片）':`–${page.end}`} / ${page.total}`;
    }
    if(s.status==='stale')progress='';
    else if(result.next)progress='可续读';
    else if(page)progress='本项已读完';
    else if(range && !s.truncated)progress='已读完';
    else if(result.boards?.[0]?.topology_limited)progress='';
    const delegated=['delegate','followup_task'].includes(s.tool);
    if(delegated&&s.status==='completed'&&result.delivery){
      progress=result.delivery.document?.status==='handed_off'?'调研报告已交给需求确认':
        result.delivery.verification==='PASS'?'同版通过':'已返回 · 交付未通过';
    }
    const paused=delegated&&['approval_required','input_required'].includes(s.code);
    const text=[name,s.query||s.file,paused?result.operation:'',delegated&&result.delivery&&s.status==='completed'?'':label,s.parallel?'并发读取':'',s.attempts>1?`已重试 ${s.attempts-1} 次`:'',s.ms==null?'':(paused?'暂停前执行 ':'')+`${s.ms} ms`,
      version?`快照 ${version.slice(0,10)}`:'',range,progress,result.boards?.[0]?.topology_limited?'拓扑仅展示部分记录':''].filter(Boolean).join(' · ');
    el('summary',text,row).dataset.error=String(needsReview(s));
    if(s.code && s.result?.hint)el('p',s.result.hint,row);
    if(s.tool==='engineering_sweep'&&result.model==='selection'&&s.status!=='stale')selectionDetails(row,result);
    if(s.tool==='engineering_search'){
      for(const warning of (result.warnings||[]).slice(0,3))el('p',warning,row);
      if(result.skipped?.some?.(item=>item.code==='missing_key'))el('p','Brave 未配置，自动跳过。',row);
    }
    el('pre',JSON.stringify(s.result,null,2),row);
  }
}
