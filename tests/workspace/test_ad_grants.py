"""Offline, disposable projects only. No live model or desktop credentials."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from reda.core import security as sec
from reda.engine.dashboard import dashboard
from reda.model import providers, tool_registry
from reda.model.project_security import DRAFTS
from reda.pipeline import catalog


class ProjectGrants(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.project = home/'projects'/'trial'
        self.enterContext(patch.dict(os.environ, REDA_PROJECTS=str(self.project.parent),
            REDA_CONFIG_HOME=str(home/'config'), REDA_AD_DUMMY='never-sent-fixture',
            REDA_REFERENCE_ROOTS='', REDA_STREAM_SCOPE=''))
        self.enterContext(patch('socket.socket.connect',side_effect=AssertionError('offline only')))
        self.opener = self.enterContext(patch('urllib.request.build_opener'))
        dashboard('create','trial')
        dashboard('create','other')
        self.config = dict(model='fixture',key_env='REDA_AD_DUMMY',base_url='https://example.invalid/v1',
                           protocol='chat',data_scope='full',stream=False,tool_mode='text')
        providers.activate('offline',dict(self.config,base_url='http://localhost:9999/v1'))
        providers.activate('test',self.config)
        self.cloud = 'test · fixture · https://example.invalid/v1/chat/completions · 历史、记忆、工序上下文和问题'

    def preview(self):
        return dashboard('security_grant_preview','trial','P0','{}')

    def choices(self,**updates):
        args = dict(snapshot=self.preview()['snapshot'],days=1,confirm=True,drafts=True,cloud=self.cloud)
        args.update(updates)
        return args

    def apply(self,args):
        return dashboard('security_grant','trial','P0',json.dumps(args))

    def rows(self):
        return dashboard('security_view','trial')['approvals']

    def revoke(self,identifier):
        dashboard('security_decide','trial','project',json.dumps(dict(choice='revoked',id=identifier)))

    def test_default_explicit_scope_and_expiry(self):
        added = catalog.add(self.project,'已有工序')['id']
        view = self.preview()
        self.assertEqual(self.rows(),[])
        self.assertEqual([i['resource'] for i in view['offers'] if i['action']=='cloud'],[self.cloud])
        for private in ('never-sent-fixture','REDA_AD_DUMMY','localhost'):
            self.assertNotIn(private,json.dumps(view))
        prior = sec.control()
        request = self.choices()
        grant = self.apply(request)
        self.assertEqual(grant['grants'],1+len(DRAFTS))
        self.assertEqual(sec.control(),prior)
        self.assertFalse(dashboard('security_view','trial')['policies'])
        with self.assertRaises(ValueError):
            self.apply(request)
        self.assertEqual(self.preview()['offers'],[])
        self.assertEqual(len(self.rows()),grant['grants'])
        for item in self.rows():
            self.assertEqual(set(item['agents']),{'project',added,*catalog.BUILTINS})
        for agent in ('project','P0','P4',added):
            with sec.session(self.project,agent):
                for step in range(3):
                    sec.authorize(self.project,agent,'cloud',self.cloud,step)
                    for resource in DRAFTS:
                        sec.authorize(self.project,agent,'project',resource,step)
                for action,resource in [('cloud','research github'),('cloud',self.cloud+' / other'),
                                        ('project','sim_run'),('project','hardware.apply')]:
                    with self.assertRaises(sec.ApprovalRequired):
                        sec.authorize(self.project,agent,action,resource)
        new = catalog.add(self.project,'后来工序')['id']
        for project,agent in [(self.project,new),(self.project.parent/'other','project')]:
            with sec.session(project,agent), self.assertRaises(sec.ApprovalRequired):
                sec.authorize(project,agent,'cloud',self.cloud)
        with patch('reda.core.security.time.time',return_value=grant['expires']):
            with self.assertRaisesRegex(ValueError,'预览已过期'):
                self.apply(request)
            with self.assertRaises(sec.ApprovalRequired):
                sec.authorize(self.project,'project','cloud',self.cloud)
        self.opener.assert_not_called()

    def test_no_unreviewed_choices_or_scope_drift(self):
        request = self.choices()
        for change in (dict(confirm=False),dict(confirm=1),dict(days=True),dict(days=100),
                       dict(drafts=1),dict(cloud='*'),dict(cloud='research github'),
                       dict(drafts=False,cloud=None),dict(snapshot='stale'),dict(scope='global'),
                       dict(agents=['*']),dict(resource='draw_native')):
            with self.subTest(change=change),self.assertRaises(ValueError):
                self.apply(dict(request,**change))
        for project in ('','../other','other','missing'):
            with self.assertRaises(ValueError):
                dashboard('security_grant',project,'project',json.dumps(request))
        for project in ('','../other','missing'):
            with self.assertRaises(ValueError):
                dashboard('security_grant_preview',project)
        with self.assertRaises(ValueError):
            dashboard('security_grant_preview','trial','project','{"confirm":true}')
        with self.assertRaises(ValueError):
            dashboard('security_grant','trial','project','{"confirm":false,"confirm":true}')
        with sec.session(self.project,'project'),self.assertRaises(sec.AccessDenied):
            self.apply(request)
        catalog.add(self.project,'临时增加')
        with self.assertRaises(ValueError):
            self.apply(request)
        request = self.choices()
        providers.activate('test',dict(self.config,data_scope='stage'))
        with self.assertRaises(ValueError):
            self.apply(request)
        request = self.choices(cloud=None)
        dashboard('security_stop','trial')
        with self.assertRaises(sec.AccessDenied):
            self.apply(request)
        dashboard('security_resume','trial')
        with self.assertRaises(ValueError):
            self.apply(request)
        self.assertEqual(self.rows(),[])
        self.opener.assert_not_called()

    def test_creation_and_per_actor_grants_not_reissued_or_extended(self):
        dashboard('create','new','',json.dumps(dict(scheme='default',security=dict(mode='standard',drafts=True))))
        offers = dashboard('security_grant_preview','new')['offers']
        self.assertEqual([item['action'] for item in offers],['cloud'])
        with self.assertRaises(sec.ApprovalRequired) as pending:
            sec.authorize(self.project,'P4','cloud',self.cloud,'fixture')
        identifier = pending.exception.approval_id
        dashboard('security_decide','trial','P4',json.dumps(dict(choice='project',id=identifier)))
        previous, = self.rows()
        self.apply(self.choices(drafts=False))
        extra,old = self.rows()
        self.assertEqual(old,previous)
        self.assertNotIn('P4',extra['agents'])
        self.revoke(extra['id'])
        sec.authorize(self.project,'P4','cloud',self.cloud,'another')
        with self.assertRaises(sec.ApprovalRequired):
            sec.authorize(self.project,'P5','cloud',self.cloud,'another')

    def test_standard_sensitive_operations_and_unrelated_pending_stay_separate(self):
        dashboard('create','new','',json.dumps(dict(scheme='default',security=dict(mode='standard'))))
        project = self.project.parent/'new'
        with sec.session(project,'project'):
            for action,name in [('copy','draw_native'),('restore','restore_item'),('share','save_lesson'),
                                ('archive','decide_change'),('cloud','research github')]:
                with self.assertRaises(sec.ApprovalRequired):
                    sec.authorize(project,'project',action,name)
        before = dashboard('security_view','new')['approvals']
        view = dashboard('security_grant_preview','new')
        dashboard('security_grant','new','project',json.dumps(self.choices(snapshot=view['snapshot'])))
        self.assertEqual([a for a in dashboard('security_view','new')['approvals'] if a['state']=='pending'],before)
        with sec.session(project,'project'), self.assertRaises(sec.ApprovalRequired):
            sec.authorize(project,'project','copy','draw_native')

    def test_denials_archives_and_revoke(self):
        dashboard('security_policy','trial','P3',json.dumps(dict(mode='custom',rules={'cloud':'deny'})))
        dashboard('security_policy','trial','P4',json.dumps(dict(mode='read')))
        self.apply(self.choices())
        grants = {r['resource']:r for r in self.rows()}
        self.assertNotIn('P3',grants[self.cloud]['agents'])
        self.assertNotIn('P4',grants['draw_draft']['agents'])
        with self.assertRaises(sec.AccessDenied):
            sec.authorize(self.project,'P3','cloud',self.cloud)
        with sec.session(self.project,'P4'):
            with self.assertRaises(sec.AccessDenied):
                sec.authorize(self.project,'P4','copy','draw_native')
        self.revoke(grants['draw_draft']['id'])
        with sec.session(self.project,'P1'):
            sec.authorize(self.project,'P1','cloud',self.cloud)
            sec.authorize(self.project,'P1','project','prepare_design')
            with self.assertRaises(sec.ApprovalRequired):
                sec.authorize(self.project,'P1','project','draw_draft')
        dashboard('security_policy','trial','P3',json.dumps(dict(mode='standard')))
        with self.assertRaises(sec.ApprovalRequired):
            sec.authorize(self.project,'P3','cloud',self.cloud)
        (self.project/'.pipeline/archived.json').write_text('{}',encoding='utf8')
        with self.assertRaises(ValueError):
            self.preview()

    def test_resume_original_cloud_then_write_once_no_secondary_approval(self):
        stale = self.choices()
        reply = dashboard('ask','trial','P0',json.dumps(dict(question='保存需求')))
        self.assertTrue(reply['resumable'])
        row, = self.rows()
        self.assertEqual(row['resource'],self.cloud)
        with self.assertRaises(ValueError):
            self.apply(stale)
        self.apply(self.choices(days=7))
        covered, = [r for r in self.rows() if r.get('resumable')]
        self.assertEqual((covered['id'],covered['expires'],covered['state']),(row['id'],row['expires'],'once'))
        self.assertTrue(covered['covered_by'])
        self.opener.assert_not_called()
        def answer(text):
            return json.dumps(dict(choices=[dict(message=dict(content=text))])).encode()
        response = self.opener.return_value.open.return_value.__enter__.return_value
        response.headers = {}
        response.read.side_effect = [answer(json.dumps(dict(tool='publish_record',
            args=dict(key='REQ',value='四线风扇',evidence='用户输入')))),answer('已保存 REQ')]
        result = dashboard('continue_run','trial','P0',row['id'])
        self.assertIn('保存',result['observed'])
        self.assertTrue((self.project/'spec.md').exists())
        self.assertEqual(self.opener.return_value.open.call_count,2)
        self.assertEqual([r['state'] for r in self.rows()],['project']*6)
        with self.assertRaises(ValueError):
            dashboard('continue_run','trial','P0',row['id'])

    def test_revoke_cancels_bound_continuation_and_respects_prior_rejection(self):
        with self.assertRaises(sec.ApprovalRequired) as error:
            sec.authorize(self.project,'P0','cloud',self.cloud,'refused')
        dashboard('security_decide','trial','P0',json.dumps(dict(choice='rejected',id=error.exception.approval_id)))
        dashboard('ask','trial','P0',json.dumps(dict(question='确认需求')))
        row, = self.rows()
        self.apply(self.choices(drafts=False))
        with self.assertRaises(sec.AccessDenied):
            sec.authorize(self.project,'P0','cloud',self.cloud,'refused')
        covered, = [r for r in self.rows() if r.get('resumable')]
        self.revoke(covered['covered_by'])
        self.assertEqual(self.rows(),[])
        with self.assertRaises(ValueError):
            dashboard('continue_run','trial','P0',row['id'])
        self.opener.assert_not_called()

    def test_review_is_desktop_only(self):
        for name,action in [('review_preview','read'),('review_submit','check')]:
            self.assertEqual(sec.classify(name),action)
            self.assertNotIn(name,tool_registry.TOOLS)
            self.assertNotIn(name,DRAFTS)


@unittest.skipUnless(shutil.which('node'),'requires Node.js')
class GrantForm(unittest.TestCase):
    def test_opt_in_scope_reset_and_submit(self):
        script = Path(__file__).resolve().parents[2]/'ui/workspace/security.js'
        controls = (script.parents[1]/'controls.js').read_text(encoding='utf8')
        harness = r"""
