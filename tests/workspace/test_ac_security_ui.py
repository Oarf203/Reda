"""Run the security script with a small offline DOM and a fake dashboard."""
from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which('node'),'requires Node.js')
class SecurityForm(unittest.TestCase):
    def test_consent_reset_impact_preview_and_resume_hook(self):
        script = Path(__file__).resolve().parents[2]/'ui/workspace/security.js'
        controls = (script.parents[1]/'controls.js').read_text(encoding='utf8')
        harness = r"""
const assert=require('node:assert/strict');
const window={addEventListener(){}}, manager={open:true}, folders=new Map();
const selectedProject='fixture',selectedStage='P4',displayStage=(_,key)=>key;
function el(tag,textContent,parentElement){
  const node={tag,textContent,parentElement,children:[],style:{},isConnected:true,
    classList:{toggle(){}},before(){},setAttribute(k,v){if(k==='aria-label')this.ariaLabel=v;},replaceChildren(){this.children=[];},
    querySelectorAll(tag){return all(this).filter(c=>c.tag===tag);}};
  if(parentElement)parentElement.children.push(node);
  return node;
}
const all=node=>[node,...node.children.flatMap(all)];
const root=el('body',''), add=id=>Object.assign(el('div','',root),{id});
const $=selector=>all(root).find(node=>node.id===selector.slice(1));
const box=add('create-security');
add('security');add('stop-all');
const config={profiles:{
  local:{model:'offline',base_url:'http://localhost:8000/v1'},
  one:{model:'model-1',base_url:'https://one.invalid/v1',binding:'first',data_scope:'stage',key_env:'IGNORE'},
  two:{model:'model-2',base_url:'https://two.invalid/v1',protocol:'responses',data_scope:'question'}
}};
const error=reportError=e=>{throw e;};
let body, resumed=[], issued=[], completePreview;
const modal=()=>body=el('section','',root);
const resumeControl=(row,project,item)=>resumed.push([row,project,item.id]);
const view={stopped:false,policies:[],levels:{},approvals:[
  {id:'1',agent:'P4',state:'pending',digest:'one',resource:'H5 test',action:'copy',once_only:true,task:'job'},
  {id:'2',agent:'P3',state:'once',digest:'two',resource:'model',action:'cloud',resumable:true}
]};
async function invoke(operation,project,stage,raw){
  issued.push(operation);
  if(operation==='security_view')return view;
  if(operation==='security_policy_preview'){
    const {mode}=JSON.parse(raw);
    if(mode==='custom')return new Promise(resolve=>{completePreview=resolve;});
    return {changed:mode!=='standard',affected:3};
  }
  throw Error('unexpected write');
}
"""
        checks = r"""
async function check(){
  installCreateSecurity();
  const defaults={mode:'standard',drafts:false,cloud:null};
  assert.deepEqual(readCreateSecurity(),defaults);
  const assistance=$('#create-assistance');
  assert.equal(assistance.value,'guided');
  assert.deepEqual(assistance.children.map(n=>n.value),['guided','autonomous','expert','standard']);
  const model=$('#create-cloud-model'), mode=$('#create-security-mode');
  const drafts=$('#create-drafts'),confirm=$('#create-cloud-confirm');
  assert.deepEqual(model.children.map(n=>n.value),['','one','two']);
  model.value='one';model.onchange();
  assert.deepEqual(readCreateSecurity(),defaults);
  drafts.checked=confirm.checked=true;confirm.onchange();
  assert.deepEqual(readCreateSecurity(),{mode:'standard',drafts:true,cloud:{
    name:'one',model:'model-1',base_url:'https://one.invalid/v1',protocol:'chat',binding:'first',data_scope:'stage'}});
  const description=all(box).map(n=>n.textContent).join(' ');
  for(const label of ['主代理','工序','30 天','费用','one.invalid','工序上下文'])assert(description.includes(label));
  assistance.value='autonomous';assistance.onchange();
  assert.deepEqual(readCreateSecurity(),defaults);
  assert.equal(model.value,'');
  assert.equal(drafts.checked,false);
  assert.equal(confirm.checked,false);
  assert.ok(all(box).some(n=>n.textContent.includes('协作方式不增加权限')));
  assert.ok(all(box).some(n=>n.textContent.includes('原生绘图需单独批准')));
  model.value='two';model.onchange();
  assert.equal(readCreateSecurity().cloud,null);
  confirm.checked=true;mode.value='read';mode.onchange();
  assert.deepEqual(readCreateSecurity(),{...defaults,mode:'read'});
  assert(drafts.disabled);
  installCreateSecurity(box,{profiles:{}});
  assert.deepEqual(readCreateSecurity(),defaults);
  assert($('#create-cloud-model').disabled);
  await securityCenter('审批');
  const rows=body.children.filter(n=>n.tag==='section');
  assert.deepEqual(resumed,[[rows[1],'fixture','2']]);
  assert.deepEqual(rows[0].querySelectorAll('button').map(b=>b.textContent),['仅一次','拒绝']);
  await securityCenter('协作');
  const select=$('#project-assistance')||all(body).find(n=>n.id==='project-assistance');
  const saveStyle=all(body).find(n=>n.textContent==='保存协作方式');
  assert.equal(select.value,'standard');
  assert.ok(saveStyle.disabled);
  select.value='expert';select.onchange();
  assert.equal(saveStyle.disabled,false);
  assert.ok(all(body).some(n=>n.textContent.includes('签认和生产放行')));
  await securityCenter('策略');
  await Promise.resolve();
  const save=all(body).find(n=>n.textContent==='保存策略');
  assert(save.disabled);
  const policy=body.querySelectorAll('select').find(n=>n.ariaLabel==='安全模式');
  policy.value='read';policy.onchange();await Promise.resolve();
  assert.equal(save.disabled,false);
  assert(all(body).some(n=>n.textContent.includes('3 项')));
  const staleSave=save.onclick;
  policy.value='custom';policy.onchange();
  assert(save.disabled);
  for(const key of ['share','cloud']){
    const select=body.querySelectorAll('select').find(n=>n.name===key);
    assert.deepEqual(select.children.map(n=>n.value),['ask','deny']);
  }
  policy.value='standard';policy.onchange();await Promise.resolve();
  completePreview({changed:true,affected:99});
  await new Promise(resolve=>setImmediate(resolve));
  assert(save.disabled);
  assert(!all(body).some(n=>n.textContent.includes('99 项')));
  await staleSave();
  assert(issued.every(op=>['security_view','security_policy_preview'].includes(op)));
}
check().catch(e=>{console.error(e);process.exitCode=1;});
"""
        result = subprocess.run(['node','-'],input=harness+controls+script.read_text(encoding='utf8')+checks,
                                encoding='utf8',capture_output=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stderr)
