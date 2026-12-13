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
const original = [['DOCHEAD','',{docType:'PCB'}],['COMPONENT','u',{x:12,y:20,angle:0,layerId:1}],
  ['ATTR','attr',{key:'Designator',parentId:'u',value:'U2'}],
  ['PAD_NET',JSON.stringify(['PAD_NET','u','3','pad']),{padNet:'VCC'}]]
  .map(([type,id,body])=>`${JSON.stringify({type,id})}||${JSON.stringify(body)}|`).join('\n');
writeFileSync(pcb,original);
const probes = [];
const gateway = createServer(async (req,res)=>{
  let body='';
  for await (const chunk of req) body+=chunk;
  probes.push({url:req.url,body:JSON.parse(body)});
  res.writeHead(200,{'Content-Type':'application/json'});
  res.end(JSON.stringify({stop_reason:'tool_use',content:[{type:'tool_use',id:'test1',name:'reda_probe',input:{}}],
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
  await expect('工程与时间线');
  await run(`document.querySelector('#create input').value='临时验证';document.querySelector('#create').requestSubmit()`);
  await expect('架构选型');
  await click('#workbench-tools');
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
  await click('[data-id=resume_checks]');
  await expect('checks/voltage.json');
  await click('[data-id=doctor]');
  await expect('离线样例');
  console.log(await run(`document.querySelector('.operations section').innerText`));
  await click('[data-id=evaluate]');
  await expect('3 / 3');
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
    f.base_url.value='${base}/messages';f.protocol.onchange();f.tool_mode.value='native';
    f.stream.value='false';document.querySelector('#model-form').requestSubmit()})()`);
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
  assert.equal(readFileSync(pcb,'utf8'),original);
  console.log('PASS: protocol switch, original unchanged');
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
