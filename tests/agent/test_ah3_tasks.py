"""Offline regressions for repeated project checks and model approval scope."""
import json
from unittest import TestCase
from unittest.mock import patch

from reda import caba
from reda.core import security
from reda.engine.dashboard import dashboard
from reda.model import questions
from tests.agent.test_ad_protocol import message, SAVE, READ
from tests.agent.test_ag_recovery import http
from tests.agent import test_ah_dialogue as fixtures


def review():
    return fixtures.call('engineering_decide',dict(mode='project'))


class Flow(TestCase):
    setUp = fixtures.Dialogue.setUp
    ask = fixtures.Dialogue.ask
    thread = fixtures.Dialogue.thread
    reply = fixtures.Dialogue.reply


class Review(Flow):
    def test_choices_survive_bad_recommendation_in_text_and_native(self):
        batch = dict(questions=[dict(question='输入？',options=['3S','4S'],recommended='B',reason='无效推荐'),
                         dict(question='接口？',options=['USB','SPI'],recommended='USB'),
                         fixtures.ASK['questions'][0]])
        for mode in ('text','native'):
            with self.subTest(mode=mode):
                self.profile['tool_mode'] = mode
                first = message('',('q',questions.NAME,batch)) if mode=='native' else fixtures.call(questions.NAME,batch)
                self.http.side_effect = [first,message('已收到')]
                stage = 'project' if mode=='text' else 'P0'
                self.assertTrue(self.ask(stage)['awaiting_input'])
                card, = self.thread(stage)['pending']
                a,b,c = card['questions']
                self.assertEqual([opt['label'] for opt in a['options']],['3S','4S'])
                for item in (a,b):
                    self.assertNotIn('recommended',item)
                    self.assertNotIn('reason',item)
                self.assertEqual(c['recommended'],'最新值')
                self.reply(card,answers=dict(q1=dict(selected=[1]),q2=dict(defer=True),q3=dict(selected=[0])))
                sent = json.loads(self.http.call_args.args[0].data)
                self.assertNotIn('无效推荐',str(sent))
                self.assertIn('4S',str(sent))

    def test_same_version_after_invalid_question_continues(self):
        self.http.side_effect = [fixtures.call(questions.NAME,fixtures.ASK),review(),
            fixtures.call('engineering_progress',{}),
            fixtures.call(questions.NAME,dict(questions=[dict(question='x',options=['A','A'])])),
            review(),message('请先整理需求草稿')]
        self.ask()
        card, = self.thread()['pending']
        with patch.object(caba,'evaluate',wraps=caba.evaluate) as evaluate:
            result = self.reply(card,answers=fixtures.CHOICE)
        evaluate.assert_called_once()
        self.assertNotIn('reason',result)
        self.assertIn('请先整理需求草稿',result['answer'])
        self.assertEqual(result['steps'][-1]['reused_from'],2)
        self.assertEqual(result['steps'][-1]['attempts'],0)
        self.assertEqual(result['steps'][-2]['code'],'invalid_arguments')
        self.assertIn('省略 recommended',json.loads(self.http.call_args_list[-2].args[0].data)['messages'][0]['content'])

    def test_unchanged_review_stops_with_specific_gap(self):
        self.http.side_effect = [review(),review(),review()]
        with patch.object(caba,'evaluate',wraps=caba.evaluate) as evaluate:
            result = self.ask()
        evaluate.assert_called_once()
        answer = result['answer'].split('执行回执')[0]
        self.assertIn('refs/refs.md',answer)
        self.assertIn('第 1 步',answer)
        self.assertEqual([s.get('reused_from') for s in result['steps']],[None,1,1])

    def test_changed_review_reads_new_artifact_and_updates_source(self):
        def respond(*args,**kwargs):
            if self.http.call_count==2:
                (self.project/'spec.md').write_text('新需求',encoding='utf8')
            return review() if self.http.call_count<=3 else message('需要人工确认')
        self.http.side_effect = respond
        with patch.object(caba,'evaluate',wraps=caba.evaluate) as evaluate:
            result = self.ask()
        self.assertEqual(evaluate.call_count,2)
        a,b,c = result['steps']
        self.assertNotEqual(a['result']['revision'],b['result']['revision'])
        self.assertEqual(c['reused_from'],2)

    def test_revision_bound_review_still_guarded(self):
        check = dict(mode='project',revision='stale')
        self.http.side_effect = [fixtures.call('engineering_decide',check) for _ in range(2)]
        result = self.ask()
        self.assertEqual(len(result['steps']),1)
        self.assertEqual(result['reason'],'duplicate_call')
        self.assertIn('第 1 步',result['answer'])


