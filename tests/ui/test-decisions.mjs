// Run with node --test tests/ui/test-decisions.mjs. No desktop, EDA or project writes.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import {runInNewContext} from 'node:vm';

const source=['controls.js','workspace/decisions.js'].map(file=>
  readFileSync(new URL('../../ui/'+file,import.meta.url),'utf8')).join('\n');

// Only the DOM operations used by the decision panel. Detached controls stay detached.
class Element {
  children=[];
  value='';
  attrs={};
  constructor(tag,text,parent){
    this.tag=tag;
    this.text=String(text);
    this.parentElement=parent;
    if(parent)parent.children.push(this);
  }
  get isConnected(){return this.tag==='root'||!!this.parentElement?.isConnected;}
  get textContent(){return this.text+this.children.map(c=>c.textContent).join('');}
  set textContent(text){this.replaceChildren();this.text=String(text);}
  replaceChildren(){
    this.text='';
    for(const node of this.children)node.parentElement=null;
    this.children=[];
  }
  remove(){
    if(this.parentElement)this.parentElement.children=this.parentElement.children.filter(c=>c!==this);
    this.parentElement=null;
  }
  setAttribute(key,value){this.attrs[key]=value;}
  focus(){}
  querySelectorAll(selector){
    return this.children.flatMap(c=>[
      ...(selector==='*'||selector===c.tag||selector==='[role=status]'&&c.attrs.role==='status'?[c]:[]),
      ...c.querySelectorAll(selector)]);
  }
  querySelector(selector){return this.querySelectorAll(selector)[0];}
}

test('面板请求按实例失效，切换项目和移除节点后忽略回执',()=>{
  const root=new Element('root',''), first=new Element('section','',root);
  const {panelRequests}=runInNewContext(source+'\n;({panelRequests})',{});
  let project='P',ready=true;
  const a=panelRequests(first,()=>project==='P'), b=panelRequests(root);
  const old=a.begin(), other=b.begin();
  const current=a.begin(), action=a.capture(()=>ready);
  assert.equal(old(),false);
  assert.ok(other()&&current()&&action());
  ready=false;
  assert.ok(current()&&!action());
  project='Q';
  assert.ok(!current()&&other());
  project='P';
  a.invalidate();
  assert.equal(current(),false);
  const last=a.begin();
  first.remove();
  assert.ok(!last()&&other());
});

const request={decision:{snapshot:'s1',claims:[{id:'layout',target:'R1',criterion:'位置约束',condition:'本版'}]},
  goals:[{kind:'run_study',claim_ids:['layout'],params:{}}],inputs:{study:{}},limits:{parallel:2,k:3,top:3,timeout_ms:500}};
const preview={status:'PROPOSED',snapshot:'s1',authorized:false,
  review:{cards:{layout:{claim:request.decision.claims[0],hard:true,verdict:'refuted'}},
    root_causes:['layout'],blockers:['layout'],coverage:{unresolved:0,total:1}},
  plan:{verify:['scope'],repair:['layout'],ranked:['a'],selected:'a',stop:null,remaining:{compute:200},
    reasons:{a:{reason:'eligible',hard_blockers:['layout'],gain:[0,1]}}},
  proposals:[{id:'a',actions:[{type:'run_study',params:{}}],claim_ids:['layout'],intent:'verify',
    cost:{compute:49,minutes:2},risk:'medium',contract:{required:['grid_limit']},access:'read'}],
  rejected:[{id:'b',reason:'budget_exhausted'}]};
const board={id:'plan1',source:'engineering/test.eprj3',snapshot:'s1',options:{budget:400},
  summary:{moved:['R1'],locked:['J1']},can_apply:true};
const run=(fields={})=>({run_id:'r1',status:'running',preview,receipts:[],pending:null,spent:{compute:2},...fields});
const planned=changes=>run({receipts:[{tool:'pcb_plan',board_plan:{...board,...changes}}]});

function panel(...replies){
  const root=new Element('root',''),calls=[],security=[];
  const el=(...args)=>new Element(...args);
  const context={selectedProject:'P',el,badge:(parent,text,status,label)=>el('span',text+' · '+label,parent),
    workbench:{scope:()=>'P',state:()=>({views:{P:{file:board.source,snapshot:'s1'}}})},
    securityCenter:page=>security.push(page),
    invoke:async(action,project,stage,artifact)=>{
      calls.push({action,project,stage,artifact,data:JSON.parse(artifact)});
      const reply=replies.shift();
      if(reply instanceof Error)throw reply;
      return reply;
    }};
  runInNewContext(source+'\nengineeringDecisions',context)(root,'P');
  const box=root.querySelector('details');
  box.open=true;
  const field=name=>box.querySelectorAll('*').find(n=>n.attrs['aria-label']===name);
  function select(name,value){
    const control=field(name);
    control.value=value;
    control.onchange();
  }
  select('决策类型','propose');
  const button=name=>box.querySelectorAll('button').find(n=>!n.hidden&&n.textContent===name);
  function click(name){
    const b=button(name);
    assert.ok(b,'missing button '+name+' in '+box.textContent);
    assert.ok(!b.disabled,name+' disabled');
    return b.onclick();
  }
  function edit(value){
    const input=field('决策请求 JSON');
    input.value=value;
    input.oninput({});
  }
  return {box,context,calls,security,field,select,button,click,edit};
}

