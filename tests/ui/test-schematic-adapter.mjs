// Run the installed script with an in-memory editor. No SDK, files or network.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import {Script} from 'node:vm';

const source=readFileSync(new URL('../../reda/schematic/native.js',import.meta.url),'utf8');
const script=new Script('(async()=>{\n'+source+'\n})()');

function editor(drc=[]){
  const calls=[];
  let current='page';
  const eda={
    dmt_Project:{getCurrentProjectInfo:async()=>({uuid:'trial'})},
    dmt_Schematic:{getAllSchematicsInfo:async()=>[{name:'Test',uuid:'sheet',parentProjectUuid:'trial',
      page:[{uuid:'page',name:'P5'}]}]},
    dmt_EditorControl:{openDocument:async id=>id,getDocumentReadyState:async()=>'ready',
      activateDocument:async id=>{current=id;}},
    dmt_SelectControl:{getCurrentDocumentInfo:async()=>({uuid:current})},
    sch_Document:{waitForAllDocsConsistent:async()=>calls.push('ready')},
    sch_Drc:{check:async()=>{calls.push('drc');return drc;}},
    sch_ManufactureData:{getNetlistFile:async()=>{calls.push('export');return {text:async()=>'{}'};}},
    lib_Device:{getByLcscIds:async()=>({uuid:'dev',libraryUuid:'lib',name:'fixture'})},
    sch_SourceDocument:{waitForPersistReady:async()=>true},
    sch_SourcePrimitiveComponent:{
      add:async()=>({ok:true,value:{primitiveId:'actual'}}),
      get:async()=>({ok:true,value:{primitiveId:'actual',properties:{
        'Supplier Part':'C123','Manufacturer Part':'fixture','Supplier Footprint':'0805',private:'hidden'}}})
    },
    sch_SourcePin:{getGeometry:async()=>({ok:true,value:[{pinNumber:'1',pinName:'VIN'}]})}
  };
  const run=(action,args={})=>script.runInNewContext({eda,__CLI__:{args:{page:'page',action,...args}}});
  return {run,eda,calls,change:()=>{current='changed';}};
}

test('试放返回实际料号、型号和封装，不回传其他属性',async()=>{
  const e=editor();
  const {geometry}=await e.run('place',{parts:[['R1','C123',0,0,'dev']]});
  const item=JSON.parse(JSON.stringify(geometry.R1));
  assert.equal(item.pins[0].pinName,'VIN');
  assert.deepEqual(item.identity,{code:'C123',mpn:'fixture',package:'0805'});
  assert.deepEqual(e.calls,[]);
});

test('布线前只筛查属性冲突，正式导出仍保留全部原生 DRC',async()=>{
  const flags=[{rule:'UNWIRED'},{rule:'ATTRMATCHCODE',type:'warn',
    primitives:[{name:'J2(1)',private:'hidden'}]}];
  const e=editor(flags);
  const preview=await e.run('check_devices');
  assert.deepEqual(JSON.parse(JSON.stringify(preview)),{drc:[
    {rule:'ATTRMATCHCODE',type:'warn',primitives:[{name:'J2(1)'}]}]});
  assert.deepEqual(e.calls,['ready','drc']);
  const actual=await e.run('export');
  assert.deepEqual(actual.drc,flags);
  assert.deepEqual(e.calls,['ready','drc','ready','export','drc']);
});

test('试放检查缺失或文档切换时停止，不能以空数组冒充成功',async()=>{
  await assert.rejects(editor(null).run('check_devices'),/Missing device precheck/);
  const e=editor();
  e.eda.sch_Drc.check=async()=>{e.change();return [];};
  await assert.rejects(e.run('check_devices'),/Active page changed/);
});
