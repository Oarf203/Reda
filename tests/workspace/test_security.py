import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from reda.core import security as sec
from reda.engine.dashboard import dashboard
from reda.model import providers


class SecurityTests(unittest.TestCase):
    def setUp(self):
        root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ,REDA_CONFIG_HOME=str(root/'config'),REDA_PROJECTS=str(root),REDA_TEST_KEY='test-value-only'))
        dashboard('create','A')
        dashboard('create','B')
        self.a=root/'A'
        self.b=root/'B'

    def test_project_and_parent(self):
        sec.manage(self.a,'project','security_policy',dict(scope='agent',mode='read'))
        with sec.session(self.a,'project'),sec.session(self.a,'P8'):
            with self.assertRaises(ValueError):sec.authorize(self.a,'P8','check')
        dashboard('add_stage','B','','extra')
        with self.assertRaises(ValueError):dashboard('add_stage','A','','extra')
        with self.assertRaises(ValueError):dashboard('files','A','','../B')
        with self.assertRaises(ValueError):dashboard('files','A','','.env')

    def test_once_expire_and_revoke(self):
        def request():sec.authorize(self.a,'project','cloud','example','question')
        def decide(choice):
            row=sec.manage(self.a,'project','security_view',{})['approvals'][0]
            sec.manage(self.a,'project','security_decide',dict(id=row['id'],choice=choice))
        with self.assertRaises(ValueError):request()
        decide('once')
        request()
        with self.assertRaises(ValueError):request()
        decide('project')
        request()
        with self.assertRaises(ValueError):sec.authorize(self.b,'project','cloud','example','question')
        decide('revoked')
        with self.assertRaises(ValueError):request()
        with patch('reda.core.security.time.time',return_value=9999999999):
            self.assertEqual(sec.manage(self.a,'project','security_view',{})['approvals'],[])

    def test_standard_auto_and_planning(self):
        with sec.session(self.a,'P3'):
            with self.assertRaisesRegex(ValueError,'待审批'):
                sec.authorize(self.a,'P3','project','publish_record')
        sec.manage(self.a,'project','security_policy',dict(scope='project',mode='auto'))
        with sec.session(self.a,'P3'):
            sec.authorize(self.a,'P3','project','publish_record')
            with self.assertRaises(ValueError): sec.authorize(self.a,'P3','share','save_lesson')
        sec.manage(self.a,'project','security_policy',dict(scope='project',mode='plan'))
        with self.assertRaises(ValueError): sec.authorize(self.a,'project','copy')
        with self.assertRaises(ValueError): sec.authorize(self.a,'project','publish')

    def test_task_isolation(self):
        with sec.session(self.a,'P8','task-A'):
            with self.assertRaises(ValueError):sec.authorize(self.a,'P8','cloud','example','one')
            row,=dashboard('security_view','A')['approvals']
            sec.manage(self.a,'project','security_decide',dict(id=row['id'],choice='task'))
            sec.authorize(self.a,'P8','cloud','example','two')
        with sec.session(self.a,'P8','task-B'):
            with self.assertRaises(ValueError):sec.authorize(self.a,'P8','cloud','example','two')

    def test_queued_stop(self):
        from reda.model import jobs
        with patch('reda.model.jobs.subprocess.Popen'), patch('reda.model.providers.settings',return_value={'active':'test'}):
            task=jobs.enqueue(self.a,'P8','test')
        dashboard('security_stop','A')
        dashboard('security_resume','A')
        jobs.run(self.a,task['id'])
        row,=dashboard('jobs','A')
        self.assertEqual(row['state'],'cancelled')

    def test_stop_resume_invalidates_inflight(self):
        with sec.session(self.a,'project'):
            dashboard('security_stop','A')
            with self.assertRaises(ValueError):dashboard('add_stage','B','','later')
            dashboard('security_resume','A')
            with self.assertRaises(ValueError):sec.checkpoint()
        dashboard('add_stage','B','','later')

    def test_manual_run_obeys_plugin_switch(self):
        dashboard('library_save','A','P8',json.dumps(dict(action='set',skills=[],disabled=['check_drc'])))
        with self.assertRaisesRegex(ValueError,'检查插件已停用'):
            dashboard('run','A','P8')

    def test_stage_scope_excludes_archives(self):
        providers.activate('mock',dict(model='sample',base_url='http://127.0.0.1:12345/v1',
                                       key_env='REDA_TEST_KEY',data_scope='stage'))
        with sec.session(self.a,'P8'),patch('reda.model.providers.request.build_opener') as opener:
            reply=opener.return_value.open.return_value.__enter__.return_value
            reply.headers={}
            reply.read.return_value=b'{"choices":[{"message":{"content":"ok"}}]}'
            providers.ask('mock','review',dict(id='P8',evidence='current',handoff='old handoff',
                          checkpoint='old checkpoint',history_hits=['old question']),
                          history=[dict(role='user',content='old message')],memory='old note')
            sent=json.loads(opener.return_value.open.call_args.args[0].data)['messages']
            self.assertIn('current',sent[-1]['content'])
            self.assertNotIn('old ',str(sent))

    def test_data_scope_and_audit(self):
        profile=dict(model='sample',base_url='https://example.invalid/v1',key_env='REDA_TEST_KEY',data_scope='question')
        providers.activate('test',profile)
        with sec.session(self.a,'project'),patch('reda.model.providers.request.build_opener') as opener:
            def send():return providers.ask('test','sample prompt',{'id':'project','handoff':'private note'},memory='private note')
            with self.assertRaises(ValueError):send()
            opener.assert_not_called()
            state=sec.manage(self.a,'project','security_view',{})
            for item in ('private note','sample prompt','test-value-only'):
                self.assertNotIn(item,json.dumps(state))
            sec.manage(self.a,'project','security_decide',dict(id=state['approvals'][0]['id'],choice='project'))
            response=opener.return_value.open.return_value.__enter__.return_value
            response.headers={}
            response.read.return_value=b'{"choices":[{"message":{"content":"ok"}}]}'
            self.assertEqual(send()['answer'],'ok')
            self.assertNotIn('private note',opener.return_value.open.call_args.args[0].data.decode())
            providers.activate('test',dict(profile,data_scope='full'))
            with self.assertRaises(ValueError):send()
            self.assertEqual(opener.return_value.open.call_count,1)