class Cloud(Flow):
    def setUp(self):
        super().setUp()
        self.profile.update(base_url='https://example.invalid/v1')

    def card(self,stage='project',kind='approval'):
        item, = self.thread(stage)['pending']
        self.assertEqual(item['kind'],kind)
        return item

    def start(self,stage='project'):
        self.assertTrue(self.ask(stage)['resumable'])
        card = self.card(stage)
        self.assertTrue(card['task_allowed'])
        self.assertEqual(card['action'],'cloud')
        return card

    def allow(self,card,choice='task'):
        return self.reply(card,choice=choice,digest=card['digest'])

    def rows(self):
        return dashboard('security_view','trial','project')['approvals']

    def test_responses_stream_answer_review_bad_recommendation_and_repeat(self):
        from tests.agent.test_af_guidance import stream, text_call
        import os
        self.profile.update(protocol='responses',stream=True)
        os.environ['REDA_STREAM_SCOPE'] = 'muted'
        inputs = dict(questions=[dict(question=q,options=['方案甲','方案乙'])
                                 for q in ('供电电压？','供电方向？','通信接口？','工作速率？')])
        bad = dict(questions=[dict(question='存储？',options=['板载','外置'],recommended='A',reason='无法匹配')])
        check = text_call('engineering_decide',dict(mode='project'))
        self.http.side_effect = [stream(text_call(questions.NAME,inputs)),stream(check),
            stream(text_call('engineering_progress',{})),stream(text_call(questions.NAME,bad)),
            stream(check),stream('请核对需求草稿')]
        with patch.object(caba,'evaluate',wraps=caba.evaluate) as evaluate:
            first = self.start()
            self.assertIn('/responses',first['resource'])
            self.allow(first)
            self.reply(self.card(kind='question'),answers={f'q{i}':dict(selected=[0]) for i in range(1,5)})
            followup = self.card(kind='question')
            self.assertNotIn('recommended',followup['questions'][0])
            result = self.reply(followup,answers=fixtures.CHOICE)
        evaluate.assert_called_once()
        self.assertEqual(self.http.call_count,6)
        self.assertTrue(all(json.loads(c.args[0].data)['stream'] for c in self.http.call_args_list))
        self.assertEqual(result['steps'][-1]['reused_from'],2)
        self.assertEqual(len(result['steps'][0]['result']['answers']),4)
        self.assertTrue(result['answer'].startswith('请核对需求草稿'))
        self.assertFalse(self.rows())

    def test_ten_model_requests_one_choice_and_no_network_error(self):
        self.http.side_effect = [fixtures.call('python_calc',dict(code=f'{i}+1')) for i in range(9)]+[message('完成')]
        card = self.start()
        self.http.assert_not_called()
        task = self.rows()[0]['task']
        result = self.allow(card)
        self.assertEqual(self.http.call_count,10,result['answer'][:180])
        self.assertTrue(result['answer'].startswith('完成'))
        self.assertEqual(result['usage']['run_tokens'],70)
        self.assertFalse(self.thread()['pending'])
        self.assertFalse(self.rows())
        self.assertFalse(any(e['kind']=='request_error' for e in dashboard('timeline','trial','project')['events']))
        for req in self.http.call_args_list:
            self.assertNotIn(task,str(json.loads(req.args[0].data)))
        self.start()
        self.assertNotEqual(task,self.rows()[0]['task'])
        self.assertEqual(self.http.call_count,10)

    def test_once_still_pauses_after_tool_and_rejection_stops(self):
        self.http.side_effect = [message(READ)]
        first = self.start('P0')
        self.assertTrue(self.allow(first,'once')['resumable'])
        second = self.card('P0')
        self.assertNotEqual(first['digest'],second['digest'])
        self.assertTrue(self.allow(second,'rejected')['rejected'])
        self.assertFalse(self.rows())
        with self.assertRaises(ValueError):
            self.allow(second)
        self.http.assert_called_once()

    def test_grant_survives_answer_but_not_separate_question(self):
        self.http.side_effect = [fixtures.call(questions.NAME,fixtures.ASK),message('收到')]
        self.assertTrue(self.allow(self.start())['awaiting_input'])
        card = self.card(kind='question')
        self.assertEqual(self.rows()[0]['state'],'task')
        answer = self.reply(card,answers=fixtures.CHOICE)['answer']
        self.assertEqual(answer.split('\n\n执行回执\n')[0],'收到')
        self.assertIn('最新值',answer)
        self.assertFalse(self.rows())
        self.start()
        self.assertEqual(self.http.call_count,2)

    def test_grant_survives_inference_checkpoint(self):
        self.http.side_effect = [message(READ),http(400),message('恢复')]
        result = self.allow(self.start('P0'))
        self.assertIn('retry_turn',result)
        self.assertEqual(self.rows()[0]['state'],'task')
        self.assertTrue(self.ask('P0','重试')['answer'].startswith('恢复'))
        self.assertFalse(self.rows())
        self.assertEqual(self.http.call_count,3)

    def test_pending_write_requires_separate_consent(self):
        self.http.side_effect = [message(SAVE),message('完成')]
        self.allow(self.start('P0'))
        write = self.card('P0')
        self.assertFalse(write['task_allowed'])
        with self.assertRaises(ValueError):
            self.allow(write)
        self.assertFalse((self.project/'spec.md').exists())
        self.allow(write,'once')
        self.assertTrue((self.project/'spec.md').exists())
        self.assertEqual(self.http.call_count,2)
        self.assertFalse(self.rows())

    def test_delegated_cloud_needs_independent_scope(self):
        self.http.side_effect = [fixtures.call('delegate',dict(stage='P2',task='核对缺项')),message('收到')]
        lead = self.start()
        self.assertEqual(self.allow(lead)['reason'],'approval_required')
        child = self.card()
        self.assertEqual(child['agent'],'P0')
        self.assertTrue(child['task_allowed'])
        self.http.assert_called_once()
        self.allow(child)
        self.assertFalse(self.rows())

    def test_task_only_matches_exact_project_agent_and_model(self):
        self.http.side_effect = [fixtures.call(questions.NAME,fixtures.ASK)]
        self.allow(self.start())
        row, = self.rows()
        task,resource = row['task'],row['resource']
        for root,who,target in ((self.project.parent/'other','project',resource),
                (self.project,'P1',resource),(self.project,'project',resource.replace('fixture','changed')),
                (self.project,'project',resource.replace('example.invalid','different.invalid')),
                (self.project,'project',resource.split(' · 历史')[0]+' · 仅当前问题')):
            with self.assertRaises(security.ApprovalRequired):
                security.authorize(root,who,'cloud',target,{},task=task)
        with self.assertRaises(security.ApprovalRequired):
            security.authorize(self.project,'project','cloud',resource,{},task='chat:other')
        self.http.assert_called_once()

    def test_expired_task_asks_again_before_sending_answer(self):
        self.http.side_effect = [fixtures.call(questions.NAME,fixtures.ASK)]
        self.allow(self.start())
        card = self.card(kind='question')
        with security.database() as db:
            db.execute("UPDATE approvals SET expires=0 WHERE state='task'")
        self.assertEqual(self.reply(card,answers=fixtures.CHOICE)['reason'],'approval_required')
        self.assertTrue(self.card()['task_allowed'])
        self.http.assert_called_once()

    def test_revocation_and_stop_prevent_resume(self):
        for operation in ('revoke','stop'):
            self.http.side_effect = [fixtures.call(questions.NAME,fixtures.ASK)]
            self.allow(self.start())
            question = self.card(kind='question')
            item, = self.rows()
            if operation=='revoke':
                dashboard('security_decide','trial','project',json.dumps(dict(id=item['id'],choice='revoked')))
            else:
                dashboard('security_stop')
            with self.assertRaises(ValueError):
                self.reply(question,answers=fixtures.CHOICE)
            self.assertFalse(self.rows())
        self.assertEqual(self.http.call_count,2)

    def test_policy_change_and_dismissal_end_task(self):
        for op in ('dismiss','policy'):
            self.http.side_effect = [fixtures.call(questions.NAME,fixtures.ASK)]
            self.allow(self.start())
            question = self.card(kind='question')
            if op=='dismiss':
                self.reply(question,choice='dismiss')
            else:
                options = json.dumps(dict(mode='read'))
                self.assertEqual(dashboard('security_policy_preview','trial','project',options)['affected'],1)
                dashboard('security_policy','trial','project',options)
            self.assertFalse(self.rows())
        self.assertEqual(self.http.call_count,2)

    def test_stale_route_wrong_digest_busy_and_no_silent_upgrade(self):
        from reda.core.locks import agent_lock, Busy
        card = self.start()
        with self.assertRaises(ValueError):
            self.reply(card,choice='task',digest='wrong')
        with agent_lock(self.project,'project'), self.assertRaises(Busy):
            self.allow(card)
        self.profile['model'] = 'different'
        with self.assertRaises(ValueError):
            self.allow(card)
        self.assertEqual(self.rows()[0]['state'],'pending')
        self.http.assert_not_called()

    def test_failure_after_claim_does_not_leave_a_live_grant(self):
        self.http.side_effect = [http(400)]
        card = self.start()
        with self.assertRaises(ValueError):
            self.allow(card)
        self.assertFalse(self.rows())
        self.http.assert_called_once()

    def test_security_center_grant_without_auto_resume(self):
        self.http.side_effect = [message(READ),message('完成')]
        card = self.start('P0')
        dashboard('security_decide','trial','P0',json.dumps(dict(id=card['id'],choice='task')))
        self.http.assert_not_called()
        dashboard('continue_run','trial','P0',card['id'])
        self.assertEqual(self.http.call_count,2)
        self.assertFalse(self.rows())