test('扫参手动恢复只提交本进程恢复点，归档不转交为新仿真',async()=>{
  const report=values=>({mode:'study',authorized:false,status:'UNVERIFIED',cost:{exact:0,full:180},
    failures:[],unknown:[4],scheduling:{goal:'blocker',policy:'adaptive',method:'archive',
      reason:'budget_exhausted',resume:{values,tag:'checked'},stats:{steps:1,checked:values.length}}});
  const ui=panel(report([1]),report([1,2]),report([1,2,3]));
  ui.select('决策类型','study');
  const input=ui.field('复核参数 JSON');
  input.value='{"archive":{},"adaptive":{"budget":{"steps":1}}}';
  input.oninput({});
  await ui.click('只读分析');
  assert.match(ui.box.textContent,/归档读取 1 \/ 180/);
  assert.ok(!ui.button('带入决策中心'));
  await ui.click('按本轮预算继续核对');
  await ui.click('按本轮预算继续核对');
  assert.deepEqual(ui.calls[2].data.resume,{values:[1,2],tag:'checked'});
  assert.equal(ui.calls.length,3);
});

test('handoff brings the original input but never the earlier verdict',async()=>{
  const ui=panel({mode:'strategy',authorized:false,status:'UNVERIFIED'},preview);
  ui.select('决策类型','strategy');
  const field=ui.field('复核参数 JSON');
  field.value='{"board":{"outline":[0,0,100,100]}}';
  field.oninput({});
  await ui.click('只读分析');
  await ui.click('带入决策中心');
  await ui.click('只读预览');
  assert.deepEqual(ui.calls[1].data,{mode:'propose',task:ui.calls[0].data});
});

test('example and preview stay read-only, then start reuses the complete request',async()=>{
  const ui=panel({example:request},preview,run());
  await ui.click('载入示例');
  await ui.click('只读预览');
  assert.deepEqual(ui.calls.map(c=>c.action),['engineering_decide','engineering_decide']);
  assert.deepEqual(ui.calls[0].data,{mode:'propose',example:true});
  assert.deepEqual(ui.calls[1].data,{mode:'propose',...request});
  for(const text of ['主要矛盾','硬反例 1','已有反例','未决负担 0 / 1','查证 · scope','修复 · layout',
    '建议下一步 · 离线试验','影响硬阻断 layout','计算量 49','分钟 2','grid_limit','预算耗尽','剩余预算']){
    assert.ok(ui.box.textContent.includes(text),text);
  }
  assert.ok(!ui.button('申请副本'));
  await ui.click('保存并开始本轮');
  assert.equal(ui.calls[2].action,'engineering_session');
  assert.deepEqual(ui.calls[2].data,{op:'start',request:ui.calls[1].data});
  assert.ok(ui.calls.every(c=>c.project==='P'&&c.stage===''));
  assert.match(ui.box.textContent,/实际支出 · 计算量 2/);
});

test('project calibration is opt-in and only sent to the desktop session command',async()=>{
  const ui=panel(preview,run());
  ui.edit(JSON.stringify(request));
  await ui.click('只读预览');
  ui.field('校准来源项目').value=' R3 ';
  await ui.click('保存并开始本轮');
  assert.equal(ui.calls[0].data.calibrate_from,undefined);
  assert.equal(ui.calls[1].data.calibrate_from,'R3');
  assert.equal(ui.calls[1].action,'engineering_session');
});

test('legacy decision analysis keeps its command, draft and separate result controls',async()=>{
  const ui=panel({mode:'decision',status:'UNVERIFIED',coverage:{unresolved:1,total:2},blockers:[],actions:[]});
  ui.edit('{"goals":[]}');
  ui.select('决策类型','decision');
  ui.field('复核参数 JSON').value='{"snapshot":"old"}';
  ui.field('复核参数 JSON').oninput({});
  await ui.click('只读分析');
  assert.deepEqual(ui.calls[0].data,{mode:'decision',snapshot:'old'});
  assert.match(ui.box.textContent,/未决负担 1 \/ 2/);
  assert.ok(!ui.button('最近会话'));
  assert.ok(!ui.button('保存并开始本轮'));
  ui.select('决策类型','propose');
  assert.equal(ui.field('决策请求 JSON').value,'{"goals":[]}');
});

test('full JSON preserves raw numbers and duplicate keys for host validation',async()=>{
  const ui=panel(preview,run(),new Error('重复键'));
  ui.edit('{"mode":"decision"}');
  await ui.click('只读预览');
  assert.equal(ui.calls.length,0);
  const raw='{"mode":"propose","decision":{"context":9007199254740993}}';
  ui.edit(raw);
  await ui.click('只读预览');
  await ui.click('保存并开始本轮');
  assert.equal(ui.calls[0].artifact,raw);
  assert.equal(ui.calls[1].artifact,'{"op":"start","request":'+raw+'}');
  ui.edit('{"decision":{},"decision":{}}');
  await ui.click('只读预览');
  assert.equal(ui.calls[2].artifact,'{"mode":"propose","decision":{},"decision":{}}');
  assert.match(ui.box.textContent,/重复键/);
  assert.ok(!ui.button('保存并开始本轮'));
});

