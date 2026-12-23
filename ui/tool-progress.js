const traceToolNames={board_query:'工程查询',read_input:'读取输入',lookup_record:'查询记录',shared_status:'共享状态',
  activate_tools:'加载本轮专用工具',schedule_stages:'按依赖调度工序',find_devices:'批量查料',
  draw_draft:'绘制预审草图',engineering_search:'工程联合检索',verify_part_evidence:'器件证据核查',query_detail:'读取本轮检索详情',
  find_lessons:'检索经验',memory_search:'检索记忆',delegate:'派工',delegate_background:'后台派工',move_candidate:'移动副本器件',
  find_device:'查询真实符号与封装',record_intent:'登记独立验收意图',prepare_design:'展开电路并匹配参数',
  draw_native:'原生绘图、重开验证与 PCB 同步',audit_native:'复核物料和焊盘',
  generate_schematic:'绘制原理图并导出网表',check_netlist:'网表检查',check_drc:'设计规则检查',check_review:'工序审查',publish_record:'发布共享记录',
  verify_voltage:'核验电压',verify_placement:'核验布局',verify_footprint:'核验封装',verify_power:'核验功耗',verify_fabrication:'核验制造包'};
const toolStates={error:'失败',completed:'完成',pass:'通过',passed:'通过',fail:'未通过',failed:'未通过',unverified:'证据不足',queued:'已排队',no_match:'无匹配',select_board:'需指定板文件',stale:'快照已失效',
  invalid_arguments:'参数待修正',unknown_board:'未找到指定板',missing_input:'缺少输入',approval_required:'等待审批',access_denied:'未获授权',transient_read:'暂时无法读取',busy:'工程占用中',
  snapshot_changed:'快照已失效',reconcile_pending:'副本待核对',write_failed:'写入未确认',dispatch_failed:'派工未完成'};
const needsReview=s=>['error','fail','failed','unverified','select_board','stale','blocked','partial'].includes(String(s.status).toLowerCase());
const toolLabel=s=>toolStates[s.status==='stale'?'stale':s.code]||toolStates[String(s.status).toLowerCase()]||s.status;

function showLiveTools(box,run) {
  const steps=Array.from(run.steps.values()).sort((a,b)=>a.number-b.number);
  box.replaceChildren();
  box.hidden=!steps.length;
  if(!steps.length)return;
  const active=steps.filter(s=>s.phase!=='finished').length;
  const stop=steps.find(s=>s.status==='stale'||['approval_required','snapshot_changed','reconcile_pending','write_failed','dispatch_failed'].includes(s.code));
  const headline=run.error?'本轮已中断':stop?toolLabel(stop):active?`${active} 项处理中`:'等待模型回复';
  el('div',`本轮工具 ${steps.length} 次 · ${headline}`,box).setAttribute('role','status');
  for(const s of steps){
    const row=el('div','',box);row.className='live-row';
    const working=s.phase==='running'||s.phase==='retrying';
    row.dataset.active=String(working&&!run.error);
    row.dataset.error=String(needsReview(s));
    el('b',[traceToolNames[s.tool]||s.tool,s.target].filter(Boolean).join(' · '),row);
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
function renderToolTrace(parent,steps) {
  const trace=el('details','',parent);
  trace.className='tool-trace';
  const failures=steps.filter(needsReview).length;
  const title=el('summary',`工具调用 ${steps.length} 次${failures?`，${failures} 项需查看`:''}`,trace);
  title.dataset.error=String(failures>0);
  for (const s of steps) {
    const row=el('details','',trace);
    const version=s.result?.boards?.[0]?.snapshot;
    const label=toolLabel(s);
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
    const text=[traceToolNames[s.tool]||s.tool,s.query||s.file,label,s.parallel?'并发读取':'',s.attempts>1?`已重试 ${s.attempts-1} 次`:'',`${s.ms} ms`,
      version?`快照 ${version.slice(0,10)}`:'',range,progress,result.boards?.[0]?.topology_limited?'拓扑仅展示部分记录':''].filter(Boolean).join(' · ');
    el('summary',text,row).dataset.error=String(needsReview(s));
    if(s.code && s.result?.hint)el('p',s.result.hint,row);
    el('pre',JSON.stringify(s.result,null,2),row);
  }
}
