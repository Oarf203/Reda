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

function moduleFixture(reply){
  const root=new Element('root'),sent=[];
  const code=['controls.js','engineering/module-fields.js','engineering/module-library.js'].map(file=>
    readFileSync(new URL('../../ui/'+file,import.meta.url),'utf8')).join('\n');
  const context={el:(...args)=>{
    const node=new Element(...args);
    node.value='';
    node.dispatchEvent=event=>{for(let n=node;n;n=n.parent)n['on'+event.type]?.(event);};
    Object.defineProperty(node,'valueAsNumber',{get:()=>node.value===''?NaN:Number(node.value)});
    return node;
  },error:e=>{throw e;},Event,setTimeout,clearTimeout,invoke:async(action,p,s,raw)=>{
    const args=JSON.parse(raw);
    assert.equal(p,'Demo');assert.equal(s,'P1');
    sent.push([action,args]);
    return reply(action,args);
  }};
  const lib=runInNewContext(code+'\n;({moduleLibrary,moduleFields})',context);
  const button=text=>root.querySelectorAll('button').find(b=>b.text===text);
  const field=(label,tag='input')=>root.querySelectorAll(tag).find(i=>i.attrs['aria-label']===label);
  return {root,...lib,sent,button,field};
}

test('选区区分内部与边界网络，报告只读路径，过期版本不能自动换成新版',async()=>{
  const {moduleFields:api,root,button,field}=moduleFixture();
  const nets=api.boundary({V:['J1.1','U1.8'],X:['R1.1','U1.1'],Y:['J1.2']},['U1','R1']);
  assert.deepEqual([...nets.names],['V','X']);
  assert.deepEqual([...nets.external],['V']);
  const editor=api.ports(root,'new');
  editor.set(nets);
  field('端口网络','select').value='V';
  field('端口方向','select').value='in';
  field('类型，如 power').value='power';
  field('最低 V').value='3';
  field('最高 V').value='4';
  await button('记录端口').onclick();
  assert.match(root.textContent,/请核对方向/);
  field('电流 mA').value='20';
  await button('记录端口').onclick();
  field('接口报告','textarea').value='checks/power.json';
  assert.deepEqual(JSON.parse(JSON.stringify(editor.read())),{
    ports:{V:{direction:'in',type:'power',voltage:[3,4],ma:20}},records:['checks/power.json']});
  field('接口报告','textarea').value='[{"snapshot":"old","evidence":"checks/v1.json"}]';
  assert.equal(editor.read().records[0].snapshot,'old');
  await button('移除端口').onclick();
  assert.equal(Object.keys(editor.read().ports).length,0);
});

test('组合位置按钮在上下限禁用，切换页签不会触发上一次筛选',async()=>{
  const {root,moduleLibrary,button,field,sent}=moduleFixture(()=>[]);
  const refresh=moduleLibrary.mount(root,'Demo','P1');
  await refresh();
  const more=button('增加模块'),less=button('移除末位');
  assert.equal(less.disabled,true);
  for(let i=0;i<10;i++)await more.onclick();
  assert.ok(field('M12 固定版本','select'));
  assert.equal(more.disabled,true);
  for(let i=0;i<10;i++)await less.onclick();
  assert.equal(less.disabled,true);
  assert.equal(more.disabled,false);
  assert.equal(field('M3 固定版本','select'),undefined);
  field('按模块名筛选').oninput();
  await button('工作区共享').onclick();
  const count=sent.length;
  await new Promise(resolve=>setTimeout(resolve,240));
  assert.equal(sent.length,count);
});

test('重新核对已登记参考会预填原端口和报告，仍需重新核验许可',async()=>{
  const ports={V:{type:'power',direction:'in',voltage:[3,4],ma:10}};
  const draft={name:'demo',draft_id:'draft',origin:{provider:'local',license:'MIT'},
    refs:['J1'],nets:['V'],boundary:['V'],registered:{id:'abc',ports,records:['checks/io test.json'],review:'checks/ap.json'}};
  const {root,moduleLibrary,field,button}=moduleFixture((action,args)=>args.registered?[draft]:[]);
  const refresh=moduleLibrary.mount(root,'Demo','P1');
  await refresh('','module_drafts');
  await button('重新核对已登记参考').onclick();
  assert.deepEqual(JSON.parse(field('端口 JSON','textarea').value),ports);
  assert.deepEqual(JSON.parse(field('接口报告','textarea').value),draft.registered.records);
  assert.equal(field('本地补充复核文件').value,'checks/ap.json');
  assert.equal(button('登记为项目模块'),undefined);
  await button('返回待核列表').onclick();
  assert.equal(field('端口 JSON','textarea'),undefined);
});