test('PCB helper binds both snapshots and prepares placement or one named net without invoking tools',()=>{
  const ui=panel();
  const fill=()=>ui.click('填入并替换请求 JSON');
  const draft=()=>JSON.parse(ui.field('决策请求 JSON').value);
  ui.select('PCB 目标','place_near');
  ui.field('移动位号').value='R1';
  ui.field('参考位号').value='J1';
  ui.field('最大中心距 (mil)').value='65';
  fill();
  assert.match(ui.box.textContent,/请填写不同位号/);
  ui.field('规则依据').value='测板规则';
  fill();
  assert.deepEqual(draft(),{mode:'propose',decision:request.decision,
    goals:[{kind:'place_near',claim_ids:['layout'],params:{target:'R1',reference:'J1',constraint_ref:'spacing'}}],
    inputs:{board:{source:board.source,snapshot:'s1',options:{budget:400,iterations:1,
      electrical:[{kind:'bypass',refs:['J1','R1'],source:'测板规则',max_mil:65}]}}}});
  ui.select('PCB 目标','plan_route');
  ui.field('网络名').value='SIG';
  fill();
  assert.deepEqual(draft().goals,[{kind:'plan_route',claim_ids:['layout'],params:{net:'SIG'}}]);
  assert.ok(!draft().inputs.board.options.electrical);
  ui.field('PCB 工程相对路径').value='../other.eprj3';
  fill();
  assert.match(ui.box.textContent,/请填写工程内相对路径/);
  assert.equal(ui.calls.length,0);
});

test('recent, get, pause and resume never step automatically',async()=>{
  const ui=panel({runs:[{run_id:'r1',status:'running'}]},run(),run({status:'paused'}),run(),planned());
  await ui.click('最近会话');
  await ui.click('打开会话');
  await ui.click('暂停本轮');
  assert.ok(!ui.button('执行下一步'));
  await ui.click('继续本轮');
  assert.equal(ui.calls.length,4);
  await ui.click('执行下一步');
  assert.deepEqual(ui.calls.map(c=>c.data),[{op:'recent'},...['get','pause','resume','step'].map(op=>({op,run_id:'r1'}))]);
  assert.ok(ui.calls.every(c=>c.action==='engineering_session'));
  assert.match(ui.box.textContent,/预期差异.*moved.*R1.*locked.*J1/s);
  assert.ok(!ui.button('确认申请副本'));
});

test('cancel sends nothing, one-time approval requires an explicit second click, latest receipt replaces the plan',async()=>{
  const ui=panel({runs:[run()]},planned(),new Error('请在安全中心仅批准一次'),
    run({receipts:[...planned().receipts,{changes:'R1 已移动',gaps:['native_drc'],recovery:'recover-1'}]}));
  await ui.click('最近会话');
  await ui.click('打开会话');
  ui.click('申请副本');
  ui.click('取消');
  assert.equal(ui.calls.length,2);
  ui.click('申请副本');
  await ui.click('确认申请副本');
  assert.match(ui.box.textContent,/安全中心.*仅一次.*再点一次「确认申请副本」/s);
  ui.click('打开安全中心');
  assert.deepEqual(ui.security,['审批']);
  assert.equal(ui.calls.length,3);
  await ui.click('确认申请副本');
  for(const c of ui.calls.slice(2)){
    assert.equal(c.action,'engineering_apply_candidate');
    assert.deepEqual(c.data,{run_id:'r1',plan_id:'plan1'});
    assert.equal(c.stage,'');
  }
  assert.match(ui.box.textContent,/实际差异 · R1 已移动/);
  assert.match(ui.box.textContent,/检查缺口 · native_drc/);
  assert.ok(!ui.button('申请副本'));
});

test('ineligible, incomplete, stale, paused and unsettled plans cannot request copies',async()=>{
  for(const data of [planned({can_apply:false}),planned({can_apply:'true'}),planned({summary:{}}),
    planned({summary:{operations:0}}),planned({summary:{blockers:['locked']}}),
    planned({snapshot:'old'}),planned({id:''}),{...planned(),status:'paused'},
    {...planned(),pending:{execution_id:'in-flight'}}]){
    const ui=panel({runs:[data]},data);
    await ui.click('最近会话');
    await ui.click('打开会话');
    assert.ok(!ui.button('申请副本'));
  }
});

test('unsettled executions use resume only, even while paused, and show receipt feedback',async()=>{
  for(const status of ['paused','running']){
    const pending={execution_id:'e1',proposal_id:'a',cost:{compute:1}};
    const result=run({receipts:[{message:'已核对历史记录',summary:'副本已生成，待复验',
      feedback:{outcome:'unknown',missing:['native_drc'],passed:['readback']}}]});
    const ui=panel({runs:[run()]},{...planned(),status,pending},result);
    await ui.click('最近会话');
    await ui.click('打开会话');
    assert.match(ui.box.textContent,/仅核对已有记录，不会重写/);
    for(const name of ['申请副本','执行下一步','继续本轮','暂停本轮'])assert.ok(!ui.button(name));
    await ui.click('核对中断结果');
    assert.equal(ui.calls.length,3);
    assert.equal(ui.calls[2].action,'engineering_session');
    assert.deepEqual(ui.calls[2].data,{op:'resume',run_id:'r1'});
    assert.match(ui.box.textContent,/已核对历史记录摘要 · 副本已生成，待复验反馈 · .*unknown/);
    assert.match(ui.box.textContent,/缺失检查 · native_drc/);
    assert.ok(!ui.button('核对中断结果'));
  }
});

