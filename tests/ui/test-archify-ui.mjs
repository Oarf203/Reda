// node --test tests/ui/test-archify-ui.mjs tests/ui/test-chat.mjs
// All projects, streams, clipboard operations and dashboard calls are in-memory fixtures.
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {Script} from 'node:vm';
import {setImmediate as flush} from 'node:timers/promises';

const read=file=>readFileSync(new URL('../../ui/'+file,import.meta.url),'utf8');
const source=['state','controls','chat/tool-progress','chat/archify','chat/chat-actions','chat/turn-deliveries','chat/turn-inspector','chat/chat-history','chat/chat','workspace/workbench']
  .map(name=>read(name+'.js')).join('\n');
const script=new Script(source+`
workbench.tabs=workbench.poll=()=>{};
function select(project,stage=''){
  selectedProject=project;selectedStage=stage;
  if(!folders.has(project))folders.set(project,{data:{stages:[]}});
}
({select,folders,readableChatText,
  mount(root,project,stage){
    select(project,stage);
    root.replaceChildren();
    el('div','',root).className='chat-toolbar';
    renderAssistant(root,project,stage||'project',el('div','',root));
  },
  render(node,answer,steps){workbench.answer(node,{answer,steps});}
})`);

class Element {
  children=[];attrs={};style={};dataset={};text='';value='';open=false;
  constructor(tag){this.tag=tag;}
  get isConnected(){return this.tag==='root'||!!this.parent?.isConnected;}
  get textContent(){return this.text+this.children.map(n=>n.textContent).join('');}
  set textContent(text){this.replaceChildren();this.text=String(text);}
  set innerHTML(_){assert.fail('不得插入 HTML');}
  setAttribute(key,value){this.attrs[key]=value;}
  remove(){
    if(this.parent)this.parent.children.splice(this.parent.children.indexOf(this),1);
    this.parent=null;
  }
  insertBefore(node,ref){
    if(typeof node==='string')node=Object.assign(new Element('text'),{text:node});
    if(node.tag==='fragment'){
      for(const item of [...node.children])this.insertBefore(item,ref);
      return;
    }
    node.remove();node.parent=this;
    this.children.splice(ref?this.children.indexOf(ref):this.children.length,0,node);
  }
  append(node){this.insertBefore(node);}
  add(node){this.append(node);}
  prepend(node){this.insertBefore(node,this.children[0]);}
  replaceChildren(...nodes){
    this.text='';
    for(const child of this.children)child.parent=null;
    this.children=[];
    for(const node of nodes)this.append(node);
  }
  querySelectorAll(key){
    return this.children.flatMap(c=>[
      ...(c.tag===key||c.className?.split(' ').includes(key.slice(1))&&key.startsWith('.')?[c]:[]),
      ...c.querySelectorAll(key)]);
  }
  querySelector(key){return this.querySelectorAll(key)[0];}
  button(label){return this.querySelectorAll('button').find(b=>b.text===label);}
  click(){assert.ok(this.isConnected&&!this.disabled&&!this.hidden,this.text);return this.onclick();}
  input(text){this.value=text;this.oninput();}
  showModal(){assert.ok(this.isConnected);this.open=true;}
  close(){this.open=false;this.onclose();}
  focus(){}
}

const workflow={type:'workflow',title:'供电检查',nodes:[{id:'a',label:'输入'},{id:'b',label:'负载'}],
  edges:[{from:'a',to:'b',label:'供电'}]};
const architecture={type:'architecture',title:'结构',nodes:[{id:'A-1',label:'控制',note:'U2.3'},{id:'B_2',label:'输出'}],
  edges:[{from:'A-1',to:'B_2'}]};
const fence=(spec=workflow)=>'```archify\n'+JSON.stringify(spec,null,2)+'\n```';
const table='| 位号 | 说明 |\n| :--- | ---: |\n| U2.3 | <img src=x> |';
const svg='<?xml version="1.0" encoding="UTF-8"?>\n<svg xmlns="http://www.w3.org/2000/svg"><text>供电 #1</text></svg>';

