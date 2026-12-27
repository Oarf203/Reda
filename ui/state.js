// Scope every stream to the immutable project/stage pair, even after switching tabs.
const folders = new Map();
const drafts = new Map();
let selectedProject = '', selectedStage = '';

const pendingThreads = new Map();
const threadKey = (project,stage) => JSON.stringify([project,stage||'project']);
const designEvents = new EventTarget();

function publishProgress(key,phase,fields={}) {
  const [project,stage]=JSON.parse(key);
  designEvents.dispatchEvent(new CustomEvent('progress',{
    detail:Object.freeze({project,stage,key,phase,...fields})
  }));
}

function beginThread(key) {
  if(pendingThreads.has(key))throw new Error('该会话已有请求');
  const run={steps:new Map(),text:''};
  pendingThreads.set(key,run);
  publishProgress(key,'started');
  return run;
}

function receiveFrame(key,run,frame) {
  if(pendingThreads.get(key)!==run)return;
  const event=frame.tool_progress;
  if(event){
    const previous=run.steps.get(event.number);
    run.steps.set(event.number,{started:performance.now(),...previous,...event});
    run.text='';
    publishProgress(key,'tool',{number:event.number,tool:event.tool,state:event.phase,status:event.status});
  }else if(typeof frame.delta==='string')run.text=(frame.reset===true?'':run.text)+frame.delta;
  run.paint(Boolean(event));
}

function finishThread(key,run) {
  if(pendingThreads.get(key)!==run)return;
  pendingThreads.delete(key);
  publishProgress(key,'finished',{failed:Boolean(run.error)});
}