test('board plan stays reviewable after replanning, with a visible scoped diff before confirmation',async()=>{
  const stopped={...preview,plan:{...preview.plan,selected:null,stop:'no_candidates',ranked:[]},proposals:[]};
  const data={...planned({summary:{moved:['R1'],nets:['SIG'],operations:2,removals:0,
    blockers:[],before:'FAIL',after:'PASS',native_drc:'UNVERIFIED'}}),preview:stopped,status:'awaiting_approval'};
  const ui=panel({runs:[run()]},data);
  await ui.click('最近会话');
  await ui.click('打开会话');
  assert.match(ui.box.textContent,/移动位号 · R1 \/ 涉及网络 · SIG/);
  assert.match(ui.box.textContent,/几何检查 · FAIL → PASS \/ 原生 DRC · UNVERIFIED/);
  assert.match(ui.box.textContent,/停止原因 · 暂无候选/);
  assert.ok(ui.button('申请副本'));
  assert.ok(!ui.button('执行下一步'));
});

test('structured PCB changes use the existing diff renderer and truncated receipts retain their total',async()=>{
  const changes={schema:'reda.pcb.diff.v1',view:{after:{}},counts:{moved:1}};
  const data=run({status:'applied',truncated:true,receipt_count:5,
    receipts:[{changes,actual_cost:{compute:400},message:'副本已生成，待复验',native_drc:'UNVERIFIED'}]});
  const ui=panel({runs:[data]},data);
  const diffs=[];
  ui.context.boardInsight={diff:(parent,value)=>diffs.push(value)};
  await ui.click('最近会话');
  await ui.click('打开会话');
  assert.deepEqual(diffs,[changes]);
  assert.match(ui.box.textContent,/最近回执 · 共 5 条/);
  assert.match(ui.box.textContent,/本步支出 · 计算量 400/);
  assert.match(ui.box.textContent,/历史已截断/);
  assert.ok(!ui.button('申请副本'));
  assert.ok(!ui.button('执行下一步'));
});

test('PCB comparisons show both drill diameters and qualify incomplete evidence',()=>{
  const boardSource=['controls','engineering/boardview'].map(file=>
    readFileSync(new URL('../../ui/'+file+'.js',import.meta.url),'utf8')).join('\n');
  const el=(tag,text,parent)=>{
    const node=new Element(tag,text,parent);
    node.style={setProperty(){}};
    node.addEventListener=()=>{};
    node.getContext=()=>new Proxy({},{get:()=>()=>{}});
    Object.defineProperty(node,'childElementCount',{get:()=>node.children.length});
    return node;
  };
  const board=runInNewContext(boardSource+'\nboardInsight',{el,window:{},ResizeObserver:class{observe(){}}});
  const root=new Element('root','');
  const via=drill=>({net:'GND',center:[100,180],diameter:24,drill});
  const diff=board.diff(root,{identical:false,counts:{vias_added:1,vias_removed:1},limits:[],truncated:[],
    view:{after:{outline:[],vias:[],pads:[],traces:[]}},outline:{changed:false},
    components:{added:[],removed:[],moved:[],rotated:[],flipped:[],changed:[]},
    connections:{pins:[],nets_added:[],nets_removed:[]},
    copper:{vias_removed:[via(12)],vias_added:[via(4)],traces_added:[],traces_removed:[],net_length:[]}});
  for(const detail of diff.querySelectorAll('details')){
    detail.open=true;detail.ontoggle();
  }
  assert.match(diff.textContent,/原版.*孔径 12 mil.*新版.*孔径 4 mil/);
  const partial=board.diff(root,{counts:{vias_added:0},identical:true,limits:['非全层过孔']});
  assert.match(partial.textContent,/比较不完整.*非全层过孔/);
  assert.doesNotMatch(partial.textContent,/内容相同/);
});

test('a late preview cannot restore obsolete controls after editing, switching project or closing',async()=>{
  for(const invalidate of [u=>u.edit('{}'),u=>{u.context.selectedProject='Q';},u=>{u.box.open=false;u.box.ontoggle();}]){
    const late=Promise.withResolvers();
    const ui=panel(late.promise);
    ui.edit('{}');
    const pending=ui.click('只读预览');
    invalidate(ui);
    late.resolve(preview);
    await pending;
    assert.ok(!ui.button('保存并开始本轮'));
  }
});

test('double clicks and ambiguous copy failures do not resubmit an old plan',async()=>{
  const late=Promise.withResolvers();
  const ui=panel({runs:[run()]},planned(),late.promise,run());
  await ui.click('最近会话');
  await ui.click('打开会话');
  ui.click('申请副本');
  const old=ui.button('确认申请副本');
  const pending=old.onclick();
  await old.onclick();
  assert.equal(ui.calls.length,3);
  late.reject(new Error('工程快照变化，候选与旧审批已失效，请重新预览'));
  await pending;
  assert.match(ui.box.textContent,/重新预览/);
  assert.ok(!ui.button('打开安全中心'));
  assert.ok(!ui.button('确认申请副本'));
  await old.onclick();
  await ui.click('刷新会话');
  assert.equal(ui.calls.length,4);
  assert.deepEqual(ui.calls.at(-1).data,{op:'get',run_id:'r1'});
});

const design={text:'采样板，需要电池供电'};
const knowledge={status:'BLOCKED',authorized:false,production:'BLOCKED',scope:'需求与供电，不含实测',
  findings:[
    {id:'parts.alt',title:'无替代料记录',rules:[51,63],status:'unknown',level:'experience',reason:'未提交备选 BOM',
      next:'向供应商询价',subjects:['U1'],risk:'medium'},
    {id:'power.loop.0',title:'供电超出工作范围',rules:[29,38],status:'refuted',level:'hard',
      reason:'输入上限超过手册推荐值',next:'复核稳压器输入',subjects:['J1','U1'],risk:'high',
      source:'手册第 3 页',cost:1,bounds:{max:5},action:'inspect_part_fit'}],
  questions:['输入电压最高是多少？','是否有备选料？'],selected:'power.loop.0',
  graph:{impacted:['VIN','U1'],full:false},stats:{active:3,cache_hits:1},
  summary:{unknown:1,refuted:1,conflict:0,conditional:0,advice:0},proposal_request:{mode:'propose',...request}};