function fixture({turns=[],receipts=[],model=''}={}){
  const root=new Element('root'),calls=[],copies=[],locations=[];
  const thread={segment:{number:1,start_id:0},agent:{effective:model},sections:[],turns,receipts};
  const ui={root,calls,copies,locations,thread};
  function el(tag,text,parent){
    const node=new Element(tag);node.textContent=text;parent.append(node);return node;
  }
  const api=script.runInNewContext({
    document:{createElement:tag=>new Element(tag),createDocumentFragment:()=>new Element('fragment')},
    Option:class extends Element{constructor(text,value){super('option');this.text=text;this.value=value;}},
    $:()=>new Element('button'),el,performance,EventTarget,CustomEvent,
    labels:{pending:'待开始',passed:'通过',running:'运行中'},displayStage:(_,stage)=>stage,
    config:{active:model,profiles:model?{[model]:{}}:{}},drawingTools:{locate:(...args)=>locations.push(args)},
    navigator:{clipboard:{writeText:async raw=>copies.push(raw)}},
    invoke:async(action,project,stage,raw)=>{
      if(action==='thread')return structuredClone(thread);
      if(action==='archive')return {number:1,turns:ui.archive};
      const data=JSON.parse(raw);
      calls.push({action,project,stage,data});
      if(ui.handle)return ui.handle(action,data);
      if(action==='archify_preview')return {svg,title:data.spec.title,type:data.spec.type};
      if(action==='archify_export')return {path:'图解/供电检查_2.'+data.format};
      throw Error(action);
    },
    setInterval(){},clearInterval(){},
    window:{addEventListener(){},__TAURI__:{core:{Channel:class{},invoke(action,{updates}){
      assert.equal(action,'ask_stream');
      ui.stream={updates,...Promise.withResolvers()};
      return ui.stream.promise;
    }}}}
  });
  api.select('甲');
  ui.api=api;
  ui.render=(answer,steps)=>{const node=el('pre','',root);api.render(node,answer,steps);return node;};
  ui.mount=async(project='甲',stage='')=>{api.mount(root,project,stage);await flush();};
  ui.editor=()=>{
    root.querySelector('.chat-toolbar').button('图解').click();
    return root.querySelector('.archify-editor');
  };
  return ui;
}

