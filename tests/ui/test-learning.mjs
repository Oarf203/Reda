// Run with node --test tests/ui/test-learning.mjs. No model, Tauri, EDA or project is needed.
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const source=file=>readFileSync(new URL('../../ui/learning/'+file,import.meta.url),'utf8');
const context=vm.createContext({});
for(const file of ['hardware-lessons.js','hardware-labs.js','hardware-figures.js'])
  vm.runInContext(source(file),context,{filename:file});
const {lessons,labs,draw}=vm.runInContext('({lessons:hardwareLessons,labs:hardwareLabs,draw:drawHardwareFigure})',context);
const {calculate,defaults}=labs;
function approx(a,b){assert.ok(Math.abs(a-b)<1e-8,`${a} != ${b}`);}

test('15 节课覆盖稳定工序键，所有题目、反馈和实验引用完整',()=>{
  const topics=lessons.topics;
  assert.equal(topics.length,15);
  assert.equal(lessons.byId.size,topics.length);
  assert.equal(new Set(topics.map(t=>t.title)).size,topics.length);
  assert.equal(topics.filter(t=>t.stage).length,13);
  assert.deepEqual(Array.from(topics.filter(t=>t.lab),t=>t.lab).sort(),Object.keys(labs.labs).sort());
  for(const t of topics){
    assert.match(t.id,/^[a-z]+$/);
    for(const key of ['title','question','idea','task','source','tags','group'])assert.ok(t[key]?.trim(),t.id+' '+key);
    assert.equal(t.quiz.length,2);
    assert.equal(t.terms.length,2);
    for(const [name,definition] of t.terms){
      assert.ok(name&&definition);
      assert.ok(lessons.find(name).includes(t),name);
    }
    if(t.lab)assert.ok(t.tryIt);
    else assert.equal(t.cases.length,2);
    for(const [question,choices,answer,feedback] of t.quiz){
      assert.ok(question&&feedback&&choices[answer]);
      assert.equal(choices.length,3);assert.equal(new Set(choices).size,3);
    }
  }
  const stages=['budget','limits','levels','ldo','led','pinout','bypass','return','rules','dfm','cam','probe','retest'];
  stages.forEach((id,i)=>assert.equal(lessons.recommend('P'+i).id,id));
  for(const stage of ['project','custom','',undefined,'constructor'])assert.equal(lessons.recommend(stage).id,'led');
});

test('按工序与位号推荐，二极管和未知位号不被认定为 LED',()=>{
  for(const [ref,id] of [['r17','divider'],['C8','rc'],['LED1','led'],['U2','pinout'],['J14','pinout'],
    ['D12','pinout'],['Q4','pinout'],['U','levels'],['<img>','levels'],['AX93','levels']])
    assert.equal(lessons.recommend('P2',{ref}).id,id);
  assert.equal(lessons.recommend('P6',{ref:'C11'}).id,'bypass');
  assert.equal(lessons.find(' DRc cam ')[0].id,'cam');
  assert.equal(lessons.find('adc  分压')[0].id,'divider');
  assert.equal(lessons.find('低通')[0].id,'rc');
  assert.equal(lessons.find('   ').length,lessons.topics.length);
  assert.equal(lessons.find('不存在的话题').length,0);
});

test('LED 电流、功率、低于压降及电阻增大',()=>{
  const led=calculate('led',defaults('led')).values;
  approx(led.ma,1300/330);approx(led.loss,1690/330);
  assert.equal(calculate('led',[1.5,2,100]).values.ma,0);
  assert.equal(calculate('led',[2,2,100]).values.loss,0);
  approx(calculate('led',[3.3,2,660]).values.ma,led.ma/2);
});

test('看图认网只取同一快照内的唯一位号，原理图须有匹配。缺网、冲突和单一网络不出题',()=>{
  const part={ref:'C12',status:'matched'};
  const pads=[{ref:'C12',pin:'2',net:'GND'},{ref:'C11',pin:'1',net:'other'},{ref:'C12',pin:1,net:'V33'}];
  const model={document:{kind:'pcb'},board:{snapshot:'a'},parts:[part],pads};
  const read=(changes={},p=part)=>Array.from(lessons.boardQuiz({...model,...changes},p),row=>[row.pin,row.net]);
  const expected=[['1','V33'],['2','GND']];
  assert.deepEqual(read(),expected);
  assert.deepEqual(read({document:{kind:'sch'}}),expected);
  assert.deepEqual(read({document:{kind:'sch'}},{...part,status:'candidate'}),[]);
  assert.deepEqual(read({parts:[part,part]}),[]);
  assert.deepEqual(read({board:{}}),[]);
  assert.deepEqual(read({pads:undefined}),[]);
  assert.deepEqual(read({pads:Array.from({length:513},(_,i)=>({ref:'C12',pin:i,net:'N'+i}))}),[]);
  assert.deepEqual(read({pads:[...pads,pads[0]]}),expected);
  assert.deepEqual(read({pads:[...pads,{ref:'C12',pin:'1',net:'V5'}]}),[]);
  assert.deepEqual(read({pads:[pads[0],{ref:'C12',pin:'1',net:''}]}),[]);
  assert.deepEqual(read({pads:[pads[0],{ref:'C12',pin:'1',net:'GND'}]}),[]);
  assert.deepEqual(read({pads:[...pads,{ref:'C12',pin:'10',net:'X'},{ref:'C12',pin:'3',net:'Y'}]}),[...expected,['3','Y']]);
  const peers=['C3','C3','C12','U2','U3','U4'].map(ref=>({ref,pin:'1',net:'V33'}));
  const [v,gnd]=lessons.boardQuiz({...model,pads:[...pads,...peers]},part);
  assert.deepEqual(Array.from(v.others),['C3.1','U2.1','U3.1']);
  assert.deepEqual(Array.from(gnd.others),[]);
});

