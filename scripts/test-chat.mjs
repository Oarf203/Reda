// node --test scripts/test-chat.mjs — synthetic DOM, profiles, projects and streams only.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import {Script} from 'node:vm';
import {setImmediate as flush} from 'node:timers/promises';

const source=['state','tool-progress','chat','workbench'].map(name=>
  readFileSync(new URL('../ui/'+name+'.js',import.meta.url),'utf8')).join('\n');
const script=new Script(source+`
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
  const api=script.runInNewContext({
    EventTarget,CustomEvent,performance,...hooks,
    config:{active:'local',profiles:{local:{},other:{}}},manager:{open:false},activeTab:'files',
    document:{createElement:tag=>new Element(tag),createDocumentFragment:()=>new Element('fragment'),
      body:{classList:{contains:()=>false},style:{getPropertyValue:()=>''}}},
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
      invoke(action,{project,stage,artifact,updates}){
        assert.equal(action,'ask_stream');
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

test('断流即时显示，复查未完成或失败时只准重读，核对成功才可重试',async()=>{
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
  assert.ok(!a.retry.hidden&&!a.retry.disabled);
  assert.equal(a.question.value,'后续输入');
  assert.equal(ui.requests.length,1);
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
