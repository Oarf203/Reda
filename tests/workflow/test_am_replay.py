"""AM-17. One offline desktop run through a real pause, one-time consent, and timeout."""
import json
import os
import unittest
from unittest.mock import patch

from reda.engine.dashboard import dashboard
from reda.model import providers, project_security
from reda.schematic import workflow
from tests.agent.test_ah_dialogue import call
from tests.eda import test_ac15_16_schematic as eda


class WorkflowReplay(unittest.TestCase):
    def setUp(self):
        self.eda = eda.Native()
        self.addCleanup(self.eda.doCleanups)
        self.eda.setUp()
        self.root = self.eda.root
        self.enterContext(patch.dict(os.environ,REDA_AM_KEY='offline-test',REDA_STREAM_SCOPE='',REDA_TOOL_PROGRESS=''))
        profile = dict(model='fixture',tool_mode='text',key_env='REDA_AM_KEY',stream=False,
                       base_url='http://localhost/v1',max_seconds=300)
        settings = dict(active='offline',profiles=dict(offline=profile))
        self.enterContext(patch.object(providers,'settings',return_value=settings))
        self.http = self.enterContext(patch.object(providers.request,'build_opener')).return_value.open
        project_security.initialize_project_security(self.root,dict(mode='standard',drafts=True))
        self.action('set_assistance','project',style='autonomous',previous='standard')

    def action(self,action,stage='P4',**args):
        return dashboard(action,self.root.name,stage,json.dumps(args) if args else '')

    def card(self):
        item, = self.action('thread')['pending']
        return item

    def test_questions_approval_timeout_registration_and_selection(self):
        questions = [dict(question='取舍 '+str(n)) for n in range(5)]
        self.http.side_effect = [call('ask_user_question',dict(questions=questions)),call('draw_native',dict(mode='source'))]
        self.assertTrue(self.action('ask',question='按已核对的器件绘制原理图并核对网表')['awaiting_input'])
        for group in (1,2):
            item = self.card()
            self.assertEqual((item['assistance'],item['group']),('autonomous',group))
            answers = {q['id']:dict(propose=True) for q in item['questions']}
            result = self.action('chat_respond',id=item['id'],answers=answers)
        self.assertEqual(result['reason'],'approval_required')
        self.assertFalse(self.eda.events)
        item = self.card()
        self.assertEqual((item['kind'],item['action']),('approval','copy'))
        now = [0.0]
        build = workflow.build

        def draw(*args,**kwargs):
            result = build(*args,**kwargs)
            now[0] += 326.535
            return result

        approval = dict(id=item['id'],choice='once',digest=item['digest'])
        with patch.object(workflow,'build',side_effect=draw) as render, \
                patch('reda.model.orchestrator.time.monotonic',side_effect=lambda:now[0]):
            result = self.action('chat_respond',**approval)
            render.assert_called_once()
        self.assertEqual((result.get('reason'),result.get('status')),('budget_limit','unverified'))
        self.assertIn('原理图已保存',result['answer'])
        self.assertIn('继续网表核对',result['answer'])
        self.assertEqual(self.http.call_count,2)
        self.assertEqual(self.eda.events.count('check_devices'),1)
        self.assertEqual(self.eda.events.count('wire'),1)
        with self.assertRaises(ValueError):
            self.action('chat_respond',**approval)
        view = self.action('view','')
        state = next(row for row in view['stages'] if row['id']=='P4')
        self.assertEqual(state['registration']['state'],'ready')
        revision = state['registration']['revision']
        self.assertEqual(revision,result['steps'][-1]['result']['revision'])
        shadow = self.root/'.local/archive/pcb'
        shadow.mkdir(parents=True)
        (shadow/'old.epcb2').write_text('stale')
        (shadow.parent/'old.eprj3').write_text('{}')
        bound = dict(project=self.root.name,stage='P4',native_revision=revision)
        checked = dashboard('run',self.root.name,'P4',json.dumps(bound))
        self.assertEqual(checked['status'],'passed')
        after = self.action('view','')
        self.assertEqual(len(after['files']),1)
        self.assertEqual(after['board_selection']['role'],'schematic')
        self.assertEqual(next(row for row in after['stages'] if row['id']=='P4')['registration']['state'],'registered')
        self.assertEqual(self.eda.events.count('wire'),1)
        self.assertFalse((self.root/'reviews').exists())
        self.assertFalse(self.action('thread')['pending'])
