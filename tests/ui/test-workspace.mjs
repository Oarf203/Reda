// Workspace dialogs with in-memory responses. No project or provider calls.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import {runInNewContext} from 'node:vm';

const source=['controls.js','workspace/library.js'].map(file=>
  readFileSync(new URL('../../ui/'+file,import.meta.url),'utf8')).join('\n');

class Element {
  children=[]; dataset={}; style={}; attrs={}; classes=new Set();
  classList={contains:k=>this.classes.has(k),add:k=>this.classes.add(k),remove:k=>this.classes.delete(k)};
  constructor(tag,text='',parent){
    Object.assign(this,{tag,text,parent});
    parent?.children.push(this);
  }
  get isConnected(){return this.tag==='root'||!!this.parent?.isConnected;}
  get textContent(){return this.text+this.children.map(n=>n.textContent).join('');}
  set textContent(value){this.replaceChildren();this.text=value;}
  replaceChildren(){for(const c of this.children)c.parent=null;this.children=[];this.text='';}
  get childElementCount(){return this.children.length;}
  get options(){return this.children;}
  get parentNode(){return this.parent;}
  append(...nodes){for(const node of nodes)this.insertBefore(node,null);}
  insertBefore(node,anchor){
    if(node.parent)node.parent.children.splice(node.parent.children.indexOf(node),1);
    this.children.splice(anchor?this.children.indexOf(anchor):this.children.length,0,node);
    node.parent=this;
  }
  focus(){}
  setCustomValidity(message){this.validationMessage=message;}
  addEventListener(){}
  removeAttribute(k){delete this.attrs[k];}
  setAttribute(k,v){this.attrs[k]=v;}
  showModal(){this.open=true;}
  close(){this.open=false;}
  querySelector(selector){return this.querySelectorAll(selector)[0];}
  remove(){this.parent.children.splice(this.parent.children.indexOf(this),1);this.parent=null;}
  querySelectorAll(selector){
    return this.children.flatMap(c=>[
      ...((selector===c.tag||selector==='.'+c.className)?[c]:[]),...c.querySelectorAll(selector)
    ]);
  }
}

function delay(){
  let resolve;
  const waiting=new Promise(done=>{resolve=done;});
  return {waiting,resolve};
}

async function library(reply=()=>({}),extra={}){
  const elements=new Map(), writes=[];
  const $=selector=>{
    if(!elements.has(selector))elements.set(selector,new Element('root'));
    return elements.get(selector);
  };
  const view={
    prefs:{skills:[],disabled:['old']},skills:{s1:{}},stale:[],
    entries:[{id:'s1',title:'本地规则',kind:'custom',deps:[],stages:[],blocked:[]}],
    tools:['old','next'],tool_info:{old:{category:'read',label:'查询'},next:{category:'write',label:'绘制'}},
    agents:[{id:'P1',label:'当前代理'},{id:'P2',label:'其他代理'}],...extra
  };
  const context={$,el:(...args)=>new Element(...args),displayStage:()=>'',folders:new Map([['Test',{data:{}}]]),
    document:{querySelector:$},window:{addEventListener(){}},ResizeObserver:class {observe(){}},
    invoke:async(action,project,scope,raw)=>{
      assert.equal(project,'Test');
      assert.equal(scope,'P1');
      if(!raw)return view;
      const params=JSON.parse(raw);
      if(action==='library_save')writes.push(params);
      return reply(params);
    }};
  await runInNewContext(source+'\nopenLibrary',context)('Test','P1','skills');
  const all=selector=>$('#manager-body').querySelectorAll(selector);
  const button=label=>all('button').find(b=>b.text===label);
  const check=index=>{
    const node=all('input').filter(i=>i.type==='checkbox')[index];
    node.checked=!node.checked;
    node.onchange();
  };
  return {all,button,check,writes,$};
}

