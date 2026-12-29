// Use only the version-bound indices returned by Reda. Explicit confirmation creates a copy.
function pcbWorkbench(project,actor,data,openCandidate){
  const body=sheet('PCB 布局布线 · '+project);
  body.className='inspector pcb-lab';
  const spec=board=>({file:board.file,snapshot:board.snapshot});
  const current=spec(data.board);
  const scope=workbench.scope();
  const alive=()=>body.isConnected&&manager.open&&workbench.scope()===scope;
  const call=(action,args)=>invoke(action,project,actor,JSON.stringify(args));
  el('small','当前板 · '+current.file+' · '+current.snapshot.slice(0,10),body);
  const bar=el('div','',body);bar.className='pcb-bar';
  const group=label=>{
    const g=el('div','',bar);g.className='pcb-group';
    el('span',label,g).className='pcb-group-label';
    const row=el('div','',g);row.className='pcb-group-row';
    return row;
  };
  const analysis=group('分析'),inspect=group('联合检查'),output=group('输出与副本');
  const rules=el('details','',body);
  el('summary','布线约束和 FreeCAD 回传',rules);
  el('label','布线规则 · mil',rules);
  const input=el('textarea','',rules);
  input.setAttribute('aria-label','PCB 设计约束');
  input.rows=7;
  input.value=JSON.stringify({width:6,grid:10,iterations:3,signal_layers:[],movable:[],route:[],pairs:[],groups:[],electrical:[]},null,2);
  el('small','electrical 支持隔离区 isolation、中心回路 loop 和采样网络 sense，每条规则须注明 source。',rules);
  el('small','分级求解只生成候选。可在 solver 中填写 near、groups、cases 等软建议；不得用建议更改锁定或检查规则。',rules);
  details(rules,'求解选项示例 · 位号须存在于本板',{
    solver:{mode:'standard',objective:'length',candidates:8,experiments:6,near:[['U1','C1']]}
  });
  details(rules,'电气布局规则示例 · 请按本板调整',[
    {kind:'isolation',area:[160,75,215,125],source:'示例隔离区'},
    {kind:'loop',refs:['C1','U1'],max_mil:140,source:'示例回路'},
    {kind:'sense',net:'SENSE',max_mil:200,source:'示例采样路径'}
  ]);
  el('label','FreeCAD 回传 · mm',rules);
  const change=el('textarea','',rules);change.placeholder='可选 · reda.mechanical.changes.v1';
  const engines=el('select','',analysis);engines.setAttribute('aria-label','布线引擎');
  engines.add(new Option('按规则 · 默认 A*',''));
  engines.add(new Option('正交通道','channel'));
  engines.add(new Option('对比 A* 与正交通道','both'));
  const profile=el('select','',analysis);profile.setAttribute('aria-label','求解档位');
  for(const [key,label] of [['','按当前规则 · 默认原策略'],['auto','分级求解 · 自动'],['light','轻量求解'],
                          ['standard','标准求解'],['full','完整求解']])profile.add(new Option(label,key));
  const engineName=k=>({astar:'A*',channel:'正交通道'})[k]||k;
  const calc=el('button','重新计算',analysis);calc.className='pcb-recalculate';
  const auto=el('button','四层自动布局布线',analysis);auto.className='pcb-auto';
  const brief=el('details','',body);
  el('summary','四层同步空板约束 · mm',brief);
  el('small','默认读取项目根目录 board-constraints.json。也可直接粘贴 reda.autoboard.v1 约束。只处理尚未画板框和布线的双层同步 PCB。',brief);
  const autoInput=el('textarea','',brief);autoInput.rows=6;
  autoInput.setAttribute('aria-label','四层自动布局布线约束');
  autoInput.placeholder='board-constraints.json';
  const verify=el('button','离线联合检查',inspect);verify.className='pcb-check';
  const native=el('button','立创联合复验',inspect);
  const schematic=el('button','预览原理图重排',output);
  const groups=el('textarea','',rules);groups.rows=2;groups.value='[]';
  groups.setAttribute('aria-label','原理图位号分组');
  groups.placeholder='[["U1","R1"],["U2","R2"]]';
  const sim=el('textarea','',rules);sim.rows=2;sim.setAttribute('aria-label','RC 仿真');
  sim.placeholder='{"r_ohm":1000,"c_f":0.000001,"voltage":5,"time_s":0.001,"min_v":3}';
  const peer=el('select','',analysis);peer.setAttribute('aria-label','比较另一版 PCB');
  peer.add(new Option('选择比较版本',''));
  for(const file of data.files)if(file!==current.file)peer.add(new Option(file,file));
  const compare=el('button','比较',analysis);
  const ibom=el('button','交互式装配图',analysis);ibom.className='pcb-ibom';
  const drc=el('button','当前板原生 DRC',inspect);
  const dfm=el('button','DFM 预检',inspect);dfm.className='pcb-dfm';
  const copper=el('select','',inspect);copper.setAttribute('aria-label','DFM 铜厚');
  copper.add(new Option('1 oz','1'));copper.add(new Option('2 oz','2'));
  const cad=el('button','导出 FreeCAD 数据',output);
  const message=el('p','',body);message.setAttribute('role','status');
  const results=el('div','',body);
  let busy=false;
  function details(parent,title,items){
    const d=el('details','',parent);el('summary',title,d);
    d.ontoggle=()=>{if(d.open&&d.childElementCount===1)el('pre',JSON.stringify(items,null,2),d);};
  }
  function metric(q){
    return q.status+' · '+q.score+' 分 · '+q.open.length+' 条未连通 · '+q.length_mil.toFixed(1)+' mil · '+q.vias+' 个过孔';
  }
  function paint(plan){
    const g=plan.geometry;
    const surface=el('canvas','',results);surface.width=1200;surface.height=480;
    const ctx=surface.getContext('2d');
    const select=el('select','',results);select.setAttribute('aria-label','走线图层');
    select.add(new Option('全部图层',''));
    for(const k of plan.stackup.actual_layers)select.add(new Option('层 '+k,k));
    const label=el('label',' 新增走线与移动 ',results);
    const overlay=el('input','',label);overlay.type='checkbox';overlay.checked=true;
    const points=g.outline.length?g.outline:Object.values(g.parts);
    if(!points.length){surface.hidden=true;return;}
    const xs=points.map(p=>p[0]),ys=points.map(p=>p[1]);
    const l=Math.min(...xs),t=Math.max(...ys),w=Math.max(...xs)-l,h=t-Math.min(...ys);
    const scale=Math.min(1120/Math.max(w,1),410/Math.max(h,1));
    const x=a=>600+(a-l-w/2)*scale,y=b=>240+(t-b-h/2)*scale;
    const line=(ps,color,width)=>{
      ctx.beginPath();
      for(const [a,b] of ps)ctx.lineTo(x(a),y(b));
      ctx.strokeStyle=color;ctx.lineWidth=Math.max(1.2,width*scale);ctx.stroke();
    };
    const disk=([a,b],size,color)=>{
      ctx.beginPath();ctx.arc(x(a),y(b),Math.max(3,size*scale/2),0,2*Math.PI);
      ctx.fillStyle=color;ctx.fill();
    };
    const draw=()=>{
      ctx.fillStyle='#11262d';ctx.fillRect(0,0,1200,480);
      line(g.outline,'#a4bebf',0);
      for(const ring of g.cutouts)line(ring,'#a4bebf',0);
      ctx.fillStyle='#ff857044';
      for(const [a,b,c,d] of g.keepouts)ctx.fillRect(x(a),y(d),(c-a)*scale,(d-b)*scale);
      const layer=Number(select.value);
      for(const s of g.traces)if(!layer||s.layer===layer)line(s.points,s.layer===1?'#f58e83':'#68a8ff',s.width);
      for(const v of g.vias)disk(v.center,v.diameter,'#ecbd7a');
      const moved=new Map();
      if(overlay.checked)for(const step of plan.steps){
        if(step.op==='place_components')moved.set(step.ref,[step.x,step.y]);
        if(step.op==='route_pcb'&&(!layer||layer===step.layer))line(step.points,'#55efd1',step.width);
        if(step.op==='add_via')disk([step.x,step.y],step.diameter,'#55efd1');
      }
      ctx.fillStyle='#ebc26f';
      for(const p of g.pads){
        if(layer&&!p.layers.includes(layer))continue;
        const [a,b,c,d]=p.bounds,[u,v]=g.parts[p.ref],[m,n]=moved.get(p.ref)||[u,v];
        ctx.fillRect(x(a+m-u),y(d+n-v),Math.max(2,(c-a)*scale),Math.max(2,(d-b)*scale));
      }
      ctx.fillStyle='#e5fcfa';ctx.font='17px Consolas';
      if(Object.keys(g.parts).length<=60)for(const [ref,at] of Object.entries(g.parts)){
        const [a,b]=moved.get(ref)||at;ctx.fillText(ref,x(a)+4,y(b)-5);
      }
    };
    select.onchange=overlay.onchange=draw;draw();
    const legend=el('div','',results);legend.className='pcb-legend';
    for(const [color,name] of [['#f58e83','顶层'],['#68a8ff','其他层'],['#55efd1','候选'],['#ebc26f','焊盘范围']]){
      el('span',name,legend).style.setProperty('--swatch',color);
    }
    if(g.pours.length)el('small','覆铜未绘制',legend);
  }
  function report(p){
    el('p','原板 · '+metric(p.baseline),results);
    const headline=el('strong',p.selected?'推荐 '+engineName(p.selected_engine)+' V'+p.selected+' · '+metric(p.result):
      p.blockers.length?'自动修改受阻':'保留原板 · 暂无更优的完整候选',results);
    headline.className='pcb-result';
    badge(results,p.result.status,p.result.status,'离线几何计算 · 未经原生 DRC');
    el('small','仅限离线几何分析。原生 DRC、阻抗、仿真及制造放行均待复核。',results);
    if(p.solver){
      const s=p.solver;
      el('strong','分级求解 · '+({light:'轻量',standard:'标准',full:'完整'})[s.mode]+' · '+
        ({FEASIBLE:'离线模型可行',UNKNOWN:'未决',CHECK_FAILED:'独立检查失败',TIMEOUT:'超时'})[s.status],results);
      el('p','已试算 '+s.candidates+'/'+s.budget.candidates+' · 搜索步 '+s.spent+'/'+s.budget.steps+
        ' · 剪枝 '+s.pruned+' · 生产未放行',results);
      el('p','独立复核：'+s.assurance.status+' · 下一项：'+(s.next.selected||'无预算内实验'),results);
      for(const row of [...s.assurance.failures,...s.assurance.unknown].slice(0,4))el('p',row,results);
      details(results,'保护对象与独立回放',s.assurance);
      details(results,'线长、过孔边界与未决风险',s.bounds);
      details(results,'拓扑参考与语义建议（未经验证）',{参考:s.references,建议:s.advice});
      details(results,'冲突与下一步验证计划',s.next);
    }
    for(const [name,run] of Object.entries(p.engines)){
      const quality=run.quality?metric(run.quality):'未选出完整改进方案';
      el('p',engineName(name)+' · 搜索 '+run.spent+'/'+run.budget+' · '+quality,results);
    }
    if(p.result.electrical.length)details(results,'电气布局复核与规则来源',p.result.electrical);
    paint(p);
    for(const issue of [...new Set([...p.blockers,...p.result.failures,...p.result.unknown])].slice(0,6))el('p',issue,results);
    if(p.selected){
      const apply=el('button','确认并生成候选副本',results);apply.className='primary';
      apply.onclick=()=>run('pcb_apply',p.id);
    }
    for(const trial of p.versions)details(results,engineName(trial.engine)+' V'+trial.version+' · '+metric(trial),trial);
    details(results,'叠层方案与阻抗估算',p.stackup);
    details(results,'板内规则与覆铜',{规则:p.geometry.rules,覆铜:p.geometry.pours});
    details(results,'网络分类、长度、压降与回流',p.result.nets);
    details(results,'差分与等长检查',{候选:p.pairs,测量:p.result.groups});
    details(results,'完整基线与风险',{原板:p.baseline,工程:p.ir_baseline,限制:p.blockers});
    details(results,'拟执行操作 · '+p.steps.length+' 项',p.steps);
  }
  function controls(){
    for(const node of body.querySelectorAll('button,textarea,select'))node.disabled=busy;
    compare.disabled=busy||!peer.value;
  }
  async function run(action,plan_id,automatic=false){
    if(busy||!alive())return;
    busy=true;controls();message.textContent='正在核对工程快照…';
    try{
      const own={pcb_drc:undefined,pcb_ibom:{},pcb_dfm:{copper_oz:Number(copper.value)}};
      if(automatic)message.textContent=plan_id?'正在校验预览、重铺并重开副本，原生复验可能需要数分钟…':'正在比较四层布局与布线方案…';
      const options=automatic?{autoboard:autoInput.value.trim()?JSON.parse(autoInput.value):'board-constraints.json'}:
                    action in own?own[action]:JSON.parse(input.value);
      if(!automatic&&options&&profile.value&&['pcb_plan','pcb_apply'].includes(action)){
        options.solver={...options.solver,mode:profile.value};
      }
      if(!automatic&&options&&!(action in own)&&engines.value)options.engines=engines.value==='both'?['astar','channel']:['channel'];
      if(!automatic&&options&&!(action in own)&&change.value.trim())options.mechanical=JSON.parse(change.value);
      const args={board:current,options,plan_id};
      if(action.startsWith('schematic')){
        delete args.options;
        args.groups=JSON.parse(groups.value);
      }
      if(action.startsWith('engineering'))args.simulation=sim.value.trim()?JSON.parse(sim.value):null;
      if(action==='pcb_compare'){
        const b=await call('canvas_view',{board_file:peer.value});
        args.other=spec(b.board);
      }
      const result=await call(action,args);
      if(!alive())return;
      message.textContent='';
      if(result.schema==='reda.autoboard.plan.v1'){
        results.replaceChildren();
        autoBoardPreview(results,result,details,()=>run('pcb_apply',result.id,automatic));
      }else if(action.startsWith('engineering')){
        results.replaceChildren();
        el('strong','联合检查 · '+result.status+' · '+result.snapshot.slice(0,10),results);
        badge(results,result.status,result.status,action==='engineering_native'?'立创原生复验':'离线联合检查');
        const names={design:'工程基线',geometry:'几何与回流',pins:'原理图引脚',netlist:'网表',erc:'ERC',drc:'DRC',simulation:'RC 仿真',parameters:'器件参数'};
        for(const [k,v] of Object.entries(result.checks))details(results,names[k]+' · '+v.status+(v.count!=null?' · '+v.count+' 项':''),v);
      }else if(action==='schematic_plan'){
        results.replaceChildren();
        details(results,'原理图重排 · '+result.placements.length+' 个符号',result.placements);
        el('button','确认在副本重排并重新连线',results).onclick=()=>run('schematic_apply',result.id);
      }else if(action==='pcb_drc'){
        message.textContent='当前板 DRC · '+result.status+' · '+result.count+' 项 · '+result.file;
        badge(results,result.status,result.status,'立创原生 DRC');
        details(results,'原生 DRC 报告 · '+result.snapshot.slice(0,10),result);
      }else if(action==='pcb_export')message.textContent=result.file+' · '+result.note;
      else if(action==='pcb_apply'||action==='schematic_apply'){
        results.replaceChildren();
        el('strong','候选副本已回读 · '+result.source,results);
        if(result.engine==='autoboard'){
          badge(results,'原生 DRC · '+result.native_drc,result.native_drc,'原生回读');
          badge(results,'光绘 · '+result.cam.status,result.cam.status,'Gerber 与 IPC');
          el('p',result.cam.nets+' 网 · '+result.cam.opens+' 断路 · '+result.cam.shorts+' 短路 · '+
             result.cam.vias+' 过孔 · 原理图 ERC '+result.erc+' · 未签认生产',results);
          details(results,'检查材料与摘要',result.evidence);
        }else{
          badge(results,'待原生复验','unverified','副本回读');
          el('p',result.quality?metric(result.quality)+' · 仍需原生 DRC':'原理图引脚已回读 · 等待原生复验',results);
        }
        details(results,'恢复记录和变更',result);
        if(openCandidate){
          const open=el('button','打开候选板',results);
          open.className='pcb-open';
          open.onclick=()=>{if(alive()){manager.close();openCandidate(result.board_file);}};
        }else el('p','原生会话仍绑定原板，断开后可切换候选。',results);
      }else if(action==='pcb_compare'){
        results.replaceChildren();
        el('p','当前 · '+metric(result.before),results);
        el('p','对比 · '+metric(result.after),results);
        el('strong',result.preferred?'优先复核 '+result.preferred:result.comparable?'无明确优胜版本':'两版约束或基线不同，无法直接排名',results);
        if(result.changes)boardInsight.diff(results,result.changes);
        details(results,'差异明细',result.delta);
      }else if(action==='pcb_ibom'){results.replaceChildren();boardInsight.ibom(results,result,{project});}
      else if(action==='pcb_dfm'){results.replaceChildren();boardInsight.dfm(results,result);}
      else{results.replaceChildren();report(result);}
    }catch(e){message.textContent=String(e);}
    finally{busy=false;controls();}
  }
  profile.onchange=engines.onchange=rules.oninput=autoInput.oninput=()=>{results.replaceChildren();message.textContent='约束已变化，请重新计算';};
  auto.onclick=()=>run('pcb_plan',undefined,true);
  peer.onchange=controls;
  compare.onclick=()=>run('pcb_compare');
  calc.onclick=()=>run('pcb_plan');
  verify.onclick=()=>run('engineering_check');
  native.onclick=()=>run('engineering_native');
  schematic.onclick=()=>run('schematic_plan');
  cad.onclick=()=>run('pcb_export');
  drc.onclick=()=>run('pcb_drc');
  ibom.onclick=()=>run('pcb_ibom');
  dfm.onclick=()=>run('pcb_dfm');
  run('pcb_plan');
}
