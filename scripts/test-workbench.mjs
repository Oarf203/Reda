// Windows, Node 22+. Drive only the WebView2 instance created for this test.
import {spawn, execFileSync} from 'node:child_process';
import {mkdtempSync, mkdirSync, writeFileSync, readFileSync, rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {createServer} from 'node:http';
import {join, resolve} from 'node:path';
import {setTimeout as pause} from 'node:timers/promises';
import assert from 'node:assert/strict';

const root = mkdtempSync(join(tmpdir(),'reda-ui-'));
const profile = join(root,'webview');
const manifest = join(root,'fixture.eprj3');
mkdirSync(join(root,'pcb'));
writeFileSync(manifest,JSON.stringify({format:'folder'}));
const pcb = join(root,'pcb','sample.epcb2');
const encode = rows => rows.map(([type,id,body])=>`${JSON.stringify({type,id})}||${JSON.stringify(body)}|`).join('\n');
const ref = ['ATTR','attr',{key:'Designator',parentId:'u',value:'U2'}];
const original = encode([['DOCHEAD','',{docType:'PCB',uuid:'pcb1'}],['META','',{board:'board1'}],
  ['COMPONENT','u',{x:12,y:20,angle:0,layerId:1,attrs:{'Unique ID':'i2'}}],ref,
  ['PAD_NET',JSON.stringify(['PAD_NET','u','3','pad']),{padNet:'VCC'}]]);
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
const probes = [];
let changeWhileAnswering = false;
let holdReply;
const gateway = createServer(async (req,res)=>{
  let body='';
  for await (const chunk of req) body+=chunk;
  probes.push({url:req.url,body:JSON.parse(body)});
  res.writeHead(200,{'Content-Type':'application/json'});
  const request = probes.at(-1).body;
  const probe = request.tools?.some(t=>t.name==='reda_probe');
  const content = request.messages.at(-1).content;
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
const env = {...process.env,REDA_E2_FIXTURE:'fixture-test-only',NO_PROXY:'127.0.0.1',
  REDA_PROJECTS:join(root,'projects'),REDA_CONFIG_HOME:join(root,'settings'),
  WEBVIEW2_USER_DATA_FOLDER:profile,WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS:'--remote-debugging-port=0'};
const exe = resolve(process.argv[2] || 'shell/target/release/reda-shell.exe');
const app = spawn(exe,[],{env});
let socket, id = 0;
async function wait(label, test) {
  const until = Date.now()+15000;
  while (Date.now()<until) {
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
  await wait(text,()=>run(`document.body.innerText.includes(${JSON.stringify(text)})`));
  console.log('PASS',text);
}
const click = selector => run(`document.querySelector(${JSON.stringify(selector)}).click()`);
try {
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
  await wait('工作台加载完成',()=>run(`document.readyState==='complete' && !!document.body`));
  await expect('工程与时间线');
  await run(`document.querySelector('#create input').value='临时验证';document.querySelector('#create').requestSubmit()`);
  await expect('架构选型');
  await wait('临时项目已选中',()=>run(`document.querySelector('.lead-row[aria-current=true]') && !!document.querySelector('.chat-composer') && typeof document.querySelector('#workbench-tools').onclick==='function'`));
  await click('#workbench-tools');
  await wait('工程窗口已打开',()=>run(`!!document.querySelector('#manager[open] .operations')`));
  await expect('暂无执行记录');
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
  const imported = join(env.REDA_PROJECTS,'临时验证','engineering','fixture','sch','timer.esch2');
  writeFileSync(imported,page.replace('"i2"','"other"'));
  await run(`document.querySelector('[aria-label=工程查询]').value='U2'`);
  await click('.query button');
  await expect('属性冲突：实例');
  assert.equal(readFileSync(sheet,'utf8'),page);
  console.log('PASS: scoped index, library lookup, conflict after sheet edit, source unchanged');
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
  assert.equal(await run(`document.querySelector('[name=stream]').value`),'false');
  assert.equal(await run(`document.querySelector('[name=batch_reads]').value`),'true');
  assert.equal(probes[0].body.tool_choice.disable_parallel_tool_use,true);
  await click('#cancel-provider');
  await click('#provider-list .provider-card footer button:nth-child(3)');
  await expect('发送给 local demo');
  await click('#dismiss');
  await click('.builtin-row[data-stage=P6]');
  await expect('工序代理');
  await wait('代理可用',()=>run(`!!document.querySelector('.chat-composer button:not(:disabled)')`));
  await run(`document.querySelector('.chat-composer textarea').value='核对 U2.3 和 U2.8 的网络'`);
  await click('.chat-composer button');
  await expect('工具调用 2 次');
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
  assert.equal(probes.length,5);
  assert.equal(await run(`document.body.innerText.split('U2.3 接 VCC').length-1`),1);
  await run(`Array.from(document.querySelectorAll('.tool-trace > summary')).at(-1).click()`);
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
} catch (e) {
  if(socket?.readyState===1) console.error(await run('document.body.innerText.slice(-600)'));
  throw e;
} finally {
  gateway.close();
  socket?.close();
  if(app.exitCode===null) execFileSync('powershell.exe',['-NoProfile','-Command',
    `$p=Get-Process -Id ${app.pid}; if(!$p.MainWindowHandle.ToInt64()){$p=Get-CimInstance Win32_Process -Filter 'ParentProcessId=${app.pid}' | Where-Object Name -eq 'reda-shell.exe' | ForEach-Object {Get-Process -Id $_.ProcessId}}; if($p){$null=$p.CloseMainWindow();$null=$p.WaitForExit(5000)}`]);
  for (let attempt=0; attempt<30; attempt++) {
    try {rmSync(root,{recursive:true,force:true});break;}
    catch(e) {
      if (attempt===29) console.warn('WebView2 cache still in use:',root);
      else await pause(200);
    }
  }
}
