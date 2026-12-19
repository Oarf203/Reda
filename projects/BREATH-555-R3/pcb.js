const {place,action}=__CLI__.args;
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const out={files:{}};
const b64=blob=>new Promise((resolve,reject)=>{
  const r=new FileReader();
  r.onload=()=>resolve(String(r.result).split(',')[1]);
  r.onerror=reject;
  r.readAsDataURL(blob);
});
async function open(doc){
  const tab=await eda.dmt_EditorControl.openDocument(doc.uuid);
  for(let i=0;i<50;i++){
    if(await eda.dmt_EditorControl.getDocumentReadyState(doc.uuid)==='ready')return tab;
    await wait(400);
  }
  throw Error('not ready '+doc.uuid);
}
let phase='load';
try{
  let project,page,pcb;
  for(let i=0;i<60;i++){
    project=await eda.dmt_Project.getCurrentProjectInfo();
    page=(await eda.dmt_Schematic.getAllSchematicsInfo())?.[0]?.page?.[0];
    pcb=(await eda.dmt_Pcb.getAllPcbsInfo())?.[0];
    if(project&&page&&pcb)break;
    await wait(400);
  }
  if(!project.name.endsWith('BREATH-555-R3'))throw Error('not R3');
  if(['check','pcb'].includes(action)){
    phase='schematic';
    await open(page);
    await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:60000});
    out.sch=await eda.sch_Drc.check(false,false,true);
    const f=await eda.sch_ManufactureData.getNetlistFile('R3.net');
    out.files['actual.json']=await b64(f);
    if(action==='check')return out;
  }
  phase='board';
  const tab=await open(pcb);
  if(action==='pcb'){
    phase='import';
    out.imported=!!await eda.pcb_Document.importChanges(undefined,true);
    await wait(1500);
    await eda.pcb_Document.save();
  }
  const comps=await eda.pcb_PrimitiveComponent.getAll();
  out.count=comps.length;
  out.missing=Object.keys(place).filter(d=>!comps.some(c=>c.designator===d));
  if(out.missing.length || comps.length!==Object.keys(place).length)throw Error('board mismatch');
  if(action!=='export'){
    phase='placement';
    await eda.pcb_Document.clearRouting();
    for(const c of comps){
      const [x,y]=place[c.designator];
      await eda.pcb_PrimitiveComponent.modify(c.primitiveId,{x,y});
    }
    const poly=(n)=>eda.pcb_MathPolygon.createPolygon([n,n,'L',2540-n,n,'L',2540-n,1540-n,'L',n,1540-n,'L',n,n]);
    phase='outline';
    if(!(await eda.pcb_PrimitivePolyline.getAll()).some(p=>p.layerId===11))
      await eda.pcb_PrimitivePolyline.create('',11,await poly(0),10);
    await eda.pcb_Document.save();
    phase='routing';
    const job=await eda.pcb_Document.startAutoRouting({engineConfig:{rules:{clearance:24,width:10}}});
    for(let i=0;i<90;i++){
      await wait(1200);
      const v=await eda.pcb_Document.getAutoJobStatus(job.jobId||job.id);
      out.route=v.state||v.status;
      if(/done|finished|complete|success|failed|error|cancel/i.test(out.route))break;
    }
    await eda.pcb_Document.save();
    phase='copper';
    if(!(await eda.pcb_PrimitivePour.getAll()).length){
      for(const layer of [1,2])
        await eda.pcb_PrimitivePour.create('GND',layer,await poly(20),'solid',false,'GND'+layer,5,10,false);
    }
    out.pours=(await eda.pcb_PrimitivePour.rebuildAllCopperRegions()).length;
    phase='silk';
    if(!(await eda.pcb_PrimitiveString.getAll()).length){
      for(const [x,y,text,size] of [[1880,235,'BREATH   /   555     R3',64],[1880,125,'1S   4.2V    /    PROTECTED PACK',38],[430,337,'NTC    -',38],[890,337,'BAT+   -',38],[680,1480,'CHG',32],[920,1480,'FULL',32],[2280,1290,'FADE',36],[270,1420,'USB  5V',40]]){
        try{await eda.pcb_PrimitiveString.create(3,x,y,text,'default',size,6,5,0,false,0,false,false);}
        catch(e){out.silkError=String(e)}
      }
    }
    out.save=await eda.pcb_Document.save();
  }
  phase='drc';
  out.drc=await eda.pcb_Drc.checkDetailed();
  phase='fab';
  out.files['R3-gerber.zip']=await b64(await eda.pcb_ManufactureData.getGerberFile('R3.zip'));
  out.files['R3-bom.tsv']=await b64(await eda.pcb_ManufactureData.getBomFile('R3.csv','csv'));
  out.files['R3-pnp.xlsx']=await b64(await eda.pcb_ManufactureData.getPickAndPlaceFile('R3.xlsx'));
  phase='preview';
  await eda.pcb_Document.zoomToBoardOutline();
  await wait(600);
  out.files['R3-board.png']=await b64(await eda.dmt_EditorControl.getCurrentRenderedAreaImage(tab));
}catch(e){out.error=phase+' '+String(e)}
return out;