test('技能与停用插件分开保存，跨代理选择保留，提交期间不能重复发送',async()=>{
  const pending=delay();
  const {all,button,check,writes,$}=await library(()=>pending.waiting);
  check(0);
  button('插件').onclick();
  assert.deepEqual(all('input').filter(n=>n.type==='checkbox').map(n=>n.checked),[false,true,false]);
  check(0);check(1);check(2);
  const search=all('input').find(n=>n.type==='search');
  search.value='  绘制 ';search.oninput();
  assert.deepEqual(all('.cap-row').map(n=>n.style.display),['none','']);
  button('技能').onclick();
  assert.equal(all('input').find(n=>n.type==='checkbox').checked,true);
  const save=button('保存到当前代理');
  const sent=save.onclick();
  await save.onclick();
  assert.deepEqual(writes,[{action:'set',skills:['s1'],disabled:['next'],targets:['P2']}]);
  assert.equal(save.disabled,true);
  pending.resolve({});
  await sent;
  assert.equal($('#manager').open,false);
});

test('删除需再次点击，失败解锁且保留错误',async()=>{
  const {button,writes,$}=await library(()=>{throw new Error('拒绝删除');});
  await button('删除').onclick();
  assert.equal(writes.length,0);
  const confirm=button('确认删除');
  await confirm.onclick();
  assert.deepEqual(writes,[{action:'remove',id:'s1'}]);
  assert.equal(confirm.disabled,false);
  assert.match($('#manager-error').textContent,/拒绝删除/);
});

test('预设的迟到回执不应追加到已切换的标签页',async()=>{
  const pending=delay();
  const {button,$}=await library(()=>pending.waiting);
  button('预设').onclick();
  button('插件').onclick();
  pending.resolve({已过期:{stages:{}}});
  await new Promise(resolve=>setImmediate(resolve));
  assert.doesNotMatch($('#manager-body').textContent,/已过期/);
  assert.ok(button('恢复默认'));
});

test('切换目录使旧扫描和勾选失效，导入仅使用同次扫描的目录与选择',async()=>{
  const first=delay(),importing=delay();
  const report={items:[{name:'a',status:'new'},{name:'b',status:'same'},{name:'c',status:'update'}]};
  const {all,button,check,writes}=await library(({action,root})=>
    action==='import'?importing.waiting:root==='old'?first.waiting:report);
  const path=all('input').find(i=>i.placeholder==='技能库根目录路径');
  const scan=()=>path.parentNode.onsubmit();
  path.value='old';
  const waiting=scan();
  path.value='second';path.oninput();
  first.resolve(report);await waiting;
  assert.equal(button('导入所选'),undefined);
  await scan();
  const stale=button('导入所选');
  path.value=' third ';path.oninput();
  await stale.onclick();
  assert.equal(writes.length,0);
  await scan();
  assert.deepEqual(all('input').filter(i=>i.type==='checkbox').slice(1).map(i=>i.checked),[true,false,true]);
  check(1);check(2);
  const apply=button('导入所选');
  const sent=apply.onclick();await apply.onclick();
  assert.deepEqual(writes,[{action:'import',root:'third',names:['b','c']}]);
  importing.resolve({count:2,errors:[]});await sent;
});

test('记录页按需读取反馈，收起后迟到的反馈不覆盖新记录',async()=>{
  const log=[],first=delay();
  const {all,button}=await library(({action})=>{
    log.push(action);
    if(action!=='report')return {};
    return log.length===3?first.waiting:{runs:[]};
  });
  button('记录').onclick();
  await new Promise(resolve=>setImmediate(resolve));
  assert.deepEqual(log,['summary','audit']);
  const feedback=all('details').find(n=>n.textContent.includes('技能调用记录'));
  feedback.open=true;
  const late=feedback.ontoggle();
  feedback.open=false;await feedback.ontoggle();
  feedback.open=true;await feedback.ontoggle();
  first.resolve({runs:[{name:'旧数据',digest:'old'}]});await late;
  assert.match(feedback.textContent,/暂无技能调用记录/);
  assert.doesNotMatch(feedback.textContent,/旧数据/);
});

