const wait = ms=>new Promise(r=>setTimeout(r,ms));
const {parts,nets,action}=__CLI__.args;
let project,sch,page;
for(let i=0;i<60;i++){
  project=await eda.dmt_Project.getCurrentProjectInfo();
  sch=(await eda.dmt_Schematic.getAllSchematicsInfo())?.[0];
  page=sch?.page?.[0];
  if(project && page) break;
  await wait(400);
}
if(!project?.name?.endsWith('BREATH-555-R3') || !page) throw Error('R3 not loaded');
const id={projectId:project.uuid,schematicName:sch.name,pageName:page.name};
const checked=r=>{if(!r?.ok) throw Error(JSON.stringify(r?.error||r));return r.value};
const cache={},geometry={},out={errors:[],geometry};
let phase='add';
try{
  for(const [designator,[code,x,y]] of Object.entries(parts)){
    phase='part '+designator;
    let comp=(await eda.sch_SourcePrimitiveComponent.get({...id,designator}))?.value;
    if(!comp && action!=='wire'){
      const dev=cache[code]??=await eda.lib_Device.getByLcscIds(code);
      comp=checked(await eda.sch_SourcePrimitiveComponent.add({...id,libraryUuid:dev.libraryUuid,name:dev.name,x,y,designator}));
    }
    if(!comp)throw Error('missing');
    const primitiveId=comp.primitiveId;
    const pins=checked(await eda.sch_SourcePin.getGeometry({...id,primitiveId}));
    geometry[designator]=pins.map(p=>[p.pinNumber,p.pinName,p.x,p.y,p.side]);
    if(pins.length!==Object.keys(nets).filter(k=>k.startsWith(designator+'.')).length)
      out.errors.push([designator,pins.length,comp.name]);
  }
  if(action!=='add' && !out.errors.length){
    for(const designator of Object.keys(parts)){
      const {primitiveId}=checked(await eda.sch_SourcePrimitiveComponent.get({...id,designator}));
      const pins=checked(await eda.sch_SourcePin.getGeometry({...id,primitiveId}));
      for(const p of pins){
        phase=designator+'.'+p.pinNumber;
        const net=nets[phase];
        if(net===undefined)throw Error('unknown pin');
        if(!net){
          checked(await eda.sch_SourcePin.setNoConnect({...id,primitiveId,pinId:p.pinId}));
          continue;
        }
        const [dx,dy]=({left:[-1,0],right:[1,0],top:[0,1],bottom:[0,-1]})[String(p.side).toLowerCase()]||[1,0];
        const x=p.x+dx*30,y=p.y+dy*30;
        checked(await eda.sch_SourcePrimitiveWire.add({...id,line:[[p.x,p.y],[x,y]],net}));
        checked(await eda.sch_SourcePrimitiveAttribute.addNetLabel({...id,net,x,y}));
      }
    }
  }
}catch(e){out.error=phase+' '+String(e)}
out.persist=await eda.sch_SourceDocument.waitForPersistReady({projectId:project.uuid,timeoutMs:60000});
return out;
