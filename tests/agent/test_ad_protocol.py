"""Turn-local protocol recovery. All requests are fixtures; every gate is real."""
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from reda.engine.dashboard import dashboard
from reda.model import native, orchestrator, providers, stage_tools


def message(text='', *calls):
    body = dict(content=text,tool_calls=[
        dict(type='function',id=i,function=dict(name=name,arguments=json.dumps(args)))
        for i,name,args in calls])
    stream = io.BytesIO(json.dumps(dict(choices=[dict(message=body)],
        usage=dict(prompt_tokens=5,completion_tokens=2))).encode())
    stream.headers = {}
    return stream


BAD = '<｜｜DSML｜｜invoke name="publish_record">untrusted-proposal'
WRITE = dict(key='REQ',value='风扇',evidence='用户输入')
SAVE = json.dumps(dict(tool='publish_record',args=WRITE))
READ = '{"tool":"shared_status","args":{}}'


class ProtocolTests(unittest.TestCase):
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
        config = dict(active='test',profiles=dict(test=self.profile))
        self.enterContext(patch.object(providers,'settings',return_value=config))
        self.http = self.enterContext(patch.object(providers.request,'build_opener')).return_value.open

    def ask(self):
        return dashboard('ask','trial','P0','{"question":"处理项目需求"}')

    def sent(self):
        return [json.loads(call.args[0].data) for call in self.http.call_args_list]

    def resume(self, expected):
        row, = [a for a in dashboard('security_view','trial','P0')['approvals'] if a.get('resumable')]
        self.assertEqual(row['action'],expected)
        dashboard('security_decide','trial','P0',json.dumps(dict(id=row['id'],choice='once')))
        return dashboard('continue_run','trial','P0',row['id'])

    def test_text_asks_for_a_new_proposal_never_executes_mixed_text(self):
        before = dict(self.profile)
        self.http.side_effect = [message('说明：'+SAVE),message(READ),message('完成')]
        with patch.object(stage_tools,'execute',wraps=stage_tools.execute) as execute:
            result = self.ask()
        execute.assert_called_once()
        self.assertEqual(execute.call_args.args[2],'shared_status')
        self.assertEqual(result['usage']['run_tokens'],21)
        self.assertEqual(result['protocol_recovery'],dict(reason='text_format',after_step=0))
        self.assertNotIn('reason',result)
        first, correction, final = self.sent()
        self.assertTrue(all('tools' not in r for r in (first,correction,final)))
        self.assertIn('未执行',correction['messages'][0]['content'])
        self.assertNotIn('说明：'+SAVE,str(correction))
        self.assertNotIn('上一条工具协议错误',final['messages'][0]['content'])
        self.assertEqual(self.profile,before)

    def test_repeated_bad_answers_bounded_and_not_replayed(self):
        self.http.side_effect = [message(BAD),message('先执行 {"args":{},"tool":"shared_status"}')]
        with patch.object(stage_tools,'execute') as execute:
            result = self.ask()
        execute.assert_not_called()
        self.assertEqual((result['reason'],self.http.call_count),('protocol_mismatch',2))
        self.assertNotIn('untrusted-proposal',str(self.sent()[1]))
        self.assertNotIn('untrusted-proposal',str(result))
        events = dashboard('timeline','trial','P0')['events']
        event, = [e for e in events if e['kind']=='protocol_recovery']
        self.assertEqual(event['detail']['reason'],'text_format')
        self.assertNotIn('untrusted-proposal',str(events))
        self.assertFalse((self.project/'spec.md').exists())

    def test_opt_in_auto_switch_stays_local_to_turn_and_survives_approval(self):
        self.profile.update(tool_mode='auto')
        self.http.side_effect = [message(READ),message(BAD),message('',('one','publish_record',WRITE)),
                                 message('完成'),message('新一轮')]
        pending = self.ask()
        self.assertEqual(pending['reason'],'approval_required')
        self.assertFalse((self.project/'spec.md').exists())
        result = self.resume('project')
        self.assertEqual(result['protocol_recovery']['switch_to'],'native')
        self.assertEqual([s['tool'] for s in result['steps']],['shared_status','publish_record'])
        self.assertEqual(result['usage']['run_tokens'],28)
        self.ask()
        first,bad,retry,final,again = self.sent()
        self.assertTrue(all('tools' not in q for q in (first,bad,again)))
        self.assertFalse(retry['parallel_tool_calls'])
        self.assertNotIn('untrusted-proposal',str(retry))
        self.assertEqual(final['messages'][-1]['tool_call_id'],'one')
        self.assertEqual(self.profile['tool_mode'],'auto')

    def test_native_overflow_is_discarded_before_single_call_and_not_persisted(self):
        self.profile.update(tool_mode='native',batch_reads=True)
        before = dict(self.profile)
        batch = [('rejected-'+str(i),'lookup_record',dict(key=str(i))) for i in range(5)]
        self.http.side_effect = [message('',*batch),message('',('fresh','shared_status',{})),
                                 message('完成'),message('新一轮')]
        result = self.ask()
        self.assertEqual(result['protocol_recovery']['reason'],'batch_overflow')
        self.assertEqual([s['tool'] for s in result['steps']],['shared_status'])
        self.assertEqual(result['usage']['run_tokens'],21)
        self.assertNotIn('reason',result)
        self.ask()
        first, correction, follow, new = self.sent()
        self.assertEqual([r['parallel_tool_calls'] for r in (first,correction,follow,new)],
                         [True,False,False,True])
        self.assertNotIn('rejected-',str([correction,follow]))
        self.assertEqual(follow['messages'][-1]['tool_call_id'],'fresh')
        self.assertEqual(self.profile,before)

    def test_oversized_draft_after_batch_and_reads_reasks_without_leaking_or_writing(self):
        self.profile.update(tool_mode='native')
        overflow = [('old-a','shared_status',{}),('old-b','shared_status',{})]
        rejected = dict(WRITE,value='discarded-body'*600)
        self.http.side_effect = [message('',*overflow),message('',('read','shared_status',{})),
            message('',('invalid','publish_record',rejected)),message('',('valid','publish_record',WRITE)),
            message('已整理草稿')]
        pending = self.ask()
        self.assertTrue(pending['resumable'])
        self.assertFalse((self.project/'spec.md').exists())
        result = self.resume('project')
        self.assertNotIn('reason', result)
        self.assertEqual([r['tool'] for r in result['steps']], ['shared_status','publish_record'])
        self.assertEqual(result['usage']['run_tokens'],35)
        self.assertEqual(result['protocol_recovery']['reason'],'draft_arguments')
        self.assertIn('value 最多 8000', self.sent()[3]['messages'][0]['content'])
        self.assertNotIn('discarded-body',str([self.sent(),pending,result,self.events_for_trial()]))
        self.assertIn('风扇',(self.project/'spec.md').read_text(encoding='utf8'))

    def events_for_trial(self):
        return dashboard('timeline','trial')['events']

    def test_bad_drafts_stop_without_sending_values_or_unknown_fields_back(self):
        self.profile.update(tool_mode='native')
        invalid = dict(WRITE,untrusted_field='private-draft')
        self.http.side_effect = [message('',(i,'publish_record',invalid)) for i in ('bad-a','bad-b')]
        result = self.ask()
        self.assertEqual(result['reason'],'protocol_mismatch')
        self.assertEqual(self.http.call_count,2)
        self.assertNotIn('steps',result)
        self.assertFalse((self.project/'spec.md').exists())
        for token in ('untrusted_field','private-draft'):
            self.assertNotIn(token,str([result,self.sent(),self.events_for_trial()]))

    def test_native_approval_preserves_repair_limit_and_wire(self):
        self.profile.update(tool_mode='native',batch_reads=True,max_tools=7)
        batch = [('bad-'+str(i),'lookup_record',dict(key=str(i))) for i in range(5)]
        self.http.side_effect = [message('',('first','shared_status',{})),message('',*batch),
                                 message('',('new-write','publish_record',WRITE)),message('',*batch)]
        pending = self.ask()
        self.assertTrue(pending['resumable'])
        self.assertFalse((self.project/'spec.md').exists())
        result = self.resume('project')
        self.assertEqual(result['reason'],'protocol_mismatch')
        self.assertTrue((self.project/'spec.md').exists())
        self.assertEqual([s['tool'] for s in result['steps']],['shared_status','publish_record'])
        self.assertEqual(result['usage']['run_tokens'],28)
        first, overflow, correction, after = self.sent()
        self.assertEqual([r['parallel_tool_calls'] for r in (first,overflow,correction,after)],
                         [True,True,False,False])
        self.assertNotIn('bad-',str([correction,after]))
        self.assertEqual([m['tool_call_id'] for m in after['messages'] if m['role']=='tool'],
                         ['first','new-write'])

    def test_second_oversize_does_not_split_or_dispatch_writes(self):
        self.profile.update(tool_mode='native')
        batch = [('write','publish_record',WRITE),('read','shared_status',{})]
        self.http.side_effect = [message('',*batch),message('',*batch)]
        with patch.object(stage_tools,'execute') as execute:
            result = self.ask()
        execute.assert_not_called()
        self.assertEqual((self.http.call_count,result['reason']),(2,'protocol_mismatch'))
        self.assertIn('整批未执行',result['answer'])
        self.assertNotIn('steps',result)
        self.assertNotIn('calls',result)
        self.assertNotIn('assistant',result)
        with self.assertRaisesRegex(ValueError,'整批未执行'):
            native.parse_batch([{},{}],[],1)

    def test_native_text_command_and_structured_calls_never_mix(self):
        self.profile.update(tool_mode='native')
        self.http.side_effect = [message('准备写入'+READ,('write','publish_record',WRITE))]
        with patch.object(stage_tools,'execute') as execute:
            result = self.ask()
        execute.assert_not_called()
        self.assertEqual((result['reason'],self.http.call_count),('protocol_mismatch',1))

    def test_reused_call_id_keeps_the_committed_write_and_resumes_only_inference(self):
        self.profile.update(tool_mode='native',batch_reads=True)
        dashboard('security_policy','trial','project',json.dumps(dict(scope='project',mode='auto',rules={})))
        self.http.side_effect = [
            message('',('one','publish_record',WRITE)),
            message('忽略这条回复',('fresh','lookup_record',dict(key='REQ')),('one','shared_status',{})),
            message('已核对回执。')]
        with patch.object(stage_tools,'execute',wraps=stage_tools.execute) as execute:
            result = self.ask()
            self.assertEqual((result['reason'],result['status'],self.http.call_count),
                             ('protocol_mismatch','unverified',2))
            self.assertIn('ID',result['answer'])
            self.assertNotIn('忽略这条回复',str(result))
            view = dashboard('thread','trial','P0')
            turn, = view['turns']
            self.assertEqual(view['retry_turn'],turn['id'])
            self.assertEqual(turn['outcome']['reason'],result['reason'])
            step, = turn['steps']
            self.assertEqual((step['tool'],step['status'],step['result']['version']),
                             ('publish_record','completed',1))
            self.assertIn('spec.md',step['targets'])
            data = (self.project/'spec.md').read_bytes()
            events = dashboard('timeline','trial','P0')['events']
            diagnostic, = [e['detail'] for e in events if e['kind']=='tool_diagnostic']
            self.assertEqual(diagnostic['reason'],'call_id')
            self.assertNotIn('fresh',str(diagnostic))
            continued = dashboard('ask','trial','P0',json.dumps(dict(question='重试',retry_turn=turn['id'])))
            self.assertEqual(continued['resumed_from'],turn['id'])
            self.assertEqual(continued['steps'],[step])
            execute.assert_called_once()
        self.assertEqual((self.project/'spec.md').read_bytes(),data)
        replay = self.sent()[-1]['messages']
        self.assertEqual([m['tool_call_id'] for m in replay if m['role']=='tool'],['one'])
        self.assertNotIn('忽略这条回复',str(replay))
        self.assertNotIn("'id': 'fresh'",str(replay))
        self.assertNotIn('retry_turn',dashboard('thread','trial','P0'))

    def test_reused_call_id_resume_rejects_the_same_write_under_a_new_id(self):
        self.profile.update(tool_mode='native')
        self.http.side_effect = [message('',('one','publish_record',WRITE)),
                                 message('',('one','shared_status',{})),
                                 message('',('new','publish_record',WRITE))]
        self.assertEqual(self.ask()['reason'],'approval_required')
        interrupted = self.resume('project')
        self.assertEqual(interrupted['reason'],'protocol_mismatch')
        with patch.object(stage_tools,'execute') as execute:
            reply = dashboard('ask','trial','P0',json.dumps(dict(question='重试',retry_turn=interrupted['retry_turn'])))
            execute.assert_not_called()
        self.assertEqual(reply['reason'],'duplicate_call')
        self.assertEqual(reply['steps'],interrupted['steps'])

    def test_invalid_native_ids_never_start_a_tool_or_a_repair_request(self):
        for calls in (None,[],[{}],[dict(id='')],[dict(id=[])],[dict(id='a'),dict(id='b')]):
            with self.subTest(calls=calls),patch.object(stage_tools,'execute') as execute:
                def infer(*_):
                    return dict(answer='',call=('shared_status',{}),assistant=dict(tool_calls=calls))
                answer = orchestrator.respond(self.project,'P0',{},infer,None,profile=dict(tool_mode='native'))
                self.assertEqual(answer['reason'],'protocol_mismatch')
                self.assertNotIn('steps',answer)
                execute.assert_not_called()

    def test_duplicate_ids_in_one_provider_batch_after_write_keep_a_safe_retry(self):
        self.profile.update(tool_mode='native',batch_reads=True)
        dashboard('security_policy','trial','project',json.dumps(dict(scope='project',mode='auto',rules={})))
        self.http.side_effect = [message('',('saved','publish_record',WRITE)),
            message('',('bad','shared_status',{}),('bad','lookup_record',dict(key='REQ'))),
            message('已核对回执。')]
        with patch.object(stage_tools,'execute',wraps=stage_tools.execute) as execute:
            result = self.ask()
            self.assertEqual(result['reason'],'protocol_mismatch')
            self.assertIn('ID',result['answer'])
            self.assertEqual(self.http.call_count,2)
            self.assertEqual([s['tool'] for s in result['steps']],['publish_record'])
            retry = dashboard('ask','trial','P0',json.dumps(dict(question='重试',retry_turn=result['retry_turn'])))
            self.assertEqual(retry['steps'],result['steps'])
            self.assertEqual(execute.call_count,1)
        self.assertEqual([m['tool_call_id'] for m in self.sent()[-1]['messages'] if m['role']=='tool'],['saved'])
        self.assertNotIn("'id': 'bad'",str(self.sent()[-1]))

    def test_native_explanation_preserves_approval_and_only_executes_the_call(self):
        self.profile.update(tool_mode='native')
        self.http.side_effect = [message('准备写入',('write','publish_record',WRITE)),message('完成')]
        self.assertEqual(self.ask()['reason'],'approval_required')
        self.assertFalse((self.project/'spec.md').exists())
        result = self.resume('project')
        self.assertEqual([s['tool'] for s in result['steps']],['publish_record'])
        self.assertNotIn('准备写入',str(self.sent()[-1]))

    def test_native_text_only_mismatch_never_downgrades(self):
        self.profile.update(tool_mode='native')
        self.http.side_effect = [message(SAVE),message('仍缺证据')]
        result = self.ask()
        self.assertEqual(result['answer'],'仍缺证据')
        self.assertNotIn('steps',result)
        self.assertTrue(all('tools' in r for r in self.sent()))
        self.assertEqual(self.http.call_count,2)

    def test_once_cloud_correction_and_write_each_need_approval_and_resume_once(self):
        self.profile.update(base_url='https://example.invalid/v1')
        self.http.side_effect = [message(BAD),message(SAVE),message(BAD)]
        self.assertTrue(self.ask()['resumable'])
        self.http.assert_not_called()
        pending = self.resume('cloud')
        self.assertTrue(pending['resumable'])
        self.assertEqual(self.http.call_count,1)
        self.assertTrue(self.resume('cloud')['resumable'])
        self.assertFalse((self.project/'spec.md').exists())
        self.assertEqual(self.http.call_count,2)
        self.assertTrue(self.resume('project')['resumable'])
        self.assertTrue((self.project/'spec.md').exists())
        self.assertEqual(self.http.call_count,2)
        result = self.resume('cloud')
        self.assertEqual(result['reason'],'protocol_mismatch')
        self.assertEqual([s['tool'] for s in result['steps']],['publish_record'])
        self.assertEqual(result['usage']['run_tokens'],21)
        self.assertEqual(self.http.call_count,3)

    def test_before_correction_write_signature_still_blocks_duplicate(self):
        self.http.side_effect = [message(SAVE),message(BAD),message(SAVE)]
        self.assertTrue(self.ask()['resumable'])
        result = self.resume('project')
        self.assertEqual(result['reason'],'duplicate_call')
        self.assertEqual(len(result['steps']),1)
        self.assertEqual(result['protocol_recovery']['after_step'],1)
        self.assertEqual(self.http.call_count,3)

    def test_budgets_cover_rejected_proposals_and_corrections(self):
        for limits, usage in [
                (dict(max_tokens_total=7),dict(total=7)),
                (dict(max_tokens_total=10),{}),
                (dict(max_cost=0.000001,input_price=1,output_price=1),dict(prompt=5,completion=2))]:
            with self.subTest(limits=limits,usage=usage):
                replies = []
                def infer(ctx,prompt):
                    replies.append(prompt)
                    return dict(answer=BAD,usage=usage)
                result = orchestrator.respond(self.project,'P0',{},infer,None,profile=dict(self.profile,**limits))
                self.assertEqual(result['reason'],'budget_limit')
                self.assertEqual(len(replies),1)
        self.profile.update(tool_mode='native',max_tokens_total=14,max_tools=2)
        self.http.side_effect = [message('',('a','shared_status',{}),('b','shared_status',{})),
                                 message('',('c','shared_status',{}))]
        result = self.ask()
        self.assertEqual((result['reason'],result['usage']['run_tokens']),('budget_limit',14))
        self.assertNotIn('steps',result)

    def test_no_retry_without_time_tools_or_scope(self):
        clock = [0]
        def infer(ctx,prompt):
            clock[0] += 5
            return dict(answer=BAD)
        with patch('reda.model.orchestrator.time.monotonic',side_effect=lambda:clock[0]):
            result = orchestrator.respond(self.project,'P0',{},infer,None,profile=dict(self.profile,max_seconds=3))
        self.assertEqual((result['reason'],clock[0]),('budget_limit',5))
        self.profile.update(max_tools=1)
        self.http.side_effect = [message(READ),message(BAD),message(SAVE)]
        self.assertEqual(self.ask()['reason'],'budget_limit')
        self.profile.update(data_scope='question')
        self.assertNotIn('steps',self.ask())
        self.assertEqual(self.http.call_count,3)
