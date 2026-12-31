import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from reda.engine.dashboard import dashboard
from reda.model import orchestrator, tool_registry
from reda.core.digest import sha


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, REDA_CONFIG_HOME=folder, REDA_PROJECTS=folder))
        dashboard('create','demo')
        self.project = Path(folder)/'demo'

    def run_calls(self,*calls,stage='project',**opts):
        replies = iter([json.dumps(dict(tool=n,args=a)) for n,a in calls]+['done'])
        return orchestrator.respond(self.project,stage,{},lambda *_:dict(answer=next(replies)),None,**opts)

    def call(self,name,**args):
        return self.run_calls((name,args))['steps'][0]['result']

    def test_main_engineering(self):
        data = self.call('workflow_plan',text='48W 逆变器，效率至少88%')
        self.assertIn('criteria',data)
        self.assertIn('hardware_inspect_hardware',tool_registry.MASTER)
        self.assertNotIn('hardware_apply',tool_registry.MASTER)
        self.assertIn('error',self.call('hardware_inspect_hardware',params='{"source":"x","source":"y"}'))
        self.assertIn('error',self.call('workflow_apply',params='{}'))

    def test_project_and_draft(self):
        path = self.project/'sample.txt'
        path.write_bytes(b'baseline')
        for name in ['../sample.txt','.pipeline/P0.json',str(path),'foo:sample.txt','providers.json','secret.key']:
            self.assertIn('error',self.call('file_read',path=name))
        self.assertIn('sample.txt',str(self.call('file_search',query='baseline')))
        self.assertEqual(self.call('file_read',path='sample.txt')['sha256'],sha(b'baseline'))
        edited = self.call('draft_edit',path='sample.txt',expected='new',text='candidate')
        self.assertIn('error',self.call('draft_edit',path='sample.txt',expected='new',text='overwrite'))
        changed = self.call('draft_edit',path='sample.txt',expected=edited['sha256'],text='modified')
        restored = self.call('draft_restore',path='sample.txt',expected=changed['sha256'])
        self.assertEqual(restored['sha256'],edited['sha256'])
        self.assertEqual(path.read_bytes(),b'baseline')
        self.assertEqual(self.call('draft_read',path='sample.txt')['excerpt'],'candidate')
        self.assertIn('error',self.call('draft_edit',path='../example.txt',expected='new',text='x'))

    def test_analysis_limits(self):
        for code in ['import os','(2).__class__','9**999999','[1]*999999','while True: pass','1/0','True','1e500']:
            self.assertIn('error',self.call('python_calc',code=code))
        self.assertAlmostEqual(self.call('python_calc',code='p=48/0.88\np-48')['value'],48/0.88-48)
        self.assertIn('error',self.call('draft_check',command='cmd.exe',path='x.py'))

    def test_restricted(self):
        for options in [dict(stage='P1'),dict(readonly=True),dict(profile=dict(data_scope='stage'))]:
            step = self.run_calls(('draft_edit',dict(path='x.txt',expected='new',text='x')),**options)['steps'][0]
            self.assertEqual(step['code'],'access_denied')

    def test_durable_evidence_brief(self):
        data = dict(evidence_id='b'*64,status='UNVERIFIED',excerpt='x'*1500)
        short = orchestrator._brief(dict(tool='workflow_verify',result=data,status='UNVERIFIED'))
        self.assertEqual(short['evidence_id'],data['evidence_id'])
        self.assertEqual(short['status'],'UNVERIFIED')
        self.assertLess(len(str(short)),500)

    def test_storage_failure_does_not_replay_write(self):
        import sqlite3
        with patch('reda.model.agent_tasks.remember',side_effect=sqlite3.OperationalError('locked')):
            data = self.call('draft_edit',path='store.txt',expected='new',text='data')
        self.assertEqual(data['code'],'write_failed')
        self.assertEqual(self.call('draft_read',path='store.txt')['excerpt'],'data')

    def test_native_turn(self):
        from reda.model import native
        def infer(ctx,guide):
            if not ctx['_wire']:
                calls = [dict(id='first',type='function',function=dict(name='python_calc',arguments='{"code":"2+3"}'))]
                call = native.parse(calls,native.definitions(ctx['_allowed'],{}))
                return dict(answer='',call=call,assistant=dict(role='assistant',content=None,tool_calls=calls))
            result = json.loads(ctx['_wire'][-1]['content'])
            self.assertEqual(result['value'],5)
            return dict(answer='5')
        result = orchestrator.respond(self.project,'project',{},infer,None,profile=dict(tool_mode='native'))
        self.assertEqual(result['steps'][0]['status'],'completed')