test('组合失败仅转入本地检索，保留原位号和版本，未触发下载或联网',async()=>{
  const found=[],state={};
  const {root,moduleLibrary,sent,button,field}=moduleFixture((name,args)=>{
    if(name==='module_list')return [{id:'pin',name:'负载'}];
    if(name==='synthesis_plan')return {status:'FAIL',attempts:[],gaps:[
      {slot:'M1',port:'OUT',code:'capacity',capacity_ma:5,load_ma:20}]};
    throw new Error('非预期 '+name);
  });
  const refresh=moduleLibrary.mount(root,'Demo','P1',{state,search:(...x)=>found.push(x)});
  await refresh();
  field('模块名称关键词').value='电源';
  field('M2 固定版本','select').value='pin';
  await button('比较组合方案').onclick();
  assert.deepEqual(sent.at(-1),['synthesis_plan',{budget:24,slots:{M1:'电源',M2:['pin']}}]);
  assert.equal(state.slots[1].id,'pin');
  await button('查找参考方案').onclick();
  assert.deepEqual(found,[['电源','M1.OUT 负载 20 mA，输出能力 5 mA']]);
  assert.ok(sent.every(([action])=>['module_list','synthesis_plan'].includes(action)));
});

test('共享审批绑定模块包，重复点击只提交一次，切换页签后旧结果不覆盖新页',async()=>{
  const wait=delay();
  let accepted=false;
  const {root,moduleLibrary,sent,button}=moduleFixture((action,args)=>{
    if(action==='module_list')return [{name:'test',id:'abc'}];
    if(action==='module_inspect')return {shareable:true,status:'PASS',license:'MIT'};
    if(action==='module_share_preview')return {contents:{},package:'pkg'};
    if(action==='module_share')return accepted?{package:'pkg'}:{approval:{id:'once',resource:'pkg'}};
    if(action==='security_decide'){accepted=true;return wait.waiting;}
    if(action==='module_library')return [];
    throw new Error(action);
  });
  const refresh=moduleLibrary.mount(root,'Demo','P1');
  await refresh();
  const item=root.querySelector('details');item.open=true;await item.ontoggle();
  await button('预览共享范围').onclick();await button('申请本机共享').onclick();
  assert.equal(accepted,false);
  const approve=button('仅允许本次共享');
  const active=approve.onclick();await approve.onclick();
  assert.equal(sent.filter(([a])=>a==='security_decide').length,1);
  wait.resolve({});await active;
  assert.deepEqual(sent.filter(([a])=>a==='module_share').map(([,args])=>args),
    [{key:'abc',package:'pkg'},{key:'abc',package:'pkg'}]);
  assert.match(root.textContent,/已共享 test/);
  await button('工作区共享').onclick();
  assert.match(root.textContent,/没有匹配的共享模块/);
});

test('补入新版本前保留原组合，用户点击后只更新缺口位置并复算',async()=>{
  const state={slots:[{name:'旧电源',id:'old'},{name:'',id:'load'}],budget:5,cost:400,
    gap:{slot:'M1',issue:'M1 输出能力不足'}};
  const {root,moduleLibrary,button,sent}=moduleFixture((action,args)=>{
    if(action==='module_list')return [{name:'新版',id:'new'},{name:'旧电源',id:'old'},{name:'传感器',id:'load'}];
    if(action==='module_library')return [{name:'新版',package:'pkg',project:'Source',refs:['J1']}];
    if(action==='module_import')return {name:'新版',id:'new'};
    if(action==='synthesis_plan')return {status:'PASS',attempts:[],gaps:[]};
    throw new Error(action);
  });
  const refresh=moduleLibrary.mount(root,'Demo','P1',{state});
  await refresh('','module_library');
  await button('导入本项目').onclick();
  assert.equal(state.slots[0].id,'old');
  assert.equal(sent.some(([op])=>op==='synthesis_plan'),false);
  await button('填入 M1 并重新比较').onclick();
  assert.deepEqual(sent.at(-1),['synthesis_plan',{budget:5,max_fen:400,slots:{M1:['new'],M2:['load']}}]);
  assert.equal(state.slots[0].id,'new');
  assert.equal(button('填入 M1 并重新比较'),undefined);
  assert.equal(sent.some(([op])=>op==='synthesis_publish'),false);
});

test('参考复核要确认许可才能登记，修改端口后旧按钮立即失效',async()=>{
  const requests=[];
  const {root,moduleFields:api,button,field}=moduleFixture();
  api.review(root,async(action,args)=>{
    requests.push([action,args]);
    return {status:'PASS',eligible:true,origin:{license:'MIT'},review_id:'check',snapshot:'new'};
  },{name:'timer',origin:{provider:'github',license:'MIT'},draft_id:'ref1',binding:{},refs:['U1'],
     nets:['VCC'],boundary:[]},()=>{});
  await button('核对参考与接口').onclick();
  const old=button('登记为项目模块');
  assert.equal(old.disabled,true);
  const consent=root.querySelectorAll('input').find(i=>i.type==='checkbox');
  consent.checked=true;consent.onchange();
  assert.equal(old.disabled,false);
  field('端口 JSON','textarea').dispatchEvent(new Event('input'));
  assert.equal(button('登记为项目模块'),undefined);
  await old.onclick();
  assert.equal(requests.length,1);
});
