"""No real credentials, provider, desktop state or project files."""
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from reda.core import security
from reda.engine.dashboard import dashboard
from reda.model import adapters, health, providers, request_errors, stage_tools
from scripts import model_samples
from tests.agent.test_ad_protocol import message, BAD, READ, SAVE
from tests.agent.test_af_guidance import stream, text_call


def http(code,delay=None):
    return HTTPError('http://localhost',code,'private',{'Retry-After':delay} if delay else {},io.BytesIO())


def broken():
    data = dict(type='response.output_text.delta',delta='private partial '+SAVE)
    reply = io.BytesIO(b'data: '+json.dumps(data).encode()+b'\n\n')
    reply.headers = {'Content-Type':'text/event-stream'}
    return reply


class Recovery(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ,REDA_CONFIG_HOME=str(home/'config'),
            REDA_PROJECTS=str(home/'projects'),REDA_REFERENCE_ROOTS='',REDA_STREAM_SCOPE='silent',
            REDA_TOOL_PROGRESS='',REDA_SAMPLE_KEY='temporary-fixture-only'))
        self.enterContext(patch('socket.socket.connect',side_effect=AssertionError('offline')))
        self.wait = self.enterContext(patch('reda.model.request_recovery._wait'))
        self.project = home/'projects/demo'
        dashboard('create','demo')
        self.profile = dict(model='fixture',base_url='http://localhost/v1',key_env='REDA_SAMPLE_KEY',
                            protocol='chat',tool_mode='text',stream=False)
        self.config = dict(active='main',profiles={'main':self.profile})
        self.enterContext(patch.object(providers,'settings',return_value=self.config))
        self.http = self.enterContext(patch.object(providers.request,'build_opener')).return_value.open

    def ask(self,q='处理项目需求',stage='P0',**data):
        return dashboard('ask','demo',stage,json.dumps(dict(question=q,**data)))

    def payloads(self):
        return [json.loads(c.args[0].data) for c in self.http.call_args_list]

    def events(self,kind):
        return [e['detail'] for e in dashboard('timeline','demo')['events'] if e['kind']==kind]

    def test_http_backoff_and_terminal_rejections(self):
        self.http.side_effect = [http(502),http(503),message('ok'),http(400),http(401),http(403),http(429,'60')]
        self.assertEqual(self.ask()['answer'],'ok')
        self.assertEqual(self.wait.call_count,2)
        self.assertLess(self.wait.call_args_list[0].args[0],self.wait.call_args_list[1].args[0])
        for code in (400,401,403,429):
            with self.assertRaises(request_errors.RequestFailure) as problem:
                self.ask()
            self.assertEqual(problem.exception.status,code)
        self.assertEqual(self.http.call_count,7)
        self.assertEqual([d['http_status'] for d in self.events('request_retry')],[503,502])
        self.assertGreater(health.status(providers.profile_fields(self.profile))['retry_in'],0)

    def test_connection_budget_cancellation_and_no_retry_for_short_deadline(self):
        self.http.side_effect = [ConnectionResetError(),message('ok'),TimeoutError(),http(503,'3'),http(502)]
        self.assertIsNone(self.ask()['usage']['run_tokens'])
        self.profile['max_tokens_total'] = 100
        with self.assertRaises(request_errors.RequestFailure):
            self.ask()
        self.profile.update(max_tokens_total=0,max_seconds=1)
        with self.assertRaises(request_errors.RequestFailure):
            self.ask()
        self.profile.update(max_seconds=300,model='other')
        self.wait.side_effect = lambda _:security.manage(self.project,'project','security_stop',{})
        with self.assertRaisesRegex(ValueError,'停止'):
            self.ask()
        self.assertEqual(self.http.call_count,5)

    def test_cut_stream_only_reissues_pending_inference_as_json(self):
        self.profile.update(protocol='responses',stream=True)
        complete = io.BytesIO(b'{"status":"completed","output":[{"type":"message","content":[{"type":"output_text","text":"done"}]}]}')
        complete.headers = {}
        self.http.side_effect = [stream(READ),broken(),complete]
        with patch.object(stage_tools,'execute',wraps=stage_tools.execute) as execute:
            result = self.ask()
            execute.assert_called_once()
        first,second,last = self.payloads()
        self.assertTrue(first['stream'] and second['stream'])
        self.assertNotIn('stream',last)
        self.assertEqual(second['input'],last['input'])
        self.assertTrue(result['answer'].startswith('done'))
        self.assertTrue(self.events('request_retry')[0]['non_stream'])
        self.assertNotIn('private partial',str([result,last,self.events('request_retry')]))

    def test_stream_cut_inside_json_drops_incomplete_arguments(self):
        self.profile.update(protocol='responses',stream=True)
        partial = io.BytesIO(b'data: {"type":"response.function_call_arguments.delta","delta":"private')
        partial.headers = {'Content-Type':'text/event-stream'}
        self.http.side_effect = [partial,stream('done')]
        self.assertEqual(self.ask()['answer'],'done')
        self.assertNotIn('stream',self.payloads()[-1])
        self.assertNotIn('private',str(self.payloads()[-1]))
        self.assertFalse(self.events('tool'))

    def test_one_time_cloud_approval_is_not_a_retry_grant(self):
        self.profile.update(base_url='https://example.invalid/v1')
        self.http.side_effect = [http(503),message('ok')]
        def grant():
            row, = [r for r in dashboard('security_view','demo','P0')['approvals'] if r.get('resumable')]
            dashboard('security_decide','demo','P0',json.dumps(dict(id=row['id'],choice='once')))
            return dashboard('continue_run','demo','P0',row['id'])
        self.assertEqual(self.ask()['reason'],'approval_required')
        self.assertEqual(grant()['reason'],'approval_required')
        self.http.assert_called_once()
        self.assertEqual(grant()['answer'],'ok')
        self.assertEqual(self.http.call_count,2)

    def test_no_recovery_without_usage_under_a_hard_budget(self):
        self.profile.update(protocol='responses',stream=True,max_tokens_total=1000)
        self.http.side_effect = [stream(READ),broken()]
        reply = self.ask()
        self.assertEqual(reply['reason'],'model_error')
        self.assertNotIn('retry_turn',reply)
        self.assertEqual(self.http.call_count,2)

    def test_cross_turn_retry_preserves_original_question_and_usage(self):
        self.profile.update(tool_mode='native',max_tools=2)
        self.http.side_effect = [message('先核对',('a','shared_status',{})),http(400),
                                 message('',('b','shared_status',{})),message('完成'),message('下一轮')]
        with patch.object(stage_tools,'execute',wraps=stage_tools.execute) as execute:
            first = self.ask()
            view = dashboard('thread','demo','P0')
            self.assertEqual(view['retry_turn'],first['retry_turn'])
            result = self.ask('重试',retry_turn=first['retry_turn'])
            execute.assert_called_once()
        self.assertTrue(result['steps'][1]['reused'])
        self.assertEqual(result['usage']['run_tokens'],21)
        self.assertEqual(result['resumed_from'],first['retry_turn'])
        self.assertNotIn('tools',self.payloads()[-1])
        self.assertEqual(self.payloads()[1]['messages'],self.payloads()[2]['messages'])
        with self.assertRaises(ValueError):
            self.ask('重试')
        self.ask('继续分析')
        messages = self.payloads()[-1]['messages']
        self.assertEqual([m['content'] for m in messages[1:3]],['处理项目需求','完成'])
        self.assertNotIn('HTTP 400',str(messages))
        self.assertEqual(len(self.events('model_resume')),1)

    def test_no_write_replay_even_when_the_model_repeats_its_request(self):
        security.manage(self.project,'P0','security_policy',dict(mode='auto'))
        self.http.side_effect = [message(SAVE),http(400),message(SAVE)]
        with patch.object(stage_tools,'execute',wraps=stage_tools.execute) as execute:
            self.assertIn('retry_turn',self.ask())
            result = self.ask('重试')
            execute.assert_called_once()
        self.assertEqual(result['reason'],'duplicate_call')
        self.assertEqual(len(result['steps']),1)
        self.assertTrue((self.project/'spec.md').exists())

    def test_rejects_stale_turn_profile_epoch_and_memory(self):
        self.http.side_effect = [message(READ),http(400)]
        failed = self.ask()
        with self.assertRaises(ValueError):
            self.ask('重试',retry_turn=failed['retry_turn']+1)
        self.profile.update(model='new')
        with self.assertRaises(ValueError):
            self.ask('重试')
        self.profile.update(model='fixture')
        dashboard('memory','demo','P0',json.dumps(dict(text='changed',version=0)))
        with self.assertRaises(ValueError):
            self.ask('重试')
        security.manage(self.project,'P0','security_stop',{})
        security.manage(self.project,'P0','security_resume',{})
        with self.assertRaises(ValueError):
            self.ask('重试')
        self.assertEqual(self.http.call_count,2)

    def test_changed_input_or_new_turn_must_not_restart_old_task(self):
        file = self.project/'placement.json'
        file.write_bytes(b'{}')
        self.http.side_effect = [message(text_call('read_input',dict(file=file.name))),http(400),message('done')]
        self.assertIn('retry_turn',self.ask(stage='P6'))
        file.write_bytes(b'{"changed":true}')
        with self.assertRaises(ValueError):
            self.ask('重试','P6')
        self.ask('新问题','P6')
        with self.assertRaises(ValueError):
            self.ask('重试','P6')
        self.assertEqual(self.http.call_count,3)

    def test_expiration_and_project_local_receipts_cannot_authorize_resume(self):
        self.http.side_effect = [message(READ),http(400)]
        self.assertIn('retry_turn',self.ask())
        with security.database() as db:
            db.execute('UPDATE inference_frames SET expires=0')
        self.assertNotIn('retry_turn',dashboard('thread','demo','P0'))
        with self.assertRaises(ValueError):
            self.ask('重试')
        self.assertEqual(self.http.call_count,2)

    def test_six_turn_flight_controller_replay(self):
        self.profile.update(protocol='responses',stream=True)
        q = '我想要一块高速六层板的四轴无人机飞控，请对比两个方案'
        plan = text_call('workflow_plan',dict(text=q))
        decision = json.dumps(dict(name='engineering_decide',arguments=json.dumps(dict(mode='knowledge',design={'text':q}))))
        self.http.side_effect = [stream(plan),broken(),http(400),stream('供电待定'),stream('还需确认尺寸'),
                                 stream('说明 '+plan),stream(decision),stream(BAD),stream('建议先给出输入条件')]
        ask = lambda text:self.ask(text,'project')
        self.assertIn('retry_turn',ask(q))
        self.assertIn('供电待定',ask('重试')['answer'])
        ask('。。。')
        result = ask('你帮我选一下')
        self.assertEqual([s['tool'] for s in result['steps']],['engineering_decide'])
        self.assertEqual(len(self.events('protocol_recovery')),2)
        for text in ('为什么工具请求格式无效','为什么工具请求格式无效和模型请求中断发生得很频繁'):
            local = ask(text)
            self.assertEqual(local['model'],'本地诊断')
            self.assertNotIn('steps',local)
        self.assertIn('HTTP 400',local['answer'])
        self.assertEqual(self.http.call_count,9)
        self.assertEqual(sum(e['name']=='workflow_plan' for e in self.events('tool')),1)
        self.assertIn('tool_error',str(self.payloads()[6]))
        self.assertNotIn('private partial',str(self.payloads()))

    def test_auto_learns_validated_native_read_and_keeps_explicit_text(self):
        self.profile.update(tool_mode='auto')
        self.http.side_effect = [message(BAD),message('先看一下',('a','shared_status',{})),message('完成'),
                                 message('下一轮'),message('兼容模式')]
        self.ask()
        self.assertTrue(health.prefers_native(self.profile))
        self.ask()
        self.assertIn('tools',self.payloads()[-1])
        self.profile.update(tool_mode='text')
        self.ask()
        self.assertNotIn('tools',self.payloads()[-1])

    def test_identical_plan_in_adjacent_turns_checks_revision_and_input(self):
        q = '我想要一块六层开发板'
        plan = text_call('workflow_plan',dict(text=q))
        other = text_call('workflow_plan',dict(text=q+'和扩展板'))
        self.http.side_effect = [message(plan),message(plan),message('继续讨论'),
                                 message(plan),message('已变化'),message(other),message('新需求')]
        first = self.ask(q,'project')
        second = self.ask('继续','project')
        self.assertEqual(second['steps'][0]['reused_from_turn'],1)
        self.assertNotIn('matches_question',second['steps'][0])
        self.assertEqual(first['steps'][0]['result'],second['steps'][0]['result'])
        with patch('reda.planning.plan_revision',return_value='updated'):
            for text in ('继续','换个方案'):
                self.assertNotIn('reused',self.ask(text,'project')['steps'][0])

    def test_reused_plan_keeps_questions_only_when_bound_to_current_input(self):
        q = '我想要一块六层开发板'
        plan = text_call('workflow_plan',dict(text=q))
        self.http.side_effect = [message(plan),message(plan),http(400),message(plan),http(400)]
        self.ask(q,'project')
        same = self.ask(q,'project')
        self.assertTrue(same['steps'][0]['reused'])
        self.assertIn('供电',same['answer'].split('\n\n执行回执')[0])
        unrelated = self.ask('请分析另一个需求','project')
        self.assertNotIn('供电',unrelated['answer'].split('\n\n执行回执')[0])

    def test_incomplete_native_args_are_never_replayed(self):
        self.profile.update(tool_mode='native')
        def invalid():
            data = message('',('rejected','shared_status',{}))
            return data.getvalue().replace(b'"arguments": "{}"',b'"arguments": "{private"')
        first = io.BytesIO(invalid())
        first.headers = {}
        self.http.side_effect = [first,message('请重新确认目标')]
        reply = self.ask()
        self.assertEqual(reply['protocol_recovery']['reason'],'native_arguments')
        self.assertFalse(self.events('tool'))
        self.assertNotIn('private',str([reply,self.payloads()[-1]]))

    def test_aliases_and_explicit_no_tools_cannot_silently_write(self):
        for value in (dict(name='publish_record',arguments={}),dict(tool='draft_edit',args='{}'),
                      dict(tool='shared_status',args='{"x":1,"x":2}')):
            with self.assertRaises(ValueError):
                stage_tools.request_from(json.dumps(value))
        self.profile.update(tool_mode='native')
        self.http.side_effect = [message('答复')]
        self.ask('请不要调用工具，只解释含义')
        self.assertNotIn('tools',self.payloads()[0])

    def test_window_keeps_whole_latest_pair_and_current_request(self):
        def batch(identifier,size):
            return [dict(role='assistant',tool_calls=[dict(id=identifier)]),
                    dict(role='tool',tool_call_id=identifier,content='x'*size)]
        payload = dict(messages=[dict(role='system',content='rules'),dict(role='user',content='operation_index'),
                                 *batch('old',4500),*batch('latest',28)])
        self.assertEqual(adapters.fit(payload,500,0,indexed=True),0)
        self.assertEqual(payload['messages'][2:],batch('latest',28))
        with self.assertRaises(request_errors.RequestFailure):
            adapters.fit(payload,10,0,indexed=True)

    def test_sample_runner_is_fixed_bounded_and_sanitized(self):
        self.http.side_effect = [message('{"tool":"reda_probe","args":{}}'),
                                 message('OK',('probe','reda_probe',{})),http(429)]
        with patch.object(model_samples.profiles,'settings',return_value=self.config):
            rows = list(model_samples.run('main',6))
            with self.assertRaises(ValueError):
                list(model_samples.run('main',7))
        self.assertEqual([r['ok'] for r in rows],[True,True,False])
        self.assertEqual(self.http.call_count,3)
        self.assertNotIn('private',str(rows))
        self.assertNotIn(self.project.name,str(self.payloads()))
        self.assertNotIn('tools',self.payloads()[0])
        self.assertEqual(len(self.payloads()[1]['tools']),1)
