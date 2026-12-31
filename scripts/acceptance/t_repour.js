// Acceptance fixture only. The host has verified the fresh copy's session path.
const {uuid,refs}=__CLI__.args;
const delay=ms=>new Promise(resolve=>setTimeout(resolve,ms));
let project,boards;
for(let i=0;i<60;i++){
  project=await eda.dmt_Project.getCurrentProjectInfo();
  boards=await eda.dmt_Pcb.getAllPcbsInfo();
  if(project?.uuid && boards?.length)break;
  await delay(400);
}
if(!project?.uuid || boards?.length!==1 || boards[0].uuid!==uuid)throw Error('Unexpected R3 project');
const editor=eda.dmt_EditorControl;
const tab=await editor.openDocument(uuid);
if(!tab || !await editor.waitForDocumentReady(uuid,15000))throw Error('PCB not ready');
await editor.activateDocument(tab);
async function check(){
  const doc=await eda.dmt_SelectControl.getCurrentDocumentInfo();
  if(doc?.uuid!==uuid || (doc.parentProjectUuid && doc.parentProjectUuid!==project.uuid))
    throw Error('Unexpected active board');
  const parts=await eda.pcb_PrimitiveComponent.getAll();
  const pours=await eda.pcb_PrimitivePour.getAll();
  if(JSON.stringify(parts.map(c=>c.designator).sort())!==JSON.stringify(refs) || pours.length!==2)
    throw Error('Unexpected components or pours');
}
await check();
const rebuilt=await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
if(rebuilt?.length!==2)throw Error('Expected two rebuilt GND pours');
await check();
if(!await eda.pcb_Document.save())throw Error('PCB save not confirmed');
await check();
return {uuid,rebuilt:rebuilt.length,saved:true};