function expand(ui,label){
  const node=ui.box.querySelectorAll('summary').find(n=>n.textContent===label)?.parentElement;
  assert.ok(node,'missing disclosure '+label);
  node.open=true;
  node.ontoggle?.();
  return node;
}
function fillReview(ui,raw=JSON.stringify({design})){
  ui.select('决策类型','knowledge');
  const field=ui.field('预审请求 JSON');
  field.value=raw;
  field.oninput({});
}

test('工程预审：示例仅填草稿，预审突出选定风险并按需展示依赖、规则和边界',async()=>{
  const ui=panel({example:{design}},knowledge);
  assert.ok(ui.box.querySelectorAll('option').some(n=>n.value==='knowledge'&&n.textContent==='工程预审'));
  ui.select('决策类型','knowledge');
  await ui.click('载入示例');
  assert.deepEqual(ui.calls.map(c=>c.data),[{mode:'knowledge',example:true}]);
  assert.deepEqual(JSON.parse(ui.field('预审请求 JSON').value),{design});
  assert.match(ui.box.textContent,/合成示例，非本项目证据/);
  await ui.click('只读分析');
  assert.deepEqual(ui.calls[1].data,{mode:'knowledge',design});
  assert.ok(ui.calls.every(c=>c.action==='engineering_decide'&&c.project==='P'&&c.stage===''));
  for(const label of ['阻断 · 合成示例','未授权 · 禁止生产放行',knowledge.scope,'未决 1','反例 1','建议 0',
    '主要风险 · 供电超出工作范围','高风险','输入上限超过手册推荐值','下一步：复核稳压器输入',
    '优先反问','输入电压最高是多少？','已激活 3 · 缓存命中 1','不授权采购、投板或上电']){
    assert.ok(ui.box.textContent.includes(label),label);
  }
  assert.doesNotMatch(ui.box.textContent,/无替代料记录|是否有备选料|手册第 3 页|VIN/);
  assert.equal(ui.box.querySelectorAll('pre').length,0);
  assert.match(expand(ui,'其余问题（1）').textContent,/是否有备选料/);
  assert.match(expand(ui,'依赖与影响范围 · 增量').textContent,/VIN、U1/);
  const list=expand(ui,'风险明细（2）');
  for(const text of ['无替代料记录','规则 29、38','强制约束','涉及：J1、U1','手册第 3 页','成本级别 L1','核对器件适配']){
    assert.ok(list.textContent.includes(text),text);
  }
  assert.match(expand(ui,'条件与边界').textContent,/"max": 5/);
  assert.deepEqual(JSON.parse(expand(ui,'完整预审回执').querySelector('pre').textContent),knowledge);
  assert.equal(ui.calls.length,2);
});

test('许愿只带入原话并进行一次只读预审，提案需主动转入、再次预览',async()=>{
  const ui=panel(knowledge,preview);
  ui.select('决策类型','wish');
  const text='原话："带电池"\n</textarea><script>test()</script>';
  ui.field('需求原话').value=text;
  ui.field('指定完整料号').value='R1';
  ui.field('需求原话').oninput({});
  await ui.click('带入工程预审');
  assert.deepEqual(ui.calls.map(c=>c.data),[{mode:'knowledge',design:{text}}]);
  assert.equal(ui.field('决策类型').value,'knowledge');
  assert.equal(ui.field('预审请求 JSON').value,JSON.stringify(ui.calls[0].data,null,2));
  for(const label of ['执行下一步','最近会话','保存并开始本轮','申请副本'])assert.ok(!ui.button(label));
  await ui.click('带入决策中心');
  assert.equal(ui.calls.length,1);
  assert.equal(ui.field('决策类型').value,'propose');
  assert.deepEqual(JSON.parse(ui.field('决策请求 JSON').value),knowledge.proposal_request);
  assert.ok(!ui.button('保存并开始本轮'));
  assert.match(ui.box.textContent,/尚未保存或执行/);
  await ui.click('只读预览');
  assert.deepEqual(ui.calls.map(c=>c.action),['engineering_decide','engineering_decide']);
  assert.deepEqual(ui.calls[1].data,knowledge.proposal_request);
  assert.ok(ui.button('保存并开始本轮'));
  ui.select('决策类型','wish');
  assert.equal(ui.field('需求原话').value,text);
  assert.equal(ui.field('指定完整料号').value,'R1');
});

test('空许愿和错误模式不得发起调用；完整请求保留原始数值与重复键供宿主拒绝',async()=>{
  const ui=panel(new Error('重复键'));
  ui.select('决策类型','wish');
  ui.field('需求原话').value='  ';
  await ui.click('带入工程预审');
  assert.match(ui.box.textContent,/请先填写需求原话/);
  fillReview(ui,'{"mode":"propose"}');
  await ui.click('只读分析');
  assert.match(ui.box.textContent,/只接受 knowledge/);
  assert.equal(ui.calls.length,0);
  const raw='{"mode":"knowledge","design":{"max":9007199254740993,"max":0}}';
  fillReview(ui,raw);
  await ui.click('只读分析');
  assert.equal(ui.calls[0].artifact,raw);
  assert.match(ui.box.textContent,/重复键/);
});

