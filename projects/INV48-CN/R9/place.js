const {place,board,action,w,h}=__CLI__.args,wait=ms=>new Promise(r=>setTimeout(r,ms));
let boards=[];
for(let i=0;i<60&&!boards.length;i++){boards=await eda.dmt_Pcb.getAllPcbsInfo()||[];await wait(250)}
if(boards.length!==1||boards[0].uuid!==board)throw Error('Wrong study board');
const tab=await eda.dmt_EditorControl.openDocument(board);
for(let i=0;i<65;i++){
 if(await eda.dmt_EditorControl.getDocumentReadyState(board)==='ready')break;
 await wait(300);
}
if((await eda.dmt_SelectControl.getCurrentDocumentInfo())?.uuid!==board)throw Error('Not active');
const list=await eda.pcb_PrimitiveComponent.getAll();
if(list.length!==75||list.some(c=>!place[c.designator]))throw Error('Unexpected revision');
if(action==='place'){
 if((await eda.pcb_PrimitivePolyline.getAll()).some(p=>p.layerId===11))throw Error('Not an empty study');
 for(const item of list){
  const [x,y]=place[item.designator];
  await eda.pcb_PrimitiveComponent.modify(item.primitiveId,{x,y,...(item.designator==='C3'?{rotation:180}:{})});
 }
 const outline=await eda.pcb_MathPolygon.createPolygon([0,0,'L',w,0,'L',w,h,'L',0,h,'L',0,0]);
 await eda.pcb_PrimitivePolyline.create('',11,outline,8);
 await eda.pcb_PrimitiveString.create(3,4724,300,'INV48-CN   /   R9   /   PLACEMENT STUDY ONLY   /   NO FAB OR POWER','default',65,8,5,0,false,0,false,false);
 for(const [x,y,label] of [[1380,3240,'HV RECTIFIER'],[4830,3650,'DC LINK'],[7900,3550,'AC OUTPUT'],[1320,460,'PUSH-PULL'],[4550,1820,'CONTROL'],[7700,2550,'ISOLATED DRIVE'],[8150,1500,'DANGER - HV / NO POWER']]) await eda.pcb_PrimitiveString.create(3,x,y,label,'default',58,7,5,0,false,0,false,false);
 if(!await eda.pcb_Document.save())throw Error('Save failed');
 return {count:list.length};
}
const drc=await eda.pcb_Drc.checkDetailed();
await eda.pcb_Document.zoomToBoardOutline();
await wait(800);
const image=await eda.dmt_EditorControl.getCurrentRenderedAreaImage(tab);
const png=await new Promise((resolve,reject)=>{const f=new FileReader();f.onload=()=>resolve(f.result.split(',')[1]);f.onerror=reject;f.readAsDataURL(image)});
return {drc,png};