test('预览按文件读取，单个版本自测绑定摘要，两个入口保留各自的详情',async()=>{
  const calls=[],pending=delay();
  const pack={name:'pack',active:'abc',versions:[{version:'1',digest:'abc'}]};
  const {button,all}=await library(params=>{
    calls.push(params);
    if(params.action==='versions')return pack;
    if(params.action==='test')return pending.waiting;
    if(params.file)return {text:params.file};
    return {meta:{name:'pack'},digest:'abc',chain:['pack'],files:['SKILL.md','x'],text:'content'};
  },{entries:[{kind:'pack',title:'测试',id:'p',deps:[],stages:[],blocked:[]}],installed_packs:[pack]});
  await button('查看').onclick();
  const file=all('select')[0];
  file.value='x';await file.onchange();
  assert.equal(all('pre')[0].textContent,'x');
  const testPack=button('运行自测');
  const sent=testPack.onclick();await testPack.onclick();
  assert.equal(calls.filter(p=>p.action==='test').length,1);
  pending.resolve({status:'PASS',cases:[{case:'x',file:'a.calc',status:'PASS',expected:1,actual:1}]});
  await sent;
  assert.match(all('pre')[1].textContent,/a.calc 期望 1 实际 1/);
  await button('收起').onclick();
  assert.ok(button('查看'));
  await button('版本与回滚').onclick();
  await button('自测').onclick();
  assert.equal(all('pre').at(-1).textContent.trim(),'PASS · \nx PASS');
  assert.deepEqual(calls.filter(p=>p.action==='test'),Array(2).fill({action:'test',name:'pack',digest:'abc'}));
});

test('候选发布成功后保持锁定，失败允许重试',async()=>{
  const bind=runInNewContext(source.split('const manager =')[0]+'\nbuttonAction');
  const button={},failures=[];
  let calls=0;
  const run=bind(button,async()=>{if(++calls===1)throw new Error('第一次失败');},e=>failures.push(e.message),{once:true});
  await run();
  assert.deepEqual(failures,['第一次失败']);
  assert.equal(button.disabled,false);
  await run();await run();
  assert.equal(calls,2);
  assert.equal(button.disabled,true);
});

function fixture(file,extra={}){
  const nodes=new Map();
  const $=key=>{
    if(!nodes.has(key))nodes.set(key,new Element('root'));
    return nodes.get(key);
  };
  const context={$,el:(...args)=>new Element(...args),window:{addEventListener(){}},...extra};
  function run(expression){
    const code=['controls.js','workspace/'+file+'.js'].map(name=>
      readFileSync(new URL('../../ui/'+name,import.meta.url),'utf8')).join('\n');
    return runInNewContext(code+'\n'+expression,context);
  }
  return {$,context,run};
}

test('历史版本保留空文件预览，切换项目后旧面板不能发起恢复',async()=>{
  const calls=[],pending=delay(),errors=[];
  const {$,context,run}=fixture('versions',{selectedProject:'first',error:e=>errors.push(e.message),
    invoke:async(cmd,project,stage,raw)=>{
      calls.push([cmd,project,JSON.parse(raw)]);
      if(cmd==='version_status')return {mode:'full',history:[{id:'abc',date:'today',message:'初版'}]};
      if(cmd==='version_files')return pending.waiting;
      if(cmd==='version_diff')return [{status:'A',path:'a'}];
      if(cmd==='version_preview')return {text:''};
      if(cmd==='version_restore')return {path:'copy',count:1};
      throw new Error('unexpected call');
    }});
  $('#versions').open=true;
  const show=run('showVersions');
  await show();
  const panel=$('#version-panel');
  const group=panel.querySelectorAll('details')[0];
  group.open=true;
  const first=group.ontoggle();
  await group.ontoggle();
  pending.resolve(['a']);
  await first;
  assert.equal(calls.filter(c=>c[0]==='version_files').length,1);
  const [diff,restore,preview]=group.querySelectorAll('button');
  const output=group.querySelectorAll('pre')[0];
  await diff.onclick();assert.equal(output.textContent,'新增 a');
  await preview.onclick();assert.equal(output.textContent,'');
  await restore.onclick();assert.equal(output.textContent,'已恢复 1 个文件\ncopy');
  context.selectedProject='second';
  await show();
  await restore.onclick();
  assert.deepEqual(calls.filter(c=>c[0]==='version_restore'),[['version_restore','first',{id:'abc'}]]);
  assert.deepEqual(errors,[]);
});

