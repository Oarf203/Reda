// node tests/ui/test-gateway.mjs — local DOM and desktop stubs only, no EDA or project access.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import {Script} from 'node:vm';

const read=file=>readFileSync(new URL('../../ui/'+file,import.meta.url),'utf8');
const html=read('index.html'), js=read('engineering/gateway.js');
const script=new Script(js,{filename:'ui/engineering/gateway.js'});
const binding='opaque-session', project='测试工程', stage='P4';
const board={file:'engineering/demo/pcb/main.epcb2',manifest:'engineering/demo/main.eprj3',snapshot:'a'.repeat(64)};
const other={...board,file:'candidates/rev/pcb/main.epcb2',manifest:'candidates/rev/main.eprj3',snapshot:'b'.repeat(64)};
const ir='c'.repeat(64);
const png='data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=';
const reply=(action,extra={})=>({action,channel:'Gateway',status:'observation',binding,complete:true,
  issues:[],summary:{document:'pcb'},items:[],next:'',...extra});

class Element {
  children=[]; dataset={}; checked=false; open=false; value=''; inner='';
  constructor(tag='div',start=''){
    this.tag=tag;
    this.hidden=/\shidden\b/.test(start);
    this.disabled=/\sdisabled\b/.test(start);
    this.value=this.defaultValue=/\svalue="([^"]*)"/.exec(start)?.[1]??'';
  }
  append(node){this.children.push(node);}
  replaceChildren(){this.children=[];this.inner='';if(this.tag==='select')this.value='';}
  set textContent(value){this.replaceChildren();this.inner=String(value);}
  get textContent(){return this.inner+this.children.map(node=>node.textContent).join('');}
  set innerHTML(_){assert.fail('不得把回执当作 HTML');}
  get selectedOptions(){return this.children.filter(n=>n.value===this.value);}
  get options(){return this.children;}
  get valueAsNumber(){return this.value===''?NaN:Number(this.value);}
  removeAttribute(key){delete this[key];}
  showModal(){this.open=true;}
  close(){this.open=false;this.onclose();}
  click(){if(!this.disabled&&!this.hidden)return this.onclick();}
  check(value=true){assert.ok(!this.disabled);this.checked=value;return this.onchange();}
  select(value){
    assert.ok(!this.disabled&&this.children.some(n=>n.value===value&&!n.disabled),'缺少或不可选：'+value);
    this.value=value;
    return this.onchange();
  }
}

function panel({documentType='pcb',current=project,prior,rows=[board]}={}){
  const nodes={}, events={}, calls=[], local=[], replies=[];
  for(const match of html.matchAll(/<(\w+)\b[^>]*\sid="(open-gateway|gateway|gw-[\w-]+|drawing|dv-board)"[^>]*>/g)){
    const [start,tag,id]=match;
    assert.ok(!nodes[id],'重复的 ID '+id);
    const node=nodes[id]=new Element(tag,start);
    if(tag!=='select')continue;
    const body=html.slice(match.index+start.length,html.indexOf('</select>',match.index));
    for(const [,value,label] of body.matchAll(/<option value="([^"]*)">([^<]*)<\/option>/g)){
      const option=new Element('option');
      option.value=value;option.textContent=label;node.append(option);
    }
  }
  const ui={calls,indexCalls:local,replies,events,dialog:nodes.gateway,drawing:nodes.drawing,active:nodes['dv-board']};
  for(const [id,node] of Object.entries(nodes))if(id.startsWith('gw-'))ui[id.slice(3)]=node;
  const states=new Map([[current,{views:{[JSON.stringify([current,stage])]:prior}}]]);
  const listen=(name,fn)=>{events[name]=fn;};
  const invoke=async (name,owner,actor,raw)=>{
    if(name==='gateway'){
      assert.deepEqual([owner,actor],['','']);
      const payload=JSON.parse(raw);
      calls.push(payload);
      const response=replies.shift();
      if(response instanceof Error)throw response;
      return response??reply(payload.action,{summary:{document:documentType}});
    }
    local.push([name,owner,actor,raw]);
    if(name==='project_index')return {boards:rows};
    if(name==='design_model')return ui.model??{snapshot:ir};
    throw Error('不支持的本地动作');
  };
  script.runInNewContext({document:{getElementById:id=>nodes[id],createElement:tag=>new Element(tag),
    addEventListener:listen},window:{addEventListener:listen},selectedProject:current,selectedStage:stage,
    setTimeout:(fn,ms)=>{assert.equal(ms,600000);events.expire=fn;return fn;},
    clearTimeout:id=>{if(events.expire===id)delete events.expire;},
    workbench:{states},invoke});
  ui.open=()=>nodes['open-gateway'].click();
  ui.start=async()=>{ui.consent.check();await ui.connect.click();assert.equal(ui.tools.hidden,false);};
  ui.open();
  return ui;
}

