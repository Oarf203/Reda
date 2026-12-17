// No browser or EDA needed. Exercise stale frames and concurrent project streams.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';

const source = readFileSync(new URL('../ui/state.js',import.meta.url),'utf8');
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
