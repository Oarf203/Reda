"""Offline end-to-end checks for agent coordination and current review evidence."""
import json
from unittest import TestCase
from unittest.mock import patch

from reda.engine.dashboard import dashboard
from reda.model import jobs
from reda.core.locks import Busy
from tests.agent.test_ad_protocol import message, SAVE
from tests.agent import test_ah_dialogue as fixtures


class Coordination(TestCase):
    setUp = fixtures.Dialogue.setUp
    ask = fixtures.Dialogue.ask
    thread = fixtures.Dialogue.thread

    def test_no_synchronous_race_with_queued_worker(self):
        self.http.side_effect = [fixtures.call('delegate_background',dict(stage='P2',task='起草')),
            fixtures.call('delegate',dict(stage='P2',task='整理并保存')),message('稍后再看'),message('不应执行')]
        with patch.object(jobs,'_launch'):
            reply = self.ask()
        first,second = reply['steps']
        self.assertEqual(second['code'],'busy')
        self.assertEqual(second['result']['id'],first['result']['id'])
        self.assertEqual(self.thread('P0')['turns'],[])
        self.assertEqual(self.http.call_count,3)

    def test_running_stage_rejects_queue_before_launch(self):
        def running(*a,**kw):
            with self.assertRaises(Busy):
                jobs.enqueue(self.project,'P0','并发任务')
            return message('完成')
        self.http.side_effect = running
        with patch.object(jobs,'_launch') as launch:
            self.ask('P0')
        launch.assert_not_called()
        self.assertFalse(jobs.manage(self.project,'jobs'))

    def test_live_result_and_group_usage(self):
        def step(*a,**kw):
            if self.http.call_count==1:
                return fixtures.call('delegate_background',dict(stage='P1',task='核对'))
            if self.http.call_count==2:
                jobs.run(self.project,jobs.manage(self.project,'jobs')[0]['id'])
                return fixtures.call('engineering_progress',{})
            if self.http.call_count==3:
                return message('异步检查结果')
            return message('收到')
        self.http.side_effect=step
        with patch.object(jobs,'_launch'):
            reply = self.ask()
        self.assertIn('异步检查结果',json.loads(self.http.call_args.args[0].data)['messages'][-1]['content'])
        self.assertEqual(reply['usage']['run_tokens'],21)
        self.assertEqual(reply['usage']['team_tokens'],28)
        self.assertEqual(self.thread('P1')['turns'][0]['outcome']['source'],'background')

    def test_partial_delivery_is_visible_and_not_passed(self):
        dashboard('security_policy','trial','project',json.dumps(dict(scope='project',mode='auto',rules={})))
        self.http.side_effect=[fixtures.call('delegate',dict(stage='P2',task='整理')),message(SAVE),
                               message('我已读取 fake.txt'),message('结束')]
        reply=self.ask()
        self.assertTrue((self.project/'spec.md').is_file())
        step=reply['steps'][0]
        self.assertEqual(step['code'],'dispatch_failed')
        self.assertIn('spec.md',step['result']['operation_targets']['保存'])
        self.assertNotEqual(step['result']['delivery']['verification'],'PASS')

    def sign(self):
        (self.project/'refs').mkdir()
        (self.project/'refs/refs.md').write_text('test analysis',encoding='utf8')
        (self.project/'spec.md').write_text('test requirement',encoding='utf-8')
        view=dashboard('review_preview','trial','P0')
        approval=dict(approved=True,reviewer='Test reviewer',revision=view['revision'])
        self.assertEqual(dashboard('review_submit','trial','P0',json.dumps(approval))['status'],'passed')

    def test_signed_evidence_and_stale_change(self):
        self.sign()
        self.assertTrue(next(d['signed'] for d in dashboard('view','trial')['deliverables'] if d['stage']=='P0'))
        self.http.side_effect=[fixtures.call('engineering_progress',{}),fixtures.call('engineering_progress',{}),
                               message('当前需重新检查')]
        result=self.ask(text='已经确认')
        self.assertIn('已签认',result['answer'])
        self.assertIn('arch.md',result['answer'])
        self.assertEqual(self.http.call_count,1)
        (self.project/'spec.md').write_text('changed',encoding='utf8')
        self.assertFalse(next(d['signed'] for d in dashboard('view','trial')['deliverables'] if d['stage']=='P0'))
        changed=self.ask(text='已经确认')
        self.assertEqual(changed['steps'][0]['result']['signed'],[])
        self.assertNotIn('已签认',changed['answer'])

    def test_prior_save_cannot_be_a_new_write(self):
        self.sign()
        self.http.side_effect=[fixtures.call('engineering_progress',{}),message('spec.md 已在上轮保存，本轮只做核对。'),
                               message('我已保存 fake.txt')]
        reply=self.ask()
        self.assertIn('P2 当前版本已签认',reply['answer'])
        self.assertNotIn('保存',reply['observed'])
        self.assertEqual(self.ask()['reason'],'missing_receipt')

    def test_same_revision_stops_but_changed_progress_is_read(self):
        self.http.side_effect=[fixtures.call('engineering_progress',{}) for _ in range(3)]
        reply=self.ask()
        self.assertEqual(self.http.call_count,3)
        self.assertEqual([r.get('reused_from') for r in reply['steps']],[None,1,1])
        self.assertIn('refs/refs.md',reply['answer'])
        def changes(*a,**k):
            if self.http.call_count==5:
                (self.project/'refs').mkdir()
                (self.project/'refs/refs.md').write_text('new',encoding='utf8')
            if self.http.call_count==6:
                return message('当前需要人工评审')
            return fixtures.call('engineering_progress',{})
        self.http.side_effect=changes
        reply=self.ask()
        self.assertNotIn('reused',reply['steps'][1])
        self.assertEqual(reply['steps'][1]['result']['next_action']['action'],'clarify_requirements')

    def test_stage_message_delivery_and_no_redelivery(self):
        self.http.side_effect=[fixtures.call('send_message',dict(stage='P1',message='核对接口电平')),
                               message('消息已投递'),message('收到'),message('另一个问题')]
        result=self.ask('P0')
        self.assertEqual(result['steps'][0]['status'],'sent')
        note,=self.thread('P1')['messages']
        self.assertEqual(note['sender'],'P0')
        self.assertIsNone(note['received'])
        self.assertFalse(self.thread('P1')['turns'])
        self.ask('P1')
        payload=json.loads(self.http.call_args.args[0].data)['messages'][-1]['content']
        self.assertIn('核对接口电平',payload)
        self.assertIn('"sender":"P2"',payload)
        self.assertTrue(self.thread('P1')['messages'][0]['received'])
        self.ask('P1')
        self.assertNotIn('核对接口电平',json.loads(self.http.call_args.args[0].data)['messages'][-1]['content'])

    def test_followup_bound_to_background_job(self):
        with patch.object(jobs,'_launch'):
            job=jobs.enqueue(self.project,'P0','只读分析')
        self.http.side_effect=[fixtures.call('followup_task',dict(stage='P2',task='补充核对接口')),
                               message('待接收'),message('完成分析')]
        reply=self.ask()
        self.assertEqual(reply['steps'][0]['result']['job'],job['id'])
        self.assertFalse(self.thread('P0')['turns'])
        jobs.run(self.project,job['id'])
        self.assertIn('补充核对接口',json.loads(self.http.call_args.args[0].data)['messages'][-1]['content'])
        self.assertNotIn('publish_record',[t['tool'] for t in reply['steps']])
        self.assertEqual(len(self.thread('P0')['turns']),1)

    def test_followup_preserves_context_and_reports_delivery(self):
        self.http.side_effect=[message('上次意见'),fixtures.call('followup_task',dict(stage='P2',task='请复核')),
                               message('已考虑'),message('缺少输入')]
        self.ask('P0')
        reply=self.ask()
        self.assertIn('上次意见',str(json.loads(self.http.call_args_list[2].args[0].data)['messages']))
        self.assertEqual(reply['steps'][0]['result']['delivery']['verification'],'UNVERIFIED')
        self.assertEqual(self.thread('P0')['turns'][-1]['outcome']['source'],'delegate')

    def test_total_budget_includes_nested_agent(self):
        self.profile['max_tokens_total']=14
        self.http.side_effect=[fixtures.call('delegate',dict(stage='P2',task='读取')),message('缺少输入')]
        reply=self.ask()
        self.assertEqual(reply['reason'],'budget_limit')
        self.assertEqual(reply['usage']['team_tokens'],14)
        self.assertEqual(self.http.call_count,2)

    def test_context_scope_and_message_identity(self):
        self.http.side_effect=[fixtures.call('send_message',dict(stage='P1',message='禁止泄露')),
            message('稍后核对'),message('正常答复')]
        self.ask('P0')
        self.profile['data_scope']='stage'
        self.ask('P1')
        self.assertNotIn('禁止泄露',json.loads(self.http.call_args.args[0].data)['messages'][-1]['content'])
        self.assertIsNone(self.thread('P1')['messages'][0]['received'])
        from reda.model import mailbox
        from reda.core import security
        with self.assertRaises(security.AccessDenied):
            mailbox.send(self.project,'project',dict(stage='P2',message='test'),{})

    def test_failed_commit_keeps_actual_steps(self):
        from reda.model import conversations
        original=conversations._handle
        def fail(project,stage,*args,**kw):
            reply=original(project,stage,*args,**kw)
            if stage=='P0' and kw.get('dispatch_id'):
                raise ValueError('对话写入冲突')
            return reply
        dashboard('security_policy','trial','project',json.dumps(dict(scope='project',mode='auto',rules={})))
        self.http.side_effect=[fixtures.call('delegate',dict(stage='P2',task='整理')),message(SAVE),message('稿件就绪')]
        with patch.object(conversations,'_handle',side_effect=fail):
            reply=self.ask()
        self.assertEqual(reply['reason'],'dispatch_failed')
        self.assertIn('spec.md',reply['steps'][0]['result']['operation_targets']['保存'])
        self.assertEqual(self.http.call_count,3)

    def test_wrong_task_revision_never_restarts_completed_agent(self):
        with patch.object(jobs,'_launch'):
            job=jobs.enqueue(self.project,'P0','先核对')
        item,=self.thread()['active_jobs']
        args=dict(stage='P2',task='追加要求',id=item['id'],revision='0000000000000000')
        self.http.side_effect=[fixtures.call('followup_task',args),message('核对版本'),message('工作完成'),
                               fixtures.call('followup_task',dict(args,revision=item['revision'])),message('原任务已结束')]
        self.assertEqual(self.ask()['steps'][0]['code'],'invalid_arguments')
        self.assertFalse(self.thread('P0')['messages'])
        jobs.run(self.project,job['id'])
        self.assertEqual(self.ask()['steps'][0]['code'],'invalid_arguments')
        self.assertEqual(len(self.thread('P0')['turns']),1)
        self.assertEqual(self.http.call_count,5)

    def test_deferred_usage_refresh_and_cross_process_budget(self):
        self.profile['max_tokens_total']=14
        self.http.side_effect=[fixtures.call('delegate_background',dict(stage='P1',task='分析')),
                               message('待回传')]
        with patch.object(jobs,'_launch') as launch:
            reply=self.ask()
        self.assertEqual(reply['usage']['team_tokens'],14)
        jobs.run(self.project,launch.call_args.args[-1])
        job,=jobs.manage(self.project,'jobs')
        self.assertEqual(job['state'],'failed')
        self.assertEqual(json.loads(job['result'])['reason'],'budget_limit')
        self.assertEqual(self.http.call_count,2)

    def test_later_background_updates_persisted_team_total(self):
        self.http.side_effect=[fixtures.call('delegate_background',dict(stage='P1',task='核查参考')),
                               message('待回传'),message('核查完成')]
        with patch.object(jobs,'_launch') as launch:
            self.ask()
        jobs.run(self.project,launch.call_args.args[-1])
        result=self.thread()['turns'][0]
        self.assertEqual(result['usage']['run_tokens'],14)
        self.assertEqual(result['usage']['team_tokens'],21)

    def test_busy_stage_does_not_consume_one_time_approval(self):
        from reda.core.locks import agent_lock
        self.http.side_effect=[message(SAVE),message('记录就绪')]
        self.ask('P0')
        card,=self.thread('P0')['pending']
        with agent_lock(self.project,'P0'), self.assertRaises(Busy):
            fixtures.Dialogue.reply(self,card,choice='once',digest=card['digest'])
        self.assertEqual(self.thread('P0')['pending'],[card])
        fixtures.Dialogue.reply(self,card,choice='once',digest=card['digest'])
        self.assertTrue((self.project/'spec.md').exists())
        self.assertEqual(self.http.call_count,2)

    def test_native_agent_message_and_bounded_reply(self):
        self.profile['tool_mode']='native'
        self.http.side_effect=[message('',('note','send_message',dict(stage='P0',message='缺少输入资料'))),
                               message('等待补充'),message('核对资料')]
        self.assertEqual(self.ask('P1')['steps'][0]['status'],'sent')
        self.ask()
        wire=json.loads(self.http.call_args.args[0].data)['messages']
        self.assertIn('缺少输入资料',wire[-1]['content'])
        self.assertNotIn('缺少输入资料',wire[0]['content'])

    def test_same_agent_does_not_message_itself(self):
        self.http.side_effect=[fixtures.call('send_message',dict(stage='P2',message='test')),message('结束')]
        self.assertEqual(self.ask('P0')['steps'][0]['code'],'invalid_arguments')
        self.assertFalse(self.thread('P0')['messages'])

    def test_finished_background_identical_request_needs_explicit_followup(self):
        task=dict(stage='P1',task='核实接口')
        def step(*a,**kw):
            if self.http.call_count==1:
                return fixtures.call('delegate_background',task)
            if self.http.call_count==2:
                jobs.run(self.project,jobs.manage(self.project,'jobs')[0]['id'])
                return fixtures.call('delegate',task)
            return message('实际分析结果')
        self.http.side_effect=step
        with patch.object(jobs,'_launch'):
            reply=self.ask()
        self.assertEqual(reply['steps'][1]['code'],'duplicate_task')
        self.assertEqual(len(self.thread('P1')['turns']),1)
        self.assertEqual(self.http.call_count,4)

    def test_legacy_draft_hash_and_historical_origin(self):
        from contextlib import closing
        from reda.model.thread_store import connection
        from reda.pipeline import shared_drafts,shared
        from reda.core.database import session
        from reda.core.digest import sha
        dashboard('security_policy','trial','project',json.dumps(dict(scope='project',mode='auto',rules={})))
        self.http.side_effect=[fixtures.call('delegate',dict(stage='P2',task='整理')),message(SAVE),
                               message('完成草稿'),message('等待核对')]
        self.ask()
        with closing(connection(self.project)) as db,db:
            db.execute('DELETE FROM turn_outcomes WHERE turn_id IN (SELECT id FROM turns WHERE stage="P0")')
        self.assertEqual(self.thread('P0')['turns'][0]['outcome']['source'],'delegate')
        path=self.project/'spec.md'
        old=path.read_bytes().replace('生成时未签核，当前签认状态请查同版工序记录'.encode(),'待人工复核，未签核'.encode())
        path.write_bytes(old)
        with session(shared_drafts.database_path(self.project)) as db:
            db.execute('UPDATE shared_drafts SET sha256=? WHERE stage="P0"',(sha(old),))
        self.assertEqual(shared_drafts.managed_bytes(self.project,'P0','spec.md'),old)
        shared.operate(self.project,'P0','publish_record',dict(key='B',value='新增条件',evidence='test'))
        self.assertIn('生成时未签核',path.read_text(encoding='utf8'))
