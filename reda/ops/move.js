const {ref, x, y} = __CLI__.args;
let boards = [];
for (let i = 0; i < 25 && !boards.length; i++) {
  boards = await eda.dmt_Pcb.getAllPcbsInfo() || [];
  if (!boards.length) await new Promise(resolve => setTimeout(resolve, 300));
}
if (boards.length !== 1) throw Error('Expected exactly one board');
const uuid = boards[0].uuid;
await eda.dmt_EditorControl.openDocument(uuid);
await eda.dmt_EditorControl.waitForDocumentReady(uuid);
const parts = await eda.pcb_PrimitiveComponent.getAll();
const match = parts.filter(c => c.designator === ref);
if (match.length !== 1) throw Error('Expected a unique designator: ' + ref);
await eda.pcb_PrimitiveComponent.modify(match[0].primitiveId, {x, y});
return {saved: await eda.pcb_Document.save(), count: parts.length};
