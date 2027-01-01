"""AC-01/02. Synthetic projects, a private security DB and no model traffic."""
import json
import os
from importlib.util import find_spec
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from reda.core import security as sec
from reda.engine.dashboard import dashboard
from reda.model import providers
from reda.model.project_security import initialize_project_security, validate_project_security
from reda.pipeline import stages


class ProjectSecurity(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, REDA_CONFIG_HOME=str(root/'config'),
                                     REDA_PROJECTS=str(root/'work'), REDA_AC_TEST_KEY='fixture-secret'))
        self.opener = self.enterContext(patch('urllib.request.build_opener'))
        response = self.opener.return_value.open.return_value.__enter__.return_value
        response.headers = {}
        response.read.return_value = b'{"choices":[{"message":{"content":"mock"}}]}'
        self.a = root/'work'/'a'
        self.b = root/'work'/'b'
        stages.init(self.a)
        stages.init(self.b)

    def view(self,project=None):
        return sec.manage(project or self.a,'project','security_view',{})

    def policy(self,mode,scope='project',agent='project',rules=None,preview=False,project=None):
        return sec.manage(project or self.a,agent,'security_policy_preview' if preview else 'security_policy',
                          dict(mode=mode,scope=scope,rules=rules or {}))

    def pending(self,*args,**kwargs):
        with self.assertRaises(sec.ApprovalRequired) as error:
            sec.authorize(*args,**kwargs)
        self.assertTrue(error.exception.approval_id)
        return error.exception.approval_id

    def decide(self,ident,choice='project'):
        sec.manage(self.a,'project','security_decide',dict(id=ident,choice=choice))

    def model(self,name='mock',**changes):
        fields = dict(base_url='https://mock.invalid/v1',model='fixture',key_env='REDA_AC_TEST_KEY',
                      data_scope='stage',protocol='chat')
        config = providers.activate(name,dict(fields,**changes))
        return dict(name=name,**{k:config['profiles'][name][k]
                    for k in ('base_url','model','binding','protocol','data_scope')})

    def ask(self,actor='project',name='mock',project=None,**context):
        with sec.session(project or self.a,actor):
            return providers.ask(name,'private fixture question',dict(id=actor,**context))['answer']

    def test_classification_and_pending_identity(self):
        for name,action in dict(find_devices='copy',draw_draft='project',engineering_search='analysis',
                                verify_part_evidence='analysis').items():
            self.assertEqual(sec.classify(name),action)
        args = self.a,'P4','cloud','model'
        ident = self.pending(*args,{'one':1,'two':2},task='job')
        self.assertEqual(ident,self.view()['approvals'][0]['id'])
        self.assertEqual(ident,self.pending(*args,{'two':2,'one':1},task='job'))
        self.assertNotEqual(ident,self.pending(*args,{'one':1},task='job'))
        self.assertNotEqual(ident,self.pending(*args,{'one':1,'two':2},task='other'))
        self.decide(ident,'rejected')
        with self.assertRaises(sec.AccessDenied):
            sec.authorize(*args,{'one':1,'two':2},task='job')

    def test_previews_read_each_callers_policy_once_per_transaction(self):
        self.policy('custom','agent','project',dict(read='allow',analysis='allow',check='deny'))
        self.policy('auto','agent','P4')
        actions = {'read','analysis','check','cloud','project','copy'}
        with sec.session(self.a,'project'), sec.session(self.a,'P4'), sec.session(self.a,'P4'):
            with patch.object(sec,'_policies',wraps=sec._policies) as reads:
                self.assertEqual(sec.denied_actions(self.a,'P4',actions),{'check'})
                self.assertEqual(reads.call_count,2)
            self.assertEqual(sec.denied_actions(self.a,'P4',actions,include_approval=True),
                             {'check','cloud','project','copy'})
            with self.assertRaises(sec.AccessDenied):
                sec.authorize(self.a,'P4','check','run')
            self.policy('read','agent','P4')
            self.assertEqual(sec.denied_actions(self.a,'P4',actions),actions)
        self.assertEqual(self.view()['approvals'],[])

    def test_default_and_equivalent_policy_are_noops(self):
        ident = self.pending(self.a,'P3','cloud','model')
        with sec.session(self.a,'P3'):
            initial = self.view(),sec.control()
            for scope in ('global','project','agent'):
                self.assertFalse(self.policy('standard',scope,agent='P3')['changed'])
                sec.checkpoint()
            self.assertEqual(initial,(self.view(),sec.control()))
        self.policy('custom',rules={'check':'deny','analysis':'allow'})
        initial = self.view(),sec.control()
        with sec.session(self.a,'project'):
            result = self.policy('custom',rules={'analysis':'allow','cloud':'ask','check':'deny'})
            self.assertFalse(result['changed'])
            self.assertEqual(initial,(self.view(),sec.control()))
            sec.checkpoint()
        self.assertEqual(ident,self.pending(self.a,'P3','cloud','model'))

    def test_default_does_not_override_explicit_restrictions(self):
        self.policy('auto','global')
        self.assertTrue(self.policy('standard')['changed'])
        with sec.session(self.a,'P3'):
            self.pending(self.a,'P3','project','publish_record')
        with sec.session(self.b,'P3'):
            sec.authorize(self.b,'P3','project','publish_record')
        self.policy('read','global')
        with self.assertRaises(sec.AccessDenied):
            sec.authorize(self.a,'P3','project','publish_record')

    def test_diff_preview_and_no_resurrection(self):
        task = self.pending(self.a,'P4','cloud','model',task='job')
        self.decide(task,'task')
        sibling = self.pending(self.a,'P5','cloud','model')
        self.decide(sibling,'once')
        other = self.pending(self.b,'P4','cloud','model')
        shared = self.pending(self.a,'P4','share','sample')
        before = self.view(),sec.control()
        options = dict(mode='custom',scope='agent',agent='P4',rules={'cloud':'deny'})
        impact = self.policy(**options,preview=True)
        self.assertEqual(impact['affected'],1)
        self.assertEqual(before,(self.view(),sec.control()))
        with sec.session(self.a,'P5'):
            self.assertEqual(impact,self.policy(**options))
            sec.checkpoint()
            self.assertFalse(sec.denied_actions(self.a,'P5',{'analysis'}))
            sec.authorize(self.a,'P5','cloud','model')
        self.assertEqual(other,self.pending(self.b,'P4','cloud','model'))
        self.assertEqual(shared,self.pending(self.a,'P4','share','sample'))
        with self.assertRaises(sec.AccessDenied):
            sec.authorize(self.a,'P4','cloud','model',task='job')
        self.policy('standard','agent','P4')
        self.assertNotEqual(task,self.pending(self.a,'P4','cloud','model',task='job'))
        with self.assertRaises(ValueError):
            self.decide(task,'revoked')
        self.assertNotEqual(sibling,self.pending(self.a,'P5','cloud','model'))

    def test_policy_epoch_and_hard_boundaries(self):
        with sec.session(self.a,'project'),sec.session(self.a,'P3'):
            self.policy('read',project=self.b)
            sec.checkpoint()
            self.policy('read','agent','project')
            with self.assertRaises(ValueError):
                sec.checkpoint()
            with self.assertRaises(sec.AccessDenied):
                sec.authorize(self.a,'P3','check')
        grant = self.pending(self.a,'P3','cloud','first')
        self.decide(grant)
        other = self.pending(self.a,'P3','cloud','second')
        self.decide(other)
        with sec.session(self.a,'P3'):
            self.decide(grant,'revoked')
            self.policy('plan',project=self.b)
            with self.assertRaises(ValueError):
                sec.checkpoint()
        self.assertNotEqual(grant,self.pending(self.a,'P3','cloud','first'))
        sec.authorize(self.a,'P3','cloud','second')
        for cmd in ('security_stop','security_resume'):
            sec.manage(self.a,'project',cmd,{})
        self.assertNotEqual(other,self.pending(self.a,'P3','cloud','second'))

    def test_creation_scopes_project_writes_and_never_grants_sensitive_actions(self):
        result = dashboard('create','new','',json.dumps(dict(scheme='default',security=dict(mode='standard',drafts=True))))
        self.assertEqual(result['security']['mode'],'standard')
        new = self.a.parent/'new'
        for who in ('project','P0','P4','P12'):
            with sec.session(new,who):
                for resource in ('publish_record','cite_record','record_intent','prepare_design','draw_draft'):
                    sec.authorize(new,who,'project',resource,{'stage':who})
                for action,resource in [('project','sim_run'),('project','hardware.apply'),('copy','draw_native'),
                                        ('archive','decide_change'),('restore','restore_item'),('share','save_lesson'),
                                        ('cloud','mock')]:
                    self.pending(new,who,action,resource)
                for action in ('publish','unknown'):
                    with self.assertRaises(sec.AccessDenied):
                        sec.authorize(new,who,action)
        for project,actor in [(new,'P88'),(self.b,'P4')]:
            with sec.session(project,actor):
                self.pending(project,actor,'project','draw_draft')
        with self.assertRaises(ValueError):
            initialize_project_security(new,dict(mode='auto'))
        self.opener.assert_not_called()

    def test_grants_are_revocable_expire_and_never_override_denials(self):
        initialize_project_security(self.a,dict(mode='standard',drafts=True,cloud=self.model()))
        grants = {r['resource']:r for r in self.view()['approvals']}
        self.assertEqual(set(grants['draw_draft']['agents']),{'project',*stages.IDS})
        self.decide(grants['draw_draft']['id'],'revoked')
        with sec.session(self.a,'project'),sec.session(self.a,'P4'):
            self.pending(self.a,'P4','project','draw_draft')
            sec.authorize(self.a,'P4','project','prepare_design')
        self.policy('read','agent','P4')
        with sec.session(self.a,'P4'),self.assertRaises(sec.AccessDenied):
            sec.authorize(self.a,'P4','project','prepare_design')
        self.policy('standard','agent','P4')
        with sec.session(self.a,'P4'):
            self.pending(self.a,'P4','project','prepare_design')
        with sec.session(self.a,'P3'):
            sec.authorize(self.a,'P3','project','prepare_design')
        self.assertEqual(self.ask('P4'),'mock')
        expires = grants['prepare_design']['expires']
        with patch('reda.core.security.time.time',return_value=expires):
            self.assertFalse(self.view()['approvals'])
            with sec.session(self.a,'P3'):
                self.pending(self.a,'P3','project','prepare_design')

    def test_cloud_only_exact_model_endpoint_scope_and_current_members(self):
        self.model('backup')
        selected = self.model()
        initialize_project_security(self.a,dict(mode='standard',cloud=selected))
        for actor in ('project','P0','P3','P12'):
            self.assertEqual(self.ask(actor),'mock')
        for kwargs in [dict(name='backup'),dict(project=self.b),dict(_probe=True),dict(actor='P99')]:
            with self.assertRaises(sec.ApprovalRequired):
                self.ask(**kwargs)
        self.pending(self.a,'P3','cloud','research crossref · mock')
        for changed in [dict(model='other'),dict(data_scope='full'),dict(protocol='messages'),
                        dict(base_url='https://elsewhere.invalid/v1')]:
            self.model(**changed)
            with self.assertRaises(sec.ApprovalRequired):
                self.ask()
        self.assertEqual(self.opener.return_value.open.call_count,4)
        for private in ('private fixture question','fixture-secret','REDA_AC_TEST_KEY'):
            self.assertNotIn(private,json.dumps(self.view()))

    def test_invalid_unconfirmed_and_stale_choices_fail_closed(self):
        cloud = self.model()
        local = self.model('local',base_url='http://localhost:9000')
        for opts in [None,{},dict(mode='standard',cloud=True),dict(mode='standard',cloud=local),
                     dict(mode='custom'),dict(mode='read',drafts=True),dict(mode='plan',drafts=True),
                     dict(mode='standard',drafts='yes'),dict(mode='standard',allow_all=True),
                     dict(mode='standard',cloud=dict(cloud,base_url='https://elsewhere.invalid'))]:
            with self.subTest(options=opts),self.assertRaises(ValueError):
                validate_project_security(opts)
        opts = validate_project_security(dict(mode='standard',drafts=True,cloud=cloud))
        self.model(data_scope='full')
        with self.assertRaises(ValueError):
            initialize_project_security(self.a,opts)
        self.assertEqual(self.view()['policies'],[])
        initialize_project_security(self.a,dict(mode='standard'))
        self.assertEqual(self.view()['approvals'],[])
        with sec.session(self.a,'P4'):
            self.pending(self.a,'P4','project','draw_draft')
        with self.assertRaises(sec.ApprovalRequired):
            self.ask()
        self.opener.assert_not_called()

    def test_atomic_creation_and_restricted_revisions(self):
        self.policy('custom','global',rules={'cloud':'deny','project':'allow','copy':'allow'})
        with self.assertRaises(sec.AccessDenied):
            initialize_project_security(self.a,dict(mode='standard',drafts=True,cloud=self.model()))
        self.assertFalse(self.view()['approvals'])
        self.assertEqual(len(self.view()['policies']),1)
        for prefix in ('H5 ','VW '):
            args = self.a,'project',prefix+'preview','revision',sec.control()[0]
            with self.assertRaises(sec.ApprovalRequired) as pending:
                sec.approve_copy_once(*args)
            ident = pending.exception.approval_id
            with self.assertRaises(ValueError):
                self.decide(ident)
            self.decide(ident,'once')
            self.assertEqual(ident,sec.approve_copy_once(*args))
            with self.assertRaises(sec.ApprovalRequired):
                sec.approve_copy_once(*args)
            with self.assertRaises(ValueError):
                self.decide(ident,'revoked')
            self.assertTrue(sec.used_copy(self.a,'project',ident,'revision'))

    def test_auto_still_limits_sensitive_requests_to_one_digest(self):
        initialize_project_security(self.a,dict(mode='auto'))
        with sec.session(self.a,'P4','job'):
            for action in ('copy','restore','archive','share'):
                args = self.a,'P4',action,'item'
                ident = self.pending(*args,{'v':1})
                for choice in ('task','project'):
                    with self.assertRaises(ValueError):
                        self.decide(ident,choice)
                self.decide(ident,'once')
                self.pending(*args,{'v':2})
                sec.authorize(*args,{'v':1})
                self.assertNotEqual(ident,self.pending(*args,{'v':1}))
            self.pending(self.a,'P4','cloud','mock')