test('模型新建和旧配置回填，保留零价格及仅发问题的工具限制',()=>{
  const {$,run}=fixture('providers',{profiles:{old:{base_url:'https://example.invalid',model:'offline',
    data_scope:'question',tool_mode:'native',input_price:0,output_price:0,stream:false},legacy:{}}});
  const form=$('#model-form');
  for(const name of ['name','base_url','key_source','key_env','api_key','window','model']){
    Object.assign(new Element('input','',form),{name,value:''});
  }
  form.append($('#model-endpoint'),$('#provider-actions'));
  const field=name=>[...form.querySelectorAll('input'),...form.querySelectorAll('select')].find(n=>n.name===name);
  form.elements={namedItem:field};
  const edit=run('config={profiles};editProvider');
  edit('old');
  assert.equal(field('input_price').value,0);
  assert.equal(field('output_price').value,0);
  assert.equal(field('tool_mode').value,'text');
  assert.equal(field('batch_reads').disabled,true);
  assert.equal(field('stream').value,'false');
  assert.equal($('#model-endpoint').textContent,'请求地址：https://example.invalid/chat/completions');
  assert.ok(field('tool_mode').options.slice(1).every(o=>o.disabled));
  edit('legacy');
  assert.equal(field('tool_mode').value,'text');
  assert.equal(field('input_price').value,'');
  assert.equal(field('data_scope').value,'full');
  edit();
  assert.equal(field('tool_mode').value,'auto');
  assert.equal(field('stream').value,'true');
  assert.equal(field('max_tools').value,12);
  assert.equal(field('max_seconds').value,300);
  assert.ok(field('tool_mode').options.every(o=>!o.disabled));
  assert.equal(form.querySelectorAll('select').filter(n=>n.name==='tool_mode').length,1);
  field('tool_mode').value='native';
  field('tool_mode').onchange();
  assert.equal(field('batch_reads').disabled,false);
});

test('新建和编辑工序保留模板默认值、排序及内置限制',()=>{
  const {run}=fixture('library',{document:{querySelector:()=>new Element('root')},
    ResizeObserver:class {observe(){}}});
  const stageFields=run('stageFields');
  const templates=[{id:'hidden',name:'内置',builtin:true},{id:'plan',name:'规划',disabled:['write']},
    {id:'review',name:'复核',skills:['inspect']}];
  const stages=[{id:'P1',number:'P1',name:'调研'},{id:'P7',number:'P2',name:'自定',custom:true,
    template:'plan',anchor:'P1',side:'before'}];
  function mount(row){
    const form=new Element('root');
    return {...stageFields(form,templates,stages,row),form};
  }
  const add=mount();
  assert.equal(add.template.value,'review');
  assert.deepEqual(add.template.options.map(o=>o.value),['plan','review']);
  assert.match(add.form.textContent,/默认技能：inspect/);
  add.template.value='plan';add.template.onchange();
  assert.match(add.form.textContent,/默认停用插件：write/);
  assert.equal(add.anchor.value,'P7');
  assert.equal(add.side.value,'after');
  const edit=mount(stages[1]);
  assert.equal(edit.name.value,'自定');
  assert.equal(edit.template.value,'plan');
  assert.deepEqual(edit.anchor.options.map(o=>o.value),['','P1']);
  assert.equal(edit.anchor.value,'P1');
  assert.equal(edit.side.value,'before');
  const builtin=mount(stages[0]);
  assert.ok(builtin.name.disabled&&builtin.template.disabled);
  assert.ok(!builtin.anchor.disabled&&!builtin.side.disabled);
});