class Publication(Flow):
    def test_invalid_key_does_not_get_an_approval(self):
        bad = dict(fixtures.WRITE,key='需求 / 01')
        self.http.side_effect = [fixtures.call('publish_record',bad),message(SAVE)]
        self.assertTrue(self.ask('P0')['resumable'])
        self.assertEqual(self.thread('P0')['turns'][-1]['steps'][0]['code'],'invalid_arguments')
        cards = dashboard('security_view','trial','P0')['approvals']
        self.assertEqual(len(cards),1)
        card, = self.thread('P0')['pending']
        self.assertEqual(card['preview']['record'],'REQ')
        self.assertFalse((self.project/'spec.md').exists())

    def test_existing_key_never_overwrites_or_represents_a_second_write(self):
        from reda.pipeline import shared
        shared.operate(self.project,'P0','publish_record',fixtures.WRITE)
        before = (self.project/'spec.md').read_bytes()
        self.http.side_effect = [fixtures.call('publish_record',dict(fixtures.WRITE,value='不得覆盖'))]
        result = self.ask('P0')
        self.assertEqual(result['reason'],'record_exists')
        self.assertFalse(dashboard('security_view','trial','P0')['approvals'])
        self.assertIn('REQ',result['answer'])
        self.assertEqual((self.project/'spec.md').read_bytes(),before)
        with self.assertRaises(shared.RecordExists):
            shared.operate(self.project,'P0','publish_record',fixtures.WRITE)
        self.http.assert_called_once()