test('折叠设置入口、风险提示、环境变量和内存边界',()=>{
  assert.match(html,/<details id="workspace-settings"[^>]*>[^]*?id="open-gateway" aria-controls="gateway"[^]*?<\/details>/);
  assert.doesNotMatch(html.match(/<div id="project-strip">.*<\/div>/)[0],/open-gateway/);
  assert.match(html,/href="engineering\/gateway\.css"/);
  assert.match(html,/src="engineering\/gateway\.js"/);
  const block=html.match(/<dialog id="gateway"[^]*?<\/dialog>/)[0];
  assert.match(block,/不授权验收通过/);
  assert.match(block,/环境变量.*REDA_GATEWAY_TOKEN/);
  assert.match(block,/点击“读取”后.*保存对话框.*临时预览.*激活图页.*不指定保存路径.*不自动读取保存文件/);
  assert.match(block,/检索词可能发送到嘉立创系统库/);
  assert.match(block,/启动飞线计算/);
  assert.match(block,/按需运行本机 CLI.*隔离副本/);
  assert.doesNotMatch(block,/<input[^>]*(?:password|token|key)/i);
  assert.doesNotMatch(js,/\b(?:fetch|localStorage|sessionStorage|indexedDB|XMLHttpRequest|WebSocket|sendBeacon|clipboard|innerHTML)\b/);
});

test('打开不访问编辑器，授权与端口校验后才连接；原理图和 PCB 分别预选',async()=>{
  for(const [kind,preset,port] of [['pcb','pcb',49800],['sch','schematic',49809]]){
    const ui=panel({documentType:kind});
    assert.equal(ui.port.value,'49800');
    assert.ok(ui.tools.hidden&&ui.connect.disabled);
    ui.connect.onclick();ui.read.onclick();
    ui.consent.check();
    for(const bad of ['','49799','49810','49800.1','4980e1']){
      ui.port.value=bad;ui.connect.click();assert.match(ui.error.textContent,/端口/);
    }
    assert.deepEqual(ui.calls,[]);
    ui.port.value=String(port);await ui.connect.click();
    assert.equal(ui.action.value,preset);
    const unavailable=kind==='pcb'?'schematic':'pcb';
    assert.ok(ui.action.options.find(n=>n.value===unavailable).disabled);
    assert.ok(ui.port.disabled&&ui.consent.disabled);
    assert.deepEqual(ui.calls,[{action:'connect',port,consent:true}]);
    assert.deepEqual(ui.indexCalls,[]);
    await ui.read.click();
    assert.deepEqual(ui.calls[1],{action:preset,port,binding});
    ui.disconnect.click();
    assert.ok(ui.tools.hidden&&ui.connect.disabled&&!ui.consent.checked);
    assert.equal(ui.calls.length,2);
  }
});

test('只读白名单、检索词、未布通提示及无关字段隔离',async()=>{
  const ui=panel();await ui.start();
  assert.equal(ui.action.children.length,14);
  for(const action of ['devices','footprints','models3d']){
    ui.action.select(action);
    assert.ok(!ui.library.hidden&&!ui.query.hidden);
    const count=ui.calls.length;
    ui.query.value='  ';ui.read.click();assert.equal(ui.calls.length,count);
    ui.query.value='  C123  ';await ui.read.click();
    assert.deepEqual(ui.calls.at(-1),{action,binding,port:49800,query:'C123'});
  }
  const sch=panel({documentType:'sch'});await sch.start();
  for(const [view,actions] of [[ui,['pcb','stackup','drc','unrouted']],[sch,['schematic','erc','netlist']]]){
    for(const action of actions){
      view.action.select(action);
      assert.equal(view.ratlines.hidden,action!=='unrouted');
      assert.ok(view.library.hidden&&view.query.hidden);
      await view.read.click();
      assert.deepEqual(view.calls.at(-1),{action,port:49800,binding});
    }
  }
  const count=ui.calls.length;
  for(const name of ['eda_script','eda_call','write','connect','constructor','render','netlist']){
    ui.action.value=name;ui.read.onclick();
  }
  assert.equal(ui.calls.length,count);
});

