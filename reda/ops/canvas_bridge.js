const args = __CLI__.args;
const editor = eda.dmt_EditorControl;
const pause = ms => new Promise(resolve => setTimeout(resolve,ms));
const step = async (label,operation,limit=4500) => {
  let timer;
  try {
    return await Promise.race([operation,new Promise((_,reject)=>{
      timer = setTimeout(()=>reject(Error(label+' 超时')),limit);
    })]);
  } finally { clearTimeout(timer); }
};
let project;
if (!args.project) await pause(1500);
for (let i=0;i<40 && !project?.uuid;i++) {
  try {
    project = await step('读取工程',eda.dmt_Project.getCurrentProjectInfo(),10000);
  } catch (err) {
    if (args.project || i!==0 || err.message!=='读取工程 超时') throw err;
  }
  if (!project?.uuid) await pause(250);
}
if (!project?.uuid || (args.project && project.uuid!==args.project)) throw Error('工程已切换或尚未就绪');
if (args.document) {
  const tab = await step('打开文档',editor.openDocument(args.document),13000);
  if (!tab || !await step('加载画布',editor.waitForDocumentReady(args.document,12000),13000)) throw Error('画布未就绪');
  await step('激活文档',editor.activateDocument(tab));
}
const current = await step('读取活动文档',eda.dmt_SelectControl.getCurrentDocumentInfo());
const target = args.documents.find(item=>item.id===current?.uuid);
if (!target || !current.tabId || (args.document && args.document!==current.uuid) ||
    (current.parentProjectUuid && current.parentProjectUuid!==project.uuid)) throw Error('请切回联动工程的图页');
const control = target.kind==='pcb' ? eda.pcb_SelectControl : eda.sch_SelectControl;
if (args.preview) {
  if (target.kind!=='pcb') throw Error('3D 预览需要 PCB');
  const preview = await step('打开 3D 预览',editor.openPcb3DPreview(current.tabId),15000);
  if (!preview) throw Error('立创 3D 预览不可用');
  return {document:current.uuid,project:project.uuid,preview:true};
}
if (args.document && target.kind==='sch') {
  await step('适配原理图',editor.zoomToAllPrimitives(current.tabId));
  await pause(350);
}
if (args.primitive) {
  await step('清空选区',control.clearSelected());
  await step('选中图元',control.doSelectPrimitives([args.primitive]));
  if (target.kind==='pcb') await step('定位选区',editor.zoomToSelectedPrimitives(current.tabId));
} else if (args.document) {
  await step('重置选区',control.clearSelected());
  if (target.kind==='pcb') await step('适配全图',editor.zoomToAllPrimitives(current.tabId));
}
if (args.document) await pause(350);
const selected = await step('读取选区',control.getAllSelectedPrimitives_PrimitiveId());
if (!Array.isArray(selected) || selected.length>512) throw Error('选区过大或不可用');
if (args.exportPage && (target.kind!=='sch'||target.id!==args.exportPage)) throw Error('原理图页已变化');
const image = args.exportPage
  ? await step('读取原理图整页',eda.sch_ManufactureData.getPngFile(),20000)
  : await step('截图',editor.getCurrentRenderedAreaImage(current.tabId),8000);
if (!image || image.size>9*1024*1024) throw Error('原生画布图像不可用');
const bytes = new Uint8Array(await image.arrayBuffer());
let binary = '';
for (let i=0;i<bytes.length;i+=16384) binary+=String.fromCharCode(...bytes.subarray(i,i+16384));
const after = await eda.dmt_SelectControl.getCurrentDocumentInfo();
if (after?.tabId!==current.tabId) throw Error('截图时文档已切换');
return {document:current.uuid, project:project.uuid, selected, png:btoa(binary)};
