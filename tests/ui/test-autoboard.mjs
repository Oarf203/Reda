// Targeted offline UI regression. Use the same PCB functions as the desktop.
import {strict as assert} from 'node:assert';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const nodes=[],calls=[],paints=[];
const canvas=new Proxy({}, {get:(obj,key)=>obj[key]||((...a)=>paints.push([key,...a]))});
class FakeNode {
  constructor(tag,text){
    this.tag=tag;this.textContent=text;this.value='';this.children=[];
    this.isConnected=true;this.attributes={};nodes.push(this);
  }
  setAttribute(k,v){this.attributes[k]=v;}
  getContext(){return canvas;}
  add(node){this.children.push(node);}
  replaceChildren(){for(const c of this.children)c.isConnected=false;this.children=[];}
  querySelectorAll(){return [];}
}
function el(tag,text,parent){
  const node=new FakeNode(tag,text);
  parent?.add(node);
  return node;
}
const geometry={size_mm:[30,26],parts:{U1:[5,6,0]},bounds:{U1:[4,5,6,7]},
  pads:[{net:'OUT',through:false,bounds:[4,5,5,6]}],holes:[[3,2,1]],module:null,
  fields:{GND:[.45,.45,29.55,25.55],VDD:[.45,.45,29.55,25.55]},ground:'GND',
  routes:{OUT:{width:.16,lines:[[1,4,5,8,5],[2,8,5,8,10]],vias:[[8,5]]}}};
const plan={schema:'reda.autoboard.plan.v1',id:'verified-digest',selected:1,geometry,readback:{decoupling:[]},
  result:{parts:1,net_count:1,vias:1,lines:2,length_mm:9,minimum_clearance_mm:.19,decoupling:0,
          nets:{OUT:{length_mm:9,lines:2,vias:1}}}};
const applied={engine:'autoboard',source:'candidates/rev/sample.eprj3',native_drc:'PASS',erc:'PASS',
  cam:{status:'PASS',nets:1,opens:0,shorts:0,vias:1},board_file:'candidates/rev/pcb/sample.epcb2'};
let result={...plan,selected:0,blockers:['缺少空板']},opened;
const sandbox=vm.createContext({el,sheet:()=>el('body',''),Option:class{constructor(name,id){this.value=id;}},
  workbench:{scope:()=>1},manager:{open:true,close(){}},badge:(p,t)=>el('span',t,p),
  invoke:async (name,_p,_a,json)=>{calls.push([name,JSON.parse(json)]);return result;}});
for(const f of ['controls','engineering/autoboard','engineering/pcb']){
  vm.runInContext(readFileSync(new URL('../../ui/'+f+'.js',import.meta.url),'utf8'),sandbox);
}
const byTitle=t=>nodes.findLast(n=>n.textContent===t);
const byLabel=t=>nodes.findLast(n=>n.attributes['aria-label']===t);
sandbox.pcbWorkbench('demo','project',{board:{file:'base.epcb2',snapshot:'input'},files:[]},k=>{opened=k;});
await new Promise(r=>setImmediate(r));
assert.ok(byTitle('四层预检未通过'));
assert.equal(byTitle('生成副本并做原生复验'),undefined);
result=plan;
await byTitle('四层自动布局布线').onclick();
assert.deepEqual(calls.at(-1),['pcb_plan',{board:{file:'base.epcb2',snapshot:'input'},options:{autoboard:'board-constraints.json'}}]);
const layer=byLabel('候选铜层'), net=byLabel('高亮候选网络');
assert.equal(layer.children.length,5);
net.value='OUT';net.onchange();
assert.ok(byTitle('9.00 mm · 2 段 · 1 过孔'));
for(const id of ['1','15','16','2']){layer.value=id;layer.onchange();}
assert.ok(paints.some(([cmd,text])=>cmd==='fillText'&&text==='GND'));
assert.ok(paints.some(([cmd,text])=>cmd==='fillText'&&text==='VDD'));
result=applied;
await byTitle('生成副本并做原生复验').onclick();
assert.equal(calls.at(-1)[0],'pcb_apply');
assert.equal(calls.at(-1)[1].plan_id,plan.id);
assert.equal(calls.at(-1)[1].options.autoboard,'board-constraints.json');
assert.ok(byTitle('光绘 · PASS'));
byTitle('打开候选板').onclick();
assert.equal(opened,applied.board_file);
const input=byLabel('四层自动布局布线约束');
input.value='{"schema":"reda.autoboard.v1"}';input.oninput();result=plan;
await byTitle('四层自动布局布线').onclick();
assert.equal(calls.at(-1)[1].options.autoboard.schema,'reda.autoboard.v1');
const count=calls.length;input.value='{';input.oninput();
await byTitle('四层自动布局布线').onclick();
assert.equal(calls.length,count);
console.log('PASS  four layers, net highlight, blocked preview, pinned apply, open, inline input and syntax errors');
