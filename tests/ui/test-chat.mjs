// node --test tests/ui/test-chat.mjs — synthetic DOM, profiles, projects and streams only.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import {Script} from 'node:vm';
import {setImmediate as flush} from 'node:timers/promises';

const controls=readFileSync(new URL('../../ui/controls.js',import.meta.url),'utf8');
const source=['state','chat/tool-progress','chat/chat-actions','chat/turn-deliveries','chat/turn-inspector','chat/chat-history','chat/chat','workspace/workbench'].map(name=>
  readFileSync(new URL('../../ui/'+name+'.js',import.meta.url),'utf8')).join('\n');
const script=new Script(controls+'\n'+source+`
workbench.tabs=workbench.poll=()=>{};
({workbench,folders,drafts,pendingThreads,readableChatText,designEvents,config,
  mount(root,project,stage){
    selectedProject=project;selectedStage=stage;
    if(!folders.has(project))folders.set(project,{});
    root.replaceChildren();
    const box=el('section','',root), options=el('section','',root);
    renderAssistant(box,project,stage||'project',options);
    return {box,options};
  }
})`);

class Element {
  children=[];dataset={};attrs={};value='';text='';hidden=false;disabled=false;
  scrollHeight=800;clientHeight=240;scrollTop=560;
  constructor(tag){this.tag=tag;}
  get isConnected(){return this.tag==='root'||!!this.parent?.isConnected;}
  set textContent(value){this.replaceChildren();this.text=String(value);}
  get textContent(){return this.text+this.children.map(node=>node.textContent).join('');}
  set innerHTML(_){assert.fail('不允许把聊天内容作为 HTML');}
  setAttribute(k,v){this.attrs[k]=v;}
  insertBefore(node,before){
    if(typeof node==='string')node=Object.assign(new Element('text'),{text:node});
    if(node.tag==='fragment'){
      for(const child of [...node.children])this.insertBefore(child,before);
      return;
    }
    if(node.parent)node.parent.children.splice(node.parent.children.indexOf(node),1);
    node.parent=this;this.children.splice(before?this.children.indexOf(before):this.children.length,0,node);
  }
  append(node){this.insertBefore(node);}
  prepend(node){this.insertBefore(node,this.children[0]);}
  replaceChildren(...nodes){
    this.text='';for(const node of this.children)node.parent=null;
    this.children=[];for(const node of nodes)this.append(node);
  }
  add(option){this.append(option);}
  querySelectorAll(s){
    return this.children.flatMap(c=>[
      ...(c.tag===s||'.'+c.className===s||s==='time[data-start]'&&c.dataset.start!=null?[c]:[]),
      ...c.querySelectorAll(s)]);
  }
  querySelector(s){return this.querySelectorAll(s)[0];}
  button(label){return this.querySelectorAll('button').find(n=>n.text===label);}
  input(value){this.value=value;this.oninput();}
  click(){assert.ok(this.isConnected&&!this.disabled&&!this.hidden,'按钮不可用 '+this.text);return this.onclick();}
  showModal(){this.open=true;}
  close(){this.open=false;this.onclose?.();}
  remove(){if(this.parent)this.parent.children.splice(this.parent.children.indexOf(this),1);this.parent=null;}
  focus(){}
}
const turn=(id,extra={})=>({id,question:'问题'+id,answer:'答复'+id,provider:'local',model:'fake',...extra});
const thread=(number=1,turns=[])=>({
  segment:{number,start_id:0},turns,receipts:[],agent:{effective:'local',role:'',profile:''},
  sections:['决定'],memory:'',version:0});
const step={tool:'board_query',status:'completed',ms:42,query:'U2.3',
  result:{boards:[{file:'mock.pcb',snapshot:'0123456789abc'}],note:'**原始结果**'}};
const drawing={ref:'U2',file:'mock.pcb',snapshot:'0123456789abc',object:'mock',document:'board'};

function fixture(initial=thread(),hooks={}){
  const root=new Element('root'),calls=[],requests=[],locations=[],progress=[],saved=[],timers=new Set();
  const ui={root,calls,requests,locations,progress,saved,timers,current:initial};
  const body=Object.assign(new Element('root'),{classList:{contains:()=>false},style:{getPropertyValue:()=>''}});
  ui.body=body;
  const api=script.runInNewContext({
    EventTarget,CustomEvent,performance,...hooks,
    config:{active:'local',profiles:{local:{},other:{}}},manager:{open:false},activeTab:'files',
    document:{createElement:tag=>new Element(tag),createDocumentFragment:()=>new Element('fragment'),
      body},
    $:()=>new Element('button'),displayStage:(_,target)=>target,
    Option:class extends Element{constructor(name,value){super('option');this.text=name;this.value=value;}},
    el(tag,text,parent){const node=new Element(tag);node.textContent=text;parent.append(node);return node;},
    drawingTools:{locate:(...args)=>locations.push(args)},
    localStorage:{setItem:(_,v)=>saved.push(v)},
    setInterval(fn){timers.add(fn);return fn;},clearInterval:fn=>timers.delete(fn),
    invoke:async(action,project,stage,raw)=>{
      const data=raw&&JSON.parse(raw);
      calls.push({action,project,stage,data});
      if(ui.handle)return ui.handle(action,project,stage,data);
      if(action==='thread')return structuredClone(ui.current);
      throw Error('未提供模拟返回 '+action);
    },
    window:{addEventListener(){},__TAURI__:{core:{
      Channel:class {},
      invoke(command,{project,stage,artifact,updates,action}){
        assert.equal(command,'ask_stream');
        if(action){
          const data=action==='chat_respond'?JSON.parse(artifact):artifact;
          calls.push({action,project,stage,data});
          ui.actionFrame=frame=>updates.onmessage(frame);
          return ui.handle(action,project,stage,data);
        }
        const next=Promise.withResolvers();
        requests.push({...next,project,stage,request:JSON.parse(artifact),frame:frame=>updates.onmessage(frame)});
        return next.promise;
      }
    }}}
  });
  api.designEvents.addEventListener('progress',e=>progress.push(e.detail));
  ui.api=api;
  ui.open=async(project='A',stage='')=>{
    const {box,options}=api.mount(root,project,stage);
    await flush();
    const composer=box.querySelector('.chat-composer');
    const messages=box.querySelector('.chat-messages');
    const outgoing=messages.querySelector('.chat-outgoing');
    return {box,options,messages,outgoing,question:composer.querySelector('textarea'),
      send:composer.querySelector('button'),once:composer.querySelector('select'),
      retry:outgoing.querySelector('.chat-retry'),more:messages.querySelector('.chat-history').querySelector('button'),
      reload:messages.button('重新加载对话'),citation:composer.querySelector('.citation')};
  };
  return ui;
}

test('连续向前翻页，保留完整问答、位号回链、用量、工具与派单回执',async()=>{
  const data=thread(3,Array.from({length:43},(_,i)=>turn(i+30)));
  data.segment.handoff=JSON.stringify({next:'下一步',summary:'**交接摘要**'});
  data.segment.checkpoint='检查点';
  data.updated_since=['需求A'];
  const ui=fixture(data);
  const older=Array.from({length:21},(_,i)=>turn(i+1));
  older[0]=turn(1,{answer:'## **U2.3** 接 VCC',steps:[step],usage:{prompt:50,window:200,cached:5,run_tokens:80,estimated_cost:0.3}});
  ui.handle=(action,project,stage,payload)=>{
    assert.deepEqual([project,stage],['A','P1']);
    if(action==='thread')return data;
    assert.equal(action,'archive');
    const number=payload.number;
    return number===1?{number,turns:[]}:{number,turns:older,receipts:[
      {id:'job-id',origin:1,target:'P9',task:'核对输入',result:JSON.stringify({answer:'**回执正文**',steps:[step]})}]};
  };
  const {messages,more,options}=await ui.open('A','P1');
  const turns=()=>messages.querySelectorAll('.chat-turn');
  assert.equal(turns().length,20);
  assert.match(messages.textContent,/下一步\n交接摘要\n交接后已更新：需求A\n压缩检查点/);
  assert.match(turns()[0].textContent,/问题53/);
  await more.click();await more.click();
  assert.equal(turns().length,43);assert.equal(ui.calls.length,1);
  await more.click();await more.click();await more.click();
  assert.equal(turns().length,64);
  assert.equal(turns()[0].querySelector('.ref-link').textContent,'U2.3');
  turns()[0].querySelector('.ref-link').click();
  assert.deepEqual(ui.locations[0],['U2.3',step.result.boards[0]]);
  assert.match(turns()[0].textContent,/50 tokens.*80 tokens.*0\.300000/);
  assert.equal(messages.querySelectorAll('.tool-trace').length,2);
  assert.match(messages.textContent,/归档第 1 段本段无已完成问答归档第 2 段第 1 段派单 job-id.*核对输入回执正文/);
  assert.ok(more.parent.hidden);
  assert.deepEqual(ui.calls.slice(1).map(c=>c.data),[{number:2},{number:1}]);
  const group=options.querySelectorAll('details').find(g=>g.textContent==='归档第 2 段');
  group.open=true;await group.ontoggle();await group.ontoggle();
  assert.equal(group.querySelectorAll('.chat-turn').length,20);
  group.button('查看更早消息').click();
  assert.equal(group.querySelectorAll('.chat-turn').length,21);
  assert.equal(ui.calls.length,4);
});