test('三类画面均须逐次勾选再点击读取，切换动作不能沿用授权',async()=>{
  for(const action of ['screenshot','preview3d','render']){
    const ui=panel({documentType:action==='render'?'sch':'pcb'});await ui.start();
    ui.action.select('screenshot');ui['view-consent'].check();
    ui.action.select(action);
    assert.equal(ui.visual.hidden,false);
    assert.equal(ui.crop.hidden,action!=='screenshot');
    const count=ui.calls.length;
    assert.ok(ui.read.disabled&&!ui['view-consent'].checked);
    ui.read.onclick();ui['view-consent'].check();
    assert.equal(ui.calls.length,count);
    ui.replies.push(reply(action,{image:png}));
    await ui.read.click();
    assert.deepEqual(ui.calls.at(-1),{action,port:49800,binding,viewConsent:true});
    assert.equal(ui.image.src,png);
    assert.ok(ui.read.disabled&&!ui['view-consent'].checked);
    ui.read.onclick();assert.equal(ui.calls.length,count+1);
    ui['view-consent'].check();
    const plain=action==='render'?'schematic':'pcb';
    ui.action.select(plain);
    assert.ok(ui.visual.hidden&&!ui.image.src);
    await ui.read.click();
    assert.deepEqual(ui.calls.at(-1),{action:plain,port:49800,binding});
  }
});

test('局部百分比必须有效且只用于截图，画面拒绝外链及非 PNG',async()=>{
  const ui=panel();await ui.start();
  ui.action.select('screenshot');ui.local.check();assert.ok(!ui.region.hidden);
  ui['view-consent'].check();
  const region=(...values)=>['x','y','w','h'].forEach((key,i)=>{ui[key].value=String(values[i]);});
  for(const values of [[-1,0,10,10],[0,0,0,10],[0,95,10,10],[100,0,1,1],['',0,10,10]]){
    region(...values);ui.read.click();assert.match(ui.error.textContent,/百分比/);
  }
  assert.equal(ui.calls.length,1);
  region(12.5,20,87.5,80);
  ui.replies.push(reply('screenshot',{image:'https://invalid.example/image.png'}));
  await ui.read.click();
  assert.deepEqual(ui.calls.at(-1),{action:'screenshot',port:49800,binding,viewConsent:true,region:[12.5,20,87.5,80]});
  assert.ok(ui.image.hidden&&!ui.image.src);
  assert.match(ui.issues.textContent,/拒绝/);
  ui.action.select('preview3d');ui['view-consent'].check();
  ui.replies.push(reply('preview3d',{image:'data:image/svg+xml;base64,AAAA'}));await ui.read.click();
  assert.ok(ui.image.hidden&&!ui.image.src&&!('region' in ui.calls.at(-1)));
});

test('交叉核对只采用本地索引，板路径与板快照、清单与 IR 分别绑定',async()=>{
  const ui=panel({rows:[other,board],prior:{file:board.file,snapshot:'旧快照'}});
  ui.replies.push(reply('connect',{summary:{document:'pcb',source:'foreign.epcb2',snapshot:'错误摘要'}}));
  await ui.start();await ui.action.select('crosscheck');
  assert.deepEqual(ui.indexCalls,[['project_index',project,stage,'index:{"query":"","board_file":""}']]);
  assert.equal(ui.source.value,board.file);
  assert.ok(ui.snapshot.textContent.includes(board.snapshot));
  assert.equal(ui.calls.length,1);
  await ui.read.click();
  assert.deepEqual(ui.calls.at(-1),{action:'crosscheck',port:49800,binding,project,source:board.file,snapshot:board.snapshot});
  await ui.manifest.check();
  assert.deepEqual(ui.indexCalls.at(-1),['design_model',project,stage,JSON.stringify({file:board.file,snapshot:board.snapshot})]);
  assert.ok(ui.snapshot.textContent.includes(ir));
  await ui.read.click();
  assert.deepEqual(ui.calls.at(-1),{action:'crosscheck',port:49800,binding,project,source:board.manifest,snapshot:ir});
  await ui.manifest.check(false);await ui.source.select(other.file);
  await ui.read.click();
  assert.deepEqual(ui.calls.at(-1),{action:'crosscheck',port:49800,binding,project,source:other.file,snapshot:other.snapshot});
  await ui.refresh.click();
  assert.equal(ui.source.value,other.file);
  assert.equal(ui.indexCalls.at(-1)[0],'project_index');
});