test('无选中项、无提案或错误提案不得放行或启动，回执文字不作为标记解析',async()=>{
  const text='<img src=x onerror=alert(1)>';
  for(const proposal_request of [null,{mode:'project'},{op:'start'}]){
    const ui=panel({...knowledge,status:'UNVERIFIED',findings:[],questions:[text],scope:text,selected:null,
      graph:{full:true,impacted:[text]},summary:{unknown:0,refuted:0,conditional:0,conflict:0,advice:0},proposal_request});
    fillReview(ui);
    await ui.click('只读分析');
    assert.match(ui.box.textContent,/未核实.*禁止生产放行.*暂无发现，不代表已通过验证/s);
    assert.ok(expand(ui,'依赖与影响范围 · 全量').textContent.includes(text));
    assert.equal(ui.box.querySelector('img'),undefined);
    assert.ok(!ui.button('带入决策中心'));
    assert.ok(!ui.button('执行下一步'));
    assert.equal(ui.calls.length,1);
  }
});

test('与只读约定矛盾的预审回执不能显示通过或提供转入操作',async()=>{
  for(const fields of [{status:'PASS'},{authorized:true},{production:'RELEASED'},{mode:'propose'}]){
    const ui=panel({...knowledge,...fields});
    fillReview(ui);
    await ui.click('只读分析');
    assert.match(ui.box.textContent,/不符合只读约定，禁止放行/);
    assert.ok(!ui.button('带入决策中心'));
  }
});

test('过期的预审响应和已脱离的转入按钮不能覆盖新草稿',async()=>{
  const late=Promise.withResolvers(),ui=panel(knowledge,late.promise);
  fillReview(ui);
  await ui.click('只读分析');
  const old=ui.button('带入决策中心');
  const pending=ui.click('只读分析');
  const field=ui.field('预审请求 JSON');
  field.value='{}';
  field.oninput({});
  late.resolve(knowledge);
  await pending;
  old.onclick();
  assert.equal(ui.field('决策类型').value,'knowledge');
  assert.equal(ui.field('预审请求 JSON').value,'{}');
  assert.ok(!ui.button('带入决策中心'));
  assert.equal(ui.calls.length,2);
});

test('测板和快照由用户明确填写，不把合成参数混入测板预审',async()=>{
  const ui=panel({...knowledge,comparison:{scope:'仅比较',objectives:{cost:'CNY'},
    options:{B:{state:'pending',values:{cost:21}}}}});
  fillReview(ui);
  const name='填入测板并替换预审草稿';
  await ui.click(name);
  assert.match(ui.box.textContent,/请提供相对路径和快照/);
  ui.field('预审工程相对路径').value='engineering/x/test.eprj3';
  ui.field('预审工程快照').value='snapshot-A';
  await ui.click(name);
  assert.equal(ui.calls.length,0);
  await ui.click('只读分析');
  assert.deepEqual(ui.calls[0].data,{mode:'knowledge',board:{source:'engineering/x/test.eprj3',snapshot:'snapshot-A'}});
  assert.match(expand(ui,'同口径方案比较').textContent,/B · 待补证 · cost 21 CNY/);
});

function scheduled(offset=0,fields={}){
  return {...knowledge,scheduling:{goal:'blocker',policy:'adaptive',reason:'先复核供电',
    stats:{total:15,computed:10,hits:3,deferred:2},offset,
    previous_offset:offset?0:null,next_offset:offset?null:12,tasks:[
      {id:'power.loop.0',level:0,status:'computed',reason:'检查供电范围'},
      {id:'thermal',level:'L1',status:'hit',reason:'相同输入'},
      {id:'case',level:2,status:'deferred',reason:'budget_exhausted'}],...fields}};
}
function setBudget(ui,name,value){
  const field=ui.field(name);
  field.value=value;
  field.oninput({});
}

test('预审可分别指定四种目标和三种策略，空预算省略，保留零值和旧建议档位',async()=>{
  for(const [goal,policy] of [['blocker','adaptive'],['feasible','shadow'],['compare','full'],['acceptance','full']]){
    const ui=panel(scheduled(0,{goal,policy}),knowledge);
    fillReview(ui,JSON.stringify({max_cost:0,design}));
    ui.select('预审目标',goal);
    ui.select('调度策略',policy);
    await ui.click('只读分析');
    assert.deepEqual(ui.calls[0].data,{mode:'knowledge',max_cost:0,design,adaptive:{goal,policy}});
    if(policy==='shadow')assert.match(ui.box.textContent,/影子计划仅供对照，以全量结果为准/);
    setBudget(ui,'搜索步数','35');
    setBudget(ui,'外部调用次数','0');
    setBudget(ui,'费用','0.75');
    await ui.click('只读分析');
    assert.deepEqual(ui.calls[1].data.adaptive,{goal,policy,budget:{steps:35,external_calls:0,money:0.75}});
    assert.match(ui.box.textContent,/预算只限制本次分析，不授予/);
    assert.ok(!ui.button('下一页')&&!ui.button('恢复已有会话'));
    assert.ok(ui.calls.every(c=>c.action==='engineering_decide'));
  }
});