test('交接后旧接口只返回问答时仍可回看本次读到的回执，其他项目没有这份缓存',async()=>{
  const before=thread(1,[turn(2)]);
  before.receipts=[{id:'A-only',origin:1,target:'P1',result:'{"answer":"甲回执"}'}];
  const ui=fixture(before);
  ui.handle=(action,project,stage,data)=>{
    if(action==='thread')return ui.current;
    if(action==='handoff'){
      assert.deepEqual(data,{number:1,last:2,next:'下一段'});
      ui.current=thread(2);ui.current.segment.start_id=2;
      return ui.current.segment;
    }
    assert.equal(action,'archive');
    return {number:1,turns:project==='A'?before.turns:[]};
  };
  const a=await ui.open();
  a.options.querySelectorAll('textarea')[1].value='下一段';
  await a.options.button('交接并新开').click();
  await a.more.click();
  assert.match(a.messages.textContent,/A-only.*甲回执.*问题2/);
  const b=await ui.open('B');await b.more.click();
  assert.doesNotMatch(b.messages.textContent,/A-only|甲回执|问题2/);
  ui.api.workbench.save();
  assert.doesNotMatch(ui.saved[0],/甲回执|A-only/);
});

test('旧段加载失败可重试，重复点击、错段返回、迟到归档都不会混入当前会话',async()=>{
  const ui=fixture(thread(2,[turn(9)]));
  const a=await ui.open();
  const gate=Promise.withResolvers();
  ui.handle=()=>gate.promise;
  const pending=a.more.click();await a.more.onclick();
  assert.equal(ui.calls.length,2);
  gate.resolve({number:3,turns:[turn(101)]});await pending;
  assert.match(a.messages.textContent,/归档段不匹配/);
  assert.doesNotMatch(a.messages.textContent,/问题101/);
  const late=Promise.withResolvers();
  ui.handle=()=>late.promise;
  const request=a.more.click();
  ui.handle=null;ui.current=thread();
  const b=await ui.open('A','P2');
  late.resolve({number:1,turns:[turn(102)]});await request;
  assert.doesNotMatch(b.messages.textContent+a.messages.textContent,/问题102/);
});

test('只清理回答的基础排版，用户输入、代码、运算符、下划线、单位与原始证据不变',async()=>{
  const raw='## **结论**\n- *检查* `U2.3` 和 __VCC__\n> 计算 5 * 2 = 10，R_1 ≤ 10 kΩ，±5%，#42\n```js\nx = a ** 2\n```\n<img src=x>';
  const ui=fixture(thread(1,[turn(1,{question:'### **原始问题**',answer:raw,steps:[step]})]));
  const a=await ui.open();
  const [q,answer,receipt]=a.messages.querySelectorAll('pre');
  assert.equal(q.textContent,'### **原始问题**');
  assert.equal(answer.textContent,'结论\n• 检查 U2.3 和 VCC\n计算 5 * 2 = 10，R_1 ≤ 10 kΩ，±5%，#42\n\nx = a ** 2\n\n<img src=x>');
  assert.equal(answer.querySelector('img'),undefined);
  assert.equal(JSON.parse(receipt.textContent).note,'**原始结果**');
  assert.equal(ui.current.turns[0].answer,raw);
  assert.equal(ui.api.readableChatText('A_B__C_D__E，5*2*3，3.3V / 10mA'),'A_B__C_D__E，5*2*3，3.3V / 10mA');
  const math='> 5 V\n- 0.3 V\n+ 12 V\n2**3**2，a ** b ** c';
  assert.equal(ui.api.readableChatText(math),math);
  assert.equal(ui.api.readableChatText('直接看 `**A**` 和 **B**'),'直接看 **A** 和 B');
  const oldLink=answer.querySelector('.ref-link');
  await ui.open('B');oldLink.onclick();assert.equal(ui.locations.length,0);
});

test('发送立即上屏并清空本轮，切走再切回仍有进度，同文新草稿、引用和记忆编辑不丢失',async()=>{
  const ui=fixture();
  const a=await ui.open('A','P1');
  const text='相同的内容';
  a.question.input(text);a.once.value='other';a.once.onchange();ui.api.workbench.quote(drawing);
  const sent=a.send.click();
  assert.ok(a.send.disabled&&a.once.disabled);
  assert.equal(a.question.value,'');assert.equal(a.citation.textContent,'');
  assert.match(a.messages.textContent,/相同的内容other · 引用 U2等待模型回复/);
  a.question.input(text);await a.send.onclick();
  assert.equal(ui.requests.length,1);
  const req=ui.requests[0];
  assert.deepEqual(req.request,{provider:'local',question:text,once:'other',drawing});
  req.frame({delta:'## **流式进度**'});
  assert.match(a.messages.textContent,/流式进度/);
  const b=await ui.open('B','P1');
  assert.equal(b.question.value,'');b.question.input('项目乙');
  req.frame({tool_progress:{number:1,tool:'read_input',phase:'running'}});
  assert.doesNotMatch(b.messages.textContent,/相同|流式|读取输入/);
  const back=await ui.open('A','P1');
  assert.ok(back.send.disabled);assert.match(back.messages.textContent,/相同的内容.*读取输入/);
  assert.equal(back.question.value,text);
  ui.api.workbench.quote({...drawing,ref:'R9'});
  const notes=back.options.querySelectorAll('textarea')[2];notes.input('编辑中的记忆');
  ui.current=thread(1,[turn(8,{question:text,answer:'完成',steps:[step]})]);
  req.resolve(ui.current.turns[0]);await sent;
  assert.equal(back.question.value,text);assert.equal(notes.value,'编辑中的记忆');
  assert.match(back.citation.textContent,/R9/);
  assert.equal(back.messages.textContent.split(text).length-1,1);
  assert.ok(!back.send.disabled&&back.outgoing.hidden);
  assert.equal(ui.timers.size,0);assert.equal(ui.api.pendingThreads.size,0);
  assert.doesNotMatch(JSON.stringify(ui.progress),/相同|流式进度/);
  assert.equal((await ui.open('B','P1')).question.value,'项目乙');
});

test('断流保留失败原文，手动重试锁定原单次模型与引用，绝不消费异步输入或迟到帧',async()=>{
  const ui=fixture();
  const a=await ui.open();
  a.question.input('原消息');a.once.value='other';ui.api.workbench.quote(drawing);
  const sent=a.send.click(), req=ui.requests[0];
  a.question.input('新消息');ui.api.workbench.quote({...drawing,ref:'R8'});
  req.frame({delta:'部分内容'});
  req.reject(Error('模拟断流'));await sent;
  assert.match(a.messages.textContent,/原消息.*部分内容.*模拟断流/);
  assert.ok(!a.retry.hidden&&!a.retry.disabled);
  assert.equal(ui.requests.length,1);
  const retrying=a.retry.click();a.retry.onclick();
  a.question.input('核对中输入');
  await flush();
  assert.equal(ui.requests.length,2);
  assert.deepEqual(ui.requests[1].request,req.request);
  req.frame({delta:'已过期'});
  assert.doesNotMatch(a.messages.textContent,/已过期/);
  ui.current=thread(1,[turn(12,{question:'原消息',answer:'重试成功'})]);
  ui.requests[1].resolve(ui.current.turns[0]);await retrying;
  assert.equal(a.question.value,'核对中输入');assert.match(a.citation.textContent,/R8/);
  assert.match(a.messages.textContent,/重试成功/);
  assert.equal(ui.requests.length,2);
  assert.equal(ui.progress.filter(e=>e.phase==='finished'&&e.failed).length,1);
});