test('本地脚本和样式已加载，SVG 只通过 img 展示，原文逐字复制，三种格式仅主动导出',async()=>{
  const index=read('index.html');
  assert.match(index,/<script src="chat\/archify\.js"><\/script>/);
  assert.match(index,/<link rel="stylesheet" href="chat\/archify\.css">/);
  assert.doesNotMatch(read('chat/archify.js'),/innerHTML|outerHTML|insertAdjacentHTML|eval\(|new Function|fetch\(/);
  const ui=fixture();
  const raw=fence().replaceAll('\n','\r\n');
  ui.api.select('甲','P2');
  const node=ui.render('检查 R8\r\n'+raw+'\r\n结束');
  const card=node.querySelector('.archify');
  assert.ok(card);
  assert.match(card.textContent,/仅供说明.*验收/);
  assert.equal(card.querySelector('details').open,false);
  assert.equal(card.querySelector('code').textContent,raw);
  assert.equal(card.querySelector('img'),undefined);
  card.querySelector('details').open=true;
  await card.button('复制原文').click();
  assert.deepEqual(ui.copies,[raw]);
  assert.deepEqual(ui.calls,[]);
  const payload='<svg><script>bad()</script><text>#1 &amp; 图</text></svg>';
  ui.handle=()=>({svg:payload,title:'<i>预览</i>',type:'workflow'});
  await card.button('预览').click();
  assert.deepEqual(ui.calls,[{action:'archify_preview',project:'甲',stage:'P2',data:{spec:workflow}}]);
  assert.equal(card.querySelector('img').src,'data:image/svg+xml;charset=utf-8,'+encodeURIComponent(payload));
  assert.equal(card.querySelector('img').alt,'<i>预览</i>');
  for(const tag of ['svg','script','object','iframe','i'])assert.equal(card.querySelector(tag),undefined);
  card.button('放大查看').click();
  const view=card.querySelector('dialog');
  assert.ok(view.open);
  assert.match(view.textContent,/仅供说明.*验收/);
  assert.equal(view.querySelector('img').src,card.querySelector('img').src);
  view.button('放大').click();
  assert.equal(view.querySelector('img').style.width,'125%');
  view.button('适应宽度').click();view.button('关闭').click();
  assert.ok(!view.isConnected);
  ui.handle=null;
  const select=card.querySelector('select');
  assert.deepEqual(select.children.map(n=>n.value),['svg','html','excalidraw']);
  for(const format of ['svg','html','excalidraw']){
    select.value=format;
    await card.button('导出').click();
    assert.deepEqual(ui.calls.at(-1),{action:'archify_export',project:'甲',stage:'P2',data:{spec:workflow,format}});
    assert.ok(card.textContent.includes('图解/供电检查_2.'+format));
  }
  card.button('收起').click();
  assert.equal(card.querySelector('img'),undefined);
  assert.equal(ui.calls.length,4);
});

test('普通排版不变，保留快照位号，多个图解与表格按原顺序出现，单元格不解释 HTML',async()=>{
  const ui=fixture();
  const board={file:'board',snapshot:'snapshot'};
  const raw='## **检查** R2 和 VCC\n5 * 2 = 10，R_1 ≤ 10 kΩ\n```js\nx = a ** 2\n```';
  assert.equal(ui.render(raw).textContent,ui.api.readableChatText(raw));
  const other='信号 | 备注\n--- | :---:\nA\\|B | `x|y`\n末尾文字';
  const node=ui.render([raw,fence(),table,fence(architecture),other].join('\n'),
    [{tool:'board_query',status:'completed',result:{boards:[board]}}]);
  const cards=node.querySelectorAll('.archify'),tables=node.querySelectorAll('table');
  assert.deepEqual(node.children.map(n=>n.className).filter(name=>name&&name!=='ref-link'),
    ['archify','chat-table','archify','chat-table']);
  assert.equal(tables.length,2);
  assert.deepEqual(tables[0].querySelectorAll('th').map(n=>n.textContent),['位号','说明']);
  assert.deepEqual(tables[0].querySelectorAll('td').map(n=>n.textContent),['U2.3','<img src=x>']);
  assert.deepEqual(tables[1].querySelectorAll('td').map(n=>n.textContent),['A|B','x|y']);
  assert.equal(node.querySelector('img'),undefined);
  assert.ok(node.textContent.endsWith('末尾文字'));
  assert.equal(cards[1].querySelector('.ref-link'),undefined);
  node.button('R2').click();tables[0].button('U2.3').click();
  assert.deepEqual(ui.locations,[['R2',board],['U2.3',board]]);
  await cards[1].button('预览').click();
  assert.deepEqual(ui.calls,[{action:'archify_preview',project:'甲',stage:'project',data:{spec:architecture}}]);
  assert.equal(cards[0].querySelector('img'),undefined);
});

test('普通代码、嵌套示例、未闭合围栏和非表格管道保持原展示，不触发解析或调用',()=>{
  const ui=fixture();
  for(const text of [
    '```json\n'+table+'\n```','~~~ markdown\n'+fence()+'\n'+table+'\n~~~',
    '````md\n'+fence()+'\n'+table+'\n````','```archify\n'+table,
    '```archify-extra\n'+table+'\n```','```archify\n{}\n```尾注',
    '```text\n'+table,'~~~archify\n{}\n~~~','行内 `archify`','U2 | R1\n---\n输入 | 输出',
    '甲 | 乙\n--- | --- | ---\n丙 | 丁','普通文字 a | b || c'
  ]){
    const node=ui.render(text);
    assert.equal(node.textContent,ui.api.readableChatText(text),text);
    assert.equal(node.querySelector('table'),undefined);
    assert.equal(node.querySelector('.archify'),undefined);
  }
  assert.deepEqual(ui.calls,[]);
});

test('用户消息、派单回执、流式与中断保持原样，历史、归档和未同步的最终回答可按需预览',async()=>{
  const answer=table+'\n'+fence();
  const turn={id:3,question:answer,answer};
  const ui=fixture({turns:[turn],receipts:[{origin:1,target:'P4',result:{answer}}],model:'mock'});
  ui.thread.segment.number=2;
  ui.archive=[{...turn,id:1}];
  await ui.mount();
  const messages=ui.root.querySelector('.chat-messages'),composer=ui.root.querySelector('.chat-composer');
  assert.equal(messages.querySelector('.chat-turn').querySelector('pre').textContent,answer);
  assert.equal(messages.querySelectorAll('.archify').length,1);
  assert.equal(messages.querySelectorAll('table').length,1);
  await messages.querySelector('.chat-history').querySelector('button').click();
  assert.equal(messages.querySelectorAll('.archify').length,2);
  const outgoing=messages.querySelector('.chat-outgoing');
  for(const fail of [true,false]){
    composer.querySelector('textarea').input(answer);
    const sent=composer.querySelector('button').click();
    ui.stream.updates.onmessage({delta:answer});
    assert.equal(outgoing.querySelector('.archify'),undefined);
    assert.equal(outgoing.querySelector('table'),undefined);
    if(fail)ui.stream.reject(Error('已中断'));
    else ui.stream.resolve(turn);
    await sent;
    assert.equal(outgoing.querySelectorAll('.archify').length,fail?0:1);
    assert.equal(outgoing.querySelectorAll('table').length,fail?0:1);
  }
  assert.deepEqual(ui.calls,[]);
});

test('未配置模型仍可打开示例，编辑或粘贴 JSON、围栏，预览与导出不影响聊天草稿',async()=>{
  const ui=fixture();await ui.mount();
  const composer=ui.root.querySelector('.chat-composer');
  assert.ok(composer.querySelector('button').disabled);
  composer.querySelector('textarea').input('原草稿');
  const box=ui.editor(),editor=box.querySelector('textarea');
  assert.deepEqual(JSON.parse(editor.value),workflow);
  assert.match(box.textContent,/仅供说明.*验收/);
  assert.deepEqual(ui.calls,[]);
  await box.button('预览').click();
  assert.equal(decodeURIComponent(box.querySelector('img').src.split(',')[1]),svg);
  assert.deepEqual(ui.calls[0],{action:'archify_preview',project:'甲',stage:'project',data:{spec:workflow}});
  editor.input(JSON.stringify(architecture));
  assert.equal(box.querySelector('img'),undefined);
  box.querySelector('select').value='html';
  await box.button('导出').click();
  assert.deepEqual(ui.calls.at(-1),{action:'archify_export',project:'甲',stage:'project',data:{spec:architecture,format:'html'}});
  assert.match(box.textContent,/供电检查_2\.html/);
  editor.input(fence(architecture));
  assert.doesNotMatch(box.textContent,/供电检查_2/);
  await box.button('预览').click();
  assert.deepEqual(ui.calls.at(-1).data,{spec:architecture});
  box.button('恢复示例').click();
  assert.deepEqual(JSON.parse(editor.value),workflow);
  box.button('关闭').click();
  assert.equal(composer.querySelector('textarea').value,'原草稿');
  assert.equal(ui.stream,undefined);
});

test('载入当前目录顺序及状态快照，不推断依赖，工序重排和长文本可安全处理',async()=>{
  const ui=fixture();await ui.mount('甲','P3');
  const box=ui.editor(),editor=box.querySelector('textarea'),load=box.button('载入本项目工序');
  load.click();
  assert.match(box.textContent,/暂无/);
  assert.deepEqual(JSON.parse(editor.value),workflow);
  const data=ui.api.folders.get('甲').data;
  data.stages=[
    {id:'P3',number:'P1',name:'电源',status:'running',requires:['P9']},
    {id:'P9',number:'P2',name:'布线',status:'passed'},
    {id:'P1',number:'P3',name:'器件',status:'pending'}
  ];
  load.click();
  const spec=JSON.parse(editor.value);
  assert.equal(spec.type,'workflow');assert.match(spec.title,/甲/);
  assert.deepEqual(spec.nodes,[
    {id:'P3',label:'P1 电源',note:'运行中'},{id:'P9',label:'P2 布线',note:'通过'},
    {id:'P1',label:'P3 器件',note:'待开始'}
  ]);
  assert.deepEqual(spec.edges,[{from:'P3',to:'P9'},{from:'P9',to:'P1'}]);
  assert.match(box.textContent,/目录顺序.*状态快照.*依赖.*验收/);
  assert.deepEqual(ui.calls,[]);
  data.stages.reverse();
  await box.button('预览').click();
  assert.deepEqual(ui.calls[0],{action:'archify_preview',project:'甲',stage:'P3',data:{spec}});
  data.stages.push({id:'无效',number:'4',name:'<器件>\n\u202e\u2068'+'甲'.repeat(49),status:'\u2069'},
    {id:'stage_1',number:'5',name:'测试',status:'pending'});
  load.click();
  const update=JSON.parse(editor.value);
  assert.equal(update.nodes[0].id,'P1');
  assert.equal(update.nodes[4].id,'stage_1');
  assert.match(update.nodes[3].id,/^[A-Za-z][A-Za-z0-9_-]{0,31}$/);
  assert.notEqual(update.nodes[3].id,'stage_1');
  assert.doesNotMatch(update.nodes[3].label,/[<>\n\u202e\u2068]/);
  assert.equal(update.nodes[3].note,'未知');
  assert.equal(editor.selectionStart,0);
  assert.equal([...update.nodes[3].label].length,32);
  assert.equal(box.querySelector('img'),undefined);
  data.stages=Array(33).fill(data.stages[0]);
  load.click();assert.match(box.textContent,/32/);
  assert.deepEqual(JSON.parse(editor.value),update);
  assert.equal(ui.calls.length,1);
});

test('错误原文可回看，规格非法时本地拦截，节点、边及 Unicode 文本上限可用',async()=>{
  const ui=fixture();await ui.mount();
  const invalid='```archify\n{bad}\n```';
  const card=ui.render(invalid).querySelector('.archify');
  await card.button('预览').click();
  assert.ok(card.querySelector('details').open);
  assert.equal(card.querySelector('code').textContent,invalid);
  assert.match(card.textContent,/JSON/);
  const box=ui.editor(),editor=box.querySelector('textarea');
  const max={type:'architecture',title:'图'.repeat(48),
    nodes:Array.from({length:32},(_,i)=>({id:'A'+String(i).padStart(31,'0'),label:'🧩'.repeat(32),note:'注'.repeat(48)})),
    edges:[]};
  max.edges=Array.from({length:64},(_,i)=>({from:max.nodes[i%32].id,to:max.nodes[(i+1+Math.floor(i/32))%32].id,label:'边'.repeat(24)}));
  for(const change of [
    {type:'script'},{nodes:[]},{nodes:Array(33).fill(workflow.nodes[0])},{edges:Array(65).fill(workflow.edges[0])},
    {title:undefined},{title:''},{title:'题'.repeat(49)},{title:'<b>'},{title:'换\n行'},
    {path:'额外字段'},{nodes:[{...workflow.nodes[0],url:'额外字段'},workflow.nodes[1]]},
    {edges:[{...workflow.edges[0],style:'额外字段'}]},
    {nodes:[{...workflow.nodes[0],note:'  '},workflow.nodes[1]]},{edges:[{from:'a',to:'b',label:''}]},
    ...['\u0001','\u007f','\u2028','\u2029','\u202a','\u202e','\u2066','\u2069','\ud800','\udfff'].map(c=>({title:'图'+c+'示'})),
    {nodes:[{id:'0',label:'a'}]},{nodes:[{id:'A'.repeat(33),label:'a'}]},
    {nodes:[{id:'a',label:'a'.repeat(33)}]},{nodes:[{id:'a',label:'a',note:'注'.repeat(49)}]},
    {nodes:[{id:'a',label:'a',note:'<'}]},{nodes:[workflow.nodes[0],workflow.nodes[0]]},
    {edges:[{from:'a',to:'x'}]},{edges:[{from:'a',to:'b',label:'边'.repeat(25)}]}
  ]){
    editor.input(JSON.stringify({...workflow,...change}));
    await box.button('导出').click();
    assert.match(box.textContent,/导出失败/);
  }
  assert.deepEqual(ui.calls,[]);
  editor.input(JSON.stringify(max));
  await box.button('预览').click();
  assert.deepEqual(ui.calls[0].data.spec,max);
});

test('异常可重试，编辑使迟到的预览失效，重复点击不重复写入，切换或重建项目后旧操作失效',async()=>{
  const ui=fixture();await ui.mount('甲','P1');
  const box=ui.editor(),input=box.querySelector('textarea'),card=ui.render(fence()).querySelector('.archify');
  const gate=Promise.withResolvers();
  ui.handle=()=>gate.promise;
  const pending=box.button('预览').click();
  await box.button('预览').onclick();
  assert.equal(ui.calls.length,1);
  input.input(JSON.stringify(architecture));
  ui.handle=()=>{throw Error('模拟后端错误');};
  await box.button('预览').click();
  assert.match(box.textContent,/模拟后端错误/);
  ui.handle=null;
  await box.button('预览').click();
  gate.resolve({svg,title:'旧图'});await pending;
  assert.equal(box.querySelectorAll('img').length,1);
  assert.equal(box.querySelector('img').alt,architecture.title);
  const late=Promise.withResolvers();
  ui.handle=()=>late.promise;
  const exporting=card.button('导出').click();
  await card.button('导出').onclick();
  assert.equal(ui.calls.length,4);
  ui.api.select('甲','P2');
  await box.button('导出').onclick();
  ui.api.select('乙','P1');
  ui.api.folders.get('乙').data.stages=[{id:'X',name:'乙专属'}];
  box.button('载入本项目工序').onclick();
  assert.deepEqual(JSON.parse(input.value),architecture);
  late.resolve({path:'旧导出.svg'});await exporting;
  assert.doesNotMatch(card.textContent,/旧导出/);
  ui.api.select('甲','P1');ui.api.folders.set('甲',{data:{stages:[]}});
  await box.button('导出').onclick();
  await ui.mount('乙','P1');
  await box.button('导出').onclick();
  assert.equal(ui.calls.length,4);
  assert.doesNotMatch(ui.root.textContent,/旧图|旧导出/);
});
