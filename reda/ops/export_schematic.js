// Read only. An unsaved, empty or unrelated editor document is never an ENET source.
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
let phase='load';
const work=async()=>{
let page, project;
for (let i=0; i<40; i++){
  project=await eda.dmt_Project.getCurrentProjectInfo();
  page=(await eda.dmt_Schematic.getAllSchematicsInfo())?.[0]?.page?.[0];
  if(project && page) break;
  await wait(400);
}
if (!page || page.uuid!==__CLI__.args.page) throw Error('Unexpected page '+page?.uuid);
phase='open';
await eda.dmt_EditorControl.openDocument(page.uuid);
phase='ready';
for (let i=0;i<60;i++){
  if(await eda.dmt_EditorControl.getDocumentReadyState(page.uuid)==='ready')break;
  await wait(400);
}
if(await eda.dmt_EditorControl.getDocumentReadyState(page.uuid)!=='ready')throw Error('Page not ready');
phase='sync';
await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:15000});
phase='export';
const file=await eda.sch_ManufactureData.getNetlistFile('schematic.net');
phase='read';
const enet=await file.text();
phase='drc';
const drc=await eda.sch_Drc.check(false,false,true);
return {enet,drc,page:page.uuid};
};
return Promise.race([work().catch(e=>({error:String(e),phase})),wait(75000).then(()=>({error:'Timed out',phase}))]);