test('重试复查期间切项目、换段、模型变更、历史已有同文回复都不会重复发送',async()=>{
  for(const change of ['project','segment','model','renamedProfile','committed','otherTurn']){
    const ui=fixture(thread(1,[turn(2,{question:'同文'})]));
    const a=await ui.open();
    a.question.input('同文');
    const sent=a.send.click();ui.requests[0].reject(Error('连接断开'));await sent;
    const gate=Promise.withResolvers();
    ui.handle=()=>gate.promise;
    const retrying=a.retry.click();
    const check=structuredClone(ui.current);
    if(change==='project'){
      ui.handle=null;ui.current=thread();const b=await ui.open('B');b.question.input('乙草稿');
    }
    if(change==='segment')check.segment.number++;
    if(change==='model')check.agent.effective='other';
    if(change==='renamedProfile')ui.api.config.profiles.local.model='changed';
    if(change==='committed')check.turns.push(turn(3,{question:'同文',answer:'已写入'}));
    if(change==='otherTurn')check.turns.push(turn(3));
    gate.resolve(check);await retrying;
    assert.equal(ui.requests.length,1,change);
    if(change==='committed'){assert.ok(a.outgoing.hidden);assert.match(a.messages.textContent,/已写入/);}
    if(change==='project')assert.doesNotMatch(ui.root.textContent,/同文/);
  }
});

test('后台失败按工序找回；迟到的首次加载无法覆盖流结束后的更新',async()=>{
  const ui=fixture();
  const a=await ui.open();a.question.input('主代理原文');
  const sent=a.send.click();
  const other=await ui.open('A','P2');other.question.input('工序草稿');
  ui.requests[0].reject(Error('主代理错误'));await sent;
  assert.doesNotMatch(other.messages.textContent,/主代理错误|主代理原文/);
  const back=await ui.open();
  assert.match(back.messages.textContent,/主代理原文.*主代理错误/);
  const retrying=back.retry.click();await flush();
  const old=Promise.withResolvers();
  ui.handle=()=>old.promise;
  const active=await ui.open();
  active.question.input('最新草稿');
  ui.handle=null;ui.current=thread(1,[turn(1,{question:'主代理原文',answer:'最终答复'})]);
  ui.requests[1].resolve(ui.current.turns[0]);await retrying;
  old.resolve(thread(2,[turn(400)]));await flush();
  assert.match(active.messages.textContent,/最终答复/);
  assert.doesNotMatch(active.messages.textContent,/问题400/);
  assert.equal(active.question.value,'最新草稿');
  assert.equal((await ui.open('A','P2')).question.value,'工序草稿');
});

test('成功后读历史失败，只重读不重发，保留回答和回执，核对后只呈现一次',async()=>{
  const ui=fixture();
  const a=await ui.open();a.question.input('前一条');
  const sent=a.send.click();
  a.question.input('后一条');
  const reply=turn(1,{question:'前一条',answer:'**结果**',steps:[step]});
  ui.handle=()=>{throw Error('暂时读不到记录');};
  ui.requests[0].resolve(reply);await sent;
  assert.match(a.messages.textContent,/暂时读不到记录/);assert.match(a.messages.textContent,/结果/);
  assert.ok(a.retry.hidden&&a.send.disabled&&!a.reload.hidden);
  assert.equal(a.messages.querySelectorAll('.tool-trace').length,1);
  ui.handle=null;ui.current=thread(1,[reply]);await a.reload.click();
  assert.equal(a.messages.textContent.split('前一条').length-1,1);
  assert.equal(a.messages.querySelectorAll('.tool-trace').length,1);
  assert.equal(ui.requests.length,1);assert.equal(a.question.value,'后一条');
  assert.ok(!a.send.disabled);
});

test('工具开始后进程异常退出，没有可信断点时禁止整轮重发',async()=>{
  const ui=fixture();
  const a=await ui.open();
  a.question.input('模拟请求');
  const sent=a.send.click(),gate=Promise.withResolvers();
  ui.handle=()=>gate.promise;
  ui.requests[0].frame({tool_progress:{number:1,phase:'running',tool:'check_drc'}});
  ui.requests[0].reject(Error('模拟中断'));await flush();
  assert.match(a.messages.textContent,/模拟中断.*先核对已执行的工具/);
  assert.ok(a.send.disabled&&a.retry.disabled);
  gate.reject(Error('历史读取失败'));await sent;
  assert.ok(a.retry.hidden&&!a.reload.hidden);
  a.question.input('后续输入');
  ui.handle=null;await a.reload.click();
  assert.ok(a.retry.hidden&&a.retry.disabled);
  assert.equal(a.question.value,'后续输入');
  assert.equal(ui.requests.length,1);
});

test('共享输入过期可查看最新版本并准备新消息，不重放旧操作或覆盖已有输入',async()=>{
  const outcome={reason:'snapshot_changed',shared_change:{key:'REQ',previous:1,current:2}};
  const data=thread(1,[turn(5,{question:'编写供电方案',outcome})]);
  const ui=fixture(data),a=await ui.open('A','P3');
  ui.handle=action=>{
    if(action==='thread')return ui.current;
    assert.equal(action,'shared_status');
    return {records:[{key:'REQ',version:3,value:'1.8 V'}],changes:[{status:'review',pending:[['P3','REQ']]}]};
  };
  await a.messages.button('查看变化').click();
  assert.match(a.messages.textContent,/REQ.*原 v1.*当前 v3.*1.8 V.*待复核.*P3 \/ REQ/);
  const generate=a.messages.button('按新版重新生成');
  a.question.input('保留输入');generate.click();
  assert.equal(a.question.value,'保留输入');
  a.question.input('');generate.click();
  assert.match(a.question.value,/重新查询.*勿重复写入[\s\S]*编写供电方案/);
  assert.equal(ui.requests.length,0);
  const send=a.send.click();
  assert.equal(ui.requests.length,1);
  assert.equal(ui.requests[0].request.retry_turn,undefined);
  ui.current=thread(1,[...data.turns,turn(6)]);
  ui.requests[0].resolve({answer:'已核对'});await send;
  assert.equal(a.messages.button('按新版重新生成'),undefined);
  generate.onclick();
  assert.equal(a.question.value,'');
});

test('绘图后继续只登记同一版网表，离开页面或双击不会误操作',async()=>{
  const app=readFileSync(new URL('../../ui/app.js',import.meta.url),'utf8');
  const source=app.slice(app.indexOf('function runDrawingCheck('),app.indexOf('function stageHead('));
  const calls=[],effects=[],request=Promise.withResolvers(),row=new Element('root');
  const context={selectedProject:'A',selectedStage:'P4',error:assert.fail,
    invoke:async(action,project,stage,data)=>{calls.push([action,project,stage,JSON.parse(data)]);return request.promise;},
    load:async p=>effects.push(p),switchPanel:p=>effects.push(p)};
  const bind=new Script(source+'\nbindCheck').runInNewContext(context);
  const run=new Element('button');
  row.append(run);
  bind(run,'A','P4',{registration:{state:'ready',revision:'a'.repeat(64)}});
  assert.equal(run.textContent,'继续核对网表');
  context.selectedStage='P7';await run.onclick();
  assert.equal(calls.length,0);
  context.selectedStage='P4';
  const first=run.click();await run.onclick();
  assert.deepEqual(calls,[['run','A','P4',{project:'A',stage:'P4',native_revision:'a'.repeat(64)}]]);
  context.selectedProject='B';
  request.resolve({status:'passed'});await first;
  assert.deepEqual(effects,[]);
  for(const state of ['disabled','stale','checking','registered']){
    bind(run,'A','P4',{registration:{state}});
    assert.ok(run.disabled);
  }
});

test('工序与工程视图使用同一版次，缺少对应角色时保留手动选择',()=>{
  const app=readFileSync(new URL('../../ui/app.js',import.meta.url),'utf8');
  const source=app.slice(app.indexOf('function boardVersions('),app.indexOf('function showDeliverables('));
  const versions=['layout','routed'].map(role=>({role,file:role+'.epcb2',sha256:'a'.repeat(64)}));
  const data={files:[],board_selection:{role:'routed',current:versions[1].file,versions,by_stage:{P4:null,P6:'layout',P8:'routed'}}};
  const render=new Script(source+'\nboardVersions').runInNewContext({
    el(tag,text,parent){const node=new Element(tag);node.textContent=text;parent.append(node);return node;}
  });
  const panel=new Element('root');
  render(panel,data,'A','P6');
  assert.match(panel.textContent,/当前 · 布局板/);
  assert.doesNotMatch(panel.textContent,/当前 · 布线板/);
  const empty=new Element('root');
  render(empty,data,'A','P4');
  assert.doesNotMatch(empty.textContent,/当前 ·/);
  assert.match(empty.textContent,/手动选择板文件/);
});

