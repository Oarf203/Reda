// Installed code only. The isolated copy must contain exactly the requested PCB.
const {uuid,count,pages,repour,plots}=__CLI__.args;
const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const step=async(label,operation,limit=5000)=>{
  let timer;
  try {
    return await Promise.race([operation,new Promise((_,reject)=>{
      timer=setTimeout(()=>reject(Error(label+' timeout')),limit);
    })]);
  } finally { clearTimeout(timer); }
};
await pause(1500);
let project;
// A cold editor may not answer the first project queries. Bound only this
// read-only handshake; never retry a failed check or accept a different PCB.
const deadline=Date.now()+(repour||plots?65000:32000);
while(!project?.uuid && Date.now()<deadline){
  try{project=await step('project',eda.dmt_Project.getCurrentProjectInfo(),Math.min(10000,deadline-Date.now()));}
  catch(e){if(e.message!=='project timeout')throw e;}
  if(!project?.uuid)await pause(400);
}
if(!project?.uuid)throw Error('No active project');
let boards;
for(let i=0;i<24&&!boards?.length;i++){
  boards=await step('list boards',eda.dmt_Pcb.getAllPcbsInfo());
  if(!boards?.length)await pause(250);
}
if(boards?.length!==1||boards[0].uuid!==uuid)throw Error('PCB identity mismatch '+JSON.stringify([uuid,boards?.map(b=>b.uuid)]));
const editor=eda.dmt_EditorControl;
let schematic;
if(pages?.length){
  const docs=await step('schematics',eda.dmt_Schematic.getAllSchematicsInfo());
  const ids=docs.flatMap(doc=>doc.page.map(p=>p.uuid));
  if(docs.length!==1||ids.length!==pages.length||!pages.every(id=>ids.includes(id)))throw Error('Schematic mismatch');
  const page=pages[0];
  const sheet=await step('open sheet',editor.openDocument(page),15000);
  if(!sheet||!await step('load sheet',editor.waitForDocumentReady(page,15000),16000))throw Error('Sheet not ready');
  await step('activate sheet',editor.activateDocument(sheet));
  const verify=async()=>{
    const active=await step('read sheet',eda.dmt_SelectControl.getCurrentDocumentInfo());
    if(active?.uuid!==page||active.parentProjectUuid&&active.parentProjectUuid!==project.uuid)throw Error('Sheet changed');
  };
  await verify();
  await step('consistent',eda.sch_Document.waitForAllDocsConsistent({timeoutMs:30000}),32000);
  const erc=await step('ERC',eda.sch_Drc.check(false,false,true),50000);
  const file=await step('netlist',eda.sch_ManufactureData.getNetlistFile('Reda.net'),30000);
  if(!Array.isArray(erc)||!file||file.size>8000000)throw Error('Incomplete schematic report');
  schematic={pages,erc,netlist:await file.text()};
  await verify();
}
const tab=await step('open PCB',editor.openDocument(uuid),repour||plots?45000:13000);
if(!tab||!await step('load PCB',editor.waitForDocumentReady(uuid,12000),13000))throw Error('PCB not ready');
await step('activate PCB',editor.activateDocument(tab));
const check=async()=>{
  const active=await step('read PCB',eda.dmt_SelectControl.getCurrentDocumentInfo());
  const components=await step('components',eda.pcb_PrimitiveComponent.getAll());
  if(active?.uuid!==uuid||active.parentProjectUuid&&active.parentProjectUuid!==project.uuid||
     components.length!==count)throw Error('PCB changed');
};
await check();
if(repour){
  const pours=await step('pours',eda.pcb_PrimitivePour.getAll());
  const refs=await step('references',eda.pcb_PrimitiveComponent.getAll());
  if(pours.length!==repour.count||JSON.stringify(refs.map(c=>c.designator).sort())!==JSON.stringify(repour.refs))
    throw Error('Unexpected components or pour count');
  const rebuilt=await step('rebuild',eda.pcb_PrimitivePour.rebuildAllCopperRegions(),90000);
  if(rebuilt?.length!==repour.count)throw Error('Missing copper fills');
  await check();
  if(!await step('save',eda.pcb_Document.save(),25000))throw Error('Save not confirmed');
  await check();
  return {uuid,rebuilt:rebuilt.length,saved:true};
}
const report=await step('DRC',eda.pcb_Drc.checkDetailed(),40000);
await check();
// Keep structured errors available for a bounded repair even when export is
// unavailable on a failing board. The Python caller validates the full report.
if(plots&&report?.state==='passed'&&report.totalCount===0&&report.failedItems===0){
  const read=async file=>{
    if(!file?.size||file.size>12000000)throw Error('Unexpected plot size');
    return await new Promise((resolve,reject)=>{
      const reader=new FileReader();
      reader.onload=()=>resolve(reader.result.split(',')[1]);
      reader.onerror=()=>reject(Error('Unable to read plot'));
      reader.readAsDataURL(file);
    });
  };
  const data=eda.pcb_ManufactureData;
  const gerber=await read(await step('Gerber',data.getGerberFile('Reda.zip'),90000));
  await check();
  const ipc=await read(await step('IPC',data.getIpcD356AFile('Reda.356a'),30000));
  await check();
  return {uuid,report,schematic,gerber,ipc};
}
return {uuid,report,schematic};
