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
if(action==='route'){
 const baseline=await eda.pcb_Drc.checkDetailed();
 if(baseline.totalCount!==253||baseline.violations.some(i=>i.errorType!=='No Connection'))throw Error('Wrong board baseline');
 await eda.pcb_PrimitiveString.create(3,4760,6000,'R10   ROUTING STUDY   /   NO FABRICATION   /   NO POWER','default',55,8,5,0,false,0,false,false);
 const job=await eda.pcb_Document.startAutoRouting({engineConfig:{rules:{clearance:6,width:8}}});
 const id=job.jobId||job.id;
 let state='';
 for(let i=0;i<160;i++){
  await wait(1250);
  const s=await eda.pcb_Document.getAutoJobStatus(id);
  state=s.state||s.status;
  if(/done|finished|complete|success|failed|error|cancel/i.test(state))break;
 }
 if(!/done|finished|complete|success/i.test(state))return {state,id,saved:false};
 await wait(900);
 if(!await eda.pcb_Document.save())throw Error('Save failed');
 return {state,id,saved:true};
}
const drc=await eda.pcb_Drc.checkDetailed();
await eda.pcb_Document.zoomToBoardOutline();
await wait(800);
const image=await eda.dmt_EditorControl.getCurrentRenderedAreaImage(tab);
const png=await new Promise((resolve,reject)=>{const f=new FileReader();f.onload=()=>resolve(f.result.split(',')[1]);f.onerror=reject;f.readAsDataURL(image)});
return {drc,png};