test('工程版本保留手动入口，已核对的板必须再次核实文件与快照',async()=>{
  const app=readFileSync(new URL('../../ui/app.js',import.meta.url),'utf8');
  const source=app.slice(app.indexOf('function boardVersions('),app.indexOf('function showDeliverables('));
  const panel=new Element('root'),errors=[],opened=[];
  const entry={role:'routed',file:'done/pcb/a.epcb2',sha256:'a'.repeat(64),manifest:'done/a.eprj3'};
  const selection={versions:[entry],current:entry.file,role:entry.role,revision:'revision'};
  const data={files:['done\\a.eprj3','candidate/b.eprj3'],board_selection:selection,stage_revision:'stages'};
  let current={...entry,snapshot:'s'};
  const context={selectedProject:'A',selectedStage:'',error:e=>errors.push(String(e)),
    el(tag,text,parent){const node=new Element(tag);node.textContent=text;parent.append(node);return node;},
    invoke:async action=>action==='deliverables'?data:{board:current},
    openProjectView:(...args)=>opened.push(args)};
  new Script(source+'\nboardVersions').runInNewContext(context)(panel,data,'A','');
  assert.match(panel.textContent,/其他工程 · 1/);
  const button=panel.button('当前 · 布线板');
  await button.click();
  assert.deepEqual(opened,[[entry.file,'s']]);
  current={...current,sha256:'b'.repeat(64)};
  await button.click();
  assert.match(errors[0],/板文件已变化/);
  data.board_selection={...selection,revision:'later'};
  await button.click();
  assert.match(errors[1],/工序或版本已变化/);
  context.selectedProject='B';await button.click();
  assert.equal(errors.length,2);
  assert.equal(opened.length,1);
});

test('历史环显示影响和证据，核对后才能按原版本解除',async()=>{
  const app=readFileSync(new URL('../../ui/app.js',import.meta.url),'utf8');
  const source=app.slice(app.indexOf('function renderReferenceCycles('),app.indexOf('function render()'));
  const calls=[],row=new Element('root');
  const render=new Script(controls+'\n'+source+'\nrenderReferenceCycles').runInNewContext({
    el(tag,text,parent){const node=new Element(tag);node.textContent=text;parent.append(node);return node;},
    displayStage:(_,target)=>target,error:assert.fail,
    invoke:async(action,project,stage,data)=>calls.push([action,project,stage,JSON.parse(data)])
  });
  const ref={stage:'P0',key:'POWER',version:1,path:'P0 → P3 → P0',evidence:'初次依据',
    impact:[{id:'change',key:'REQ',removed:[['P0','POWER']],pending:[['P3','REQ']]}]};
  let refreshed=0;
  render(row,'A',{}, {reference_cycles:[ref],reference_revision:9},()=>refreshed++);
  assert.match(row.textContent,/P0 → P3 → P0.*初次依据.*移出.*P0 \/ POWER.*仍待复核.*P3 \/ REQ/);
  const button=row.button('解除循环引用'),[why,consent]=row.querySelectorAll('input');
  assert.ok(button.disabled);
  why.input('反馈');assert.ok(button.disabled);
  consent.checked=true;consent.onchange();assert.ok(!button.disabled);
  why.input('核对后解除');assert.ok(button.disabled);
  consent.checked=true;consent.onchange();
  await button.click();await button.onclick();
  assert.equal(refreshed,1);
  assert.deepEqual(calls,[['resolve_cycle','A','project',{stage:'P0',key:'POWER',version:1,revision:9,reason:'核对后解除'}]]);
});