test('面板收起、切换和销毁会使迟到的成功与错误回执同时失效',async()=>{
  const bind=runInNewContext(readFileSync(new URL('../../ui/controls.js',import.meta.url),'utf8')+'\nloadPanel');
  const panel=new Element('details','',new Element('root')),painted=[],errors=[],reads=[];
  let active=true;
  const refresh=bind(panel,()=>{
    const next=Promise.withResolvers();
    reads.push(next);
    return next.promise;
  },(value,valid)=>painted.push({value,valid}),{active:()=>active,failure:e=>errors.push(e.message)});
  panel.open=true;
  const late=panel.ontoggle(),failed=refresh();
  panel.open=false;await panel.ontoggle();
  panel.open=true;
  const latest=panel.ontoggle();
  reads[2].resolve('new');await latest;
  reads[0].resolve('stale');reads[1].reject(new Error('stale error'));await Promise.all([late,failed]);
  assert.deepEqual(painted.map(row=>row.value),['new']);
  assert.equal(painted[0].valid(),true);
  const current=refresh();reads[3].reject(new Error('visible'));await current;
  assert.equal(painted[0].valid(),false);
  active=false;await refresh();
  active=true;
  const hidden=refresh();panel.remove();reads[4].resolve('hidden');await hidden;
  assert.equal(reads.length,5);
  assert.equal(painted.length,1);
  assert.deepEqual(errors,['visible']);
});

test('同一个提案只发送一个决定，失败时恢复选择，成功后保持锁定',async()=>{
  const controls=readFileSync(new URL('../../ui/controls.js',import.meta.url),'utf8');
  const app=readFileSync(new URL('../../ui/app.js',import.meta.url),'utf8');
  const body=new Element('root'),sent=[],errors=[],requests=[];
  const code=app.slice(app.indexOf("    const changes=detailBox($('#changes')"),app.indexOf("    const records=detailBox($('#records')"));
  runInNewContext(controls+'\n'+code,{
    $:()=>body,el:(...args)=>new Element(...args),project:'demo',stage:'',data:{},
    displayStage:()=>'',renderReferenceCycles(){},refreshDeliverables(){},error:e=>errors.push(e.message),
    invoke:async(action,project,stage,raw)=>{
      if(action==='shared_status')return {records:[],untracked_stages:[],changes:[
        {status:'proposed',origin:'P4',id:'change1',key:'key',base:1,pending:[]}
      ]};
      sent.push([action,project,stage,JSON.parse(raw)]);
      const actionRequest=Promise.withResolvers();
      requests.push(actionRequest);
      return actionRequest.promise;
    }
  });
  const panel=body.querySelector('details');panel.open=true;await panel.ontoggle();
  const why=body.querySelector('input'),[yes,no]=body.querySelectorAll('button');
  why.value='核对通过';
  const accepted=yes.onclick();await no.onclick();
  assert.ok(no.disabled&&yes.disabled&&why.disabled);
  assert.deepEqual(sent,[['decide_change','demo','project',{id:'change1',accept:true,reason:'核对通过'}]]);
  requests[0].reject(new Error('重新核对'));await accepted;
  assert.deepEqual(errors,['重新核对']);
  assert.ok(!no.disabled&&!yes.disabled&&!why.disabled);
  why.value='不合适';
  const rejected=no.onclick();requests[1].resolve({});await rejected;
  assert.deepEqual(sent[1],['decide_change','demo','project',{id:'change1',accept:false,reason:'不合适'}]);
  assert.ok(no.disabled&&yes.disabled&&why.disabled);
  await yes.onclick();assert.equal(sent.length,2);
});

