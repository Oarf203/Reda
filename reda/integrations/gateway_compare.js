// Trusted helper: run only on a private LCEDA copy, never on the interactive editor.
const {uuid} = __CLI__.args;
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
async function step(name, promise, timeout=5000) {
  let timer;
  try {
    return await Promise.race([promise, new Promise((_,reject) => {
      timer=setTimeout(()=>reject(Error(name+' timeout')),timeout);
    })]);
  } finally { clearTimeout(timer); }
}
// The first project query can stall on a cold headless editor. Only the
// readiness handshake may repeat, never the actual layout observation.
await wait(1500);
let project;
const deadline=Date.now()+30000;
while (!project?.uuid && Date.now()<deadline) {
  try {
    project=await step('project',eda.dmt_Project.getCurrentProjectInfo(),Math.min(deadline-Date.now(),9000));
  } catch (error) {
    if (error.message!=='project timeout') throw error;
  }
  if (!project?.uuid) await wait(350);
}
if (!project?.uuid) throw Error('Editor not ready');
let boards;
for (let i=0; i<20 && !boards?.length; i++) {
  boards = await step('boards',eda.dmt_Pcb.getAllPcbsInfo());
  if (!boards?.length) await wait(300);
}
if (boards?.length !== 1 || boards[0].uuid !== uuid) throw Error('Unexpected PCB');
const editor = eda.dmt_EditorControl;
const tab = await step('open',editor.openDocument(uuid),30000);
if (!tab || !await step('ready',editor.waitForDocumentReady(uuid,15000),16000)) throw Error('PCB not ready');
await step('activate',editor.activateDocument(tab));
const check = async () => {
  const current = await step('document',eda.dmt_SelectControl.getCurrentDocumentInfo());
  if (current?.uuid !== uuid || current.tabId !== tab ||
      (current.parentProjectUuid && current.parentProjectUuid!==project.uuid)) throw Error('Changed document');
};
await check();
const parts = await step('components',eda.pcb_PrimitiveComponent.getAll());
if (!Array.isArray(parts) || parts.length > 200) throw Error('Outside comparison bounds');
const components = parts.map(c => ({
  ref: c.designator ?? c.getState_Designator?.(),
  primitiveId: c.primitiveId ?? c.getState_PrimitiveId?.(),
  x: c.x ?? c.getState_X?.(), y: c.y ?? c.getState_Y?.(),
  rotation: c.rotation ?? c.getState_Rotation?.()
}));
await check();
return {uuid, components};