class ReviewedCopies(unittest.TestCase):
    def setup_h5(self,mode):
        from tests.workflow import test_skills
        sample = test_skills.Skills()
        self.addCleanup(sample.doCleanups)
        sample.setUp()
        sample.prepare()
        initialize_project_security(sample.project,dict(mode=mode,drafts=mode=='standard'))
        return sample

    def test_h5_handoff_retains_the_existing_approval_sequence(self):
        sample = self.setup_h5('standard')
        with sec.session(sample.project,'project'):
            request = sample.approve()
            with self.assertRaises(sec.ApprovalRequired) as error:
                sample.run_skills(request)
            rows = sec.manage(sample.project,'project','security_view',{})['approvals']
            pending, = [item for item in rows if item['state']=='pending']
            self.assertEqual(pending['id'],error.exception.approval_id)
            self.assertEqual((pending['action'],pending['resource']),('project','hardware.apply'))
            sec.manage(sample.project,'project','security_decide',dict(id=pending['id'],choice='once'))
            # H5 consumed its previous single-use proof before the project gate.
            request = sample.approve()
            self.assertEqual(sample.run_skills(request)['status'],'pending_verification')

    def test_auto_h5_one_approval_consumed_once(self):
        sample = self.setup_h5('auto')
        with sec.session(sample.project,'project'):
            request = sample.approve()
            result = sample.run_skills(request)
        self.assertEqual(result['status'],'pending_verification')
        self.assertEqual(sec.manage(sample.project,'project','security_view',{})['approvals'],[])

    @unittest.skipUnless(find_spec('shapely'),'VW requires requirements-pcb.txt')
    def test_vw_no_second_approval(self):
        from tests.decisions import test_w_flow
        sample = test_w_flow.Board()
        self.addCleanup(sample.doCleanups)
        sample.setUp()
        initialize_project_security(sample.project,dict(mode='standard'))
        sample.test_one_shot_copy_and_recovery()
        self.assertEqual(sec.manage(sample.project,'project','security_view',{})['approvals'],[])