const assert=require('node:assert/strict');
const manager={open:true},window={addEventListener(){}},folders=new Map();
let selectedProject='trial',selectedStage='P0',body;
const displayStage=(_,id)=>id;
function el(tag,textContent,parentElement){
  const node={tag,textContent,parentElement,children:[],style:{},isConnected:true,
    classList:{toggle(){}},before(){},setAttribute(k,v){if(k==='aria-label')this.ariaLabel=v;},replaceChildren(){this.children=[];}};
  if(parentElement)parentElement.children.push(node);
  return node;
}
const root=el('body','');
const all=n=>[n,...n.children.flatMap(all)];
for(const id of ['stop-all','security'])el('button','',root).id=id;
const $=s=>all(root).find(n=>n.id===s.slice(1));
const error=reportError=e=>{throw e;};
const modal=()=>body=el('div','',root);
const model='test · fixture · https://example.invalid/v1/chat/completions · 仅当前问题';
const state={stopped:false,approvals:[
  {id:'req',agent:'P0',action:'cloud',resource:model,digest:'digest',state:'pending'}]};
const writes=[];
let reads=0;
async function invoke(op,project,stage,data){
  if(op==='security_view')return state;
  assert.equal(project,'trial');
  if(op==='security_grant_preview'){
    reads++;
    return {snapshot:'seen',agents:{project:'主代理',P0:'需求'},days:[1,7,30],offers:[
      {action:'project',resource:'publish_record',agents:['P0'],pending:[]},
      {action:'cloud',resource:model,agents:['project','P0'],pending:['req']}]};
  }
  assert.equal(op,'security_grant');writes.push(JSON.parse(data));return {ok:true};
}
"""
        checks = r"""