test('多板不猜测，缺少有效路径、摘要、项目或 IR 时不调用核对',async()=>{
  for(const opts of [{current:''},{rows:[]},{rows:[board,other]},
    {rows:[{...board,file:'../outside.epcb2'},{...other,snapshot:'缺失'},
      {...board,file:'other/example.epcb2'},{...board,manifest:null}]}]){
    const ui=panel(opts);await ui.start();await ui.action.select('crosscheck');
    assert.ok(ui.read.disabled);ui.read.onclick();assert.equal(ui.calls.length,1);
    if(opts.current==='')assert.deepEqual(ui.indexCalls,[]);
  }
  const ui=panel({rows:[board,other]});
  ui.drawing.open=true;ui.active.value=other.file;
  await ui.start();await ui.action.select('crosscheck');
  assert.equal(ui.source.value,other.file);
  ui.model={snapshot:'仅前缀'};
  await ui.manifest.check();
  assert.ok(ui.read.disabled);
  ui.read.onclick();assert.equal(ui.calls.length,1);
  assert.match(ui.snapshot.textContent,/刷新/);
});

test('过时的本地硬件 IR 回执不覆盖新选板，切换项目清空状态',async()=>{
  const ui=panel({rows:[board,other]});await ui.start();await ui.action.select('crosscheck');
  await ui.source.select(board.file);
  let resolve;
  ui.model=new Promise(done=>{resolve=done;});
  const pending=ui.manifest.check();
  assert.ok(ui.read.disabled);
  await ui.manifest.check(false);await ui.source.select(other.file);
  resolve({snapshot:ir});await pending;
  await ui.read.click();
  assert.equal(ui.calls.at(-1).snapshot,other.snapshot);
  ui.events['reda-selection']();
  assert.ok(ui.tools.hidden&&!ui.consent.checked&&!ui.source.value&&!ui.snapshot.textContent);
});

test('不完整结果标复核，按文本显示诊断和明细，不泄露绑定值',async()=>{
  const ui=panel();await ui.start();ui.action.select('drc');
  ui.replies.push(reply('drc',{complete:false,summary:{passed:null,binding,token:'not-for-ui'},
    items:[{ref:'<b>U1</b>',binding}],issues:['明细截断',binding],next:'独立复核 '+binding}));
  await ui.read.click();
  assert.match(ui.status.textContent,/不完整.*仅观察/);
  assert.match(ui.issues.textContent,/明细截断/);
  assert.match(ui.summary.textContent,/非验收.*未知/);
  assert.match(ui.next.textContent,/独立复核/);
  assert.match(ui.items.textContent,/<b>U1<\/b>/);
  for(const node of [ui.status,ui.summary,ui.items,ui.next,ui.issues])
    assert.doesNotMatch(node.textContent,/opaque-session|not-for-ui|binding/);
});

test('失败、过期、回执错配均清空并强制重新授权，不回显原始错误',async()=>{
  for(const bad of [new Error('失效 '+binding),reply('pcb',{status:'expired'}),reply('pcb',{binding:'other'}),reply('sch')]){
    const ui=panel();await ui.start();
    ui.replies.push(bad);await ui.read.click();
    assert.ok(ui.tools.hidden&&ui.result.hidden&&ui.connect.disabled&&!ui.consent.checked);
    assert.match(ui.error.textContent,/重新授权/);
    assert.ok(!ui.error.textContent.includes(binding)&&!ui.summary.textContent);
    ui.read.onclick();assert.equal(ui.calls.length,2);
  }
});

test('冲突与返回完整性分开显示，连接到期自动清除画面',async()=>{
  const ui=panel();await ui.start();
  ui.replies.push(reply('drc',{status:'CONFLICT',summary:{errorCount:2}}));
  ui.action.select('drc');await ui.read.click();
  assert.match(ui.status.textContent,/返回完整.*存在冲突.*仅观察/);
  ui.action.select('screenshot');ui['view-consent'].check();
  ui.replies.push(reply('screenshot',{image:png}));await ui.read.click();
  assert.equal(ui.image.src,png);
  ui.events.expire();
  assert.ok(ui.tools.hidden&&!ui.consent.checked&&!ui.image.src);
  assert.match(ui.status.textContent,/过期/);
});

test('断开、关闭或离开时清除图片；重复读取和过期异步结果不生效',async()=>{
  const ui=panel();await ui.start();
  ui.action.select('preview3d');ui['view-consent'].check();
  ui.replies.push(reply('preview3d',{image:png}));await ui.read.click();
  assert.equal(ui.image.src,png);
  ui.disconnect.click();assert.ok(!ui.image.src&&ui.image.hidden);
  await ui.start();
  let finish;
  ui.replies.push(new Promise(done=>{finish=done;}));
  const pending=ui.read.click();
  ui.read.onclick();assert.equal(ui.calls.length,4);
  ui.close.click();ui.open();await ui.start();
  finish(reply('pcb',{summary:{ref:'旧记录'}}));await pending;
  assert.ok(!ui.summary.textContent.includes('旧记录'));
  ui.events.pagehide();assert.ok(ui.tools.hidden&&ui.result.hidden);
});
