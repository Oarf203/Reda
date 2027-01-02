// Windows, Node 22+. Drive only the WebView2 instance created for this test.
import {spawn, execFileSync} from 'node:child_process';
import {mkdtempSync, mkdirSync, writeFileSync, readFileSync, readdirSync, rmSync, existsSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {createServer} from 'node:http';
import {dirname, join, resolve} from 'node:path';
import {setTimeout as pause} from 'node:timers/promises';
import assert from 'node:assert/strict';

const root = mkdtempSync(join(tmpdir(),'reda-ui-'));
// Only the freshly allocated test root is ever removed. Cover errors before app startup as well.
const cleanup = () => rmSync(root,{recursive:true,force:true});
async function finishCleanup(){
  // WebView2 child processes can hold a profile handle after the shell exits.
  // On Windows an rmSync EPERM may return immediately despite maxRetries.
  for(let attempt=0;;attempt++){
    try{cleanup();return;}
    catch(error){
      if(attempt>=50||!['EPERM','EBUSY','ENOTEMPTY'].includes(error.code))throw error;
      await pause(200);
    }
  }
}
process.once('exit',cleanup);
const scratch = join(root,'tmp');
mkdirSync(scratch);
const profile = join(root,'webview');
const manifest = join(root,'fixture.eprj3');
mkdirSync(join(root,'pcb'));
writeFileSync(manifest,JSON.stringify({format:'folder'}));
const pcb = join(root,'pcb','sample.epcb2');
const encode = rows => rows.map(([type,id,body])=>`${JSON.stringify({type,id})}||${JSON.stringify(body)}|`).join('\n');
const ref = ['ATTR','attr',{key:'Designator',parentId:'u',value:'U2'}];
const original = encode([['DOCHEAD','',{docType:'PCB',uuid:'pcb1'}],['META','',{board:'board1'}],
  ['COMPONENT','u',{x:12,y:20,angle:0,layerId:1,attrs:{'Unique ID':'i2'}}],ref,
  ['PAD_NET',JSON.stringify(['PAD_NET','u','3','pad']),{padNet:'VCC'}],
  ['PAD_NET',JSON.stringify(['PAD_NET','u','4','pad4']),{padNet:'GND'}]]);
mkdirSync(join(root,'sch'));
writeFileSync(join(root,'sch','main.ecfg'),encode([['DOCHEAD','',{docType:'SCH',uuid:'main'}],['META','',{board:'board1'}]]));
const sheet = join(root,'sch','timer.esch2');
const page = encode([['DOCHEAD','',{docType:'DEVICE',uuid:'d1'}],
  ['META','',{attributes:{'Supplier Part':'C7707','Manufacturer Part':'TLC555QDRG4','Supplier Footprint':'SOIC-8'}}],
  ['DOCHEAD','',{docType:'SCH_PAGE',uuid:'p1'}],['META','',{schematic:'main',title:'定时电路'}],
  ['COMPONENT','u',{x:0,y:0}],ref,['ATTR','id',{key:'Unique ID',parentId:'u',value:'i2'}],
  ['ATTR','dev',{key:'Device',parentId:'u',value:'d1'}],['WIRE','w',{}],
  ['LINE','l',{lineGroup:'w',startX:0,startY:0,endX:30,endY:0}],
  ['ATTR','net',{key:'NET',value:'VCC',parentId:'w',x:10,y:0}]]);
writeFileSync(sheet,page);
writeFileSync(pcb,original);
const library = join(root,'reference-fixtures');
for (let i=1;i<=4;i++) {
  const folder = join(library,`timer-${i}`);
  mkdirSync(folder,{recursive:true});
  writeFileSync(join(folder,'reference.json'),JSON.stringify({
    title:`RedaRank ${i}`,license:'MIT',input_v:[5,5],
    safety:{status:'pass',source:'test',result:'fixture only',date:'2026-01-01'}
  }));
  writeFileSync(join(folder,'timer.enet.json'),JSON.stringify({components:{u:{
    props:{Designator:'U1','Manufacturer Part':'TLC555QDRG4'},pinInfoMap:{1:{net:'GND'},8:{net:'VCC'}}
  }}}));
  writeFileSync(join(folder,'timer.topology.json'),JSON.stringify({source:'test',rails_v:{VCC:[5,5]}}));
}
const probes = [];
let recoveredRequests=0;
let ahRequests=0;
let centerRequests=0;
let changeWhileAnswering = false;
let holdReply;
const gateway = createServer(async (req,res)=>{
  let body='';
  for await (const chunk of req) body+=chunk;
  probes.push({url:req.url,body:JSON.parse(body),localKey:req.headers['x-api-key']==='fixture-direct-only'});
  if(probes.at(-1).body.messages?.some(m=>typeof m.content==='string'&&m.content.includes('整理独立审批样本'))){
    centerRequests++;
    const first=centerRequests%2===1;
    res.writeHead(200,{'Content-Type':'application/json'});
    res.end(JSON.stringify({stop_reason:first?'tool_use':'end_turn',content:first?
      [{type:'tool_use',id:'approval1',name:'publish_record',input:{key:'TEST01',value:'每秒采样十次',evidence:'临时项目'}}]:
      [{type:'text',text:'独立草稿已整理，等待核对。'}],usage:{input_tokens:12,output_tokens:4}}));
    return;
  }
  if(probes.at(-1).body.messages?.some(m=>typeof m.content==='string'&&m.content.includes('核对采集选项'))){
    ahRequests++;
    if(ahRequests===3)await pause(950);
    const reply=[
      {type:'tool_use',id:'q1',name:'ask_user_question',input:{questions:[
        {question:'每路每秒采样 100 次，上位机是否需要收到每次更新？',impact:'影响带宽',
         options:[{label:'按需读取',description:'只读最新值'},{label:'逐帧接收',description:'保留所有更新'}],
         recommended:'按需读取',reason:'只需查看当前读数'}]}},
      {type:'tool_use',id:'p1',name:'publish_record',input:{key:'DAQ4',value:'按需读取最新值',evidence:'对话答复'}},
      {type:'text',text:'采集要求已整理，等待人工核对。'}
    ][ahRequests-1];
    res.writeHead(200,{'Content-Type':'application/json'});
    res.end(JSON.stringify({stop_reason:reply?.type==='tool_use'?'tool_use':'end_turn',
      content:[reply],usage:{input_tokens:12,output_tokens:4}}));
    return;
  }
  if(probes.at(-1).body.messages?.some(m=>typeof m.content==='string' && m.content.includes('断点核对 U2.3'))){
    recoveredRequests++;
    if(recoveredRequests===2){res.writeHead(400);res.end('{}');return;}
    const first=recoveredRequests===1;
    res.writeHead(200,{'Content-Type':'application/json'});
    res.end(JSON.stringify({stop_reason:first?'tool_use':'end_turn',content:first?
      [{type:'text',text:'先核对引脚'},{type:'tool_use',id:'resume1',name:'board_query',input:{query:'U2.3'}}]:
      [{type:'text',text:'断点核对完成，复用原查询。'}],usage:{input_tokens:12,output_tokens:4}}));
    return;
  }
  res.writeHead(200,{'Content-Type':'application/json'});
  const request = probes.at(-1).body;
  const probe = request.tools?.some(t=>t.name==='reda_probe');
  const content = request.messages.at(-1).content;
  if(typeof content==='string' && content.includes('请用框图表示采样路径')){
    const diagram={type:'architecture',title:'采样路径',nodes:[{id:'ntc',label:'探头'},{id:'adc',label:'采集'}],
      edges:[{from:'ntc',to:'adc',label:'输入'}]};
    const text=['工作台离线示例','| 模块 | 状态 |','| --- | --- |','| 采集 | 待核对 |',
      '```archify',JSON.stringify(diagram),'```'].join('\n');
    res.end(JSON.stringify({stop_reason:'end_turn',content:[{type:'text',text}],usage:{input_tokens:12,output_tokens:4}}));
    return;
  }
  if(holdReply && Array.isArray(content) && content[0]?.type==='tool_result') {
    const release=holdReply;
    holdReply=null;
    await release.promise;
  }
  if (request.messages.some(m=>typeof m.content==='string' && m.content.includes('分页核对布局'))) {
    const prior=Array.isArray(content)?JSON.parse(content[0].content):null;
    const cursor=prior?.next?.excerpt;
    const done=prior && !cursor;
    res.end(JSON.stringify({stop_reason:done?'end_turn':'tool_use',content:done?
      [{type:'text',text:'已读到布局文件末尾，末项为 R68。'}]:
      [{type:'tool_use',name:'read_input',id:`page${prior?.end_byte||0}`,input:{file:'placement.json',cursor}}],
      usage:{input_tokens:12,output_tokens:4}}));
    return;
  }
  if (request.messages.some(m=>typeof m.content==='string' && m.content.includes('并发核对布局'))) {
    const done=Array.isArray(content);
    res.end(JSON.stringify({stop_reason:done?'end_turn':'tool_use',content:done?
      [{type:'text',text:'布局输入和 PCB 记录均已读取。'}]:[
        {type:'tool_use',name:'board_query',id:'pin',input:{query:'U2.3'}},
        {type:'tool_use',name:'read_input',id:'layout',input:{file:'placement.json'}}],
      usage:{input_tokens:12,output_tokens:4}}));
    return;
  }
  if (request.messages.some(m=>typeof m.content==='string' && m.content.includes('校正查询参数'))) {
    const prior=Array.isArray(content)?content[0].tool_use_id:null;
    const done=prior==='corrected';
    res.end(JSON.stringify({stop_reason:done?'end_turn':'tool_use',content:done?
      [{type:'text',text:'已修正引脚参数，U2.3 接 VCC。'}]:
      [{type:'tool_use',name:'board_query',id:prior?'corrected':'invalid',input:{query:prior?'U2.3':3}}],
      usage:{input_tokens:12,output_tokens:4}}));
    return;
  }
  const finished = Array.isArray(content) && content[0]?.type==='tool_result';
  if(finished && changeWhileAnswering) {
    writeFileSync(join(env.REDA_PROJECTS,'临时验证','engineering','fixture','sch','timer.esch2'),page);
  }
  const calls = probe ? [{type:'tool_use',id:'test1',name:'reda_probe',input:{}}] :
    ['U2.3','U2.8'].map((query,i)=>({type:'tool_use',id:`pin${i}`,name:'board_query',input:{query}}));
  res.end(JSON.stringify({stop_reason:finished?'end_turn':'tool_use',
    content:finished?[{type:'text',text:'U2.3 接 VCC，U2.8 未找到焊盘记录。'}]:calls,
    usage:{input_tokens:12,output_tokens:4}}));
});
await new Promise(resolve=>gateway.listen(0,'127.0.0.1',resolve));
const base=`http://127.0.0.1:${gateway.address().port}/v1`;
// A synthetic loopback MCP endpoint. Never contact an installed EDA extension.
let liveTab='fixture-tab';
const mcpCalls=[];
const mcp = createServer(async(req,res)=>{
  if(req.url!=='/mcp'||req.headers.authorization!=='Bearer workbench-test-only'){
    res.writeHead(403); res.end(); return;
  }
  let raw='';
  for await(const chunk of req)raw+=chunk;
  const msg=JSON.parse(raw);
  if(msg.method==='notifications/initialized'){res.writeHead(202);res.end();return;}
  let result;
  if(msg.method==='initialize'){
    result={protocolVersion:'2025-06-18',serverInfo:{name:'easyeda-gateway',version:'1.0.0'},capabilities:{tools:{}}};
  }else{
    const {name,arguments:args}=msg.params;
    mcpCalls.push([name,args.action]);
    const data={
      eda_context:{runtime:'desktop',eda:{version:'4.1.128',capabilities:{systemApi:true,saveFile:true}}},
      eda_project:{ok:true,action:'get_status',warnings:[],project:{uuid:'fixture'},
        documents:[{uuid:'pcb1',tabId:liveTab,type:'pcb',active:true}]},
      eda_pcb:{ok:true,action:'get_snapshot',warnings:[],activeDocument:{uuid:'pcb1'},
        components:[{primitiveId:'u',designator:'U2',x:12,y:20,rotation:0}],componentTotal:1,
        outlineCount:0,outlines:[],outlineIds:[],counts:{vias:0,tracks:0,pours:0,fills:0}}
    }[name];
    result={content:[{type:'text',text:JSON.stringify(data)}]};
  }
  res.setHeader('Content-Type','application/json');
  res.end(JSON.stringify({jsonrpc:'2.0',id:msg.id,result}));
});
if(process.env.REDA_WORKBENCH_SMOKE!=='1'){
  await new Promise((resolve,reject)=>{mcp.once('error',reject);mcp.listen(49809,'127.0.0.1',resolve);});
}
const env = {...process.env,REDA_E2_FIXTURE:'fixture-test-only',NO_PROXY:'127.0.0.1',
  REDA_GATEWAY_TOKEN:'workbench-test-only',TEMP:scratch,TMP:scratch,TMPDIR:scratch,
  REDA_PROJECTS:join(root,'projects'),REDA_CONFIG_HOME:join(root,'settings'),REDA_REFERENCE_ROOTS:library,
  // Keep component downloads and their Windows BITS locks out of the disposable test profile.
  WEBVIEW2_USER_DATA_FOLDER:profile,
  WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS:'--remote-debugging-port=0 --disable-background-networking --disable-component-update'};
const exe = resolve(process.argv[2] || 'shell/target/release/reda-shell.exe');
// Fixture commands run outside the launcher. Leave the app's own Python selection intact.
const fixturePython = env.REDA_PYTHON || 'python';
// Match Explorer launch, where the repository is not the working directory.
const app = spawn(exe,[],{env,cwd:dirname(exe),windowsHide:true});
let startupError;
app.once('error',error=>{startupError=error;});
let socket, id = 0;
async function wait(label, test) {
  const until = Date.now()+15000;
  while (Date.now()<until) {
    if (startupError) throw startupError;
    if (app.exitCode!==null) throw Error(`Exited ${app.exitCode} before ${label}`);
    const result = await test();
    if (result) return result;
    await pause(120);
  }
  throw Error(`Timed out: ${label}`);
}
const pending = new Map();
function send(method,params={}) {
  return new Promise((ok,fail)=>{
    pending.set(++id,{ok,fail});
    socket.send(JSON.stringify({id,method,params}));
  });
}
async function run(expression) {
  const result = await send('Runtime.evaluate',{expression,returnByValue:true});
  if (result.exceptionDetails) throw Error(result.exceptionDetails.exception.description);
  return result.result.value;
}
async function expect(text) {
  await wait(text,()=>run(`document.body?.innerText.includes(${JSON.stringify(text)})`));
  console.log('PASS',text);
}
const click = selector => run(`document.querySelector(${JSON.stringify(selector)}).click()`);

async function checkRecycleBin(){
  // Verify the shell is using the isolated workspace BEFORE creating or removing anything.
  await click('#trash');
  await expect('回收站为空');
  assert.equal(await run("document.querySelector('.recycle-panel code').textContent"),env.REDA_PROJECTS);
  assert.equal(await run("document.querySelector('#empty-trash').disabled"),true);
  await click('#manager-close');
  const path=join(env.REDA_PROJECTS,'回收站临时样本');
  await run(`invoke('create','回收站临时样本').then(()=>invoke('archive_item','回收站临时样本'))
    .then(()=>window.binReady=true).catch(error);void 0`);
  await wait('回收站临时样本',()=>run('window.binReady'));
  await click('#trash');
  await wait('项目路径',()=>run("!!document.querySelector('.recycle-info code')"));
  assert.equal(await run("document.querySelector('.recycle-info code').textContent"),path);
  assert.equal(await run('selectedProject'),'');
  await click('#empty-trash');
  await expect('此操作不可恢复');
  assert.equal(await run('document.activeElement.id'),'cancel-empty');
  await click('#cancel-empty');
  assert.ok(existsSync(join(path,'.pipeline','archived.json')));
  await click('.recycle-actions button');
  await wait('恢复原项目',()=>run("selectedProject==='回收站临时样本' && !!document.querySelector('.lead-row')"));
  assert.ok(!existsSync(join(path,'.pipeline','archived.json')));
  await run("document.querySelector('.lead-row').dispatchEvent(new MouseEvent('contextmenu',{cancelable:true}))");
  await click('#manager-body .danger');
  await wait('重新移入回收站',()=>run("!selectedProject && !document.querySelector('#manager').open"));
  await click('#trash');
  await wait('清空按钮可用',()=>run("!!document.querySelector('#empty-trash:enabled')"));
  await click('#empty-trash');
  await click('#confirm-empty');
  await expect('已永久删除 1 项');
  assert.ok(!existsSync(path));
  assert.equal(await run("document.querySelector('#empty-trash').disabled"),true);
  await click('#manager-close');
  console.log('PASS: recycle paths, cancel, restore, confirmed removal with no active project');
}

// Thirteen unconnected inputs produce two pages through the real knowledge bridge.
async function checkScheduledPreflight(panel, action, shown) {
  await action('工程预审');
  const requires=Array.from({length:13},(_,i)=>'SIG'+String(i+1).padStart(2,'0'));
  const fields={
    '预审请求 JSON':JSON.stringify({design:{blocks:[{id:'U1',requires}]},experience:{blocks:{power:['U1']}}}),
    '预审目标':'blocker','调度策略':'adaptive','限定领域':'design','搜索步数':'2','外部调用次数':'0'
  };
  await run(`(() => {
    const box=${panel};
    for(const [label,value] of Object.entries(${JSON.stringify(fields)})){
      const field=box.querySelector('[aria-label="'+label+'"]');
      if(!field || field.disabled)throw Error('预审控件不可用：'+label);
      field.value=value;
      field.dispatchEvent(new Event(field.tagName==='SELECT'?'change':'input',{bubbles:true}));
    }
  })()`);

  const readPage=async (button,offset)=>{
    await action(button);
    await shown('完整预审回执');
    const summary=await run(`${panel}.querySelector('.knowledge-schedule').textContent`);
    assert.match(summary,/查阻断 · 按需调度/);
    assert.ok(summary.includes('本页从第 '+(offset+1)+' 项开始'),summary);
    await run(`[...${panel}.querySelectorAll('.knowledge-review > details > summary')]
      .find(s=>s.textContent==='完整预审回执').click()`);
    const receipt=JSON.parse(await wait('展开预审回执',()=>run(
      `${panel}.querySelector('.knowledge-review > details[open] > pre')?.textContent`)));
    assert.equal(receipt.mode,'knowledge');
    assert.equal(receipt.authorized,false);
    assert.equal(receipt.production,'BLOCKED');
    const s=receipt.scheduling;
    assert.equal(s.goal,'blocker');
    assert.equal(s.policy,'adaptive');
    assert.equal(s.limits.steps,2);
    assert.equal(s.limits.external_calls,0);
    assert.equal(s.actual_cost.external_calls,0);
    assert.equal(s.actual_cost.steps,1);
    assert.deepEqual(s.pending,['domain.experience']);
    assert.equal(s.offset,offset);
    assert.equal(s.eligible,requires.length);
    assert.deepEqual(s.page_ids,receipt.findings.slice(offset,offset+12).map(f=>f.id));
    return s;
  };

  const first=await readPage('只读分析',0);
  const second=await readPage('下一页',12);
  assert.ok(first.plan_id && first.plan_id===second.plan_id);
  assert.equal(first.page_ids.length,12);
  assert.equal(second.page_ids.length,1);
  assert.equal(new Set([...first.page_ids,...second.page_ids]).size,requires.length);
  await action('带入决策中心');
  await shown('已带入提案草稿');
  const draft=JSON.parse(await run(`${panel}.querySelector('[aria-label="决策请求 JSON"]').value`));
  assert.equal(draft.mode,'propose');
  assert.deepEqual(draft.decision.claims.map(c=>c.condition.topic),second.page_ids);
  const restored=await readPage('返回预审本页',12);
  assert.equal(restored.plan_id,second.plan_id);
  assert.deepEqual(restored.page_ids,second.page_ids);
  assert.deepEqual(await run(`${JSON.stringify(Object.keys(fields))}.map(label=>
    ${panel}.querySelector('[aria-label="'+label+'"]').value)`),Object.values(fields));
  assert.deepEqual((await readPage('上一页',0)).page_ids,first.page_ids);
  console.log('PASS: Y scheduled preflight, focused steps, paged draft and return');
}

async function checkTurnHistory(draft) {
  const panel='.turn-panel[open]';
  const shows=text=>wait(text,()=>run(`document.querySelector('${panel}')?.innerText.includes(${JSON.stringify(text)})`));
  const button=label=>run(`Array.from(document.querySelectorAll('${panel} button')).find(b=>b.innerText===${JSON.stringify(label)}).click()`);
  const original=readFileSync(draft);
  const before=probes.length;
  await run(`(()=>{
    const box=document.querySelector('.chat-composer textarea');
    box.value='返回时保留此草稿';box.dispatchEvent(new Event('input'));
    const trigger=document.querySelector('.chat-messages .turn-delivery[data-kind=draft] button');
    trigger.focus({preventScroll:true});trigger.click();
  })()`);
  await shows('文件与记录同版 · 未签认');
  await button('查看草稿');
  await wait('草稿原文',()=>run("document.querySelector('.turn-panel .turn-file')?.textContent.includes('按需读取最新值')"));
  await click(panel+' button.turn-link');
  await shows('当时操作暂停');
  await click(panel+' button.turn-link');
  await shows('核对采集选项');
  await click(panel+' .turn-head button');
  await shows('当时操作暂停');
  await click(panel+' .turn-head button');
  await shows('文件与记录同版 · 未签认');
  await button('查看草稿');
  await wait('返回原草稿',()=>run("!!document.querySelector('.turn-panel .turn-file')"));
  try {
    writeFileSync(draft,Buffer.concat([original,Buffer.from('\n')]));
    await button('重新核对');
    await shows('文件或检查资料已变化');
    assert.equal(await run("!!document.querySelector('.turn-panel .turn-file,.turn-panel .turn-parts button')"),false);
  } finally {
    writeFileSync(draft,original);
  }
  await button('重新核对');
  await shows('文件与记录同版 · 未签认');
  await button('关闭');
  assert.equal(await run("document.querySelector('.chat-composer textarea').value"),'返回时保留此草稿');
  assert.ok(await run("document.activeElement===document.querySelector('.chat-messages .turn-delivery button')"));
  await run(`Array.from(document.querySelectorAll('.chat-toolbar button')).find(b=>b.innerText==='搜索对话').click()`);
  await run(`(()=>{const form=document.querySelector('#manager-body form');
    form.querySelector('input').value='核对采集选项';form.requestSubmit();})()`);
  await wait('原始问题搜索结果',()=>run("!!document.querySelector('#manager-body .turn-origin')"));
  await click('#manager-body .turn-origin');
  await shows('核对采集选项');
  for(const type of ['keyDown','keyUp'])await send('Input.dispatchKeyEvent',{
    type,key:'Escape',code:'Escape',windowsVirtualKeyCode:27,nativeVirtualKeyCode:27});
  await wait('退出侧栏返回搜索',()=>run("!document.querySelector('.turn-panel')"));
  assert.ok(await run("document.querySelector('#manager').open && document.activeElement===document.querySelector('#manager-body .turn-origin')"));
  assert.equal(await run("document.querySelector('#manager-body form input').value"),'核对采集选项');
  await click('#manager-close');
  assert.equal(probes.length,before);
  assert.deepEqual(readFileSync(draft),original);
  console.log('PASS: AK original question, answer, single approval, draft versions and nested Escape');
}

async function checkHardwareStudy(){
  const before=probes.length;
  await click('#tabs [data-page=learning]');
  assert.equal(await run("document.querySelector('#learning .study-card h3').innerText"),'LED 限流');
  await run(`(() => {
    const input=document.querySelector('.chat-composer textarea');
    input.value='暂存工序问题';input.oninput();
    const open=document.querySelector('#learning .study-primary');
    open.focus();open.click();
  })()`);
  const reader='#learning-dialog';
  assert.ok(await run(`document.querySelector('#learning-dialog[open] .study-figure svg')?.getAttribute('aria-label')`));
  assert.equal(await run(`(() => {
    const supply=document.querySelector('#learning-dialog input[type=range]');
    supply.value='5';supply.dispatchEvent(new Event('input'));
    return document.querySelector('#learning-dialog .study-metrics b').textContent;
  })()`),'9.091');
  await click(reader+' .study-lab-top button');
  assert.equal(await run("document.querySelector('#learning-dialog .study-metrics b').textContent"),'3.939');
  await click(reader+' .study-bar button[aria-pressed=false]');
  await click(reader+' .study-answer');
  assert.ok(await run("!!document.querySelector('#learning-dialog .study-feedback[data-result=miss]')"));
  await click(reader+' .study-quiz-next .study-primary');
  await click(reader+' .study-answer:nth-child(2)');
  await click(reader+' .study-quiz-next .study-primary');
  await click(reader+' .study-answer');
  assert.equal(await run("document.querySelector('#learning-dialog progress').value"),1);
  for(const type of ['keyDown','keyUp'])await send('Input.dispatchKeyEvent',{
    type,key:'Escape',code:'Escape',windowsVirtualKeyCode:27,nativeVirtualKeyCode:27});
  await wait('关闭硬件学堂',()=>run("!document.querySelector('#learning-dialog')"));
  assert.ok(await run("document.activeElement===document.querySelector('#learning .study-primary')"));
  assert.equal(await run("document.querySelector('.chat-composer textarea').value"),'暂存工序问题');
  await run("(()=>{const field=document.querySelector('.chat-composer textarea');field.value='';field.oninput();})()");
  await click('#tabs [data-page=files]');
  assert.equal(probes.length,before);
  console.log('PASS AL lesson, live calculation, retry, completion, Esc, draft and no model calls');
}

async function exerciseWorkbench(){
  const port = await wait('WebView2',()=>{
    for (const folder of [join(profile,'EBWebView'),profile]) {
      try { return Number(readFileSync(join(folder,'DevToolsActivePort'),'utf8').split('\n')[0]); }
      catch (e) { if(e.code!=='ENOENT')throw e; }
    }
  });
  const target = await wait('Reda',async()=>{
    const pages = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
    return pages.find(p=>p.type==='page' && p.url.includes('tauri.localhost'));
  });
  socket = new WebSocket(target.webSocketDebuggerUrl);
  socket.onmessage = event => {
    const {id,result,error} = JSON.parse(event.data);
    if (!pending.has(id)) return;
    if (error) pending.get(id).fail(Error(error.message)); else pending.get(id).ok(result);
    pending.delete(id);
  };
  await new Promise((resolve,reject)=>{socket.onopen=resolve;socket.onerror=reject;});
  // Initial render emits reda-selection and would invalidate a fixture dialog opened too early.
  await wait('工作台加载完成',()=>run(`document.readyState==='complete' && typeof workbench!=='undefined' && !!workbench.interval`));
  await expect('设计工具');
  await wait('产品版本',()=>run("!!document.querySelector('#app-version[title]')"));
  const shownVersion=await run("document.querySelector('#app-version').textContent");
  assert.equal(await run("(()=>{const v=document.querySelector('#app-version span');return v.clientWidth>0&&v.clientWidth>=v.scrollWidth})()"),
    true,'产品版本不能被本地构建标识挤掉');
  if(/reda-shell\.exe$/i.test(exe)){
    assert.match(shownVersion,/^开发版 v\d+\.\d+\.\d+/);
  }else{
    const product=execFileSync('powershell.exe',['-NoProfile','-Command',
      '(Get-Item -LiteralPath $env:REDA_TEST_EXE).VersionInfo.ProductVersion'],
      {encoding:'utf8',env:{...process.env,REDA_TEST_EXE:exe},windowsHide:true}).trim();
    assert.equal(shownVersion,'v'+product);
    if(product.includes('+'))assert.equal(await run("document.querySelector('#app-version b').textContent"),'+'+product.split('+')[1]);
  }
  const shownPath=await run("document.querySelector('#app-version').title.split('\\n')[1]");
  assert.equal(resolve(shownPath).toLowerCase(),exe.toLowerCase());
  console.log('PASS: build label and executable',shownVersion);
  if(process.env.REDA_WORKBENCH_SMOKE==='1')return;
  await click('.study-welcome .study-primary');
  assert.equal(await run("document.querySelector('#learning-dialog').dataset.topic"),'led');
  await click('#learning-dialog .study-close');
  assert.equal(await run("document.activeElement===document.querySelector('.study-welcome .study-primary')"),true);
  assert.equal(await run("selectedProject"),'');
  console.log('PASS AL opens without a project or a model');
  await checkRecycleBin();
  await click('#open-gateway');
  await run("document.querySelector('#gw-port').value='49809'");
  await click('#gw-consent');
  await click('#gw-connect');
  await wait('Gateway 授权',()=>run("!document.querySelector('#gw-tools').hidden"));
  await click('#gw-read');
  await wait('Gateway 观察',()=>run("document.querySelector('#gw-items').textContent.includes('U2')"));
  assert.equal(await run("document.querySelector('#gateway').textContent.includes('workbench-test-only')"),false);
  liveTab='other-tab';
  await click('#gw-read');
  await wait('Gateway 切页失效',()=>run("document.querySelector('#gw-tools').hidden && !document.querySelector('#gw-items').textContent"));
  assert.deepEqual(mcpCalls.filter(([tool])=>!['eda_project','eda_context'].includes(tool)),[['eda_pcb','get_snapshot']]);
  await click('#gw-close');
  console.log('PASS Gateway MCP · 只读连接、布局快照、切页作废');
  await run(`document.querySelector('#create input').value='临时验证';document.querySelector('#create').requestSubmit()`);
  await expect('架构选型');
  await wait('临时项目已选中',()=>run(`document.querySelector('.lead-row[aria-current=true]') && !!document.querySelector('.chat-composer') && typeof document.querySelector('#workbench-tools').onclick==='function'`));
  assert.equal(await run(`!!document.querySelector('.stage-head meter') && document.querySelector('.chat-toolbar .agent-toggle')?.textContent`),'代理');
  assert.ok(await run(`invoke('stage_list',selectedProject)===invoke('stage_list',selectedProject)`));
  await run(`window.aeRefresh='';window.aeComposer=document.querySelector('.chat-composer');refreshDeliverables(selectedProject,{}).then(()=>window.aeRefresh='ok',e=>window.aeRefresh=String(e));void 0`);
  await wait('交付文件增量刷新',()=>run(`window.aeRefresh`));
  assert.equal(await run('window.aeRefresh'),'ok');
  assert.ok(await run(`window.aeComposer===document.querySelector('.chat-composer')`));
  assert.equal(await run("folders.get(selectedProject).data.assistance"),'guided');
  await run("[...document.querySelectorAll('.stage-head button')].find(b=>b.textContent==='协作与授权').click()");
  await wait('协作偏好',()=>run("document.querySelector('#project-assistance')?.value==='guided'"));
  await run("(()=>{const s=document.querySelector('#project-assistance');s.value='autonomous';s.dispatchEvent(new Event('change'));[...document.querySelectorAll('#manager-body button')].find(b=>b.textContent==='保存协作方式').click();})()");
  await wait('自主拟案单独保存',()=>run("document.querySelector('#manager-body')?.innerText.includes('下一次新任务使用自主拟案')"));
  assert.ok(await run("document.querySelector('#assistance-open')?.title.startsWith('自主拟案')"));
  assert.ok(await run("document.querySelector('#manager-body').innerText.includes('项目级授权 · 0')"));
  await click('#manager-close');
  console.log('PASS AM assistance choice without a new grant');
  const journal=join(env.REDA_PROJECTS,'临时验证','.pipeline','ledger.jsonl');
  writeFileSync(journal,Array.from({length:51},(_,i)=>JSON.stringify({stage:'P0',kind:'selection',owner:'fixture',reason:'记录-'+i})).join('\n'));
  await run(`[...document.querySelectorAll('.stage-head button')].find(b=>b.textContent==='决策台账').click()`);
  await wait('最近 50 条决策',()=>run(`document.querySelectorAll('#manager-body article').length===50`));
  assert.ok(await run(`document.querySelector('#manager-body article').textContent.endsWith('记录-50')`));
  await click('#manager-body button');
  await wait('最后一页',()=>run(`document.querySelectorAll('#manager-body article').length===51 && document.querySelector('#manager-body button').hidden`));
  await click('#manager-close');
  writeFileSync(journal,'');
  await click('button[data-stage="P4"]');
  await wait('绘图预检',()=>run(`document.querySelector('.stage-head .stage-reason')?.textContent.includes('design.json')`));
  await click('.stage-head .stage-meta details summary');
  assert.ok(await run("!!document.querySelector('.stage-meta details[open] code')?.innerText"));
  await click('.stage-head .stage-meta details summary');
  assert.ok(await run(`[...document.querySelectorAll('.stage-head button')].find(b=>b.textContent==='原生绘图').disabled`));
  await checkHardwareStudy();
  await click('.lead-row');
  await wait('主代理恢复',()=>run(`!!document.querySelector('.stage-head meter') && !!document.querySelector('.chat-toolbar .agent-toggle')`));
  console.log('PASS AE decision pagination and drawing blockers');
  // Use the same chat toolbar, IPC stdin channel and project as the user.
  const diagramButton = text => run(`[...document.querySelectorAll('.chat-toolbar button')].find(b=>b.textContent===${JSON.stringify(text)}).click()`);
  await diagramButton('图解');
  await diagramButton('载入本项目工序');
  assert.equal(await run(`JSON.parse(document.querySelector('.archify-editor textarea').value).nodes.length`),13);
  await diagramButton('预览');
  await wait('工序图预览',async()=>{
    const error=await run(`document.querySelector('.archify [role=alert]')?.textContent`);
    if(error)throw Error(error);
    return run(`document.querySelector('.archify-picture img')?.naturalWidth>0`);
  });
  await diagramButton('放大查看');
  assert.ok(await run(`document.querySelector('.archify-view').open`));
  await click('.archify-view button');
  await diagramButton('导出');
  const svgPath = await wait('导出工序图',()=>run(`document.querySelector('.archify [role=status]').textContent.match(/diagrams\\/workflow-[a-f0-9]+\\.svg/)?.[0]`));
  assert.match(readFileSync(join(env.REDA_PROJECTS,'临时验证',svgPath),'utf8'),/需求确认/);
  await click('.archify-editor button');
  console.log('PASS: Archify local stage snapshot, SVG preview, zoom and export');
  // Decision previews use the real stdin bridge, but no provider, EDA or board writes.
  await run("document.querySelector('#tasks .decisions').open=true");
  const decisions = "document.querySelector('#tasks .decisions')";
  const shown = text => wait(text,()=>run(decisions+".textContent.includes("+JSON.stringify(text)+")"));
  await shown('查看工序');
  const previewDecision = async key=>{
    await run("(()=>{const box="+decisions+",s=box.querySelector('select');s.value="+JSON.stringify(key)+";s.onchange();box.querySelector('button').click()})()");
    await shown('合成示例，非本项目证据');
    await run("[..."+decisions+".querySelectorAll('button')].find(b=>['只读分析','只读预览','更新问题'].includes(b.textContent)).click()");
    await shown(key==='knowledge'?'完整预审回执':'完整结果与版本');
  };
  await previewDecision('wish');
  await shown('拔线后也要亮');
  await run("(()=>{const box="+decisions+",i=box.querySelector('article input');i.value='只接线';i.oninput();box.querySelectorAll('.record-tools')[1].querySelector('button').click()})()");
  await shown('答复草稿');
  assert.equal(await run(decisions+".textContent.includes('拔线后也要亮')"),false);
  await previewDecision('parts');
  await shown('CNY 11.00');
  await previewDecision('copper');
  await shown('信号跨参考面');
  await previewDecision('strategy');
  await shown('预览回到基线');
  await run("[..."+decisions+".querySelectorAll('button')].find(b=>b.textContent==='预览回到基线').click()");
  await shown('保留原板，未生成写入操作');
  await previewDecision('study');
  await shown('精算 49 / 49');
  await previewDecision('assembly');
  await shown('真实模型 0 / 2');
  await previewDecision('decision');
  await shown('未决负担');
  await previewDecision('knowledge');
  await shown('主要风险');
  await shown('禁止生产放行');
  await shown('优先反问');
  await run("[..."+decisions+".querySelectorAll('button')].find(b=>b.textContent==='带入决策中心').click()");
  await shown('已带入提案草稿');
  await run("[..."+decisions+".querySelectorAll('button')].find(b=>b.textContent==='只读预览').click()");
  await shown('主要矛盾');
  console.log('PASS: X preflight, evidence boundaries and V/W draft preview');
  await previewDecision('propose');
  const vwAction = async text => {
    await shown(text);
    await run("[..."+decisions+".querySelectorAll('button')].find(b=>b.textContent==="+JSON.stringify(text)+").click()");
  };
  await vwAction('保存并开始本轮');
  await vwAction('暂停本轮');
  await vwAction('继续本轮');
  await vwAction('执行下一步');
  await shown('最近回执');
  await shown('硬反例 1');
  console.log('PASS: V/W proposal, pause, resume and actual grid refutation');
  const showProjectDecisions=async ()=>{
    await run(`(()=>{const s=${decisions}.querySelector('[aria-label="决策类型"]');s.value='project';s.dispatchEvent(new Event('change'))})()`);
    await shown('查看工序');
  };
  await showProjectDecisions();
  await checkScheduledPreflight(decisions,vwAction,shown);
  await showProjectDecisions();
  await run(decisions+".open=false");
  console.log('PASS: decision cards, draft answers, order totals and copper evidence');
  const skillsMenu = async()=>{
    await click('.chat-toolbar .toolbar-menu > button');
    await click('.chat-toolbar [role=menuitem]');
    await expect('效率与损耗预算');
  };
  await skillsMenu();
  const powerRow = `[...document.querySelectorAll('#manager article')].find(row=>row.textContent.includes('hw-power'))`;
  await run(`${powerRow}.querySelector('button').click()`);
  await expect('6.54545 W');
  await run(`(()=>{const f=document.querySelector('.skill-preview select');f.value='scripts/loss.calc';f.onchange()})()`);
  await expect('watts / eta - watts');
  await run(`${powerRow}.querySelector('input').click()`);
  await click('#manager footer .primary');
  await wait('已启用技能',()=>run(`!document.querySelector('#manager').open`));
  await skillsMenu();
  assert.equal(await run(`${powerRow}.querySelector('input').checked`),true);
  await click('#manager details summary');
  await expect('当前代理暂无技能调用记录');
  await run(`${powerRow}.querySelector('input').click()`);
  await click('#manager footer .primary');
  await wait('已停用技能',()=>run(`!document.querySelector('#manager').open`));
  await click('#workbench-tools');
  await wait('工程窗口已打开',()=>run(`!!document.querySelector('#manager[open] .operations')`));
  assert.deepEqual(await run(`Array.from(document.querySelectorAll('.operations nav .op-group'),g=>g.getAttribute('aria-label'))`),['设计','仿真','记录','诊断']);
  assert.equal(await run(`document.querySelector('[data-id=workflow]').getAttribute('aria-pressed')`),'true');
  await click('[data-id=timeline]');
  await expect('暂无执行记录');
  await click('[data-id=sim_status]');
  await expect('新建仿真请求');
  const simulationSample = await run(`document.querySelector('.operations section textarea').placeholder`);
  assert.equal(JSON.parse(simulationSample).analysis.kind,'op');
  await click('[data-id=sim_models]');
  await expect('模型库为空');
  await click('[data-id=workflow]');
  await run(`document.querySelector('[aria-label=一句话硬件需求]').value='Type-C，闪烁，输入5V，成本10元，板尺寸30x20mm';document.querySelector('.workflow-form').requestSubmit()`);
  await expect('任务与依赖');
  await click('.operations section > button');
  await wait('需求转入检索',()=>run(`!!document.querySelector('[aria-label=需求或型号]').value`));
  await click('[data-id=timeline]');
  await expect('工具 需求与验收规划 完成');
  await click('[data-id=workflow]');
  await run(`(()=>{const s=document.querySelector('[aria-label=流程步骤]');s.value='inverter';s.onchange();document.querySelector('.workflow-form').requestSubmit();})()`);
  await expect('合成示例 · 48 W 全桥逆变器');
  await expect('6.545 W');
  await run(`(()=>{const s=document.querySelector('[aria-label=波形工况]');s.selectedIndex=5;s.onchange()})()`);
  assert.ok(await run(`(()=>{const c=document.querySelector('.operations section canvas');return c.getContext('2d').getImageData(0,0,c.width,c.height).data.some((x,i)=>i%4===1&&x>180)})()`));
  await click('[data-id=project_index]');
  await expect('没有 PCB 文件');
  await run(`document.querySelector('[aria-label=工程清单路径]').value=${JSON.stringify(manifest)}`);
  await click('.query:last-of-type button');
  await expect('已导入');
  await run(`document.querySelector('[aria-label=工程查询]').value='U2.3'`);
  await click('.query button');
  await expect('VCC');
  await expect('(12, 20) mil');
  await expect('实例匹配');
  await expect('定时电路 · 页面结构通过 · 同名标签 VCC');
  await run(`document.querySelector('[aria-label=工程查询]').value='C7707';document.querySelector('[aria-label=查询板文件]').selectedIndex=1`);
  await click('.query button');
  await expect('TLC555QDRG4 · C7707 · SOIC-8');
  assert.equal(await run(`document.querySelector('[aria-label=查询板文件]').value`),'engineering/fixture/pcb/sample.epcb2');
  if (process.argv[5]) writeFileSync(process.argv[5],Buffer.from((await send('Page.captureScreenshot')).data,'base64'));
  await run(`openProjectView()`);
  await wait('PCB 视图',()=>run(`!!document.querySelector('#dv-list button:not(:disabled)')`));
  const dockSize=()=>run(`(() => {
    const [tree,chat,view]=['#tree','main','#browser'].map(s=>document.querySelector(s).getBoundingClientRect());
    const field=document.querySelector('.chat-composer textarea');
    return {right:tree.right<=chat.left && chat.right<=view.left, width:view.width,screen:[innerWidth,innerHeight],
      edges:[tree.right,chat.left,chat.right,view.left],
      interactive:!document.querySelector(':modal') && field.offsetHeight>0,
      scroll:document.body.scrollWidth>window.innerWidth};
  })()`);
  const split=await dockSize();
  console.log('Desktop split',split);
  assert.ok(split.right && split.interactive && !split.scroll,JSON.stringify(split));
  const grip=await run(`(() => {
    const r=document.querySelector('#dv-divider').getBoundingClientRect();
    return {x:r.left+r.width/2,y:r.top+r.height/2};
  })()`);
  await send('Input.dispatchMouseEvent',{type:'mousePressed',...grip,button:'left',buttons:1,clickCount:1});
  await send('Input.dispatchMouseEvent',{type:'mouseMoved',...grip,x:grip.x+28,button:'left',buttons:1});
  await send('Input.dispatchMouseEvent',{type:'mouseReleased',...grip,x:grip.x+28,button:'left',buttons:0,clickCount:1});
  assert.ok((await dockSize()).width<split.width-20);
  await run(`document.querySelector('#dv-divider').dispatchEvent(new MouseEvent('dblclick'))`);
  await run(`document.querySelector('#dv-divider').dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowLeft'}))`);
  assert.ok((await dockSize()).width>split.width+15);
  await run(`document.querySelector('#dv-divider').dispatchEvent(new MouseEvent('dblclick'))`);
  assert.equal((await dockSize()).width,split.width);
  await run(`const input=document.querySelector('#dv-query');input.value='VCC';input.dispatchEvent(new Event('input'))`);
  await click('#dv-list button');
  await expect('定位原理图');
  assert.equal(await run(`(() => {
    const list=document.querySelector('#dv-list').getBoundingClientRect();
    const button=document.querySelector('#dv-list button').getBoundingClientRect();
    return list.height>=button.height+15 && button.bottom<=list.bottom+1;
  })()`),true);
  assert.equal(await run(`document.querySelector('#dv-details h3').innerText`),'U2');
  assert.ok(await run(`(() => {
    const box=document.querySelector('#dv-details').getBoundingClientRect();
    const button=document.querySelector('#dv-details .dv-study').getBoundingClientRect();
    const tabs=document.querySelector('.dv-switch').getBoundingClientRect();
    const query=document.querySelector('#dv-query').getBoundingClientRect();
    return button.width>0 && button.top>=box.top && button.bottom<=box.bottom+1 &&
      button.right<=box.right+1 && (tabs.right<=query.left || tabs.bottom<=query.top+1);
  })()`),'器件学习入口应可见，搜索框应避开器件和过程切换');
  const analysis=action=>run(`(() => {const more=document.querySelector('#dv-more');more.value=${JSON.stringify(action)};more.dispatchEvent(new Event('change'));})()`);
  await analysis('bom');
  await wait('BOM',()=>run(`document.querySelector('.bom-line button')?.textContent==='U2'`));
  assert.equal(await run(`(() => {
    const sheet=document.querySelector('#manager'),chat=document.querySelector('main').getBoundingClientRect(),box=sheet.getBoundingClientRect();
    return sheet.classList.contains('sheet') && !document.querySelector(':modal') && Math.abs(box.left-chat.left)<2 && box.width>300;
  })()`),true,'BOM 应在对话栏上以非模态面板打开');
  await click('.bom-ibom');
  await wait('交互式装配图',()=>run(`document.querySelectorAll('.ibom tr[data-key]').length>0 && !!document.querySelector('.ibom .board-view canvas')`));
  await run(`document.querySelector('.ibom .refs button:not([disabled])').click()`);
  await wait('装配图联动',()=>run(`!!document.querySelector('.ibom tr.active') && document.querySelector('.ibom-status').textContent.includes('mil')`));
  await click('#manager-close');
  await analysis('pcb');
  await wait('PCB 缺失几何保护',()=>run(`document.querySelector('.pcb-result')?.textContent.includes('受阻')`));
  await click('.pcb-dfm');
  await wait('DFM 预检',()=>run(`/DFM 预检 · \\d+ 项不满足/.test(document.querySelector('.dfm')?.innerText||'') && document.querySelector('.dfm small a')?.href.includes('jlcpcb.com')`));
  if (process.env.REDA_INSIGHT_PREVIEW) writeFileSync(process.env.REDA_INSIGHT_PREVIEW,Buffer.from((await send('Page.captureScreenshot')).data,'base64'));
  await click('#manager-close');
  await analysis('pcb');
  await wait('PCB 缺失几何保护',()=>run(`document.querySelector('.pcb-result')?.textContent.includes('受阻')`));
  assert.equal(await run(`!!document.querySelector('.pcb-lab canvas')&&!document.querySelector('.pcb-lab .primary')`),true);
  await run(`(()=>{const t=document.querySelector('.pcb-lab textarea');t.value='{"width":8}';t.dispatchEvent(new Event('input',{bubbles:true}));})()`);
  await expect('约束已变化');
  await click('.pcb-bar button');
  await wait('PCB 重算',()=>run(`!!document.querySelector('.pcb-result')`));
  await click('#manager-close');
  await analysis('topology');
  await wait('GND 和 VCC 网络',()=>run(`(() => {
    const rows=[...document.querySelectorAll('.inspector details summary')].map(n=>n.innerText);
    return ['VCC','GND'].every(name=>rows.some(text=>text.startsWith(name+' · 1 引脚')));
  })()`));
  await click('#manager-close');
  assert.equal(await run(`(() => {
    const c=document.querySelector('#dv-surface');
    const data=c.getContext('2d').getImageData(0,0,c.width,c.height).data;
    return c.width>200 && c.height>100 && data.some((v,i)=>i%4===0 && v>220);
  })()`),true);
  await click('#dv-in');
  await expect('125%');
  await click('#dv-expand');
  assert.ok((await dockSize()).width>split.width);
  await click('#dv-details .dv-study');
  assert.equal(await run("document.querySelector('#learning-dialog').dataset.topic"),'pinout');
  assert.ok(await run("document.querySelector('.study-part').textContent.includes('U2') && document.querySelector('.study-part').textContent.includes('sample.epcb2')"));
  assert.equal(await run("document.querySelector('#learning-dialog progress').value"),1);
  assert.ok(await run("document.querySelector('.study-board b')?.innerText.includes('U2.3')"));
  const choosePin=label=>run(`[...document.querySelectorAll('.study-board button')].find(b=>b.textContent===${JSON.stringify(label)}).click()`);
  await choosePin('GND');
  assert.ok(await run("document.querySelector('.study-board [role=status]').innerText.includes('U2.4')"));
  await choosePin('VCC');
  assert.ok(await run("document.querySelector('.study-board [role=status]').innerText.includes('U2.3 → VCC')"));
  await choosePin('回图核对');
  assert.ok(await run("!document.querySelector('#learning-dialog') && document.activeElement.matches('.dv-pin') && document.activeElement.firstElementChild.textContent==='U2.3'"));
  assert.ok(await run("document.querySelector('#dv-query').value==='VCC' && !localStorage.getItem('reda.learning.v1').includes('U2')"));
  assert.ok((await dockSize()).width>split.width);
  assert.equal(await run("document.querySelector('#dv-scale').value"),'125%');
  console.log('PASS AL U2 source, pin drill, focused return, lesson progress and maximized drawing preserved');
  await run(`document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}))`);
  assert.equal((await dockSize()).width,split.width);
  await click('#tabs [data-page=files]');
  assert.equal(await run(`document.querySelector('#drawing').hidden && !!document.querySelector('#listing').offsetWidth`),true);
  await click('#tabs [data-page=activity]');
  await wait('动态页',()=>run(`!document.querySelector('#activity').hidden && document.querySelector('#tasks details.auto')?.open && document.querySelector('#records summary')?.textContent==='运行记录'`));
  await run(`document.querySelector('#tasks .engineering-progress').open=true`);
  await wait('工程状态与证据复核',()=>run(`document.querySelector('#tasks .engineering-progress')?.innerText.includes('生产审查')`));
  await run(`document.querySelector('#tasks .engineering-progress').open=false`);
  await click('.activity-filter [data-filter=records]');
  assert.equal(await run(`document.querySelector('#tasks').hidden && !document.querySelector('#records').hidden`),true);
  await click('.activity-filter [data-filter=all]');
  await click('#tabs [data-page=files]');
  await click('#open-drawing');
  assert.equal(await run(`document.querySelector('#dv-scale').value`),'125%');
  assert.equal(await run(`document.querySelector('#dv-details h3').innerText`),'U2');
  await click('.dv-cite');
  assert.ok(await run(`document.querySelector('.citation').textContent.includes('U2')`));
  await run(`document.querySelector('#create input').value='另一个项目';document.querySelector('#create').requestSubmit()`);
  await wait('项目切换',()=>run(`selectedProject==='另一个项目' && !!document.querySelector('.chat-panel') && !document.querySelector('#drawing').open`));
  assert.equal(await run(`addFolder('另一个项目');document.querySelectorAll('#tree > details').length`),2);
  const second=join(env.REDA_PROJECTS,'另一个项目');
  await run(`invoke('import_board','另一个项目','project',${JSON.stringify(manifest)}).then(()=>window.secondReady=true).catch(error);void 0`);
  await wait('导入参考板',()=>run('window.secondReady'));
  writeFileSync(join(second,'engineering','fixture','pcb','sample.epcb2'),original.replace('"x":12','"x":35'));
  assert.equal(await run(`document.querySelector('.citation').textContent`),'');
  await run(`workbench.go('临时验证')`);
  await wait('还原图页',()=>run(`document.querySelector('#dv-details h3')?.innerText==='U2' && document.querySelector('#dv-scale').value==='125%'`));
  assert.ok(await run(`document.querySelector('.citation').textContent.includes('U2')`));
  await click('.citation button');
  await analysis('compare');
  await wait('参考工程选择',()=>run(`!!document.querySelector('.inspector select')`));
  await click('.assembly > summary');
  await expect('当前项目暂无模块');
  await run(`document.querySelectorAll('.assembly [aria-label=模块名称关键词]').forEach(i=>i.value='fixture')`);
  await run(`[...document.querySelectorAll('.assembly button')].find(b=>b.textContent==='比较组合方案').click()`);
  await expect('M1 未找到模块');
  await expect('M2 未找到模块');
  await click('.assembly > details > summary');
  const pickCanvas='.assembly .board-pair canvas';
  const bounds=await run(`(()=>{const canvas=document.querySelector('${pickCanvas}');canvas.scrollIntoView({block:'center'});
    const {x,y,width,height}=canvas.getBoundingClientRect();return {x:x+width/2,y:y+height/2};})()`);
  for(const [type,offset,buttons] of [['mousePressed',-25,1],['mouseMoved',25,1],['mouseReleased',25,0]]){
    await send('Input.dispatchMouseEvent',{type,x:bounds.x+offset,y:bounds.y+offset,buttons,button:'left',clickCount:1});
  }
  await wait('框选 U2',()=>run(`document.querySelector('.assembly .board-pair input').value==='U2'`));
  assert.deepEqual(await run(`Array.from(document.querySelectorAll('.assembly [aria-label=端口网络] option'),n=>n.value).sort()`),['GND','VCC']);
  await click('.assembly > summary');
  await run(`(()=>{const s=document.querySelector('.inspector select');s.value='另一个项目';s.dispatchEvent(new Event('change'));})()`);
  await wait('跨项目位置差异',()=>run(`document.querySelector('.inspector')?.innerText.includes('器件 · U2 · 内容不同')`));
  await run(`document.querySelectorAll('.board-pair [aria-label^=模块位号]').forEach(i=>{i.value='U2';i.dispatchEvent(new Event('input',{bubbles:true}));})`);
  await click('.board-pair ~ button');
  await expect('BLOCKED');
  await run(`[...document.querySelectorAll('.inspector section button')].find(b=>b.textContent==='保存复用计划').click()`);
  await expect('reuse/');
  assert.equal(existsSync(join(second,'reuse')),false);
  await click('#manager-close');
  await run(`workbench.go('另一个项目');openProjectView();workbench.go('临时验证')`);
  await wait('快速切换后还原本项目',()=>run(`selectedProject==='临时验证' && document.querySelector('#dv-details h3')?.innerText==='U2' && document.querySelector('#dv-details').innerText.includes('X 12')`));
  await send('Page.reload',{ignoreCache:true});
  await wait('重载项目与缩放',()=>run(`document.querySelector('#dv-details h3')?.innerText==='U2' && document.querySelector('#dv-scale').value==='125%' && document.querySelectorAll('#tree > details').length===2`));
  await click('#all-projects');
  await wait('项目中心',()=>run(`document.querySelectorAll('.hub section').length===2`));
  await click('#manager-close');
  await click('#all-jobs');
  await wait('任务中心',()=>run(`document.querySelector('.hub')?.innerText.includes('暂无后台派工')`));
  await click('#manager-close');
  await run(`document.dispatchEvent(new KeyboardEvent('keydown',{key:'k',ctrlKey:true}))`);
  await wait('命令面板',()=>run(`document.querySelector('#palette')?.open && document.activeElement===document.querySelector('#palette input')`));
  await run(`(()=>{const i=document.querySelector('#palette input');i.value='全部 任务';i.dispatchEvent(new Event('input'));i.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter'}));})()`);
  await wait('命令面板执行',()=>run(`!document.querySelector('#palette').open && document.querySelector('.hub')?.innerText.includes('暂无后台派工')`));
  await click('#manager-close');
  console.log('PASS: multi-project switch, model scope, citations, restored selection and zoom, BOM and topology');
  await click('#dv-fit');
  await click('.dv-peer');
  await expect('定位 PCB');
  await wait('图页就绪',()=>run(`!!document.querySelector('.dv-peer:not(:disabled)')`));
  await click('.dv-peer');
  await expect('定位原理图');
  await click('#dv-log');
  await wait('工程过程',()=>run(`!!document.querySelector('#dv-history article')`));
  await click('#dv-close');
  await wait('退出工程视图',()=>run(`!document.querySelector('#drawing').open`));
  await click('#workbench-tools');
  await click('[data-id=project_index]');
  await wait('重新打开工程索引',()=>run(`!!document.querySelector('[aria-label=工程查询]') && !document.querySelector('.query button').disabled`));
  console.log('PASS: indexed drawing pixels, search, zoom, bidirectional document selection and events');
  const imported = join(env.REDA_PROJECTS,'临时验证','engineering','fixture','sch','timer.esch2');
  writeFileSync(imported,page.replace('"i2"','"other"'));
  await run(`document.querySelector('[aria-label=工程查询]').value='U2'`);
  await click('.query button');
  await expect('属性冲突：实例');
  assert.equal(readFileSync(sheet,'utf8'),page);
  console.log('PASS: scoped index, library lookup, conflict after sheet edit, source unchanged');
  await click('[data-id=reference_search]');
  await run(`(()=>{const source=document.querySelector('[aria-label=参考来源]');
    source.value='auto';source.onchange();
    document.querySelector('[aria-label=需求或型号]').value='LOCALPRIVATE4321';
    document.querySelector('[aria-label=单独填写公开型号或关键词]').value='TST321';
    document.querySelector('.reference-form').requestSubmit();})()`);
  await expect('本地未匹配，允许用以下公开词联网检索吗？');
  await expect('GitHub → Crossref · TST321');
  assert.doesNotMatch(await run("document.querySelector('.operations section').innerText"),/LOCALPRIVATE4321/);
  if(process.env.REDA_AH8_SEARCH)writeFileSync(process.env.REDA_AH8_SEARCH,Buffer.from((await send('Page.captureScreenshot')).data,'base64'));
  await run(`(()=>{const term=document.querySelector('[aria-label=单独填写公开型号或关键词]');
    term.value='TST322';term.dispatchEvent(new Event('input',{bubbles:true}));})()`);
  await expect('检索条件已修改，请重新搜索');
  assert.equal(await run("document.querySelector('.operations section .reference-row button').disabled"),true);
  await click('.operations section .reference-row button:last-child');
  await expect('已拒绝，未发送检索请求。');
  await run(`(()=>{const s=document.querySelector('[aria-label=参考来源]');s.value='github';s.onchange();
    document.querySelector('[aria-label="GitHub 公开关键词"]').value='AP TEST';
    document.querySelector('.reference-form').requestSubmit();})()`);
  await expect('允许用以下公开词检索 GitHub 吗？');
  await expect('GitHub · AP TEST');
  assert.doesNotMatch(await run("document.querySelector('.operations section').innerText"),/LOCALPRIVATE4321/);
  await click('.operations section .reference-row button:last-child');
  await expect('已拒绝，未发送检索请求。');
  await run(`(()=>{const source=document.querySelector('[aria-label=参考来源]');source.value='offline';source.onchange();})()`);
  console.log('PASS: explicit public word and provider order, no outgoing request before consent');
  await run(`document.querySelector('[aria-label=需求或型号]').value='fixture';document.querySelector('.reference-form').requestSubmit()`);
  await expect('仅供研究');
  await click('.reference-item button:last-child');
  await expect('来源与分析证据');
  await click('.operations section > .reference-row button');
  await expect('评分依据与待核实项');
  await expect('暂停直接复用 · 许可仅限研究');
  await expect('可进入复用复核的候选仅 0 项');
  await run(`const reason=document.querySelector('[aria-label=拟选理由]'); reason.value='拓扑核对';reason.dispatchEvent(new Event('input'))`);
  await click('.reference-item button:last-child');
  await expect('已生成调研报告');
  await run(`document.querySelector('[aria-label=需求或型号]').value='RedaRank';document.querySelector('.reference-form').requestSubmit()`);
  await expect('RedaRank · 4 个候选');
  for (let i=0;i<4;i++) {
    await run(`document.querySelectorAll('.reference-item')[${i}].querySelector('button:last-child').click()`);
    await wait(`analyze ${i+1}`,()=>run(`document.querySelectorAll('.operations section > details').length===${i+1}`));
  }
  await click('.operations section > .reference-row button');
  await expect('复用候选前三 · 待复核');
  assert.deepEqual(await run(`Array.from(document.querySelectorAll('.reference-item'),n=>n.innerText.includes('复用候选前三'))`),[true,true,true,false]);
  await expect('供电符合');
  await checkReferenceModule();
  await click('[data-id=resume_checks]');
  await expect('checks/voltage.json');
  await click('[data-id=doctor]');
  await expect('离线样例');
  console.log(await run(`document.querySelector('.operations section').innerText`));
  await click('[data-id=evaluate]');
  await expect('3 / 3');
  await expect('原理图只读评测：12 / 12');
  await click('.operations section details summary');
  await expect('标签落在另一网络');
  await expect('空接脚被接入');
  assert.equal(await run(`document.querySelector('.operations nav').offsetHeight < 100`),true);
  if (process.argv[3]) writeFileSync(process.argv[3],Buffer.from((await send('Page.captureScreenshot')).data,'base64'));
  await click('[data-id=timeline]');
  await expect('UTC');
  if (process.env.REDA_PYTHON) {
    execFileSync(process.env.REDA_PYTHON,['-B','-c',`
import os
from pathlib import Path
from reda.ops.edit_journal import EditIntent
from reda.core.locks import writer
project = Path(os.environ['REDA_PROJECTS']).resolve()/'临时验证'
manifest = project/'engineering/fixture/fixture.eprj3'
with writer(project):
    EditIntent(project,manifest,'P6','U2',25,20).begin(manifest,manifest,'fixture','mock')
`],{env});
    await click('[data-id=timeline]');
    await expect('副本待核对');
    await click('.operations details summary');
    const ack = '.operations details button';
    assert.equal(await run(`document.querySelector('${ack}').disabled`),true);
    await click('.operations details input[type=checkbox]');
    assert.equal(await run(`document.querySelector('${ack}').disabled`),false);
    await click(ack);
    await expect('已人工核对副本');
    assert.equal(await run(`document.body.innerText.includes('副本待核对')`),false);
  }
  await click('#manager-close');
  await click('#models');
  await expect('添加配置');
  await click('#add-provider');
  await expect('接口协议');
  await run(`document.querySelector('[name=protocol]').value='responses';document.querySelector('[name=protocol]').onchange()`);
  assert.equal(await run(`document.querySelector('[value=native]').disabled`),false);
  await run(`document.querySelector('[name=data_scope]').value='question';document.querySelector('[name=data_scope]').onchange()`);
  assert.equal(await run(`document.querySelector('[value=native]').disabled`),true);
  await run(`(()=>{const f=document.querySelector('#model-form').elements;
    f.namedItem('name').value='local demo';f.model.value='fixture';f.key_env.value='REDA_E2_FIXTURE';
    f.data_scope.value='stage';f.protocol.value='messages';f.base_url.value='http://127.0.0.1:12345/v1/responses';f.protocol.onchange()})()`);
  await expect('地址末尾与所选协议不符');
  await run(`(()=>{const f=document.querySelector('#model-form').elements;
    f.base_url.value='${base}/messages';f.protocol.onchange();f.tool_mode.value='native';f.tool_mode.onchange();
    f.batch_reads.value='true';f.stream.value='false';document.querySelector('#model-form').requestSubmit()})()`);
  await wait('已保存模型配置',()=>run(`!document.querySelector('#provider-list').inert && document.querySelector('.provider-card footer button:nth-child(2)')?.textContent==='检测模型'`));
  await expect('检测模型');
  await expect(`${base}/messages`);
  await click('.provider-card footer button:nth-child(2)');
  await expect('原生工具已响应');
  await expect('输入 12 / 输出 4 tokens');
  assert.match(await run(`document.querySelector('.probe-result').innerText`),/\d+ ms · JSON 响应/);
  assert.equal(probes.length,1);
  assert.equal(probes[0].url,'/v1/messages');
  assert.deepEqual(probes[0].body.tools.map(t=>t.name),['reda_probe']);
  assert.ok(!JSON.stringify(probes[0].body).includes('临时验证'));
  if (process.argv[4]) writeFileSync(process.argv[4],Buffer.from((await send('Page.captureScreenshot')).data,'base64'));
  await click('.provider-card footer button');
  assert.equal(await run(`document.querySelector('[name=tool_mode]').value`),'native');
  assert.equal(await run(`document.querySelector('[name=route_policy]').value`),'fallback');
  assert.equal(await run(`document.querySelector('[name=stream]').value`),'false');
  assert.equal(await run(`document.querySelector('[name=batch_reads]').value`),'true');
  assert.equal(probes[0].body.tool_choice.disable_parallel_tool_use,true);
  await click('#cancel-provider');
  await click('#provider-list .provider-card footer button:nth-child(3)');
  await expect('发送给 local demo');
  await click('#dismiss');
  await click('.builtin-row[data-stage=P6]');
  await expect('工序代理');
  assert.match(await run(`document.querySelector('.stage-head .stage-run')?.textContent||''`),/^运行 /);
  await wait('代理可用',()=>run(`!!document.querySelector('.chat-composer button:not(:disabled)')`));
  await click('#open-drawing');
  await wait('工序画布就绪',()=>run(`!!document.querySelector('#dv-list button:not(:disabled)')`));
  await click('input[aria-label="跟随工程查询"]');
  assert.equal(await run(`(() => {
    const field=document.querySelector('.chat-composer textarea');
    field.focus();return document.activeElement===field;
  })()`),true);
  await run(`document.querySelector('.chat-composer textarea').value='核对 U2.3 和 U2.8 的网络'`);
  await click('.chat-composer button');
  await expect('工具调用 2 次');
  await wait('查询跟随与回链',()=>run(`document.querySelector('#dv-details h3')?.innerText==='U2' && document.querySelector('.ref-link')?.textContent==='U2.3'`));
  assert.ok((await dockSize()).interactive);
  assert.equal(await run(`document.querySelector('#dv-surface').clientWidth>200`),true);
  if (process.env.REDA_SPLIT_PREVIEW) {
    await click('#dv-list button');
    writeFileSync(process.env.REDA_SPLIT_PREVIEW,Buffer.from((await send('Page.captureScreenshot')).data,'base64'));
  }
  const theme=value=>run(`(()=>{const w=document.querySelector('#wallpaper');w.value='${value}';w.onchange();})()`);
  await theme('ark');
  await wait('方舟主题',()=>run(`(() => {
    const run=getComputedStyle(document.querySelector('.stage-head .stage-run'));
    return [document.documentElement.dataset.wallpaper,run.backgroundColor,run.borderRadius,getComputedStyle(document.querySelector('#message')).display,getComputedStyle(document.querySelector('#browser')).borderTopLeftRadius].join('|');
  })()==='ark|rgb(242, 229, 0)|0px|none|0px'`));
  if (process.env.REDA_THEME_PREVIEW) {
    writeFileSync(process.env.REDA_THEME_PREVIEW,Buffer.from((await send('Page.captureScreenshot')).data,'base64'));
    await run(`document.dispatchEvent(new KeyboardEvent('keydown',{key:'k',ctrlKey:true}))`);
    await wait('主题命令面板',()=>run(`document.querySelector('#palette').open`));
    writeFileSync(process.env.REDA_THEME_PREVIEW.replace(/\.png$/,'-palette.png'),Buffer.from((await send('Page.captureScreenshot')).data,'base64'));
    await run(`document.querySelector('#palette').close()`);
  }
  await theme('glass');
  await click('#dv-close');
  console.log('PASS: center chat, resizable right view, maximize, restore, retained zoom and chat submission');
  assert.equal(probes.length,3);
  assert.equal(probes[1].body.tool_choice.disable_parallel_tool_use,false);
  const available = new Map(probes[1].body.tools.map(t=>[t.name,t.input_schema]));
  for (const name of ['memory_search','delegate','reda_probe','check_drc']) assert.ok(!available.has(name));
  assert.ok(available.has('board_query') && available.has('verify_placement'));
  assert.ok(available.get('read_input').properties.file.enum.includes('checks/placement.json'));
  console.log('PASS: stage-scoped tool list and input schema');
  const results=probes[2].body.messages.at(-1).content;
  assert.deepEqual(results.map(r=>r.tool_use_id),['pin0','pin1']);
  assert.equal(JSON.parse(results[0].content).boards[0].matches[0].net,'VCC');
  assert.equal(JSON.parse(results[1].content).boards[0].match_count,0);
  await click('.tool-trace > summary');
  await expect('工程查询 · U2.8 · 无匹配');
  if(process.argv[6])writeFileSync(process.argv[6],Buffer.from((await send('Page.captureScreenshot')).data,'base64'));
  await click('.tool-trace details summary');
  await expect('match_count');
  assert.equal(JSON.parse(results[0].content).boards[0].snapshot,JSON.parse(results[1].content).boards[0].snapshot);
  changeWhileAnswering=true;
  await run(`document.querySelector('.chat-composer textarea').value='再次核对 U2 的两个引脚'`);
  await click('.chat-composer button');
  await expect('快照已失效');
  await wait('第二轮工具回执加载完成',()=>run(`document.querySelectorAll('.tool-trace').length===2 &&
    !!document.querySelector('.chat-composer button:not(:disabled)')`));
  assert.equal(probes.length,5);
  assert.equal(await run(`document.body.innerText.split('U2.3 接 VCC').length-1`),1);
  await wait('展开失效回执',()=>run(`(() => {
    const trace = document.querySelectorAll('.tool-trace')[1];
    if (!trace) return false;
    if (!trace.open) trace.querySelector('summary').click();
    return trace.open && trace.innerText.includes('工程查询 · U2.3 · 快照已失效');
  })()`));
  await expect('工程查询 · U2.3 · 快照已失效');
  await run(`document.querySelector('.chat-messages').scrollTop=1e6`);
  if(process.argv[7])writeFileSync(process.argv[7],Buffer.from((await send('Page.captureScreenshot')).data,'base64'));
  changeWhileAnswering=false;
  await run(`document.querySelector('.chat-composer textarea').value='校正查询参数并核对 U2.3'`);
  await click('.chat-composer button');
  await expect('已修正引脚参数，U2.3 接 VCC。');
  assert.equal(probes.length,8);
  const rejected=probes[6].body.messages.at(-1).content[0];
  assert.equal(rejected.is_error,true);
  assert.equal(JSON.parse(rejected.content).code,'invalid_arguments');
  const corrected=probes[7].body.messages.at(-1).content[0];
  assert.equal(corrected.tool_use_id,'corrected');
  assert.equal(JSON.parse(corrected.content).boards[0].matches[0].net,'VCC');
  await run(`Array.from(document.querySelectorAll('.tool-trace > summary')).at(-1).click()`);
  await expect('工程查询 · 参数待修正');
  await expect('工程查询 · U2.3 · 完成');
  await run(`document.querySelector('.chat-messages').scrollTop=1e6`);
  if(process.argv[8])writeFileSync(process.argv[8],Buffer.from((await send('Page.captureScreenshot')).data,'base64'));
  writeFileSync(join(env.REDA_PROJECTS,'临时验证','placement.json'),'{"fixture":"layout-v1"}');
  await run(`document.querySelector('.chat-composer textarea').value='并发核对布局输入和 U2.3 网络'`);
  const batchGate=holdReply=Promise.withResolvers();
  try {
    await click('.chat-composer button');
    await wait('live parallel receipts',()=>run(`document.querySelectorAll('.live-tools .live-row[data-active=false]').length===2 && document.querySelector('.live-tools').innerText.includes('等待模型回复')`));
    const live=await run(`document.querySelector('.live-tools').innerText`);
    assert.ok(live.indexOf('U2.3')>=0 && live.indexOf('U2.3')<live.indexOf('placement.json'));
    assert.equal(live.match(/并发读取/g)?.length,2);
    assert.ok(!live.includes('layout-v1') && !live.includes('VCC'));
    assert.equal(await run(`document.querySelector('.chat-composer button').disabled`),true);
    assert.equal(await run(`document.body.innerText.includes('布局输入和 PCB 记录均已读取。')`),false);
    await click('.lead-row');
    assert.equal(await run(`document.querySelector('.live-tools').hidden`),true);
    await click('.builtin-row[data-stage=P6]');
    await wait('返回布局后进度仍在',()=>run(`document.querySelector('.live-tools')?.innerText===${JSON.stringify(live)} && document.querySelector('.chat-composer button').textContent.includes('local demo')`));
    assert.equal(await run(`document.querySelector('.chat-composer button').disabled`),true);
    if(process.argv[11])writeFileSync(process.argv[11],Buffer.from((await send('Page.captureScreenshot')).data,'base64'));
  } finally { batchGate.resolve(); }
  await expect('布局输入和 PCB 记录均已读取。');
  assert.equal(await run(`document.querySelector('.live-tools').hidden && !Array.from(document.querySelectorAll('.tool-trace')).at(-1).open`),true);
  const pair=probes.at(-1).body.messages.at(-1).content;
  assert.deepEqual(pair.map(r=>r.tool_use_id),['pin','layout']);
  assert.equal(JSON.parse(pair[0].content).boards[0].matches[0].net,'VCC');
  assert.equal(JSON.parse(JSON.parse(pair[1].content).excerpt).fixture,'layout-v1');
  await run(`Array.from(document.querySelectorAll('.tool-trace > summary')).at(-1).click()`);
  await expect('读取输入 · placement.json · 完成 · 并发读取');
  await expect('工程查询 · U2.3 · 完成 · 并发读取');
  await run(`document.querySelector('.chat-messages').scrollTop=1e6`);
  if(process.argv[9])writeFileSync(process.argv[9],Buffer.from((await send('Page.captureScreenshot')).data,'base64'));
  const layout=JSON.stringify({notes:'布局核对：电源与地；'.repeat(470),last:'R68'});
  writeFileSync(join(env.REDA_PROJECTS,'临时验证','placement.json'),layout);
  const first=probes.length;
  await run(`document.querySelector('.chat-composer textarea').value='分页核对布局文件，读到末尾并确认末项'`);
  const pageGate=holdReply=Promise.withResolvers();
  try {
    await click('.chat-composer button');
    await wait('live first page',()=>run(`document.querySelector('.live-tools')?.innerText.includes('可续读')`));
    assert.ok(!await run(`document.querySelector('.live-tools').innerText.includes('电源与地')`));
    await run(`window.pageUpdates=[];new MutationObserver(()=>window.pageUpdates.push(document.querySelector('.live-tools').innerText)).observe(document.querySelector('.live-tools'),{childList:true,subtree:true})`);
  } finally { pageGate.resolve(); }
  await expect('已读到布局文件末尾，末项为 R68。');
  assert.ok(await run(`window.pageUpdates.some(s=>s.includes('续读')&&s.includes('已读完'))`));
  const pages=probes.slice(first+1).map(p=>JSON.parse(p.body.messages.at(-1).content[0].content));
  assert.ok(pages.length>1);
  assert.equal(pages.map(p=>p.excerpt).join(''),layout);
  assert.equal(new Set(pages.map(p=>p.sha256)).size,1);
  assert.equal(pages.at(-1).end_byte,Buffer.byteLength(layout));
  await run(`Array.from(document.querySelectorAll('.tool-trace > summary')).at(-1).click()`);
  await expect('可续读');
  await expect('已读完');
  await run(`document.querySelector('.chat-messages').scrollTop=1e6`);
  if(process.argv[10])writeFileSync(process.argv[10],Buffer.from((await send('Page.captureScreenshot')).data,'base64'));
  assert.equal(readFileSync(pcb,'utf8'),original);
  console.log('PASS: protocol switch, original unchanged, layout pages:',pages.length);
  await wait('工序对话可用',()=>run(`!!document.querySelector('.chat-composer button:not(:disabled)')`));
  await run(`document.querySelector('.chat-composer textarea').value='请用框图表示采样路径'`);
  await click('.chat-composer button');
  await wait('图解和表格已同步到历史',()=>run(`!!document.querySelector('.chat-turn .archify') &&
    document.querySelector('.chat-turn .chat-table td')?.textContent==='采集'`));
  assert.ok(probes.at(-1).body.system.includes('```archify'));
  const beforePreview=probes.length;
  await click('.chat-turn .archify .primary');
  await wait('聊天框图可见',()=>run(`document.querySelector('.chat-turn .archify-picture img')?.naturalWidth>0`));
  assert.equal(probes.length,beforePreview);
  console.log('PASS: loopback reply, Markdown table, local architecture preview without model retries');
  await wait('断点回放就绪',()=>run("!!document.querySelector('.chat-composer button:not(:disabled)')"));
  await run("document.querySelector('.chat-composer textarea').value='断点核对 U2.3'");
  await click('.chat-composer button');
  await expect('模型接口返回 HTTP 400');
  await wait('显示续跑按钮',()=>run("!!document.querySelector('.chat-resume:not([hidden]):enabled')"));
  await click('.chat-resume');
  await expect('断点核对完成，复用原查询。');
  assert.equal(recoveredRequests,3);
  assert.deepEqual(probes.at(-1).body,probes.at(-2).body);
  assert.equal(probes.at(-1).body.messages.at(-1).content[0].tool_use_id,'resume1');
  console.log('PASS: resume after tool result with the same call ID and no duplicate query');
  const sample=join(root,'routing');
  mkdirSync(join(sample,'pcb'),{recursive:true});
  const routing=join(sample,'routing.eprj3');
  writeFileSync(routing,JSON.stringify({format:'folder'}));
  const source=encode([
    ['DOCHEAD','fp',{docType:'FOOTPRINT',uuid:'foot'}],
    ['PAD','a',{num:'1',layerId:1,centerX:0,centerY:0,defaultPad:{padType:'RECT',width:10,height:10}}],
    ['DOCHEAD','b',{docType:'PCB',uuid:'board'}],['META','m',{board:'one'}],
    ['POLY','edge',{layerId:11,path:[0,0,'L',400,0,400,220,0,220,0,0]}],
    ...['J1','R1'].flatMap((ref,i)=>[
      ['COMPONENT',ref,{x:i?350:40,y:100,layerId:1,angle:0}],
      ['ATTR',ref+'d',{key:'Designator',value:ref,parentId:ref}],
      ['ATTR',ref+'f',{key:'Footprint',value:'foot',parentId:ref}],
      ['PAD_NET',JSON.stringify(['PAD_NET',ref,'1','a']),{padNet:'SIG'}]
    ])
  ])+'\n';
  writeFileSync(join(sample,'pcb','route.epcb2'),source);
  execFileSync(fixturePython,['-B','-m','reda.engine.dashboard','import_board','临时验证','project',routing],{env});
  await click('#open-drawing');
  await wait('显示布线样板',()=>run(`!document.querySelector('#dv-board').disabled&&[...document.querySelector('#dv-board').options].some(o=>o.value.includes('routing'))`));
  await run(`(()=>{const s=document.querySelector('#dv-board');s.value=[...s.options].find(o=>o.value.includes('routing')).value;s.dispatchEvent(new Event('change'));})()`);
  await wait('样板已切换',()=>run(`!document.querySelector('#dv-board').disabled&&document.querySelector('#dv-list').innerText.includes('J1')`));
  await analysis('pcb');
  await wait('推荐布线',()=>run(`!!document.querySelector('.pcb-lab .primary')`));
  await run(`(()=>{const s=document.querySelector('.pcb-lab [aria-label="布线引擎"]');s.value='both';s.dispatchEvent(new Event('change'));})()`);
  assert.equal(await run(`!!document.querySelector('.pcb-lab .primary')`),false);
  await click('.pcb-recalculate');
  await expect('正交通道 · 搜索');
  await expect('A* · 搜索');
  await run(`(()=>{const s=document.querySelector('.pcb-lab [aria-label="求解档位"]');s.value='standard';s.dispatchEvent(new Event('change'));})()`);
  assert.equal(await run(`!!document.querySelector('.pcb-lab .primary')`),false);
  await click('.pcb-recalculate');
  await expect('分级求解 · 标准');
  await expect('生产未放行');
  await expect('保护对象与独立回放');
  await wait('分级求解副本可复核',()=>run(`!!document.querySelector('.pcb-lab .primary')`));
  await click('.pcb-lab .primary');
  await expect('候选副本已回读');
  assert.equal(readFileSync(join(env.REDA_PROJECTS,'临时验证','engineering','routing','pcb','route.epcb2'),'utf8'),source);
  await click('.pcb-open');
  await wait('打开候选板',()=>run(`!document.querySelector('#dv-board').disabled&&document.querySelector('#dv-board').value.startsWith('candidates/')`));
  await analysis('pcb');
  await expect('原板 · PASS');
  await click('.pcb-check');
  await expect('联合检查 · UNVERIFIED');
  await click('#manager-close');
  await click('#dv-close');
  // Exercise both global resume paths. A repeated stop shortcut must never resume.
  const stopState = stopped => wait(stopped?'已停止，可恢复':'恢复完成',()=>run(`(()=>{
    const b=document.querySelector('#stop-all');
    return !b.disabled && b.textContent===${JSON.stringify(stopped?'恢复运行':'停止')} &&
      document.querySelector('#stop-status').hidden===${!stopped}
  })()`));
  const emergency = () => run(`window.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',ctrlKey:true,altKey:true}))`);
  const callsBeforeStop=probes.length;
  await click('#stop-all');
  await stopState(true);
  await click('#stop-all');
  await expect('已中断的任务不会自动重试');
  await click('#resume-cancel');
  await stopState(true);
  await emergency();
  await stopState(true);
  await click('#stop-all');
  await click('#resume-confirm');
  await stopState(false);
  await emergency();
  await stopState(true);
  await click('#security');
  await wait('安全中心可恢复',()=>run(`!!document.querySelector('#manager[open] #security-resume:not([hidden])')`));
  await click('#security-resume');
  await click('#resume-confirm');
  await stopState(false);
  await wait('安全中心状态同步',()=>run(`!!document.querySelector('#manager[open] #security-resume[hidden]')`));
  await click('#manager-close');
  assert.equal(probes.length,callsBeforeStop);
  console.log('PASS: explicit resume from sidebar and security center, no replay');
  await run(`document.querySelector('#create input').value='对话样本';document.querySelector('#create').requestSubmit()`);
  await wait('新建对话样本',()=>run("selectedProject==='对话样本' && !!folders.get(selectedProject)?.data"));
  const dialogueRefs=join(env.REDA_PROJECTS,'对话样本','refs');
  mkdirSync(dialogueRefs,{recursive:true});
  writeFileSync(join(dialogueRefs,'refs.md'),'采样方案初步可行，待确认数据带宽。');
  await run("select('对话样本','P0');load('对话样本')");
  await wait('调研自动交接',()=>run("folders.get('对话样本').data.stages[0].engineering.document.status==='handed_off'"));
  await wait('需求代理可用',()=>run("!!document.querySelector('.chat-composer button:enabled')"));
  await run("document.querySelector('.chat-composer textarea').value='核对采集选项'");
  await click('.chat-composer button');
  await expect('按需读取 · 推荐');
  const ahCard='.chat-action[data-kind=question]';
  const visibleCard=kind=>wait('可见的对话操作 '+kind,()=>run(`(()=>{
    const panel=document.querySelector('.chat-messages .chat-action[data-kind='+${JSON.stringify(kind)}+']');
    if(!panel)return false;
    const card=panel.getBoundingClientRect(),container=panel.closest('.chat-messages').getBoundingClientRect();
    return card.top>=container.top-1&&card.bottom<=container.bottom+1&&
      Array.from(panel.querySelectorAll('button')).every(b=>!b.disabled);
  })()`));
  await visibleCard('question');
  assert.equal(await run("document.querySelector('.stage-draft').getClientRects().length"),0);
  await click('.stage-pending-question');
  assert.equal(await run("document.activeElement.dataset.kind"),'question');
  assert.equal(ahRequests,1);
  await click(ahCard+' details summary');
  await expect('保留所有更新');
  await visibleCard('question');
  if(process.env.REDA_AH_SCREENSHOT)writeFileSync(process.env.REDA_AH_SCREENSHOT,Buffer.from((await send('Page.captureScreenshot')).data,'base64'));
  await click(ahCard+' button.primary');
  await expect('仅允许本次并继续');
  assert.equal(ahRequests,2);
  assert.ok(JSON.stringify(probes.at(-1).body.messages.at(-1)).includes('按需读取'));
  const approvalCard='.chat-action[data-kind=approval]';
  await visibleCard('approval');
  assert.equal(await run("document.querySelector('.stage-draft').getClientRects().length"),0);
  await click('.stage-pending-approval');
  assert.equal(await run("document.activeElement.dataset.kind"),'approval');
  assert.equal(ahRequests,2);
  await click(approvalCard+' details summary');
  await expect('按需读取最新值');
  await visibleCard('approval');
  if(process.env.REDA_AH_APPROVAL_SCREENSHOT)writeFileSync(process.env.REDA_AH_APPROVAL_SCREENSHOT,Buffer.from((await send('Page.captureScreenshot')).data,'base64'));
  const draft=join(env.REDA_PROJECTS,'对话样本','spec.md');
  assert.equal(existsSync(draft),false);
  await click(approvalCard+' button.primary');
  await wait('审批续跑实时工具回执',()=>run("!!document.querySelector('.chat-outgoing:not([hidden]) .live-tools:not([hidden]) .live-row')"));
  await expect('采集要求已整理，等待人工核对。');
  await expect('核对调研和需求');
  await visibleCard('review');
  await expect('已批准操作，接续 #');
  assert.equal(await run(`Array.from(document.querySelectorAll('.chat-turn pre')).filter(p=>p.textContent==='核对采集选项').length`),1);
  assert.equal(ahRequests,3);
  assert.equal(probes.length,callsBeforeStop+ahRequests);
  assert.ok(readFileSync(draft,'utf8').includes('按需读取最新值'));
  assert.equal(existsSync(join(env.REDA_PROJECTS,'对话样本','reviews','P0.json')),false);
  await checkTurnHistory(draft);
  console.log('PASS: inline choice, preview, single grant, resume and separate review');
  await run("document.querySelector('#create input').value='续跑样本';document.querySelector('#create').requestSubmit()");
  await wait('新建续跑样本',()=>run("selectedProject==='续跑样本' && !!folders.get(selectedProject)?.data"));
  await run("select('续跑样本','P0')");
  await wait('续跑样本可用',()=>run("!!document.querySelector('.chat-composer button:enabled')"));
  await run("document.querySelector('.chat-composer textarea').value='整理独立审批样本'");
  await click('.chat-composer button');
  await visibleCard('approval');
  await click('#security');
  await expect('仅批准，稍后继续');
  const centerCard='#manager-body .security-approval[data-kind=approval]';
  await click(centerCard+' details summary');
  await expect('每秒采样十次');
  const centerDraft=join(env.REDA_PROJECTS,'续跑样本','spec.md');
  assert.equal(existsSync(centerDraft),false);
  assert.equal(centerRequests,1);
  assert.equal(await run("document.querySelector('#manager-body .security-approval button.primary').textContent"),'仅允许本次并继续');
  if(process.env.REDA_AH_CENTER_SCREENSHOT)
    writeFileSync(process.env.REDA_AH_CENTER_SCREENSHOT,Buffer.from((await send('Page.captureScreenshot')).data,'base64'));
  await click(centerCard+' button.primary');
  await wait('批准后回到对话',()=>run("!document.querySelector('#manager').open"));
  await expect('独立草稿已整理，等待核对。');
  await wait('无调研时仅保留草稿',()=>run("folders.get('续跑样本')?.data?.deliverables.some(d=>d.path==='spec.md')"));
  assert.equal(await run("!!document.querySelector('.chat-action[data-kind=review],.stage-joint')"),false);
  const resumedRefs=join(env.REDA_PROJECTS,'续跑样本','refs');
  mkdirSync(resumedRefs,{recursive:true});
  writeFileSync(join(resumedRefs,'refs.md'),'采样带宽分析，仅作样例。');
  await run("load('续跑样本')");
  await visibleCard('review');
  assert.equal(centerRequests,2);
  assert.ok(readFileSync(centerDraft,'utf8').includes('每秒采样十次'));
  assert.equal(existsSync(join(env.REDA_PROJECTS,'续跑样本','reviews','P0.json')),false);
  await click('#security');
  await expect('暂无待审批或已授权操作');
  await click('#manager-close');
  console.log('PASS: approve from security center, resume exactly once and leave review unsigned');
  // A deliberate delayed approval changes the chat card without starting a task.
  await run("document.querySelector('#create input').value='延后样本';document.querySelector('#create').requestSubmit()");
  await wait('新建延后样本',()=>run("selectedProject==='延后样本' && !!folders.get(selectedProject)?.data"));
  const laterRefs=join(env.REDA_PROJECTS,'延后样本','refs');
  mkdirSync(laterRefs,{recursive:true});
  writeFileSync(join(laterRefs,'refs.md'),'采样带宽分析，仅作样例。');
  await run("select('延后样本','P0');load('延后样本')");
  await wait('调研交接已刷新',()=>run("folders.get('延后样本').data.stages[0].engineering.document.status==='handed_off'"));
  await wait('延后样本可用',()=>run("!!document.querySelector('.chat-composer button:enabled')"));
  await run("document.querySelector('.chat-composer textarea').value='整理独立审批样本'");
  await click('.chat-composer button');
  await visibleCard('approval');
  await click('#security');
  await expect('仅批准，稍后继续');
  await click(centerCard+' details:last-child summary');
  await expect('以下操作只保存授权');
  await click(centerCard+' details:last-child button');
  await expect('已批准，等待继续');
  const laterDraft=join(env.REDA_PROJECTS,'延后样本','spec.md');
  assert.equal(existsSync(laterDraft),false);
  assert.equal(centerRequests,3);
  await click('#manager-close');
  await expect('已经批准，正在等你继续');
  await visibleCard('approval');
  assert.equal(await run("document.querySelector('.chat-messages .chat-action button.primary').textContent"),'已批准，继续此任务');
  await click('.chat-messages .chat-action button.primary');
  await wait('延后续跑返回',()=>run("!!document.querySelector('.chat-messages .chat-action[data-kind=review]')"));
  assert.equal(centerRequests,4);
  assert.ok(readFileSync(laterDraft,'utf8').includes('每秒采样十次'));
  console.log('PASS: approve only, refresh chat, no work until explicitly continued');
  if(process.platform==='win32'){
    const callsBeforeCredentials=probes.length;
    await click('#models');
    await expect('当前默认');
    const listReady = name => wait('已更新配置 '+name,()=>run(`!document.querySelector('#provider-list').inert &&
      !document.querySelector('#provider-list').hidden && document.querySelector('.provider-card strong')?.textContent===${JSON.stringify(name)}`));
    await listReady('local demo');
    await click('.provider-card footer button');
    await run(`(()=>{
      const f=document.querySelector('#model-form').elements;
      f.namedItem('name').value='本机验证';f.key_source.value='local';f.key_source.onchange();
      f.api_key.value='fixture-direct-only';
    })()`);
    assert.equal(await run(`document.querySelector('[name=api_key]').type`),'password');
    await click('#save-provider');
    await listReady('本机验证');
    await expect('发送给 本机验证');
    const path=join(env.REDA_CONFIG_HOME,'providers.json');
    const raw=readFileSync(path,'utf8');
    assert.ok(!raw.includes('fixture-direct-only') && JSON.parse(raw).profiles['本机验证'].key_cipher);
    assert.ok(await run(`!document.querySelector('[name=api_key]').value && !JSON.stringify(config).includes('key_cipher')`));
    await click('.provider-card footer button');
    await expect('留空沿用');
    assert.ok(await run(`!document.querySelector('[name=api_key]').value && !document.querySelector('[name=api_key]').required`));
    await run(`document.querySelector('#model-form [name=name]').value='密钥沿用'`);
    await click('#save-provider');
    await listReady('密钥沿用');
    await click('.provider-card footer button:nth-child(2)');
    await expect('原生工具已响应');
    assert.equal(probes.length,callsBeforeCredentials+1);
    assert.ok(probes.at(-1).localKey && !JSON.stringify(probes.at(-1).body).includes('fixture-direct-only'));
    await click('.delete-provider');
    await expect('不会删除云端模型或对话');
    await click('#cancel-delete-provider');
    await listReady('密钥沿用');
    await click('.delete-provider');
    await click('#confirm-delete-provider');
    await expect('尚未配置模型');
    await expect('请先选择模型');
    assert.deepEqual(JSON.parse(readFileSync(path,'utf8')),{active:'',profiles:{}});
    await click('#dismiss');
    console.log('PASS: Windows local credential via stdin, retained on rename, loopback probe, confirmed deletion');
  }
  if (env.REDA_CANVAS_DESKTOP!=='1') {
    // Isolated test-only project. No model can provide the reviewer's confirmation.
    const reviewProject='评审测试';
    await run(`document.querySelector('#create input').value='评审测试';document.querySelector('#create').requestSubmit()`);
    await wait('创建评审测试',()=>run("selectedProject==='评审测试' && !!folders.get(selectedProject)?.data"));
    await wait('项目树显示新项目的首道工序',()=>run(`(()=>{
      const tree=document.querySelector('#tree').getBoundingClientRect();
      const stage=folders.get('评审测试').children.querySelector('[data-stage=P1]').getBoundingClientRect();
      return stage.height>0&&stage.top>=tree.top&&stage.bottom<=tree.bottom;
    })()`));
    const path=join(env.REDA_PROJECTS,reviewProject);
    await run("select('评审测试')");
    await wait('从调研开始',()=>run("document.querySelector('.stage-next')?.textContent.includes('P1 调研和可行性分析')"));
    await run(`(()=>{const field=document.querySelector('.chat-composer textarea');
      field.value='想做一个双探头温控风扇';field.oninput();})()`);
    if(process.env.REDA_AH8_START)writeFileSync(process.env.REDA_AH8_START,Buffer.from((await send('Page.captureScreenshot')).data,'base64'));
    await click('.stage-next button');
    await wait('进入调研工序',()=>run("selectedStage==='P1'"));
    await wait('准备好项目想法',()=>run("document.querySelector('.chat-composer textarea')?.value.includes('分析可行性')"));
    assert.match(await run("document.querySelector('.chat-composer textarea').value"),/想做一个双探头温控风扇/);
    assert.equal(await run("!!document.querySelector('.stage-run,.stage-joint,.chat-action[data-kind=review]')"),false);
    mkdirSync(join(path,'refs'),{recursive:true});
    writeFileSync(join(path,'refs','refs.md'),'双探头采样具备可行性。\n\n优先考虑双路独立测温，可保留单路故障时的告警。\n\n待确认风扇供电电压与温控范围。');
    await run("load('评审测试')");
    await wait('调研已交接',()=>run("!!document.querySelector('.stage-handoff')"));
    assert.equal(existsSync(join(path,'reviews')),false);
    assert.equal(await run("document.querySelectorAll('.stage-nav button').length"),0);
    if(process.env.REDA_AH8_HANDOFF)writeFileSync(process.env.REDA_AH8_HANDOFF,Buffer.from((await send('Page.captureScreenshot')).data,'base64'));
    await click('.stage-handoff');
    await wait('进入正确的工序',()=>run("selectedStage==='P0'"));
    await wait('无需重复输入需求',()=>run("document.querySelector('.chat-composer textarea')?.value.includes('汇总调研结果')"));
    assert.equal(await run("!!document.querySelector('.stage-joint,.chat-action[data-kind=review]')"),false);
    assert.doesNotMatch(await run("document.querySelector('.stage-head').textContent"),/reviews\/P0/);
    const beforeDraft=probes.length;
    await click('.stage-draft');
    assert.match(await run("document.querySelector('.chat-composer textarea').value"),/汇总调研结果.*需求规格/);
    await run("document.querySelector('.chat-composer textarea').value='保留原草稿'");
    await click('.stage-draft');
    assert.equal(await run("document.querySelector('.chat-composer textarea').value"),'保留原草稿');
    assert.equal(probes.length,beforeDraft);
    assert.equal(existsSync(join(path,'spec.md')),false);
    writeFileSync(join(path,'spec.md'),'测试夹具：双探头温控风扇\n\n采用 12 V 供电。双路温度采集，过温时自动提速。\n\n验收时分别检查两路测温、风扇转速和异常告警。');
    await run("load('评审测试')");
    await wait('联合评审入口',()=>run("!!document.querySelector('.stage-joint')"));
    await click('.stage-joint');
    await expect('测试夹具：双探头温控风扇');
    await click('#manager-close');
    await run("select('评审测试');load('评审测试')");
    await wait('项目评审入口',()=>run("document.querySelector('.stage-next button')?.textContent==='核对调研和需求'"));
    await click('.stage-next button');
    await expect('测试夹具：双探头温控风扇');
    await expect('双探头采样具备可行性');
    assert.equal(await run("document.querySelectorAll('#manager-body .review-pair pre').length"),2);
    assert.equal(await run("document.querySelectorAll('#manager-body input[type=checkbox]').length"),1);
    assert.ok(await run("document.querySelector('#manager-body .review-consent input').getBoundingClientRect().width<=24"));
    if(process.env.REDA_AH8_JOINT)writeFileSync(process.env.REDA_AH8_JOINT,Buffer.from((await send('Page.captureScreenshot')).data,'base64'));
    const confirmReview="#manager-body section > button.primary";
    assert.equal(await run(`document.querySelector('${confirmReview}').disabled`),true);
    assert.equal(existsSync(join(path,'reviews','P0.json')),false);
    await run(`(()=>{const name=document.querySelector('#manager-body input[aria-label="评审人姓名"]');
      name.value='离线测试夹具';name.oninput()})()`);
    await click('#manager-body input[type=checkbox]');
    await click(confirmReview);
    await expect('本工序检查通过');
    const signed=JSON.parse(readFileSync(join(path,'reviews','P0.json'),'utf8'));
    assert.equal(signed.reviewer,'离线测试夹具');
    assert.equal(signed.approved,true);
    assert.match(signed.research_sha256,/^[0-9a-f]{64}$/);
    await wait('签认后的文件状态同步',()=>run("folders.get('评审测试')?.data?.deliverables?.some(d=>d.path==='spec.md'&&d.signed&&d.verification==='current')"));
    assert.equal(existsSync(join(path,'reviews','P1.json')),false);
    await click('#manager-close');
    await wait('通过后推进到架构选型',()=>run("document.querySelector('.stage-next')?.textContent.includes('arch.md')"));
    assert.doesNotMatch(await run("document.querySelector('.stage-next').textContent"),/reviews|签认/);
    await wait('右侧文件同步签认状态',()=>run("document.querySelector('#listing').innerText.includes('spec.md · 已签认 · 同版检查通过')"));
    assert.equal(await run("document.querySelector('#listing').innerText.split('spec.md').length"),2);
    assert.equal(await run("folders.get('评审测试').children.querySelector('[data-stage=P0] i').className"),'passed');
    if(process.env.REDA_NEXT_PREVIEW)
      writeFileSync(process.env.REDA_NEXT_PREVIEW,Buffer.from((await send('Page.captureScreenshot')).data,'base64'));
    await run("select('评审测试','P0')");
    console.log('PASS: desktop explicit document review and same-version check via stdin');
    // An existing project can opt in without creating a new one or editing policy.
    const beforeGrant=probes.length;
    await click('#security');
    await expect('项目限时授权');
    await click('#manager-body details summary');
    await expect('确认项目授权');
    const grantButton='#manager-body details[open] button';
    const grantBoxes='#manager-body details[open] input[type=checkbox]';
    assert.equal(await run(`document.querySelector('${grantButton}').disabled`),true);
    assert.equal(await run(`document.querySelectorAll('${grantBoxes}:checked').length`),0);
    await click(grantBoxes);
    await run(`(()=>{const ttl=document.querySelector('[aria-label="项目授权期限"]');
      ttl.value='1';ttl.onchange()})()`);
    await expect('有效 1 天');
    assert.equal(await run(`document.querySelector('${grantButton}').disabled`),true);
    await run(`document.querySelectorAll('${grantBoxes}')[1].click()`);
    await click(grantButton);
    await expect('项目授权 · ');
    assert.equal(await run("document.querySelectorAll('#manager-body .security-approval').length"),5);
    await expect('生效中的授权 · 5');
    assert.equal(probes.length,beforeGrant);
    await click('#manager-close');
    console.log('PASS: explicit one-day draft grant for existing project, no external calls');
    if(process.platform==='win32'){
      // Reserved .invalid endpoint, isolated configuration and no approval.
      await click('#models');
      await expect('添加配置');
      await click('#add-provider');
      await run(`(()=>{
        const f=document.querySelector('#model-form').elements;
        f.namedItem('name').value='审批测试';f.model.value='offline-fixture';f.key_env.value='REDA_E2_FIXTURE';
        f.base_url.value='https://example.invalid/v1';f.protocol.value='responses';f.protocol.onchange();
        f.data_scope.value='full';f.tool_mode.value='text';f.tool_mode.onchange();
        document.querySelector('#model-form').requestSubmit();
      })()`);
      await wait('离线审批样本配置',()=>run(`!document.querySelector('#provider-list').inert &&
        document.querySelector('.provider-card footer button:nth-child(3)')?.textContent==='设为默认'`));
      await click('#provider-list .provider-card footer button:nth-child(3)');
      await expect('发送给 审批测试');
      await click('#dismiss');
      await run("document.querySelector('#create input').value='审批样本';document.querySelector('#create').requestSubmit()");
      await wait('审批样本主代理',()=>run("selectedProject==='审批样本' && !!document.querySelector('.chat-composer button:enabled')"));
      await run("document.querySelector('.chat-composer textarea').value='核对本次任务的审批范围'");
      await click('.chat-composer button');
      await expect('仅允许这次请求');
      await expect('允许本次任务并继续');
      await expect('https://example.invalid/v1/responses');
      await visibleCard('approval');
      const teamChecks='.chat-messages .approval-members input';
      assert.equal(await run("document.querySelectorAll('.chat-messages .approval-members input:checked').length"),0);
      await click('.chat-messages .approval-team summary');
      await expect('P1 调研和可行性分析');
      await click(teamChecks);
      await expect('允许主代理和所选 1 个工序并继续');
      await click('#security');
      await expect('仅批准，稍后继续');
      assert.equal(await run("document.querySelectorAll('#manager-body .approval-members input:checked').length"),0);
      await click('#manager-body .approval-team summary');
      await click('#manager-body .approval-members input');
      await wait('安全中心按工序授权',()=>run("document.querySelector('#manager-body .security-approval button.primary').textContent.includes('所选 1 个工序')"));
      await wait('工序授权按钮和关闭按钮完整可见',()=>run("document.querySelector('#manager-body .security-approval button.primary').getBoundingClientRect().bottom<=document.querySelector('#manager-body').getBoundingClientRect().bottom && document.querySelector('#manager-close').getBoundingClientRect().top>=document.querySelector('#manager').getBoundingClientRect().top"));
      if(process.env.REDA_AH_TEAM_SCREENSHOT)
        writeFileSync(process.env.REDA_AH_TEAM_SCREENSHOT,Buffer.from((await send('Page.captureScreenshot')).data,'base64'));
      await click('#manager-close');
      await wait('关闭后清除审批预览',()=>run("!document.querySelector('#manager-body .security-center')"));
      await click(teamChecks);
      await click('.chat-messages .approval-team summary');
      await expect('允许本次任务并继续');
      await visibleCard('approval');
      if(process.env.REDA_AH_CLOUD_SCREENSHOT)
        writeFileSync(process.env.REDA_AH_CLOUD_SCREENSHOT,Buffer.from((await send('Page.captureScreenshot')).data,'base64'));
      await run("document.querySelector('.chat-composer textarea').value='项目进度如何'");
      await click('.chat-composer button');
      await expect('本地进度 · 临时显示');
      await wait('原审批仍可处理',()=>run("document.querySelectorAll('.chat-action[data-kind=approval]').length===1 && !!document.querySelector('.chat-action button:enabled')"));
      assert.equal(await run("document.querySelectorAll('.chat-turn').length"),1);
      await run("Array.from(document.querySelectorAll('.chat-action button')).find(b=>b.textContent==='拒绝').click()");
      await wait('拒绝后撤下操作卡片',()=>run("!document.querySelector('.chat-action[data-kind=approval]') && !!document.querySelector('.chat-composer button:enabled')"));
      assert.equal(await run("document.querySelector('.chat-outgoing').hidden"),true);
      await click('#security');
      await expect('暂无待审批或已授权操作');
      await click('#manager-close');
      await wait('安全中心已关闭',()=>run("!document.querySelector('#manager').open"));
      assert.equal(probes.length,beforeGrant);
      console.log('PASS: opt-in model task scope, exact endpoint, rejection without sending');
    }
  }
  if (env.REDA_PYTHON) {
    // Publish a tiny drawing with the same offline editor as the Python tests,
    // then use only the desktop for registration and same-version navigation.
    const before=probes.length;
    execFileSync(fixturePython,['-B','-c',`
from pathlib import Path
import os, shutil
from tests.eda.test_ac15_16_schematic import Native
target = Path(os.environ['REDA_PROJECTS'])/'同版登记'
case = Native()
try:
    case.setUp()
    assert case.build()['level']=='L3'
    shutil.copytree(case.root,target)
    private = target/'.local/history'
    private.mkdir(parents=True)
    (private/'archived.eprj3').write_text('{}')
    (private/'archived.epcb2').write_text('ignored')
finally:
    case.doCleanups()
`],{env,windowsHide:true});
    await run("addFolder('同版登记').node.open=true");
    await wait('同版登记项目',()=>run("selectedProject==='同版登记'&&!!folders.get(selectedProject)?.data"));
    await run("select('同版登记','P4')");
    await wait('绘图待登记',()=>run("document.querySelector('.stage-head .stage-run')?.textContent==='继续核对网表'"));
    assert.equal(await run("folders.get(selectedProject).data.files.length"),1);
    const revision=await run("folders.get(selectedProject).data.stages.find(s=>s.id==='P4').registration.revision");
    await click('.stage-head .stage-run');
    await wait('同版网表通过',()=>run("document.querySelector('.stage-head .stage-run:disabled')?.textContent==='网表已登记'"));
    const proof=JSON.parse(readFileSync(join(env.REDA_PROJECTS,'同版登记','.pipeline','P4.json'),'utf8'));
    assert.equal(proof.native_revision,revision);
    assert.equal(proof.status,'passed');
    assert.ok(!existsSync(join(env.REDA_PROJECTS,'同版登记','reviews')));
    await run("document.querySelector('#deliverables').open=true");
    await wait('已核对的同步板',()=>run("document.querySelector('#deliverables .proof-board button')?.textContent.includes('原理图同步板')"));
    await click('#deliverables .proof-board button');
    await wait('已打开注册版本',()=>run("document.querySelector('#drawing').open&&document.querySelector('#dv-board').value===folders.get(selectedProject).data.board_selection.current"));
    assert.equal(await run("document.querySelector('#dv-board').options.length"),1);
    assert.equal(probes.length,before);
    await click('#dv-close');
    await wait('关闭登记预览',()=>run("!document.querySelector('#drawing').open"));
    await run("select('同版登记','P8')");
    await wait('布线检查无成品板',()=>run("document.querySelector('#deliverables')?.textContent.includes('本工序还没有匹配的板文件')"));
    assert.ok(await run("!document.querySelector('#deliverables .proof-board button').textContent.includes('当前')"));
    await click('#open-drawing');
    await wait('未自动选择同步板',()=>run("document.querySelector('#drawing').open&&!document.querySelector('#dv-board').disabled&&document.querySelector('#dv-board').value===''&&document.querySelector('#dv-board').options.length===2"));
    assert.ok(await run("document.querySelector('#dv-note').textContent.includes('请选择板文件')"));
    await run("(()=>{const s=document.querySelector('#dv-board');s.selectedIndex=1;s.dispatchEvent(new Event('change'));})()");
    await wait('手动打开同步板',()=>run("!document.querySelector('#dv-board').disabled&&document.querySelector('#dv-list').innerText.includes('R1')"));
    assert.equal(await run("document.querySelector('#dv-board').value===folders.get(selectedProject).data.board_selection.current"),true);
    await click('#dv-close');
    await wait('退出手动选板',()=>run("!document.querySelector('#drawing').open"));
    assert.equal(probes.length,before);
    console.log('PASS AM one-click registration, pinned baseline, hidden history, no model requests');
    await run("workbench.go('临时验证')");
    await wait('恢复工作台测试项目',()=>run("selectedProject==='临时验证'"));
  }
  if (env.REDA_CANVAS_DESKTOP==='1') {
    const real=resolve('projects/BREATH-555-R3/BREATH-555-R3/BREATH-555-R3.eprj3');
    const stamp=readFileSync(real);
    execFileSync(fixturePython,['-B','-m','reda.engine.dashboard','import_board','临时验证','project',real],{env});
    const inspectFrame=async label=>{
      const stats=await run(`(() => {
        const c=document.querySelector('#dv-surface'),ctx=c.getContext('2d');
        const pixels=ctx.getImageData(0,0,c.width,c.height).data;
        const colors=new Set(new Uint32Array(pixels.buffer));
        return {width:c.width,height:c.height,colors:colors.size,sample:[...colors].slice(0,8),
          note:document.querySelector('#dv-note').innerText};
      })()`);
      console.log('LCEDA',label,stats);
      if (process.env.REDA_VIEW_PREVIEW) writeFileSync(process.env.REDA_VIEW_PREVIEW.replace(/\.png$/,`-${label}.png`),
        Buffer.from((await send('Page.captureScreenshot')).data,'base64'));
      return stats;
    };
    const ready=async condition=>{
      for (let i=0;i<360;i++) {
        if (await run(condition)) return;
        const problem=await run(`document.querySelector('#dv-note[data-error=true]')?.textContent`);
        if (problem) throw Error(problem);
        await pause(250);
      }
      throw Error('native step timeout: '+condition);
    };
    await click('#open-drawing');
    await ready(`!document.querySelector('#dv-board').disabled`);
    await run(`(() => {
      const select=document.querySelector('#dv-board');
      select.value=[...select.options].find(opt=>opt.value.includes('BREATH-555-R3')).value;
      select.dispatchEvent(new Event('change'));
    })()`);
    await ready(`!document.querySelector('#dv-connect').disabled && document.querySelector('#dv-list').innerText.includes('C1')`);
    try {
      await click('#dv-connect');
      await ready(`!!document.querySelector('#dv-source[data-live=true]') && !document.querySelector('#dv-pull').disabled`);
      await click('#dv-follow');
      const whole=await inspectFrame('board');
      await run(`[...document.querySelectorAll('#dv-list button')].find(b=>b.firstChild.textContent==='C1').click()`);
      await ready(`document.querySelector('#dv-details h3')?.innerText==='C1' && !!document.querySelector('.dv-peer:not(:disabled)')`);
      const picked=await inspectFrame('selected');
      await click('.dv-peer');
      await ready(`document.querySelector('.dv-peer:not(:disabled)')?.innerText.includes('定位 PCB')`);
      const page=await inspectFrame('page');
      // Substitute a valid, uniformly blank PNG for the first refresh.
      await run(`window.savedDrawingInvoke=invoke;window.refreshCount=0;
        invoke=async function(action,...args){
          const reply=await window.savedDrawingInvoke(action,...args);
          if (action==='canvas_sync' && ++window.refreshCount===1) {
            const c=document.createElement('canvas');
            c.getContext('2d').fillRect(0,0,c.width,c.height);
            reply.png=c.toDataURL().split(',')[1];
          }
          return reply;
        }`);
      await click('#dv-pull');
      await ready(`!document.querySelector('#dv-pull').disabled && document.querySelector('#dv-details h3')?.innerText==='C1'`);
      assert.equal(await run(`invoke=window.savedDrawingInvoke;window.refreshCount`),2);
      const synced=await inspectFrame('synced');
      for (const frame of [whole,picked,page,synced]) assert.ok(frame.colors>25,JSON.stringify(frame));
      await click('#dv-connect');
      await ready(`document.querySelector('#dv-source').dataset.live==='false' && !document.querySelector('#dv-board').disabled`);
      assert.ok((await inspectFrame('offline')).colors>25);
      assert.equal(await run(`document.querySelector('#dv-docs button[aria-pressed=true]').textContent`),'PCB');
      assert.deepEqual(readFileSync(real),stamp);
      console.log('PASS: native LCEDA pixels, C1 PCB to schematic, selection feedback, disconnected');
    } finally {
      await click('#dv-close');
      await wait('关闭联动窗口',()=>run(`!document.querySelector('#drawing').open`));
    }
  }
}

async function checkReferenceModule(){
  const project=join(env.REDA_PROJECTS,'临时验证');
  const before=probes.length;
  const button=async(root,label)=>{
    const select=`[...document.querySelectorAll('${root} button')].find(b=>b.innerText===${JSON.stringify(label)}&&!b.disabled)`;
    await wait(label,()=>run(`!!${select}`));
    await run(`${select}.click()`);
  };
  const type=async(label,text)=>run(`(()=>{const input=document.querySelector('[aria-label="${label}"]');
    input.value=${JSON.stringify(text)};input.dispatchEvent(new Event('input',{bubbles:true}));})()`);
  await click('.reference-item .module-extract');
  await button('.module-reference','预览选区');
  await expect('仅保存到待核区');
  await button('.module-reference','存入待核区');
  await button('.module-reference','去复核');
  await wait('参考待核',()=>run("!!document.querySelector('.module-review summary')"));
  await click('.module-review summary');
  const ports={VCC:{direction:'in',type:'power',voltage:[5,5],ma:10},
               GND:{direction:'in',type:'ground',voltage:[0,0],ma:10}};
  await type('端口 JSON',JSON.stringify(ports));
  await button('.module-review','核对参考与接口');
  await expect('本次接口报告快照');
  const snapshot=await run("document.querySelector('.module-review').innerText.match(/本次接口报告快照 · ([0-9a-f]{64})/)[1]");
  assert.equal(await run("!!document.querySelector('.module-review input[type=checkbox]')"),false);
  mkdirSync(join(project,'checks'),{recursive:true});
  writeFileSync(join(project,'checks','ap-port.json'),JSON.stringify({
    status:'PASS',snapshot,refs:['U1'],ports,test:'Synthetic port limits',result:'Fixture only'}));
  await type('接口报告','checks/ap-port.json');
  await button('.module-review','核对参考与接口');
  await expect('可以登记逻辑模块');
  await click('.module-review input[type=checkbox]');
  await button('.module-review','登记为项目模块');
  await expect('已入库 · 仅通过逻辑接口核验');
  await wait('项目模块',()=>run("!!document.querySelector('.module-entries summary')"));
  assert.ok(await run("document.querySelector('.module-library input[type=search]').getBoundingClientRect().width>100"));
  await type('按模块名筛选','not-recorded');
  await expect('暂无匹配模块');
  await type('按模块名筛选','RedaRank');
  await wait('筛选已登记模块',()=>run("!!document.querySelector('.module-entries summary')"));
  await click('.module-entries summary');
  await expect('PASS · L2 · MIT · local');
  assert.equal(await run("document.querySelector('.module-entries').innerText.includes('申请本机共享')"),false);
  await type('模块名称关键词','APFixtureSupply');
  await run(`(()=>{const s=document.querySelector('[aria-label="M2 固定版本"]');
    s.selectedIndex=1;s.dispatchEvent(new Event('change',{bubbles:true}));})()`);
  await button('.module-library','比较组合方案');
  await expect('M1 未找到模块');
  if(process.env.REDA_AP_SCREENSHOT)writeFileSync(process.env.REDA_AP_SCREENSHOT,Buffer.from((await send('Page.captureScreenshot')).data,'base64'));
  await button('.module-library','查找参考方案');
  await expect('先查本地参考');
  assert.equal(await run("document.querySelector('[aria-label=需求或型号]').value"),'APFixtureSupply');
  assert.equal(await run("document.querySelector('[aria-label=参考来源]').value"),'offline');
  await click('[data-id=modules]');
  await wait('保留选择',()=>run("document.querySelector('[aria-label=\"M2 固定版本\"]')?.value?.length===64"));
  assert.equal(await run("document.querySelector('[aria-label=模块名称关键词]').value"),'APFixtureSupply');
  await button('.module-library','参考待核');
  await button('.module-library','重新核对已登记参考');
  await wait('登记后可重新检查',()=>run("!!document.querySelector('.module-review summary')"));
  await click('.module-review summary');
  assert.deepEqual(JSON.parse(await run("document.querySelector('.module-review [aria-label=接口报告]').value")),['checks/ap-port.json']);
  await button('.module-review','核对参考与接口');
  await expect('可以登记逻辑模块');
  assert.equal(await run("document.querySelector('.module-review input[type=checkbox]').checked"),false);
  await checkModuleTransfer(button);
  assert.equal(probes.length,before);
  console.log('PASS AP: stage, verify, promote, keep pins, open local-only gap search without model calls');
}

async function checkModuleTransfer(button){
  const source=join(env.REDA_PROJECTS,'另一个项目');
  const target=join(env.REDA_PROJECTS,'临时验证');
  const folder=join(source,'engineering','supply');
  mkdirSync(join(folder,'pcb'),{recursive:true});
  writeFileSync(join(folder,'supply.eprj3'),JSON.stringify({format:'folder'}));
  const data=original.replace('"U2"','"J1"');
  writeFileSync(join(folder,'pcb','supply.epcb2'),data);
  await click('#manager-close');
  await run("workbench.go('另一个项目')");
  await wait('进入共享来源',()=>run("selectedProject==='另一个项目' && !!document.querySelector('.chat-panel')"));
  await run("openProjectView('engineering/supply/pcb/supply.epcb2')");
  await wait('来源电路就绪',()=>run("document.querySelector('#dv-board').value.endsWith('supply.epcb2') && !document.querySelector('#dv-more').disabled"));
  await run("(()=>{const more=document.querySelector('#dv-more');more.value='compare';more.dispatchEvent(new Event('change'));})()");
  await wait('提取模块',()=>run("!!document.querySelector('.assembly > summary')"));
  await click('.assembly > summary');
  await click('.assembly > details > summary');
  await click('.assembly .board-pair summary');
  const snapshot=await run("document.querySelector('.assembly .module-fields').innerText.match(/[0-9a-f]{64}/)[0]");
  const ports={VCC:{direction:'out',type:'power',voltage:[5,5],ma:100},
               GND:{direction:'out',type:'ground',voltage:[0,0],ma:100}};
  mkdirSync(join(source,'checks'),{recursive:true});
  writeFileSync(join(source,'checks','ap-source.json'),JSON.stringify({
    status:'PASS',snapshot,refs:['J1'],ports,test:'Synthetic source',result:'Fixture only'}));
  await run(`(()=>{for(const [selector,value] of Object.entries(${JSON.stringify({
    '[aria-label^=模块位号]':'J1','[title=模块许可]':'owned','[placeholder=模块名称]':'APFixtureSupply',
    '[aria-label="端口 JSON"]':JSON.stringify(ports),'[aria-label=接口报告]':'checks/ap-source.json'
  })})){const node=document.querySelector('.assembly '+selector);
    node.value=value;node.dispatchEvent(new Event('input',{bubbles:true}));}})()`);
  await button('.assembly','保存到模块库');
  await wait('提取并保存项目模块',()=>run("document.querySelector('.assembly .module-entries summary')?.innerText.includes('APFixtureSupply')"));
  await click('.assembly .module-entries summary');
  await expect('PASS · L2 · owned');
  await button('.assembly','预览共享范围');
  await button('.assembly','申请本机共享');
  await button('.assembly','仅允许本次共享');
  await expect('已共享 APFixtureSupply');
  await click('#manager-close');
  await click('#dv-close');
  await wait('退出来源电路',()=>run("!document.querySelector('#drawing').open"));
  await run("workbench.go('临时验证')");
  await wait('进入目标项目',()=>run("selectedProject==='临时验证' && !!document.querySelector('.chat-panel')"));
  await click('#workbench-tools');
  await click('[data-id=modules]');
  await wait('目标项目参考模块',()=>run("document.querySelector('[aria-label=\"M2 固定版本\"]')?.options.length===2"));
  const pinned=await run(`(()=>{document.querySelector('[aria-label=模块名称关键词]').value='APFixtureSupply';
    const s=document.querySelector('[aria-label="M2 固定版本"]');s.selectedIndex=1;
    s.dispatchEvent(new Event('change',{bubbles:true}));return s.value;})()`);
  await button('.module-library','比较组合方案');
  await expect('M1 未找到模块');
  await button('.module-library','查找参考方案');
  await expect('先查本地参考');
  await click('[data-id=modules]');
  await button('.module-library','工作区共享');
  await wait('共享版本',()=>run("document.querySelector('.module-entries summary')?.innerText.includes('APFixtureSupply')"));
  await click('.module-entries summary');
  await button('.module-library','导入本项目');
  await expect('已导入 APFixtureSupply');
  await wait('两个模块可选',()=>run("document.querySelector('[aria-label=\"M1 固定版本\"]')?.options.length===3"));
  assert.equal(await run("document.querySelector('[aria-label=\"M1 固定版本\"]').value"),'');
  await button('.module-library','填入 M1 并重新比较');
  await expect('优选方案');
  assert.equal(await run("document.querySelector('[aria-label=\"M2 固定版本\"]').value"),pinned);
  await button('.module-library','保存候选网表');
  await expect('candidates/design-');
  const candidates=join(target,'candidates');
  const dirs=readdirSync(candidates).filter(n=>n.startsWith('design-'));
  assert.equal(dirs.length,1);
  const dest=join(candidates,dirs[0]);
  assert.deepEqual(readdirSync(dest).sort(),['bom.json','design.enet.json','design.topology.json','review.json']);
  const review=JSON.parse(readFileSync(join(dest,'review.json'),'utf8'));
  assert.equal(review.authorized,false);
  assert.equal(review.candidate.sources.M1.origin.project,'另一个项目');
  assert.equal(review.candidate.sources.M2.origin.kind,'reference');
  assert.equal(review.candidate.sources.M2.id,pinned);
  assert.equal(review.candidate.verification.pins,4);
  assert.equal(readFileSync(join(folder,'pcb','supply.epcb2'),'utf8'),data);
  assert.equal(existsSync(join(target,'checks','ap-source.json')),false);
  console.log('PASS AP desktop: select → register → consent → import → compare → publish and verify files');
}

try {
  await exerciseWorkbench();
} catch (e) {
  console.log('FAIL',e.stack||String(e));
  if(socket?.readyState===1) console.log(await run('document.body.innerText.slice(-600)').catch(String));
  throw e;
} finally {
  gateway.close();
  mcp.close();
  socket?.close();
  const running=()=>app.pid && app.exitCode===null && app.signalCode===null;
  try {
    if(running()){
      // The portable EXE owns no editor window. Close its exact child before the
      // launcher, or the shell and WebView2 can hold the isolated root indefinitely.
      execFileSync('powershell.exe',['-NoProfile','-NonInteractive','-Command',`
        $ErrorActionPreference='Stop'
        $parent=Get-Process -Id ${app.pid} -ErrorAction SilentlyContinue
        if(!$parent){exit 0}
        if($parent.Path -ne $env:REDA_TEST_EXE){throw 'Unexpected launcher'}
        $windows = if($parent.ProcessName -eq 'reda-shell'){$parent}else{
          Get-CimInstance Win32_Process -Filter "ParentProcessId=${app.pid} AND Name='reda-shell.exe'" |
            ForEach-Object {Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue} |
            Where-Object {$_.StartTime -ge $parent.StartTime}
        }
        foreach($window in $windows){
          if($window.HasExited){continue}
          $null=$window.CloseMainWindow()
          if(!$window.WaitForExit(2500)){
            if($env:REDA_CANVAS_DESKTOP -eq '1'){throw 'Canvas test window is still open'}
            Stop-Process -InputObject $window -Force -ErrorAction SilentlyContinue
            if(!$window.WaitForExit(3000)){throw 'Fixture window is still open'}
          }
        }`],{env:{...env,REDA_TEST_EXE:exe},windowsHide:true,timeout:12000});
      for(let i=0;i<20 && running();i++)await pause(100);
      if(running() && env.REDA_CANVAS_DESKTOP!=='1')app.kill();
      for(let i=0;i<20 && running();i++)await pause(100);
      assert.ok(!running(),'测试启动器未退出');
    }
  } finally {
    process.off('exit',cleanup);
    await finishCleanup();
    assert.ok(!existsSync(root),'测试临时目录仍存在');
  }
}