test('变更面板按当前导出显示依据勘误，只对无依赖的发起工序提供本地收尾',async()=>{
  const controls=readFileSync(new URL('../../ui/controls.js',import.meta.url),'utf8');
  const app=readFileSync(new URL('../../ui/app.js',import.meta.url),'utf8');
  const root=new Element('root'),sent=[];
  const code=app.slice(app.indexOf("    const changes=detailBox($('#changes')"),app.indexOf("    const records=detailBox($('#records')"));
  const change={status:'review',origin:'P0',owner:'P0',id:'good',key:'SPEC',base:1,current_version:2,target_version:2,
    path:'spec.md',export_verified:true,signed:false,pending:[],affected:[],value:'原文',evidence:'实测',
    difference:{summary:'正文未改，仅依据变化',added:[],removed:[],evidence_changed:true},previous_evidence:'估计'};
  runInNewContext(controls+'\n'+code,{
    $:()=>root,el:(...args)=>new Element(...args),project:'demo',stage:'',
    data:{stages:[{id:'P0',engineering:{document:{file:'spec.md',status:'signed'}}}]},error:e=>{throw e;},
    displayStage:()=>'',renderReferenceCycles(){},refreshDeliverables(){},
    invoke:async(action,p,s,raw)=>{
      if(action==='shared_status')return {records:[],untracked_stages:[],changes:[change,
        {...change,id:'stale',stale:true},{...change,id:'manual',export_verified:false},
        {...change,id:'review',affected:[['P4','SPEC']],pending:[['P4','SPEC']]}]};
      sent.push([action,p,s,JSON.parse(raw)]);return {};
    }
  });
  const panel=root.querySelector('details');panel.open=true;await panel.ontoggle();
  assert.match(root.textContent,/正文未改，仅依据变化/);
  assert.match(root.textContent,/同版导出已核实 · 未签认/);
  assert.doesNotMatch(root.textContent,/已同版签认/);
  assert.match(root.textContent,/估计.*实测/s);
  assert.match(root.textContent,/当前导出未核实/);
  const buttons=root.querySelectorAll('button');
  assert.equal(buttons.length,1);await buttons[0].onclick();
  assert.deepEqual(sent,[['resume_change','demo','P0',{id:'good',key:'SPEC',version:2}]]);
});

test('控件组只恢复本次临时锁定的项，重复项只算一次',()=>{
  const lock=runInNewContext(readFileSync(new URL('../../ui/controls.js',import.meta.url),'utf8')+'\nlockControls');
  const busy={disabled:true},free={disabled:false};
  const unlock=lock([busy,free,free]);
  assert.ok(free.disabled&&busy.disabled);
  unlock();
  assert.ok(!free.disabled&&busy.disabled);
});

test('同一回收站不能同时恢复和删除，恢复失败后可重试，关闭后不再提交',async()=>{
  const calls=[],pending=Promise.withResolvers();
  const {run,$}=fixture('library',{
    ResizeObserver:class {observe(){}},document:{querySelector:()=>({})},
    invoke:async(action,project,stage)=>{
      if(action==='recycle_view')return {root:'demo',items:[{kind:'custom',project:'A',stage:'P22',path:'mock'}]};
      calls.push([action,project,stage]);
      return pending.promise;
    }
  });
  run('void 0');
  await $('#trash').onclick();
  const button=text=>$('#manager-body').querySelectorAll('button').find(b=>b.text===text);
  const restore=button('恢复'),purge=button('彻底删除'),clear=button('清空回收站');
  await purge.onclick();
  assert.equal(purge.text,'确认彻底删除');
  assert.equal(calls.length,0);
  const attempt=restore.onclick();
  assert.ok(restore.disabled&&purge.disabled&&clear.disabled);
  await purge.onclick();await restore.onclick();
  pending.reject(new Error('正在使用'));await attempt;
  assert.ok(!restore.disabled&&!purge.disabled&&!clear.disabled);
  assert.match($('#manager-error').textContent,/正在使用/);
  $('#manager').close();
  await purge.onclick();await restore.onclick();
  assert.deepEqual(calls,[['restore_item','A','P22']]);
});