test('负预算、分数次数和非有限费用不能被当作未填预算',async()=>{
  const ui=panel(knowledge);
  fillReview(ui);
  for(const [name,value] of [['搜索步数','-1'],['外部调用次数','0.5'],['费用','1e400'],['搜索步数','9007199254740993']]){
    setBudget(ui,name,value);
    await ui.click('只读分析');
    assert.match(ui.box.textContent,/请填写非负/);
    assert.equal(ui.calls.length,0);
    setBudget(ui,name,'');
  }
  setBudget(ui,'费用','0');
  await ui.click('只读分析');
  assert.deepEqual(ui.calls[0].data.adaptive,{budget:{money:0}});
});

test('明细按需展开，页码来自回执，转交只用当前页，返回不启动会话',async()=>{
  const second={mode:'propose',decision:{snapshot:'page-two',claims:[]},goals:[]};
  const page2={...scheduled(12),proposal_request:second};
  const ui=panel(scheduled(0,{estimated_cost:{steps:20},actual_cost:{steps:10,external_calls:0}}),page2,page2,scheduled());
  fillReview(ui);
  ui.select('预审目标','blocker');
  ui.select('调度策略','adaptive');
  setBudget(ui,'外部调用次数','0');
  await ui.click('只读分析');
  assert.match(ui.box.textContent,/查阻断 · 按需调度.*先复核供电.*任务总数 15.*已计算 10.*已复用 3.*已延期 2/s);
  assert.doesNotMatch(ui.box.textContent,/相同输入/);
  const details=expand(ui,'查看执行明细');
  assert.match(details.textContent,/预估成本 · 搜索步数 20.*实际成本 · 搜索步数 10 · 外部调用次数 0/);
  assert.match(details.textContent,/L0 · 已计算.*检查供电范围.*待核实 · 复核稳压器输入.*L1 · 已复用.*相同输入.*已延期.*预算耗尽/s);
  assert.ok(!ui.button('上一页'));
  const stale=ui.button('带入决策中心');
  await ui.click('下一页');
  stale.onclick();
  assert.ok(!ui.button('下一页'));
  assert.match(ui.box.textContent,/第 13 项开始/);
  await ui.click('带入决策中心');
  assert.deepEqual(JSON.parse(ui.field('决策请求 JSON').value),second);
  assert.ok(!ui.button('保存并开始本轮'));
  await ui.click('返回预审本页');
  assert.equal(ui.field('外部调用次数').value,'0');
  await ui.click('上一页');
  const adaptive={goal:'blocker',policy:'adaptive',budget:{external_calls:0}};
  assert.deepEqual(ui.calls.map(c=>c.data.adaptive),[adaptive,{...adaptive,offset:12},{...adaptive,offset:12},{...adaptive,offset:0}]);
  assert.ok(ui.calls.every(c=>c.action==='engineering_decide'&&c.data.mode==='knowledge'));
});

test('手填 adaptive 可翻页，覆盖单项保留原始大整数、嵌套对象和重复键',async()=>{
  const ui=panel(scheduled(12),scheduled(),new Error('重复键'));
  const raw='{"mode":"knowledge","design":{"text":"},\\\"adaptive\\\":[","extra":[{"n":9007199254740993}]},'+
    '"adaptive":{"goal":"compare","budget":{"money":0.50,"steps":9},"offset":12}}';
  fillReview(ui,raw);
  await ui.click('只读分析');
  assert.equal(ui.calls[0].artifact,raw);
  await ui.click('上一页');
  assert.deepEqual(ui.calls[1].data.adaptive,{goal:'compare',budget:{money:0.5,steps:9},offset:0});
  assert.match(ui.calls[1].artifact,/9007199254740993/);
  fillReview(ui,raw.replace('"steps":9','"steps":9,"steps":10'));
  setBudget(ui,'搜索步数','0');
  await ui.click('只读分析');
  assert.match(ui.calls[2].artifact,/"money":0\.50,"steps":0,"steps":10/);
  assert.match(ui.box.textContent,/重复键/);
});

test('预审恢复入口只列出会话，暂停的会话需手动继续，快照变化后无审批按钮',async()=>{
  const ui=panel(scheduled(),{runs:[run({status:'paused'})]},run({status:'paused'}),planned({snapshot:'old'}));
  fillReview(ui);
  await ui.click('只读分析');
  await ui.click('恢复已有会话');
  assert.equal(ui.calls.length,2);
  await ui.click('打开会话');
  assert.ok(!ui.button('执行下一步')&&!ui.button('申请副本'));
  await ui.click('继续本轮');
  assert.ok(!ui.button('申请副本'));
  assert.deepEqual(ui.calls.slice(1).map(c=>c.data),[{op:'recent'},{op:'get',run_id:'r1'},{op:'resume',run_id:'r1'}]);
});

test('调整预算使旧分页、提案和迟到的回执失效，重新核对回到首页',async()=>{
  const late=Promise.withResolvers(),ui=panel(scheduled(),late.promise,scheduled());
  fillReview(ui);
  await ui.click('只读分析');
  const next=ui.button('下一页'),transfer=ui.button('带入决策中心');
  const pending=next.onclick();
  setBudget(ui,'搜索步数','1');
  await next.onclick();
  transfer.onclick();
  late.resolve(scheduled(12));
  await pending;
  assert.ok(!ui.button('带入决策中心')&&!ui.button('上一页'));
  await ui.click('只读分析');
  assert.equal(ui.calls.length,3);
  assert.deepEqual(ui.calls[2].data.adaptive,{budget:{steps:1}});
});

