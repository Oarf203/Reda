// Windows, Node 22+. Drive only the WebView2 instance created for this test.
import {spawn, execFileSync} from 'node:child_process';
import {mkdtempSync, mkdirSync, writeFileSync, readFileSync, rmSync, existsSync} from 'node:fs';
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
let changeWhileAnswering = false;
let holdReply;
const gateway = createServer(async (req,res)=>{
  let body='';
  for await (const chunk of req) body+=chunk;
  probes.push({url:req.url,body:JSON.parse(body),localKey:req.headers['x-api-key']==='fixture-direct-only'});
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
await new Promise((resolve,reject)=>{mcp.once('error',reject);mcp.listen(49809,'127.0.0.1',resolve);});
const env = {...process.env,REDA_E2_FIXTURE:'fixture-test-only',NO_PROXY:'127.0.0.1',
  REDA_GATEWAY_TOKEN:'workbench-test-only',
  REDA_PROJECTS:join(root,'projects'),REDA_CONFIG_HOME:join(root,'settings'),REDA_REFERENCE_ROOTS:library,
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
  // Initial render emits reda-selection and would invalidate a fixture dialog opened too early.
  await wait('工作台加载完成',()=>run(`document.readyState==='complete' && typeof workbench!=='undefined' && !!workbench.interval`));
  await expect('设计工具');
  await wait('产品版本',()=>run("!!document.querySelector('#app-version[title]')"));
  const shownVersion=await run("document.querySelector('#app-version').textContent");
  if(/reda-shell\.exe$/i.test(exe)){
    assert.match(shownVersion,/^开发版 v\d+\.\d+\.\d+/);
  }else{
    const product=execFileSync('powershell.exe',['-NoProfile','-Command',
      '(Get-Item -LiteralPath $env:REDA_TEST_EXE).VersionInfo.ProductVersion'],
      {encoding:'utf8',env:{...process.env,REDA_TEST_EXE:exe},windowsHide:true}).trim();
    assert.equal(shownVersion,'v'+product);
    if(product.includes('+'))assert.equal(await run("document.querySelector('#app-version b').textContent"),'+'+product.split('+')[1]);
    const path=await run("document.querySelector('#app-version').title.split('\\n')[1]");
    assert.equal(resolve(path).toLowerCase(),exe.toLowerCase());
  }
  console.log('PASS: build label and executable',shownVersion);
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
  await wait('绘图预检',()=>run(`document.querySelector('.stage-head details')?.textContent.includes('design.json')`));
  assert.ok(await run(`[...document.querySelectorAll('.stage-head button')].find(b=>b.textContent==='原生绘图').disabled`));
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
  assert.match(readFileSync(join(env.REDA_PROJECTS,'临时验证',svgPath),'utf8'),/需求规格/);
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
  await wait('VCC 网络',()=>run(`document.querySelector('.inspector details summary')?.innerText.includes('VCC')`));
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
  await run(`document.querySelectorAll('.assembly > div input').forEach(i=>i.value='fixture')`);
  await click('.assembly > button:nth-of-type(2)');
  await expect('未找到模块 M1、M2');
  await click('.assembly > summary');
  await run(`(()=>{const s=document.querySelector('.inspector select');s.value='另一个项目';s.dispatchEvent(new Event('change'));})()`);
  await wait('跨项目位置差异',()=>run(`document.querySelector('.inspector')?.innerText.includes('器件 · U2 · 内容不同')`));
  await run(`document.querySelectorAll('.board-pair input').forEach(i=>{i.value='U2';i.dispatchEvent(new Event('input',{bubbles:true}));})`);
  await click('.board-pair ~ button');
  await expect('BLOCKED');
  await click('.inspector section button');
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
  await expect('已生成 refs/refs.md');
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
  execFileSync(env.REDA_PYTHON,['-B','-m','reda.engine.dashboard','import_board','临时验证','project',routing],{env});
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
  if(process.platform==='win32'){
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
    assert.equal(probes.length,callsBeforeStop+1);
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
    const path=join(env.REDA_PROJECTS,reviewProject);
    writeFileSync(join(path,'spec.md'),'测试夹具：双探头温控风扇');
    await run("select('评审测试','P0')");
    await wait('人工评审入口',()=>run("!!document.querySelector('.stage-meta .link')"));
    await click('.stage-meta .link');
    await expect('测试夹具：双探头温控风扇');
    const confirmReview="#manager-body section > button";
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
    assert.equal(existsSync(join(path,'reviews','P1.json')),false);
    await click('#manager-close');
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
    assert.equal(await run("document.querySelectorAll('#manager-body section h3').length"),5);
    assert.equal(probes.length,beforeGrant);
    await click('#manager-close');
    console.log('PASS: explicit one-day draft grant for existing project, no external calls');
  }
  if (env.REDA_CANVAS_DESKTOP==='1') {
    const real=resolve('projects/BREATH-555-R3/BREATH-555-R3/BREATH-555-R3.eprj3');
    const stamp=readFileSync(real);
    execFileSync(env.REDA_PYTHON,['-B','-m','reda.engine.dashboard','import_board','临时验证','project',real],{env});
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
} catch (e) {
  console.log('FAIL',e.stack||String(e));
  if(socket?.readyState===1) console.log(await run('document.body.innerText.slice(-600)').catch(String));
  throw e;
} finally {
  gateway.close();
  mcp.close();
  socket?.close();
  if(app.exitCode===null) execFileSync('powershell.exe',['-NoProfile','-Command',
    `$p=Get-Process -Id ${app.pid}; if(!$p.MainWindowHandle.ToInt64()){$p=Get-CimInstance Win32_Process -Filter 'ParentProcessId=${app.pid}' | Where-Object Name -eq 'reda-shell.exe' | ForEach-Object {Get-Process -Id $_.ProcessId}}; if($p){$null=$p.CloseMainWindow();$null=$p.WaitForExit(5000)}`]);
  for(let i=0;i<10 && app.exitCode===null && app.signalCode===null;i++)await pause(100);
  // CloseMainWindow may dismiss only a dialog. Wait for the child we launched.
  if(app.exitCode===null && app.signalCode===null){
    if(env.REDA_CANVAS_DESKTOP==='1')throw Error('原生联动测试窗口未关闭，请核对会话');
    app.kill();
    for(let i=0;i<50 && app.exitCode===null && app.signalCode===null;i++)await pause(100);
    assert.ok(app.exitCode!==null || app.signalCode!==null,'测试窗口未退出');
  }
  for (let attempt=0; attempt<30; attempt++) {
    try {rmSync(root,{recursive:true,force:true});break;}
    catch(e) {
      if (attempt===29) console.warn('WebView2 cache still in use:',root);
      else await pause(200);
    }
  }
}
