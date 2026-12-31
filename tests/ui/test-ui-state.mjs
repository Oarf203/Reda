// No browser or EDA needed. Exercise stale frames and concurrent project streams.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';

const source = readFileSync(new URL('../../ui/state.js',import.meta.url),'utf8');
const api = runInNewContext(source+'\n({beginThread,finishThread,receiveFrame,threadKey,designEvents})',
  {performance,EventTarget,CustomEvent});
const events=[];
api.designEvents.addEventListener('progress',e=>events.push(e.detail));
const a=api.threadKey('A','P1'), b=api.threadKey('B','P1');
const first=api.beginThread(a), second=api.beginThread(b);
first.paint=second.paint=()=>{};
assert.throws(()=>api.beginThread(a));
api.receiveFrame(a,first,{delta:'private'});
api.receiveFrame(b,second,{tool_progress:{number:1,tool:'read_input',phase:'running'}});
assert.equal(first.text,'private');
assert.equal(first.steps.size,0);
assert.equal(second.steps.size,1);
api.finishThread(a,first);
const next=api.beginThread(a);
api.receiveFrame(a,first,{delta:'late'});
api.finishThread(a,first);
assert.equal(next.text,'');
assert.equal(first.text,'private');
assert.throws(()=>api.beginThread(a));
assert.equal(events.filter(e=>e.phase==='finished').length,1);
assert.equal(events.find(e=>e.phase==='tool').project,'B');
assert.ok(!JSON.stringify(events).includes('private'));
console.log('UI stream isolation passed');

// Simulate an invisible tab, re-mounted panel, and a late callback after cancellation.
const frames=new Map(), paints=[];
let sequence=0;
const batched=runInNewContext(source+'\n({beginThread,finishThread,receiveFrame})',{
  performance,EventTarget,CustomEvent,
  requestAnimationFrame(fn){const id=sequence++;frames.set(id,fn);return id;},
  cancelAnimationFrame(id){frames.delete(id);}
});
const run=batched.beginThread(a);
run.paint=()=>assert.fail('a stale panel painted');
for(let i=0;i<1000;i++)batched.receiveFrame(a,run,{delta:String(i%10)});
assert.equal(run.text,'0123456789'.repeat(100));
assert.equal(frames.size,1);
run.paint=tools=>paints.push([tools,run.text]);
const paint=frames.get(0);frames.delete(0);paint();
assert.deepEqual(paints,[[false,run.text]]);
batched.receiveFrame(a,run,{reset:true,delta:'新'});
const late=frames.get(1);
batched.receiveFrame(a,run,{tool_progress:{number:1,tool:'read_input',phase:'running'}});
assert.equal(frames.size,0);
assert.deepEqual(paints.at(-1),[true,'']);
batched.receiveFrame(a,run,{delta:'末'});
batched.receiveFrame(a,run,{delta:'字'});
late();
assert.equal(paints.length,2);
const last=frames.get(2);
run.error='中断';
batched.finishThread(a,run);
assert.deepEqual(paints.at(-1),[false,'末字']);
assert.equal(frames.size,0);
batched.beginThread(a);last();
assert.equal(paints.length,3);
console.log('UI frame batching and final flush passed');

const operations = readFileSync(new URL('../../ui/workspace/operations.js',import.meta.url),'utf8');
const labels = runInNewContext(operations+'\nboardInventoryLabels',{$:()=>({})});
const file = 'board/pcb/PCB1.epcb2';
const inventory = {enabled_copper:4,physical_order:[1,15,16,2],outline_mm:[98,76],
  outline_polys:1,lines:309,vias:159,pours:5};
const routed = labels({file,inventory});
assert.equal(routed.option,'4 层 · 309 段 · '+file);
assert.match(routed.detail,/98 × 76 mm.*自顶向下 1 \/ 15 \/ 16 \/ 2.*309 段线 · 159 个过孔 · 5 个铺铜区/);
const synced = labels({file,inventory:{enabled_copper:2,physical_order:[1,2],outline_polys:0,lines:0,vias:0,pours:0}});
assert.match(synced.option,/^2 层 · 0 段/);
assert.match(synced.detail,/未识别到板框/);
for (const physical_order of [null,[1,2],[1,15,15,2]]) {
  const partial=labels({file,inventory:{...inventory,physical_order,outline_mm:null}});
  assert.match(partial.detail,/板框尺寸待核.*启用 4 层 · 物理顺序待核/);
  assert.doesNotMatch(partial.detail,/自顶向下|通过/);
}
assert.equal(labels({file}).option,file);
assert.equal(labels({file,inventory:{}}).detail,'');
console.log('PCB inventory labels passed');