test('收到调度信息后重复默认预审不添加参数，往返决策中心始终保留最新页',async()=>{
  const ui=panel(scheduled(),scheduled(),scheduled(12),scheduled(12),scheduled(),scheduled());
  const raw='{"mode":"knowledge", "design":{ "text":"原始请求" }}';
  fillReview(ui,raw);
  await ui.click('只读分析');
  await ui.click('只读分析');
  assert.equal(ui.calls[1].artifact,raw);
  await ui.click('下一页');
  await ui.click('带入决策中心');
  await ui.click('返回预审本页');
  assert.deepEqual(ui.calls[3].data.adaptive,{offset:12});
  await ui.click('上一页');
  await ui.click('带入决策中心');
  await ui.click('返回预审本页');
  assert.equal(ui.calls[5].artifact,raw);
});

test('缺少提案仍能分页，非法偏移不生成按钮，旧快照的确认不能在新预审重用',async()=>{
  const ui=panel({runs:[run()]},planned(),{...scheduled(0,{previous_offset:-1}),proposal_request:null},
    {...scheduled(12,{next_offset:'24'}),proposal_request:null});
  await ui.click('最近会话');
  await ui.click('打开会话');
  ui.click('申请副本');
  const approval=ui.button('确认申请副本');
  fillReview(ui,JSON.stringify({snapshot:'s2',design}));
  await ui.click('只读分析');
  await approval.onclick();
  assert.ok(!ui.button('带入决策中心')&&!ui.button('上一页'));
  await ui.click('下一页');
  assert.ok(!ui.button('下一页')&&!ui.button('带入决策中心'));
  assert.equal(ui.calls.length,4);
  assert.ok(ui.calls.slice(2).every(c=>c.action==='engineering_decide'&&c.data.snapshot==='s2'));
});

test('限定领域可选且随翻页保留，完整验收清除并禁用限定，手填冲突不发出',async()=>{
  const ui=panel(scheduled(0,{focus:'power'}),scheduled(12),scheduled(0,{goal:'acceptance'}));
  fillReview(ui);
  assert.deepEqual(ui.field('限定领域').children.map(n=>n.value),['','design','power','production','experience']);
  ui.select('预审目标','blocker');
  ui.select('限定领域','power');
  await ui.click('只读分析');
  assert.match(ui.box.textContent,/查阻断 · 按需调度 · 供电/);
  await ui.click('下一页');
  assert.deepEqual(ui.calls[1].data.adaptive,{goal:'blocker',focus:'power',offset:12});
  ui.select('预审目标','acceptance');
  assert.equal(ui.field('限定领域').value,'');
  assert.equal(ui.field('限定领域').disabled,true);
  await ui.click('只读分析');
  assert.deepEqual(ui.calls[2].data.adaptive,{goal:'acceptance'});
  ui.select('预审目标','');
  assert.equal(ui.field('限定领域').disabled,false);
  fillReview(ui,JSON.stringify({design,adaptive:{goal:'acceptance',focus:'design'}}));
  await ui.click('只读分析');
  assert.equal(ui.calls.length,3);
  assert.match(ui.box.textContent,/完整验收不能限定领域/);
});

test('本页明细遵从 page_ids 顺序和空页，缺少清单时先过滤延期与条件项再分页',async()=>{
  const [part,power]=knowledge.findings;
  const explicit=scheduled(0,{page_ids:[power.id,part.id]});
  const fallback={...scheduled(12),findings:[{...part,id:'later',deferred:true},
    {...power,id:'if',status:'conditional'},...Array.from({length:12},(_,i)=>({...part,id:'part.'+i})),power]};
  const ui=panel(explicit,fallback,scheduled(0,{page_ids:[],eligible:0}));
  fillReview(ui);
  await ui.click('只读分析');
  assert.match(expand(ui,'本页风险明细（2）').textContent,/供电超出工作范围.*无替代料记录/s);
  await ui.click('下一页');
  const page=expand(ui,'本页风险明细（1）');
  assert.match(page.textContent,/供电超出工作范围/);
  assert.doesNotMatch(page.textContent,/无替代料记录/);
  assert.match(expand(ui,'全部风险明细（15）').textContent,/无替代料记录/);
  await ui.click('上一页');
  assert.match(ui.box.textContent,/本页无可处理项/);
  assert.ok(!ui.button('带入决策中心'));
});

test('影子计划与实际分开显示，失效的页码可回首页，不触发会话',async()=>{
  const result=scheduled(0,{policy:'shadow',eligible:16,limits:{steps:0},shadow_missed:['power.loop.0'],
    tasks:[{id:'domain.power',status:'computed',planned:'deferred',level:1,reason:'全量复核'}]});
  const ui=panel(result,new Error('当前页已失效，请从第一页重新预审'),result);
  fillReview(ui);
  ui.select('调度策略','shadow');
  setBudget(ui,'搜索步数','0');
  await ui.click('只读分析');
  assert.match(ui.box.textContent,/影子计划可能遗漏 · power.loop.0.*可处理项共 16 项/s);
  assert.match(expand(ui,'查看执行明细').textContent,/本次预算 · 搜索步数 0.*已计算.*影子计划 · 已延期/s);
  await ui.click('下一页');
  assert.ok(!ui.button('带入决策中心'));
  await ui.click('从首页重新预审');
  assert.deepEqual(ui.calls[2].data.adaptive,{policy:'shadow',budget:{steps:0},offset:0});
  assert.ok(ui.calls.every(c=>c.action==='engineering_decide'));
});
