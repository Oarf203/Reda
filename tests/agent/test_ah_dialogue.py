"""Exercise the desktop API across independent calls. No external services."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from reda.engine.dashboard import dashboard
from reda.model import providers, questions, native, jobs, recall
from reda.core import security
from tests.agent.test_ad_protocol import message, SAVE, WRITE

Q = '上位机需要收到每次更新吗？'
ASK = dict(questions=[dict(question=Q,impact='影响通信带宽',options=[
    dict(label='最新值',description='按需读取'),dict(label='逐帧',description='保存波形')],
    recommended='最新值',reason='仅显示当前读数')])
CHOICE = dict(q1=dict(selected=[0]))


def call(tool,args):
    return message(json.dumps(dict(tool=tool,args=args)))


class Dialogue(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ,REDA_CONFIG_HOME=str(home/'config'),
            REDA_PROJECTS=str(home/'projects'),REDA_FIXTURE='fixture-only',
            REDA_STREAM_SCOPE='',REDA_REFERENCE_ROOTS='',REDA_TOOL_PROGRESS=''))
        self.enterContext(patch('socket.socket.connect',side_effect=AssertionError('offline')))
        self.project = home/'projects'/'trial'
        dashboard('create','trial')
        self.profile = dict(base_url='http://localhost/v1',key_env='REDA_FIXTURE',
                            model='fixture',tool_mode='text',stream=False)
        self.enterContext(patch.object(providers,'settings',return_value=dict(active='test',profiles=dict(test=self.profile))))
        self.http = self.enterContext(patch.object(providers.request,'build_opener')).return_value.open

    def ask(self,stage='project',text='讨论采集方案'):
        return dashboard('ask','trial',stage,json.dumps(dict(question=text)))

    def thread(self,stage='project'):
        return dashboard('thread','trial',stage)

    def reply(self,item,**args):
        return dashboard('chat_respond','trial',item['agent'],json.dumps(dict(id=item['id'],**args)))

    def test_text_answer_independent_turn_and_repeat(self):
        self.http.side_effect = [call(questions.NAME,ASK),message('独立核对'),call(questions.NAME,ASK),message('继续')]
        self.assertTrue(self.ask()['awaiting_input'])
        card, = self.thread()['pending']
        self.assertEqual(card['questions'][0]['recommended'],'最新值')
        self.ask(text='先做独立核对')
        self.assertEqual(self.thread()['pending'],[card])
        result = self.reply(card,answers=CHOICE)
        sent = json.loads(self.http.call_args_list[2].args[0].data)['messages']
        self.assertIn('先做独立核对',[m['content'] for m in sent])
        self.assertEqual(result['steps'][0]['result']['answers'][0]['text'],'最新值')
        self.assertEqual(result['steps'][1]['result']['source'],'previous_answer')
        self.assertIn('最新值',self.thread()['turns'][-1]['question'])
        self.assertFalse(self.thread()['pending'])
        with self.assertRaises(ValueError):
            self.reply(card,answers=CHOICE)
        self.assertEqual(self.http.call_count,4)

    def test_native_multiselect_custom_and_defer(self):
        self.profile['tool_mode']='native'
        args=dict(questions=[dict(question='接口',options=['USB','SPI','I2C'],multi=True),
                             dict(question='成本'),dict(question='外壳')])
        self.http.side_effect=[message('',('ask1',questions.NAME,args)),message('已收到')]
        self.ask('P0')
        card, = self.thread('P0')['pending']
        for values in ({},dict(q1=dict(selected=[True]),q2=dict(text='大'),q3=dict(defer=True)),
                       dict(q1=dict(selected=[0,0]),q2=dict(text='十元'),q3=dict(defer=True))):
            with self.assertRaises(ValueError):
                self.reply(card,answers=values)
        self.reply(card,answers=dict(q1=dict(selected=[0,2]),q2=dict(text='十元'),q3=dict(defer=True)))
        payload = json.loads(self.http.call_args.args[0].data)
        last = payload['messages'][-1]
        self.assertEqual(last['tool_call_id'],'ask1')
        rows = json.loads(last['content'])['answers']
        self.assertEqual(rows[0]['selected'],['USB','I2C'])
        self.assertEqual(rows[-1]['status'],'unknown')
        self.assertNotIn(card['id'],str(payload))
        self.assertNotIn('_question_model',str(payload))
        self.assertNotIn('question_revision',str(payload))
        self.assertNotIn(str(self.project),str(payload))
        self.assertNotIn('token',last['content'])

    def test_delegate_question_approval_resume_and_review(self):
        self.http.side_effect=[call('delegate',dict(stage='P2',task='整理需求草稿')),
                               call(questions.NAME,ASK),message(SAVE),message('完成草稿')]
        self.assertEqual(self.ask()['reason'],'input_required')
        question,=self.thread()['pending']
        self.assertEqual(question['agent'],'P0')
        self.assertTrue(question['delegated'])
        self.assertFalse(self.thread()['receipts'])
        result=self.reply(question,answers=CHOICE)
        self.assertEqual(result['reason'],'approval_required')
        item,=self.thread()['pending']
        self.assertEqual(item['preview']['path'],'spec.md')
        self.assertEqual(item['preview']['content'],WRITE['value'])
        with self.assertRaises(ValueError):
            self.reply(item,choice='once',digest='wrong')
        self.assertFalse((self.project/'spec.md').exists())
        self.reply(item,choice='once',digest=item['digest'])
        self.assertEqual(self.thread('P0')['turns'][-1]['outcome']['approved_turn'],item['turn'])
        self.assertFalse(self.thread()['pending'])
        self.assertTrue(self.thread()['receipts'][0]['resumed'])
        self.assertTrue((self.project/'spec.md').exists())
        self.assertFalse((self.project/'reviews/P0.json').exists())
        with self.assertRaises(ValueError):
            self.reply(item,choice='once',digest=item['digest'])
        self.assertEqual(self.http.call_count,4)

    def test_input_changed_and_wrong_scope(self):
        self.http.side_effect=[call(questions.NAME,ASK)]
        self.ask('P0')
        item,=self.thread('P0')['pending']
        self.assertFalse(self.thread()['pending'])
        dashboard('create','other')
        with self.assertRaises(ValueError):
            dashboard('chat_respond','other','P0',json.dumps(dict(id=item['id'],answers=CHOICE)))
        with self.assertRaises(ValueError):
            self.reply(dict(item,agent='project'),answers=CHOICE)
        (self.project/'spec.md').write_text('new')
        with self.assertRaises(ValueError):
            self.reply(item,answers=CHOICE)
        self.assertTrue(self.reply(item,choice='dismiss')['dismissed'])
        self.assertFalse(self.thread('P0')['pending'])
        self.assertEqual(self.http.call_count,1)

    def test_default_plan_defers_questions_until_research(self):
        prompt='我想要一块六层开发板'
        self.http.side_effect=[call('workflow_plan',dict(text=prompt)),call(questions.NAME,ASK),message('收到')]
        result=self.ask(text=prompt)
        self.assertEqual(result['steps'][0]['tool'],'workflow_plan')
        self.assertIn('调研和可行性分析',result['answer'])
        self.assertFalse(self.thread()['pending'])
        (self.project/'refs').mkdir()
        (self.project/'refs/refs.md').write_text('调研结论，待明确采集方式',encoding='utf8')
        self.ask('P0','请汇总调研后确认需求')
        card,=self.thread('P0')['pending']
        result=self.reply(card,answers=CHOICE)
        self.assertIn('收到',result['answer'])
        self.assertIn('user_inputs',json.loads(self.http.call_args.args[0].data)['messages'][-1]['content'])
        self.assertEqual(self.http.call_count,3)

    def test_native_policy_and_reject(self):
        dashboard('security_policy','trial','project',json.dumps(dict(scope='project',mode='auto',rules={})))
        dashboard('security_policy','','project',json.dumps(dict(scope='global',mode='standard',rules={})))
        self.profile['tool_mode']='native'
        self.http.side_effect=[message('',('write1','publish_record',WRITE))]
        self.ask('P0')
        card,=self.thread('P0')['pending']
        self.assertIn('全局标准',card['policy'])
        self.assertEqual(card['preview']['content'],WRITE['value'])
        with self.assertRaises(ValueError):
            self.reply(card,choice='project',digest=card['digest'])
        self.reply(card,choice='rejected',digest=card['digest'])
        with self.assertRaises(ValueError):
            self.reply(card,choice='once',digest=card['digest'])
        self.assertFalse(self.thread('P0')['pending'])
        self.assertFalse((self.project/'spec.md').exists())
        self.assertEqual(self.http.call_count,1)

    def test_background_returns_while_question_is_open(self):
        self.http.side_effect=[call('delegate_background',dict(stage='P2',task='整理参考资料')),
                               call(questions.NAME,ASK),message('已完成独立查阅'),message('收到')]
        with patch.object(jobs,'_launch') as launch:
            self.ask()
        card,=self.thread()['pending']
        launch.assert_called_once()
        jobs.run(self.project,launch.call_args.args[-1])
        self.assertEqual(jobs.manage(self.project,'jobs')[0]['state'],'done')
        self.assertEqual(self.thread()['pending'],[card])
        self.assertIn('已完成独立查阅',self.thread()['receipts'][0]['result'])
        self.reply(card,answers=CHOICE)
        message_data=json.loads(self.http.call_args.args[0].data)['messages'][-1]['content']
        self.assertIn('已完成独立查阅',message_data)
        self.assertEqual(self.http.call_count,4)

    def test_partial_reuse_and_second_question(self):
        follow=dict(questions=[*ASK['questions'],dict(question='预算是多少？')])
        self.http.side_effect=[call(questions.NAME,ASK),call(questions.NAME,follow),message('已核对')]
        self.ask()
        first,=self.thread()['pending']
        self.assertTrue(self.reply(first,answers=CHOICE)['awaiting_input'])
        second,=self.thread()['pending']
        self.assertNotEqual(second['id'],first['id'])
        self.assertEqual([q['question'] for q in second['questions']],['预算是多少？'])
        result=self.reply(second,answers=dict(q1=dict(text='50 元')))
        self.assertEqual([r['text'] for r in result['steps'][-1]['result']['answers']],['最新值','50 元'])
        self.assertFalse(self.thread()['pending'])

    def test_model_change_invalidates_pending_and_prevents_reuse(self):
        self.http.side_effect=[call(questions.NAME,ASK),message('完成'),call(questions.NAME,ASK)]
        self.ask()
        card,=self.thread()['pending']
        with patch.dict(self.profile,model='other'):
            with self.assertRaisesRegex(ValueError,'模型'):
                self.reply(card,answers=CHOICE)
        self.reply(card,answers=CHOICE)
        self.profile['model']='other'
        self.assertTrue(self.ask()['awaiting_input'])
        self.assertEqual(self.http.call_count,3)

    def test_only_related_policy_change_retires_questions(self):
        self.http.side_effect=[call(questions.NAME,ASK)]
        self.ask()
        card,=self.thread()['pending']
        dashboard('create','other')
        policy=json.dumps(dict(scope='project',mode='read',rules={}))
        dashboard('security_policy','other','project',policy)
        self.assertEqual(self.thread()['pending'],[card])
        dashboard('security_policy','trial','project',policy)
        self.assertFalse(self.thread()['pending'])
        with self.assertRaises(ValueError):
            self.reply(card,answers=CHOICE)
        self.assertEqual(self.http.call_count,1)

    def revoke_fixture(self, project):
        with self.assertRaises(security.ApprovalRequired) as request:
            security.authorize(self.project.parent/project, 'project', 'cloud', 'offline fixture')
        for choice in ('project','revoked'):
            dashboard('security_decide',project,'project',json.dumps(dict(
                id=request.exception.approval_id,choice=choice)))

    def test_revoke_preserves_only_unrelated_private_dialogues(self):
        dashboard('create','other')
        follow=dict(questions=[*ASK['questions'],dict(question='预算是多少？')])
        self.http.side_effect=[call(questions.NAME,ASK),call(questions.NAME,follow)]
        self.ask()
        first,=self.thread()['pending']
        self.assertTrue(self.reply(first,answers=CHOICE)['awaiting_input'])
        second,=self.thread()['pending']
        def expiry():
            with security.database() as db:
                return [db.execute('SELECT expires FROM '+table+' JOIN control USING(epoch) WHERE project=?',
                                   (security.key(self.project),)).fetchone()[0]
                        for table in ('question_frames','question_answers')]
        before=expiry()
        # Revocation remains a hard boundary for running tasks. An unrelated
        # idle dialogue is private data, not permission to make a model request.
        with security.session(self.project,'project'):
            self.revoke_fixture('other')
            with self.assertRaises(ValueError):
                security.checkpoint()
        self.assertEqual(self.thread()['pending'],[second])
        self.assertEqual(expiry(),before)
        self.revoke_fixture('trial')
        self.assertFalse(self.thread()['pending'])
        with self.assertRaises(ValueError):
            self.reply(second,answers=dict(q1=dict(text='50 元')))
        with security.database() as db:
            self.assertFalse(db.execute('SELECT 1 FROM question_answers JOIN control USING(epoch)').fetchone())
        self.assertEqual(self.http.call_count,2)

    def test_unrelated_revocation_never_revives_stopped_or_expired_questions(self):
        dashboard('create','other')
        self.http.side_effect=[call(questions.NAME,ASK),call(questions.NAME,ASK)]
        self.ask()
        with security.database() as db:
            db.execute('UPDATE question_frames SET expires=0')
        self.revoke_fixture('other')
        self.assertFalse(self.thread()['pending'])
        self.ask()
        self.assertTrue(self.thread()['pending'])
        for cmd in ('security_stop','security_resume'):
            security.manage(self.project,'project',cmd,{})
        self.revoke_fixture('other')
        self.assertFalse(self.thread()['pending'])

    def test_expired_or_mismatched_approval(self):
        self.http.side_effect=[message(SAVE)]
        self.ask('P0')
        card,=self.thread('P0')['pending']
        with self.assertRaises(ValueError):
            self.reply(dict(card,agent='P1'),choice='once',digest=card['digest'])
        with security.database() as db:
            db.execute('UPDATE approvals SET expires=0')
        with self.assertRaises(ValueError):
            self.reply(card,choice='once',digest=card['digest'])
        self.assertFalse(self.thread('P0')['pending'])
        self.assertFalse((self.project/'spec.md').exists())
        self.assertEqual(self.http.call_count,1)

    def test_newest_answers_survive_context_budget(self):
        rows=[dict(question=str(i),text='采'*500,status='user_draft') for i in range(12)]
        packed=json.loads(recall.encode_context(dict(user_inputs=rows),limit=2200))
        self.assertEqual(packed['user_inputs'],rows[-3:])

    def test_invalid_contract(self):
        for q in (dict(question='x',multi=True),dict(question='x',options=['a','a']),
                  dict(question='x',options=['a','b'],recommended='a'),dict(question='x',action='project')):
            with self.assertRaises(ValueError):
                questions.validate(dict(questions=[q]))
        self.assertEqual(native.definitions([questions.NAME],{})[0]['function']['parameters']['properties']
                         ['questions']['maxItems'],4)

    def test_expiry_and_stop(self):
        self.http.side_effect=[call(questions.NAME,ASK),call(questions.NAME,ASK)]
        self.ask()
        with security.database() as db:
            db.execute('UPDATE question_frames SET expires=0')
        self.assertFalse(self.thread()['pending'])
        self.ask()
        item,=self.thread()['pending']
        dashboard('security_stop')
        with self.assertRaises(ValueError):
            self.reply(item,answers=CHOICE)
        self.assertFalse(self.thread()['pending'])