test('分压器带载与一阶 RC 单位换算',()=>{
  const v=calculate('divider',[3.3,10,10,1]).values;
  approx(v.open,1.65);approx(v.lower,5);approx(v.out,1.1);
  approx(calculate('divider',[3.3,10,10,0]).values.out,1.65);
  approx(calculate('divider',[5,10,10,2]).values.out,50/21);
  const atTau=calculate('rc',[10,100,1]).values;
  approx(atTau.out,3.3*(1-Math.exp(-1)));approx(atTau.hz,1000/(2*Math.PI));approx(atTau.tau,1);
  approx(calculate('rc',[10,200,1]).values.hz,atTau.hz/2);
  assert.equal(calculate('rc',[10,200,0]).values.out,0);
});

test('工作占比、静态电平、压差边界和工艺间距等号',()=>{
  approx(calculate('budget',[100,1,10]).values.avg,10.9);
  const m=calculate('levels',[2.4,2,.4,.8]).values;
  approx(m.high,.4);approx(m.low,.4);
  assert.match(calculate('levels',[2,2,.4,.8]).note,/零余量/);
  assert.match(calculate('levels',[2,2.1,.4,.8]).note,/负余量/);
  assert.equal(calculate('ldo',[5,3.3,100,.2]).values.loss,170);
  assert.equal(calculate('ldo',[3.5,3.3,100,.2]).values.loss,20);
  assert.equal(calculate('ldo',[3.4,3.3,100,.2]).values.loss,null);
  assert.equal(calculate('ldo',[3.3,5,100,.2]).values.loss,null);
  assert.equal(calculate('dfm',[.15,.15]).values.room,0);
  approx(calculate('dfm',[.18,.15]).values.room,.03);
  approx(calculate('dfm',[.1,.15]).values.room,-.05);
});

test('每项实验的所有单变量刻度产生有限结果和可读示意图，越界与非数值拒绝',()=>{
  class Element{
    attrs={};children=[];
    constructor(tag){this.tag=tag;}
    setAttribute(k,v){this.attrs[k]=v;}
    append(n){this.children.push(n);}
    replaceChildren(svg){this.svg=svg;}
  }
  context.document={createElementNS:(_ns,tag)=>new Element(tag)};
  for(const [id,spec] of Object.entries(labs.labs)){
    const input=defaults(id);
    assert.equal(calculate(id,[]),null);
    assert.equal(calculate(id,new Array(input.length)),null);
    for(const [i,f] of spec.controls.entries()){
      const values=Array.from(input);
      for(const bad of [undefined,NaN,Infinity,null,'1',-999,Symbol(),f.min+f.step/2,f.max+f.step]){
        values[i]=bad;assert.equal(calculate(id,values),null);
      }
      for(let tick=0;tick<=Math.round((f.max-f.min)/f.step);tick++){
        values[i]=Number((f.min+tick*f.step).toFixed(6));
        const result=calculate(id,values);assert.ok(result.note,id);
        assert.ok(Object.values(result.values).every(v=>v===null||Number.isFinite(v)),id);
        const host=new Element('div');draw(host,id,values,result.values);
        assert.ok(host.svg.attrs['aria-label'],id);
        assert.ok(host.svg.children.length>=4,id);
        assert.doesNotMatch(JSON.stringify([host,result]),/NaN|Infinity|undefined/);
      }
    }
  }
  assert.equal(calculate('constructor',[]),null);
  assert.equal(calculate('led',null),null);
});

test('错题优先、完成、再练与重启。仅保存 ID 和每题结果',()=>{
  let data;
  const storage=()=>({getItem:()=>data,setItem:(k,v)=>{assert.equal(k,'reda.learning.v1');data=v;}});
  const p=lessons.progress(storage);
  assert.equal(p.status('rc'),'open');assert.equal(p.first('rc'),0);
  for(const args of [['missing',0,0],['rc',1,7],['rc',-1,0],['rc','0',0]])assert.equal(p.grade(...args),undefined);
  p.visit('fake-project');assert.equal(data,undefined);
  assert.equal(p.grade('rc',1,0),-1);assert.equal(p.first('rc'),1);
  assert.equal(p.grade('rc',0,1),1);assert.equal(p.status('rc'),'review');
  assert.deepEqual(JSON.parse(data),{last:'rc',grades:{rc:[1,-1]}});
  const next=lessons.progress(storage);
  assert.equal(next.summary().review[0].id,'rc');assert.equal(next.first('rc'),1);
  assert.equal(next.grade('rc',1,2),1);
  assert.equal(next.summary().done,1);assert.equal(next.summary().review.length,0);
  assert.equal(next.status('rc'),'done');assert.equal(next.first('rc'),0);
  assert.equal(next.grade('rc',0,2),-1);assert.equal(next.summary().done,0);
});

test('存储损坏、拒绝访问或写入失败仍可答题，不带入其他键',()=>{
  for(const raw of ['{','null','true','{"last":"secret","grades":{"rc":[1],"led":[1,3],"divider":[1,1,1],"other":[1,1]}}']){
    const p=lessons.progress(()=>({getItem:()=>raw,setItem:()=>{throw Error();}}));
    assert.equal(p.summary().done,0);assert.equal(p.summary().last,undefined);
    p.grade('led',0,1);assert.equal(p.first('led'),1);assert.equal(p.summary().saved,false);
  }
  const p=lessons.progress(()=>{throw Error('blocked');});
  p.grade('led',0,1);p.grade('led',1,0);
  assert.equal(p.summary().done,1);assert.equal(p.summary().saved,false);
});
