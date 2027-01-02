// Installed adapter. The caller supplies data only.
const a=__CLI__.args, wait=ms=>new Promise(r=>setTimeout(r,ms));
const lookupUntil=a.action==='lookup'&&a.lookupBudgetMs ? Date.now()+a.lookupBudgetMs : Infinity;
const checked=r=>{if(!r?.ok)throw Error(JSON.stringify(r?.error||r));return r.value};
const control=eda.dmt_EditorControl;
let project,sch,page,tab;
for(let i=0;i<55;i++){
  project=await eda.dmt_Project.getCurrentProjectInfo();
  sch=(await eda.dmt_Schematic.getAllSchematicsInfo())?.find(s=>s.page?.some(p=>p.uuid===a.page));
  page=sch?.page.find(p=>p.uuid===a.page);
  if(project?.uuid && page && sch.parentProjectUuid===project.uuid) break;
  await wait(350);
}
if(!page || !project?.uuid || sch.parentProjectUuid!==project.uuid)throw Error('Unexpected schematic');
const boardMatches=async()=>(await eda.dmt_Pcb.getAllPcbsInfo()).some(b=>b.uuid===a.pcb);
if(a.action==='ready')return {ready:true,board:await boardMatches()};
const timings_ms={library:0,geometry:0};
async function timed(key,read){
  const start=Date.now();
  try{return await read()}
  finally{timings_ms[key]+=Math.max(0,Date.now()-start)}
}
const id={projectId:project.uuid,schematicName:sch.name,pageName:page.name};
async function open(uid){
  tab=await control.openDocument(uid);
  for(let i=0;i<55;i++){
    if(await control.getDocumentReadyState(uid)==='ready'){
      await control.activateDocument(tab);
      if((await eda.dmt_SelectControl.getCurrentDocumentInfo())?.uuid!==uid)throw Error('Document changed');
      return;
    }
    await wait(350);
  }
  throw Error('Document not ready');
}
async function device(d){
  if(!d?.symbolUuid)return null;
  const prop=d.otherProperty||{};
  const g=await timed('geometry',()=>eda.lib_Symbol.getGeometry(d.symbolUuid,d.libraryUuid));
  if(!g?.pins)return null;
  const pins=Object.fromEntries(g.pins.map(p=>[p.pinNumber,p.pinName||String(p.pinNumber)]));
  if(Object.keys(pins).length!==g.pins.length)throw Error('Duplicate physical pins');
  return {code:prop['Supplier Part'],mpn:prop['Manufacturer Part']||d.name,manufacturer:prop.Manufacturer,
    package:prop['Supplier Footprint']||d.footprintName,device:d.uuid,symbol:d.symbolUuid,
    footprint:d.footprintUuid,library:d.libraryUuid,source:prop.Datasheet||prop['Supplier Part'],
    ...Object.fromEntries(['Value','Tolerance'].filter(k=>typeof prop[k]==='string' && prop[k].trim()
        && prop[k].length<=64).map(k=>[k,prop[k]])),
    description:d.description,box:g.fullBBox,pins};
}
async function restoreValueName(actual,device) {
  const properties={...actual.properties};
  // Some Source placements replace the library's dynamic value label by a literal MPN.
  // Restrict correction to an exact, still-matching catalogue part and an equal Value.
  const library=device?.otherProperty;
  if(library?.Name!=='={Value}' || !properties.Value || properties.Value!==library.Value ||
     !properties['Supplier Part'] || properties['Supplier Part']!==library['Supplier Part'] ||
     !library['Manufacturer Part'] || properties['Manufacturer Part']!==library['Manufacturer Part'] ||
     properties.Name!==library['Manufacturer Part'])return false;
  for(const k of ['Symbol','SymbolName','Device','DeviceName','Devices','Footprint','FootprintName',
                  'Footprints','Unique ID'])delete properties[k];
  properties.Name=library.Name;
  checked(await eda.sch_SourcePrimitiveComponent.update({...id,primitiveId:actual.primitiveId,properties}));
  return true;
}
if(a.action==='lookup'||a.action==='devices'){
  const groups={source:['sch_SourcePrimitiveComponent.add','sch_SourcePin.getGeometry','sch_SourcePrimitiveWire.add',
    'sch_SourcePrimitiveAttribute.addNetLabel','sch_SourcePin.setNoConnect','sch_SourceDocument.waitForPersistReady'],
    library:['lib_Device.getByLcscIds','lib_Device.search','lib_Symbol.getGeometry'],
    canvas:['sch_PrimitiveComponent.create','sch_PrimitiveComponent.modify','sch_PrimitiveWire.create','sch_Document.save'],
    export:['sch_ManufactureData.getNetlistFile','sch_Drc.check'],pcb:['pcb_Document.importChanges','pcb_Document.save']};
  const missing=Object.fromEntries(Object.entries(groups).map(([k,v])=>[k,v.filter(n=>{
    const [obj,fn]=n.split('.');return typeof eda[obj]?.[fn]!=='function';
  })]));
  const codes=a.codes||(/^C[0-9]+$/.test(a.query)?[a.query]:
    (await timed('library',()=>eda.lib_Device.search(a.query,undefined,undefined,undefined,8,1)))
      .map(d=>d.otherProperty?.['Supplier Part']).filter(Boolean));
  const devices={};
  let limited=false,attempted=false;
  for(const code of new Set(codes)){
    // No racing/cancelling LCEDA calls. Yield the verified prefix while
    // the editor is still usable for the next authorized search term.
    if(attempted && Date.now()>=lookupUntil){limited=true;break;}
    attempted=true;
    const dev=await device(await timed('library',()=>eda.lib_Device.getByLcscIds(code)));
    if(dev && dev.code===code)devices[code]=dev;
  }
  return {devices,missing,...(limited?{limited}:{}),board:await boardMatches(),
          ...(a.action==='lookup'?{timings_ms}:{})};
}
if(a.action==='frame' && a.live){
  await open(a.page);
  await control.zoomToAllPrimitives(tab);
  await wait(220);
  const img=await control.getCurrentRenderedAreaImage(tab);
  if(!img||img.size>2000000)return {};
  const data=new Uint8Array(await img.arrayBuffer());
  let s='';
  for(let i=0;i<data.length;i+=16384)s+=String.fromCharCode(...data.subarray(i,i+16384));
  if((await eda.dmt_SelectControl.getCurrentDocumentInfo())?.uuid!==a.page)throw Error('Active page changed');
  return {png:btoa(s)};
}
if(a.action==='sync'){
  await open(a.pcb);
  const before=await eda.pcb_PrimitiveComponent.getAll();
  if(before.length)throw Error('PCB must be empty');
  const imported=await eda.pcb_Document.importChanges(sch.uuid,true);
  if(!imported)throw Error('PCB import refused');
  for(let i=0;i<20;i++){
    await wait(400);
    if((await eda.pcb_PrimitiveComponent.getAll()).length)break;
  }
  if(!await eda.pcb_Document.save())throw Error('PCB save failed');
  return {refs:(await eda.pcb_PrimitiveComponent.getAll()).map(c=>c.designator)};
}
if(a.action==='check_devices'){
  await open(page.uuid);
  await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:30000});
  const drc=await eda.sch_Drc.check(false,false,true);
  if(!Array.isArray(drc))throw Error('Missing device precheck');
  if((await eda.dmt_SelectControl.getCurrentDocumentInfo())?.uuid!==a.page)throw Error('Active page changed');
  return {drc:drc.filter(row=>row?.rule==='ATTRMATCHCODE').slice(0,8).map(row=>({
    rule:row.rule,type:row.type,primitives:(row.primitives||[]).slice(0,20).map(p=>({name:String(p?.name||'').slice(0,80)}))
  }))};
}
if(a.action==='export'){
  await open(page.uuid);
  await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:30000});
  const enet=await (await eda.sch_ManufactureData.getNetlistFile('schematic.net')).text();
  const drc=await eda.sch_Drc.check(false,false,true);
  return {enet,drc};
}
if(a.action==='place'||a.action==='wire'){
  const geometry={},cache=new Map(),selected=new Map();
  if(a.live)await open(a.page);
  async function active(){
    if(a.live && (await eda.dmt_SelectControl.getCurrentDocumentInfo())?.uuid!==a.page)throw Error('Active page changed');
  }
  for(const [designator,code,x,y,uuid] of a.parts||[]){
    await active();
    if(!cache.has(code))cache.set(code,await eda.lib_Device.getByLcscIds(code));
    const d=cache.get(code);
    if(!d || d.uuid!==uuid)throw Error('Device changed '+code);
    selected.set(designator,d);
    let primitiveId;
    if(a.live){
      const c=await eda.sch_PrimitiveComponent.create(d,x,y,undefined,0,false,true,true);
      primitiveId=c.getState_PrimitiveId();
      await eda.sch_PrimitiveComponent.modify(primitiveId,{designator});
      await control.zoomToAllPrimitives(tab);
    }else{
      primitiveId=checked(await eda.sch_SourcePrimitiveComponent.add({...id,libraryUuid:d.libraryUuid,name:d.name,x,y,designator})).primitiveId;
    }
    geometry[designator]={primitiveId};
  }
  for(const [net,line,label] of a.routes||[]){
    await active();
    if(a.live){
      if(!await eda.sch_PrimitiveWire.create(line.flat(),net))throw Error('Cannot draw '+net);
    }else{
      checked(await eda.sch_SourcePrimitiveWire.add({...id,line,net}));
      if(label){
        const [x,y]=line[1];
        checked(await eda.sch_SourcePrimitiveAttribute.addNetLabel({...id,net,x,y}));
      }
    }
  }
  for(const [net,[x,y]] of a.labels||[]){
    if(a.live)throw Error('Use a separate persistence session for labels');
    checked(await eda.sch_SourcePrimitiveAttribute.addNetLabel({...id,net,x,y}));
  }
  for(const [primitiveId,pinId] of a.nc||[]){
    if(a.live)throw Error('Use a separate persistence session for NC');
    checked(await eda.sch_SourcePin.setNoConnect({...id,primitiveId,pinId}));
  }
  if(a.live){
    await active();
    await eda.sch_Document.save();
    await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:20000});
  }
  async function persist(){
    const result=await eda.sch_SourceDocument.waitForPersistReady({projectId:project.uuid,timeoutMs:45000});
    if(result===false||result?.ok===false)throw Error('Write not persisted');
  }
  await persist();
  let changed=false;
  for(const [ref,item] of Object.entries(geometry)){
    const actual=checked(await eda.sch_SourcePrimitiveComponent.get({...id,designator:ref}));
    if(!a.live && await restoreValueName(actual,selected.get(ref)))changed=true;
    item.primitiveId=actual.primitiveId;
    const props=actual.properties||{};
    item.identity={code:props['Supplier Part'],mpn:props['Manufacturer Part'],package:props['Supplier Footprint']};
    item.pins=checked(await eda.sch_SourcePin.getGeometry({...id,primitiveId:actual.primitiveId}));
  }
  if(changed)await persist();
  return {geometry};
}
throw Error('Unknown operation');