test('中断重试绑定最后一轮，保留新草稿并清理遗留的流式片段',async()=>{
  const data=thread(1,[turn(7)]);
  data.retry_turn=7;
  const ui=fixture(data),a=await ui.open();
  a.question.input('保留此草稿');
  const resume=a.messages.querySelector('.chat-resume');
  assert.ok(!resume.hidden&&!resume.disabled);
  const sent=resume.click();resume.onclick();await flush();
  assert.equal(ui.requests.length,1);
  assert.equal(ui.requests[0].request.retry_turn,7);
  ui.requests[0].frame({delta:'残留内容'});
  ui.requests[0].frame({delta:'',reset:true});
  assert.doesNotMatch(a.messages.textContent,/残留内容/);
  const done=turn(8,{question:'重试',answer:'成功',outcome:{prior_steps:1,resumed_from:7}});
  ui.current=thread(1,[turn(7),done]);
  ui.requests[0].resolve(done);await sent;
  assert.ok(resume.hidden);
  assert.match(a.messages.textContent,/接续 #7/);
  assert.equal(a.question.value,'保留此草稿');
});

test('工序或项目标识不匹配的当前段和归档段不展示，刷新后可以继续输入',async()=>{
  const ui=fixture(thread(2,[turn(11)]));
  ui.current.segment.stage='P2';
  const a=await ui.open('A','P1');
  assert.ok(a.send.disabled&&!a.reload.hidden);
  assert.doesNotMatch(a.messages.textContent,/问题11/);
  a.question.input('输入保留');
  ui.current=thread(2,[turn(12)]);await a.reload.click();
  assert.ok(!a.send.disabled);assert.equal(a.question.value,'输入保留');
  ui.handle=()=>({number:1,project:'B',turns:[turn(13)]});
  await a.more.click();
  assert.match(a.messages.textContent,/归档段不匹配/);
  assert.doesNotMatch(a.messages.textContent,/问题13/);
  ui.handle=()=>({number:1,project:'A',turns:[turn(14)]});
  await a.more.click();
  assert.match(a.messages.textContent,/问题14.*问题12/);
});

test('工序交付刷新只在收到工具步骤或可继续的回复时触发，切换后仍传原项目与原回复',async()=>{
  for(const extra of [{steps:[step]},{resumable:true},{steps:[step],resumable:true},{steps:[],resumable:false}]){
    const actions=[],errors=[];
    const ui=fixture(thread(),{
      refreshDeliverables:async(project,reply)=>{
        actions.push(['refresh',project,reply]);
        throw Error('模拟刷新失败');
      },
      error:e=>errors.push(e.message)
    });
    ui.api.workbench.follow=(key,steps)=>actions.push(['follow',key,steps]);
    const a=await ui.open('A','P4');
    a.question.input('请求');
    const sent=a.send.click();
    const b=await ui.open('B','P4');b.question.input('乙草稿');
    const reply=turn(1,{question:'请求',...extra});
    ui.requests[0].resolve(reply);await sent;
    assert.equal(actions[0][0],'follow');
    assert.equal(actions[0][1],JSON.stringify(['A','P4']));
    if(extra.steps?.length||extra.resumable){
      assert.equal(actions.length,2);
      assert.deepEqual(actions[1],['refresh','A',reply]);
      assert.equal(actions[1][2],reply);
      assert.deepEqual(errors,['模拟刷新失败']);
    }else{
      assert.equal(actions.length,1);
      assert.deepEqual(errors,[]);
    }
    assert.equal(b.question.value,'乙草稿');
    assert.equal(ui.requests.length,1);
    assert.equal(ui.progress.at(-1).failed,false);
  }
});

test('询问卡片分页、多选、暂缓与自填独立于输入草稿，双击仅提交一次',async()=>{
  const data=thread(1,[turn(1)]);
  data.pending=[{id:'unique',kind:'question',agent:'P0',delegated:true,turn:1,route:'local',
    task:'需求',questions:[{id:'q1',question:'采集方式？',recommended:'按需',reason:'带宽',
      options:[{label:'按需',description:'只读最新值'},{label:'连续'}]},
    {id:'q2',question:'接口？',multi:true,options:[{label:'USB'},{label:'SPI'}]},
    {id:'q3',question:'补充要求？'}]}];
  const ui=fixture(data),view=await ui.open();
  view.question.input('新任务');
  const press=text=>view.messages.button(text).click();
  press('按需 · 推荐');press('USB');press('SPI');press('稍后再答');press('继续回答');
  assert.ok(view.messages.button('✓ USB'));
  press('下一题');
  const field=view.messages.querySelector('.chat-actions').querySelector('textarea');
  field.input('只评估，不写入');
  assert.equal(ui.calls.length,1);
  const response=Promise.withResolvers();
  ui.handle=async action=>action==='chat_respond'?response.promise:thread();
  const submit=view.messages.button('提交并继续');
  const sent=submit.click();submit.onclick();
  assert.ok(submit.disabled&&field.disabled);
  assert.equal(view.messages.querySelector('.chat-actions').attrs['aria-busy'],'true');
  assert.equal(ui.calls.length,2);
  assert.equal(ui.calls[1].stage,'P0');
  assert.deepEqual(ui.calls[1].data,{id:'unique',answers:{q1:{selected:[0]},q2:{selected:[0,1]},q3:{text:'只评估，不写入'}}});
  ui.actionFrame({tool_progress:{number:1,phase:'running',tool:'publish_record'}});
  assert.match(view.outgoing.textContent,/发布共享记录/);
  ui.actionFrame({tool_progress:{number:1,phase:'finished',status:'completed',ms:37}});
  assert.match(view.outgoing.textContent,/37 ms/);
  response.resolve({});await sent;
  assert.ok(view.outgoing.hidden);
  assert.equal(view.question.value,'新任务');
  assert.equal(view.messages.querySelector('.chat-actions').hidden,true);
});

test('封装矛盾只提示核对，保留原选项和回答编号',async()=>{
  for(const [question,label,warning] of [
    ['0603/0805 通孔电阻？','确认',true],['请选择封装','通孔 0805',true],
    ['0805 贴片，J1 通孔','0805 贴片',false],['连接器用通孔还是贴片？','0805',false],
  ]){
    const data=thread(1,[turn(1)]);
    data.pending=[{id:'part',kind:'question',agent:'P0',turn:1,route:'local',task:'需求',
      questions:[{id:'q7',question,options:[{label},{label:'重新确认'}]}]}];
    const ui=fixture(data),view=await ui.open();
    assert.equal(view.messages.textContent.includes('封装需核对'),warning);
    assert.ok(view.messages.textContent.includes(question));
    assert.equal(ui.calls.length,1);
    ui.handle=async action=>action==='chat_respond'?{}:thread();
    await view.messages.button('重新确认').click();
    assert.deepEqual(ui.calls[1].data,{id:'part',answers:{q7:{selected:[1]}}});
  }
});

test('自主拟案只发送本题的拟案请求，不替用户接受推荐项',async()=>{
  const data=thread(1,[turn(1)]);
  data.pending=[{id:'draft',kind:'question',agent:'P0',turn:1,route:'local',task:'需求',assistance:'autonomous',
    questions:[{id:'q1',question:'接口',recommended:'USB',options:[{label:'USB'},{label:'串口'}]}]}];
  const ui=fixture(data),view=await ui.open();
  ui.handle=async action=>action==='chat_respond'?{}:thread();
  const button=view.messages.button('请 Reda 拟案');
  assert.match(button.title,/待定/);
  await button.click();
  assert.deepEqual(ui.calls[1].data,{id:'draft',answers:{q1:{propose:true}}});
});

test('分组提问只提交当前组，下一组使用新的待办编号',async()=>{
  const data=thread(1,[turn(1)]);
  const common={kind:'question',agent:'P0',turn:1,route:'local',task:'需求',groups:2};
  data.pending=[{...common,id:'first',group:1,questions:[1,2,3,4].map(i=>({id:'q'+i,question:'输入'+i}))}];
  const ui=fixture(data),view=await ui.open();
  assert.match(view.messages.textContent,/第 1 \/ 2 组/);
  const second={...data,pending:[{...common,id:'second',group:2,questions:[{id:'q5',question:'补充'}]}]};
  ui.handle=async action=>action==='chat_respond'?{awaiting_input:true}:second;
  for(let n=0;n<3;n++)view.messages.button('此项待定').click();
  view.messages.querySelector('.chat-actions').querySelector('textarea').input('复核');
  await view.messages.button('下一组').click();
  assert.deepEqual(ui.calls[1].data,{id:'first',answers:{q1:{defer:true},q2:{defer:true},q3:{defer:true},q4:{text:'复核'}}});
  assert.match(view.messages.textContent,/第 2 \/ 2 组/);
  ui.handle=async action=>action==='chat_respond'?{}:thread();
  await view.messages.button('此项待定').click();
  assert.deepEqual(ui.calls.filter(c=>c.action==='chat_respond').at(-1).data,{id:'second',answers:{q5:{defer:true}}});
});

test('只用实时待办生成审批按钮，预览按文本显示，拒绝只提交指纹和决定',async()=>{
  const data=thread(1,[turn(1,{answer:'仅允许本次并继续',steps:[{tool:'publish_record',status:'error',
    code:'approval_required',result:{preview:'不可执行'}}]})]);
  const ui=fixture(data);
  let view=await ui.open();
  assert.ok(!view.messages.button('仅允许本次并继续'));
  data.pending=[{kind:'approval',id:'trusted',agent:'P0',action:'project',state:'pending',
    digest:'abcdef',resource:'publish_record',route:'local',turn:1,expires:12345,
    preview:{kind:'record',path:'spec.md',content:'<span>拟写入</span>',sections:['SPEC v1','APPENDIX v1']}}];
  view=await ui.open();
  assert.ok(view.messages.textContent.includes('<span>拟写入</span>'));
  assert.match(view.messages.textContent,/新增.*并存.*SPEC v1.*APPENDIX v1/s);
  ui.handle=async action=>action==='chat_respond'?{rejected:true}:thread();
  await view.messages.button('拒绝').click();
  assert.deepEqual(ui.calls.at(-2).data,{id:'trusted',choice:'rejected',digest:'abcdef'});
  assert.equal(ui.requests.length,0);
});

test('查看本地进度保留当前审批，不提示同步失败，处理后撤下临时回复',async()=>{
  const data=thread(1,[turn(8,{provider:'Reda',answer:'下一步 P1',outcome:{progress_marker:'snapshot'}}),turn(9)]);
  data.pending=[{kind:'approval',id:'trusted',agent:'project',action:'cloud',state:'pending',
    digest:'abcdef',resource:'fixture',route:'local',turn:9,expires:12345}];
  const ui=fixture(data),view=await ui.open();
  assert.equal(view.messages.querySelectorAll('.ref-link').length,0);
  view.question.input('项目进度如何');
  const sent=view.send.click();
  ui.requests[0].resolve({provider:'Reda',model:'本地进度',answer:'下一步 P1 调研和可行性分析',preserved_turn:9});
  await sent;
  assert.match(view.outgoing.textContent,/临时显示.*P1 调研和可行性分析/);
  assert.equal(view.outgoing.querySelectorAll('.ref-link').length,0);
  assert.ok(view.reload.hidden);
  assert.equal(view.messages.querySelectorAll('.chat-action').length,1);
  ui.handle=async action=>action==='chat_respond'?{rejected:true}:thread(1,data.turns);
  await view.messages.button('拒绝').click();
  assert.ok(view.outgoing.hidden);
  assert.equal(ui.requests.length,1);
});

test('按任务外发只在服务端确认的云端模型卡片上显示，其他审批保留单次',async()=>{
  for(const [action,grant,choice] of [['cloud',true,'task'],['cloud',true,'once'],['cloud',false,'once'],['project',true,'once']]){
    const data=thread(1,[turn(1)]);
    const scoped=action==='cloud'&&grant;
    data.pending=[{kind:'approval',id:'trusted',agent:'project',action,state:'pending',task_allowed:grant,
      digest:'abcdef',resource:'fixture',route:'test',turn:1,expires:12345,policy:'可能产生费用'}];
    const ui=fixture(data),view=await ui.open();
    const task=view.messages.button('允许本次任务并继续');
    assert.equal(!!task,scoped);
    if(scoped)assert.match(view.messages.textContent,/至任务结束/);
    const one=view.messages.button(scoped?'仅允许这次请求':'仅允许本次并继续');
    assert.ok(one);
    ui.handle=async action=>action==='chat_respond'?{}:thread();
    await (choice==='task'?task:one).click();
    assert.deepEqual(ui.calls.find(c=>c.action==='chat_respond').data,{id:'trusted',choice,digest:'abcdef'});
  }
});

test('代理改绑后更新待办，旧按钮不能提交，输入草稿保留',async()=>{
  const data=thread(1,[turn(1)]);
  data.pending=[{kind:'approval',id:'old',agent:'project',action:'cloud',state:'pending',
    task_allowed:true,digest:'digest',resource:'old model',route:'local',turn:1,expires:12345}];
  const ui=fixture(data),view=await ui.open();
  const old=view.messages.button('允许本次任务并继续');
  view.question.input('尚未发送的草稿');
  const picker=view.options.querySelector('select');
  picker.value='other';picker.onchange();
  const updated=thread(1,data.turns);
  updated.agent={effective:'other',profile:'other',role:''};
  ui.handle=async action=>action==='agent'?{agent:updated.agent}:updated;
  await view.options.button('保存代理配置').click();
  assert.equal(view.messages.querySelectorAll('.chat-action').length,0);
  assert.equal(view.question.value,'尚未发送的草稿');
  await old.onclick();
  assert.deepEqual(ui.calls.map(c=>c.action),['thread','agent','thread']);
});

test('指定工序默认不勾选，按名单提交一次，处理中锁住勾选和其他审批',async()=>{
  const data=thread(1,[turn(1)]);
  data.pending=[{kind:'approval',id:'gate',agent:'project',action:'cloud',state:'pending',task_allowed:true,
    digest:'digest',resource:'配置 · 模型 · https://example.invalid/v1 · 历史和问题',route:'配置',turn:1,expires:12345,
    team:{snapshot:'scope',members:[{agent:'P0',label:'P2 需求确认'},{agent:'custom',label:'P2 <样本>'}]}}];
  const ui=fixture(data),view=await ui.open();
  const checks=view.messages.querySelectorAll('input');
  assert.equal(checks.length,2);
  assert.ok(checks.every(c=>!c.checked&&!c.disabled));
  assert.match(view.messages.textContent,/https:\/\/example.invalid\/v1/);
  assert.match(view.messages.textContent,/P2 <样本>/);
  assert.ok(view.messages.button('允许本次任务并继续'));
  const select=(i,value)=>{checks[i].checked=value;checks[i].onchange();};
  select(0,true);select(1,true);
  assert.ok(view.messages.button('允许主代理和所选 2 个工序并继续'));
  select(1,false);select(0,false);
  assert.ok(view.messages.button('允许本次任务并继续'));
  select(0,true);
  const reply=Promise.withResolvers();
  ui.handle=async action=>action==='chat_respond'?reply.promise:thread();
  const send=view.messages.button('允许主代理和所选 1 个工序并继续');
  const sent=send.click();
  assert.ok(send.disabled&&checks.every(c=>c.disabled));
  assert.ok(view.messages.button('仅允许这次请求').disabled);
  await send.onclick();
  const calls=ui.calls.filter(c=>c.action==='chat_respond');
  assert.equal(calls.length,1);
  assert.deepEqual(calls[0].data,{id:'gate',choice:'team',digest:'digest',team:{snapshot:'scope',agents:['P0']}});
  reply.resolve({});await sent;
  assert.equal(view.messages.querySelectorAll('.chat-action').length,0);
});

test('指定工序只随明确的任务选择发送，单次、拒绝、旧式卡片没有联合权限',async()=>{
  for(const [agent,choice] of [['project','once'],['project','rejected'],['P0','task']]){
    const data=thread(1,[turn(1)]);
    data.pending=[{kind:'approval',id:'gate',agent,action:'cloud',state:'pending',task_allowed:true,
      digest:'digest',resource:'模型',route:'配置',turn:1,expires:12345,
      team:{snapshot:'scope',members:[{agent:'P0',label:'P2 需求确认'}]}}];
    const ui=fixture(data),view=await ui.open();
    const check=view.messages.querySelector('input');
    assert.equal(!!check,agent==='project');
    if(check){check.checked=true;check.onchange();}
    ui.handle=async action=>action==='chat_respond'?{}:thread();
    await view.messages.button({once:'仅允许这次请求',rejected:'拒绝',task:'允许本次任务并继续'}[choice]).click();
    assert.deepEqual(ui.calls.find(c=>c.action==='chat_respond').data,{id:'gate',choice,digest:'digest'});
  }
});

test('推荐项快捷键仅限问题卡片，刷新不打断阅读，撤回取消操作可保留自填草稿',async()=>{
  const data=thread(1,[turn(1)]);
  data.pending=[{id:'question1',kind:'question',agent:'project',turn:1,route:'local',
    questions:[{id:'q1',question:'采集方式？',recommended:'按需',reason:'带宽',options:[{label:'按需'},{label:'逐帧'}]}]}];
  const ui=fixture(data),view=await ui.open();
  const panel=()=>view.messages.querySelector('.chat-action');
  view.messages.scrollTop=42;
  await view.reload.onclick();
  assert.equal(view.messages.scrollTop,42);
  panel().button('自定义').click();
  panel().querySelector('textarea').input('待评估');
  panel().button('取消询问').click();
  panel().button('返回').click();
  assert.equal(panel().querySelector('textarea').value,'待评估');
  assert.equal(ui.calls.filter(c=>c.action==='chat_respond').length,0);
  data.pending[0].id='question2';
  await view.reload.onclick();
  const key={key:'Enter',ctrlKey:true,preventDefault(){},stopPropagation(){}};
  panel().onkeydown({...key,isComposing:true});
  assert.equal(ui.calls.filter(c=>c.action==='chat_respond').length,0);
  ui.handle=async action=>action==='chat_respond'?{}:thread();
  panel().onkeydown(key);
  await flush();
  assert.deepEqual(ui.calls.find(c=>c.action==='chat_respond').data,{id:'question2',answers:{q1:{selected:[0]}}});
  assert.equal(ui.requests.length,0);
});

test('自主写入后立即出现人工评审入口，审批续跑在对话里只显示一次原问题',async()=>{
  const ui=fixture(thread(),{
    refreshDeliverables:async project=>{
      ui.api.folders.get(project).data={stages:[{id:'P0',rule:{files:['spec.md']},engineering:{next_action:{action:'human_review'}}}],
        deliverables:[{stage:'P0',path:'spec.md',verification:'unverified'}]};
    }
  });
  const view=await ui.open('A','P0');
  view.question.input('准备规格');
  const sent=view.send.click();
  const reply=turn(1,{question:'准备规格',steps:[step]});
  ui.current=thread(1,[reply]);
  ui.requests[0].resolve(reply);await sent;
  assert.ok(view.messages.button('核对调研和需求'));
  ui.current.turns.push(turn(2,{question:'准备规格',outcome:{approved_turn:1}}));
  await view.reload.onclick();
  assert.equal(view.messages.textContent.split('准备规格').length,2);
  assert.match(view.messages.textContent,/已批准操作，接续 #1/);
});

test('区分派单来源和当时记录，迟到的团队用量更新原位置',async()=>{
  const data=thread(1,[turn(12,{created:'2026-12-26T02:13:27Z',outcome:{source:'background'},
    usage:{run_tokens:100,team_tokens:100}})]);
  data.messages=[{sender:'project',body:'核对接口',received:null}];
  const ui=fixture(data),view=await ui.open();
  assert.match(view.messages.textContent,/主代理派工 · 后台只读 · #12/);
  assert.match(view.messages.textContent,/当时记录/);
  assert.match(view.messages.textContent,/来自 主代理 · 待接收/);
  assert.doesNotMatch(view.messages.textContent,/你 · #12/);
  data.turns[0].usage.team_tokens=133;
  await view.reload.onclick();
  assert.match(view.messages.textContent,/含派工共 133 tokens/);
});

test('历史审批文字可回看，不会产生操作按钮。重新提问不自动发送，也不覆盖草稿',async()=>{
  const data=thread(1,[turn(5,{answer:'待审批：cloud · demo',history_flag:'unverified_approval'})]);
  data.restore_question_turn=5;
  const ui=fixture(data),view=await ui.open();
  const box=view.messages.querySelector('.chat-answer');
  assert.match(box.textContent,/没有对应的审批凭据/);
  assert.match(box.querySelector('details').textContent,/待审批：cloud/);
  assert.ok(!box.querySelector('details').open);
  assert.equal(view.messages.querySelectorAll('.chat-action').length,0);
  const restore=view.messages.button('将原问题放回输入框');
  view.question.input('新问题');restore.click();
  assert.equal(view.question.value,'新问题');
  view.question.input('');restore.click();
  assert.equal(view.question.value,'问题5');
  data.turns.push(turn(6,{question:'。。。',answer:'历史提示',history_flag:'no_retry'}));
  await view.reload.onclick();
  view.question.input('');restore.click();
  assert.equal(view.question.value,'问题5');
  assert.equal(ui.requests.length,0);
  data.turns.push(turn(7,{outcome:{unsupported_action:'queue'},steps:[step]}));
  delete data.restore_question_turn;
  await view.reload.onclick();
  assert.ok(restore.hidden);
});

test('流式回复里的模拟审批会先等核对，最终显示本地结论',async()=>{
  const ui=fixture(),view=await ui.open();
  view.question.input('查找资料');
  const sent=view.send.click(),req=ui.requests[0];
  req.frame({delta:'待审'});req.frame({delta:'批：cloud · demo'});
  assert.doesNotMatch(view.outgoing.textContent,/待审批：cloud/);
  assert.match(view.outgoing.textContent,/正在核对操作记录/);
  const reply=turn(1,{question:'查找资料',answer:'本轮没有对应的审批请求',outcome:{unsupported_action:'approval'}});
  ui.current=thread(1,[reply]);req.resolve(reply);await sent;
  assert.match(view.messages.textContent,/本轮没有对应的审批请求/);
  assert.equal(view.messages.querySelectorAll('.chat-action').length,0);
});

test('操作建议先核对，选型状态和真实余额按本地回执显示',async()=>{
  const ui=fixture(),view=await ui.open();
  view.question.input('柜灯怎么选');
  const sent=view.send.click(),req=ui.requests[0];
  req.frame({delta:'请把正负极'});req.frame({delta:'对调试一下。'});
  assert.doesNotMatch(view.outgoing.textContent,/对调试/);
  assert.match(view.outgoing.textContent,/正在核对供电/);
  const outcome={tool_budget:{used:8,limit:12,remaining:4}};
  const selection={tool:'engineering_sweep',status:'FAIL',result:{model:'selection',kind:'series',status:'FAIL',
    states:[{door:'open',on:false,expected:true},{door:'closed',on:true,expected:false}],
    totals:{required:[34,59],optional:[0,0],spare:[2,3],all:[36,62]},
    options:{甲:{status:'FAIL',violations:['hold']},乙:{status:'PASS'},丙:{status:'UNVERIFIED',missing:['door']}},
    failures:['开门动作与目标相反'],authorized:false}};
  const reply=turn(1,{question:'柜灯怎么选',answer:'请先核对两种状态。',steps:[selection],outcome});
  ui.current=thread(1,[reply]);req.resolve(reply);await sent;
  const text=view.messages.textContent;
  assert.match(text,/8\/12 次，剩余 4 次/);
  assert.match(text,/开门.*目标亮.*断路/);
  assert.match(text,/关门.*目标灭.*通路/);
  assert.match(text,/甲.*持续照明.*乙.*满足给定条件.*丙.*按门控制/);
  assert.match(text,/必选 34–59 元.*备件 2–3 元.*合计 36–62 元/);
});

test('项目进度变化时保留工具展开状态，查料全部超时或跳过时不显示完成',async()=>{
  const partial={tool:'find_devices',status:'completed',result:{unique:7,partial:true,counts:{timeout:5,skipped:2},stop_phase:'ready'}};
  const data=thread(1,[turn(1,{steps:[partial]})]);
  const ui=fixture(data),view=await ui.open();
  const trace=view.messages.querySelector('.tool-trace');
  trace.open=true;
  assert.match(trace.textContent,/未取得查询结果 · 5 项超时 · 2 项跳过/);
  assert.match(trace.textContent,/停止于编辑器就绪/);
  assert.doesNotMatch(trace.textContent,/批量查料 · 完成/);
  data.turns[0].history_flag='progress_changed';
  await view.reload.onclick();
  assert.equal(view.messages.querySelector('.tool-trace'),trace);
  assert.ok(trace.open);
  assert.match(view.messages.textContent,/项目进度已有变化/);
});

test('批量查料逐项计数，同一次进度区分就绪、检索和查到料号',async()=>{
  const lookup={unique:4,matched:0,partial:true,counts:{timeout:1,skipped:3}};
  const steps=['ready','lookup'].map(stop_phase=>({tool:'find_devices',status:'completed',result:{...lookup,stop_phase}}));
  steps.push({tool:'find_devices',status:'completed',result:{unique:4,matched:4,partial:false}});
  const ui=fixture(thread(1,[turn(1,{steps})])),view=await ui.open();
  const text=view.messages.querySelector('.tool-trace').textContent;
  assert.match(text,/1 项超时 · 3 项跳过 · 0\/4 命中 · 停止于编辑器就绪/);
  assert.match(text,/0\/4 命中 · 停止于检索器件/);
  assert.match(text,/查询已返回 · 4\/4 命中/);
});

test('调研报告即使收到旧评审提示也不能单独签认',async()=>{
  const ui=fixture(),view=await ui.open('A','P1');
  const stage={id:'P1',rule:{files:['refs/refs.md']},engineering:{document:{ready:false,status:'blocked'}}};
  ui.api.folders.get('A').data={stages:[stage],deliverables:[{stage:'P1',path:'refs/refs.md',verification:'unverified'}]};
  await view.reload.onclick();
  assert.equal(view.messages.button('查看全文与签认'),undefined);
  stage.engineering.next_action={action:'human_review'};
  await view.reload.onclick();
  assert.equal(view.messages.button('查看全文与签认'),undefined);
  assert.equal(view.messages.button('核对调研和需求'),undefined);
});

test('联合评审只采用同版检查给出的下一步，受阻时隐藏',async()=>{
  const ui=fixture(),view=await ui.open('A','P0');
  const stage={id:'P0',rule:{files:['spec.md']},engineering:{document:{ready:false,status:'blocked'}}};
  ui.api.folders.get('A').data={stages:[stage],deliverables:[{stage:'P0',path:'spec.md',verification:'unverified'}]};
  await view.reload.onclick();
  assert.equal(view.messages.button('核对调研和需求'),undefined);
  stage.engineering.next_action={action:'human_review',joint_file:'refs/refs.md'};
  await view.reload.onclick();
  assert.ok(view.messages.button('核对调研和需求'));
});


test('分页后刷新保留已展开的工具，滑动窗口追加新回复，旧段和回执各用自己的游标',async()=>{
  const page=(number,first,last,before=null)=>Object.assign(
    thread(number,Array.from({length:last-first+1},(_,i)=>turn(first+i,{steps:[step]}))),
    {number,through:last,history_id:'db-A',before});
  const ui=fixture(page(2,22,41,22));
  ui.current.receipt_before=[0,8];
  ui.current.receipts=[{id:'new',target:'P1',origin:1,result:{answer:'新回执'}}];
  ui.handle=(action,project,stage,args)=>{
    if(action==='thread'){assert.equal(args.page,true);return ui.current;}
    assert.equal(action,'turn_page');assert.equal(args.history_id,'db-A');
    if(args.receipt_before){
      assert.deepEqual(args.receipt_before,[0,8]);
      return {...page(2,1,0),receipts:[{id:'old',target:'P1',origin:1,result:{answer:'早期回执'}}]};
    }
    if(args.number===1)return page(1,1,1);
    assert.equal(args.through,41);assert.equal(args.before,22);
    return {...page(2,2,21),through:41};
  };
  const a=await ui.open();
  await a.messages.button('查看更早回执').click();
  assert.match(a.messages.textContent,/早期回执.*新回执/);
  const open=a.messages.querySelector('.tool-trace');
  open.open=true;
  await a.more.click();
  ui.current=page(2,23,42,23);
  await a.reload.onclick();
  assert.ok(open.isConnected&&open.open);
  await a.more.click();
  const ids=a.messages.querySelectorAll('.chat-turn').map(t=>Number(t.dataset.turn));
  assert.deepEqual(ids,Array.from({length:42},(_,i)=>i+1));
  assert.ok(a.more.parent.hidden);
});

test('旧游标回包迟到时不能覆盖同名替换后的项目，续页边界异常时保留重试',async()=>{
  const ui=fixture({...thread(1,[turn(2)]),history_id:'one',through:2,before:2});
  const a=await ui.open();
  ui.handle=async()=>({number:1,history_id:'one',through:2,before:2,turns:[turn(2)]});
  await a.more.click();
  assert.match(a.messages.textContent,/分页位置不匹配/);
  assert.equal(a.messages.querySelectorAll('.chat-turn').length,1);
  const gate=Promise.withResolvers();
  ui.handle=async action=>action==='thread'?{...thread(1,[turn(8)]),history_id:'two',through:8}:gate.promise;
  const old=a.more.click();
  await a.reload.onclick();
  gate.resolve({number:1,history_id:'one',through:2,turns:[turn(1)]});await old;
  assert.match(a.messages.textContent,/问题8/);
  assert.doesNotMatch(a.messages.textContent,/问题1|问题2/);
});


const traced=(id,stage='P0',extra={})=>({
  history_id:'local-db',stage,turn:turn(id,{stage,number:1}),links:[],tasks:[],messages:[],warnings:[],...extra
});
test('来路侧栏只读跨工序原文和审批历史，返回后保留原聊天、位置与草稿',async()=>{
  const data={...thread(1,[turn(4,{stage:'P0'})]),history_id:'local-db'};
  const ui=fixture(data),a=await ui.open('A','P0');
  const prev={id:3,stage:'P0',question:'用户的答复',role:'approved_turn',number:1};
  const parent={id:2,stage:'project',number:1,role:'sent',question:'原始委托',step:1,status:'input_required'};
  ui.handle=(action,project,stage,args)=>{
    assert.equal(action,'turn_trace');
    assert.equal(project,'A');assert.equal(args.history_id,'local-db');
    if(args.turn_id===4)return traced(4,'P0',{links:[prev],tasks:[{
      id:'delegation',target:'P0',parent:'project',origin:1,delivered:2,links:[parent]}]});
    if(args.turn_id===3)return traced(3,'P0',{turn:turn(3,{number:1,stage:'P0',
      history_flag:'approval_record',answer:'历史审批提示 <img src=x>'})});
    assert.equal(stage,'project');
    return traced(2,'project');
  };
  a.question.input('不要改动草稿');a.messages.scrollTop=91;
  await a.messages.button('查看来路').click();
  const modal=ui.body.querySelector('dialog');
  assert.match(modal.textContent,/批准后接续.*用户的答复.*投递至第 2 段.*原始委托/);
  const [answer,owner]=modal.querySelectorAll('.turn-link');
  await answer.click();
  assert.match(modal.textContent,/当时操作暂停.*历史审批提示 <img src=x>/);
  assert.equal(modal.querySelector('img'),undefined);
  assert.equal(modal.button('批准'),undefined);
  await modal.button('返回 #4').click();
  assert.ok(!owner.isConnected);
  await modal.querySelectorAll('.turn-link')[1].click();
  assert.match(modal.textContent,/project.*#2/);
  assert.equal(ui.api.workbench.scope(),JSON.stringify(['A','P0']));
  modal.button('关闭').click();
  assert.ok(!modal.isConnected);
  assert.equal(a.question.value,'不要改动草稿');
  assert.equal(a.messages.scrollTop,91);
  assert.equal(ui.requests.length,0);
});

test('来路侧栏单独处理 Esc，不连带关闭搜索，不拦截输入法和全局停止键',async()=>{
  const ui=fixture({...thread(1,[turn(1)]),history_id:'local-db'});
  const a=await ui.open('A','P1');
  ui.handle=()=>traced(1,'P1');
  const trigger=a.messages.button('查看来路');
  let focused=false;
  trigger.focus=()=>{focused=true;};
  await trigger.click();
  const modal=ui.body.querySelector('dialog');
  const events=[];
  const esc={key:'Escape',preventDefault(){events.push('prevent');},stopPropagation(){events.push('stop');}};
  for(const fields of [{key:'Enter'},{isComposing:true},{ctrlKey:true,altKey:true},{defaultPrevented:true}])
    modal.onkeydown({...esc,...fields});
  assert.deepEqual(events,[]);
  assert.ok(modal.open);
  modal.onkeydown(esc);
  assert.deepEqual(events,['prevent','stop']);
  assert.ok(!modal.isConnected&&focused);
});

test('交付卡按步核对，重新读取已变化的文件后清除旧内容，不传任何自选路径',async()=>{
  const item={kind:'board',step:2,steps:[2],path:'candidates/test.epcb2',plan:'a'.repeat(64),snapshot:'b'.repeat(64),
    sha256:'c'.repeat(64),native_drc:'PASS',cam:'PASS'};
  const selected=turn(12,{number:1,stage:'P6',deliveries:[item]});
  const lessons=[];
  const ui=fixture({...thread(1,[selected]),history_id:'local-db'},
    {hardwareStudy:{open:(anchor,scope,id)=>lessons.push([anchor.text,scope.label,id])}});
  const a=await ui.open('A','P6');
  let changed=false;
  ui.handle=(action,project,stage,args)=>{
    assert.ok(!('path' in args));
    if(action==='turn_trace')return traced(12,'P6',{turn:selected});
    assert.equal(action,'turn_delivery');
    assert.equal(args.step,2);
    const info={...args,stage,files:['board','review'],status:'current'};
    if(changed)return {...info,status:'changed',files:[]};
    return args.part?{...info,preview:{path:item.path,text:'同版文件内容',bytes:123}}:info;
  };
  assert.match(a.messages.textContent,/候选 PCB.*生产未授权/);
  await a.messages.button('核对本版').click();await flush();
  const modal=ui.body.querySelector('dialog');
  assert.match(modal.textContent,/原生 DRC、CAM 记录通过/);
  const calls=ui.calls.length;
  await modal.button('读懂 DRC 和 CAM').click();
  assert.deepEqual(lessons,[['读懂 DRC 和 CAM','候选 PCB','cam']]);
  assert.equal(ui.calls.length,calls);
  assert.match(modal.textContent,/生产未授权/);
  await modal.button('PCB 原文').click();
  assert.match(modal.textContent,/同版文件内容/);
  changed=true;
  await modal.button('重新核对').click();
  assert.match(modal.textContent,/文件或检查资料已变化/);
  assert.doesNotMatch(modal.textContent,/同版文件内容|PCB 原文/);
});

test('侧栏关闭、返回、切换同名项目后丢弃迟到的回复，旧暂停不显示第 0 段',async()=>{
  const ui=fixture({...thread(1,[turn(1)]),history_id:'local-db'});
  const a=await ui.open('A','P1');
  const pending=Promise.withResolvers();
  ui.handle=()=>pending.promise;
  const opening=a.messages.button('查看来路').click();
  const gone=ui.body.querySelector('dialog');
  gone.button('关闭').click();
  pending.resolve(traced(1,'P1'));await opening;
  assert.doesNotMatch(gone.textContent,/问题1/);
  const late=Promise.withResolvers();
  ui.handle=(action,project,stage,args)=>args.turn_id===1?traced(1,'P1',{tasks:[{
    id:'job',parent:'project',target:'P1',origin:2,delivered:null,retired:true,state:'resumed',
    links:[{role:'received',id:2,stage:'P1',number:1,question:'关联轮次'}]}]}):late.promise;
  await a.messages.button('查看来路').click();
  const modal=ui.body.querySelector('dialog');
  assert.match(modal.textContent,/旧暂停已结束/);
  assert.doesNotMatch(modal.textContent,/第 0 段/);
  const reading=modal.querySelector('.turn-link').click();
  await modal.button('返回 #1').click();
  late.resolve(traced(2,'P1'));await reading;
  assert.doesNotMatch(modal.textContent,/问题2/);
  const other=Promise.withResolvers();ui.handle=()=>other.promise;
  const replace=modal.querySelector('.turn-link').click();
  ui.api.folders.set('A',{});
  other.resolve(traced(2,'P1'));await replace;
  assert.doesNotMatch(modal.textContent,/问题2/);
});


test('本段目录仅在选中时读取原文，按固定边界翻页并从原文返回',async()=>{
  const ui=fixture({...thread(2,[turn(40)]),history_id:'local-db'}),a=await ui.open('A','P1');
  const first={stage:'P1',number:2,history_id:'local-db',through:40,before:21,
    items:[{id:40,question:'最新',clipped:1,has_steps:1}]};
  ui.handle=(action,project,stage,args)=>{
    if(action==='turn_trace'){
      assert.equal(args.turn_id,20);assert.equal(args.number,2);assert.equal(stage,'P1');
      return traced(20,'P1',{turn:turn(20,{number:2,stage:'P1'})});
    }
    assert.equal(action,'turn_page');assert.ok(args.directory);
    if(!args.before)return first;
    assert.deepEqual([args.before,args.through],[21,40]);
    return {...first,before:null,items:[{id:20,question:'早期',clipped:0,has_steps:0}]};
  };
  await a.messages.button('本段目录').click();
  const panel=ui.body.querySelector('dialog');
  assert.match(panel.textContent,/含工具回执.*最新…/);
  await panel.button('更早的问答').click();
  assert.match(panel.textContent,/早期/);
  assert.deepEqual(ui.calls.map(c=>c.action),['thread','turn_page','turn_page']);
  await panel.querySelector('.turn-link').click();
  assert.match(panel.textContent,/答复20/);
  await panel.button('返回').click();
  assert.match(panel.textContent,/早期/);
});

test('刷新对话不能解除正在保存的记忆锁、回退版本或覆盖之后的编辑',async()=>{
  const ui=fixture(),view=await ui.open();
  const save=view.options.button('保存记忆');
  const notes=view.options.querySelectorAll('textarea').find(n=>n.attrs['aria-label']==='工序记忆');
  const pending=Promise.withResolvers(),stale=Promise.withResolvers();
  ui.handle=action=>action==='memory'?pending.promise:thread();
  notes.input('新记忆');
  const first=save.click();
  await view.reload.onclick();
  assert.equal(save.disabled,true);
  await save.onclick();
  assert.equal(ui.calls.filter(c=>c.action==='memory').length,1);
  ui.handle=()=>stale.promise;
  const refresh=view.reload.onclick();
  pending.resolve({version:1});
  await first;
  stale.resolve(thread());
  await refresh;
  assert.equal(notes.value,'新记忆');
  const second=Promise.withResolvers();
  ui.handle=()=>second.promise;
  notes.input('第二版');
  const saving=save.click();
  assert.deepEqual(ui.calls.at(-1).data,{text:'第二版',version:1});
  notes.input('第三版');
  second.resolve({version:2});
  await saving;
  assert.equal(notes.value,'第三版');
  assert.match(view.messages.textContent,/后续修改尚未保存/);
  assert.equal(save.disabled,false);
});