async function check(){
  await securityCenter('审批',true);
  assert(!all(body).some(n=>n.tag==='summary'));
  await securityCenter();
  assert.equal(reads,0);
  const panel=all(body).find(n=>n.tag==='details');panel.open=true;await panel.ontoggle();
  assert.equal(reads,1);
  const nodes=all(panel);
  const [draft,agree]=nodes.filter(n=>n.tag==='input');
  const [cloud,days]=nodes.filter(n=>n.tag==='select');
  const save=nodes.find(n=>n.textContent==='确认项目授权');
  assert(!draft.checked&&!agree.checked&&!cloud.value&&!days.value&&save.disabled);
  draft.checked=true;draft.onchange();
  days.value='7';days.onchange();agree.checked=true;agree.onchange();
  assert.equal(save.disabled,false);
  cloud.value=model;cloud.onchange();
  assert(!agree.checked&&save.disabled);
  const summary=all(panel).map(n=>n.textContent).join(' ');
  for(const text of ['主代理','需求','待审请求','digest','费用','发布项目记录','仅当前问题','7 天'])
    assert(summary.includes(text));
  agree.checked=true;agree.onchange();
  selectedProject='another';await save.onclick();assert.equal(writes.length,0);
  selectedProject='trial';await Promise.all([save.onclick(),save.onclick()]);
  assert.deepEqual(writes,[{snapshot:'seen',days:7,drafts:true,cloud:model,confirm:true}]);
}
check().catch(e=>{console.error(e);process.exitCode=1;});
"""
        result = subprocess.run(['node','-'],input=harness+controls+script.read_text(encoding='utf8')+checks,
                                encoding='utf8',capture_output=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stderr)
