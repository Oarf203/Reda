"""Offline regression: first-turn questions, rejected arguments and safe fallback."""
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from reda.engine import operations
from reda.engine.dashboard import dashboard
from reda.model import health, providers, turn_guidance


Q = '我想要一块六层开发板'
BAD = '<｜DSML｜invoke name="publish_record">private-response'
WISH = dict(mode='wish',text=Q)
INVALID = dict(mode='wish',text=Q,private_unknown='private-value')


def encode(obj):
    return json.dumps(obj,ensure_ascii=False)


def text_call(name,args):
    return encode(dict(tool=name,args=args))


def stream(text):
    response = dict(status='completed',output=[dict(type='message',content=[dict(type='output_text',text=text)])],
                    usage=dict(input_tokens=10,output_tokens=5,total_tokens=15))
    frames = [dict(type='response.output_text.delta',delta=text),dict(type='response.completed',response=response)]
    body = io.BytesIO(b''.join(b'event: '+row['type'].encode()+b'\r\ndata: '+encode(row).encode()+b'\r\n\r\n'
                               for row in frames))
    body.headers = {'Content-Type':'text/event-stream'}
    return body


def native(identifier,args):
    call = dict(id=identifier,type='function',function=dict(name='engineering_decide',arguments=encode(args)))
    payload = dict(choices=[dict(message=dict(content='',tool_calls=[call]))],usage=dict(prompt_tokens=10,completion_tokens=5))
    body = io.BytesIO(encode(payload).encode())
    body.headers = {}
    return body


class TurnGuidance(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ,REDA_CONFIG_HOME=str(root/'config'),
            REDA_PROJECTS=str(root/'projects'),REDA_REFERENCE_ROOTS='',REDA_FIXTURE='fixture-example',
            REDA_STREAM_SCOPE='not-emitted',REDA_TOOL_PROGRESS=''))
        self.enterContext(patch('socket.socket.connect',side_effect=AssertionError('offline')))
        self.profile = dict(base_url='http://localhost/v1',key_env='REDA_FIXTURE',model='fixture',
                            protocol='responses',stream=True,tool_mode='text',max_tools=12,data_scope='full')
        config = dict(active='trial',profiles={'trial':self.profile})
        self.enterContext(patch.object(providers,'settings',return_value=config))
        self.http = self.enterContext(patch.object(providers.request,'build_opener')).return_value.open
        dashboard('create','demo')

    def ask(self,question=Q):
        return dashboard('ask','demo','project',encode(dict(question=question)))

    def events(self,kind):
        return [e['detail'] for e in dashboard('timeline','demo')['events'] if e['kind']==kind]

    def sent(self):
        return [json.loads(c.args[0].data) for c in self.http.call_args_list]

    def test_one_streamed_plan_finishes_before_invalid_decision(self):
        self.http.side_effect = [stream(text_call('workflow_plan',dict(text=Q))),
                                 stream(text_call('engineering_decide',INVALID)),stream(BAD)]
        result = self.ask()
        self.http.assert_called_once()
        self.assertNotIn('reason',result)
        self.assertEqual(result['usage']['run_tokens'],15)
        self.assertEqual([s['tool'] for s in result['steps']],['workflow_plan'])
        answer = result['answer'].split('执行回执')[0]
        for known in ('六层','功能','电压','尺寸'):
            self.assertIn(known,answer)
        self.assertNotIn('token',answer)
        self.assertEqual(self.events('turn_control')[0]['reason'],'clarification_ready')
        self.assertNotIn('tools',self.sent()[0])

    def test_no_early_exit_for_other_or_existing_requests(self):
        for question,source in [(Q,'做一块电路板'),(Q,Q),(Q+'，请保存草稿',Q+'，请保存草稿')]:
            self.http.side_effect = [stream(text_call('workflow_plan',dict(text=source))),stream('仍需讨论')]
            self.assertTrue(self.ask(question)['answer'].startswith('仍需讨论'))
        self.assertEqual(self.http.call_count,6)

    def test_narrow_clarification_uses_local_labels_only(self):
        step = dict(tool='workflow_plan',status='completed',matches_question=True,
                    result=dict(next_questions=[dict(field='function',question=BAD)]))
        self.assertNotIn(BAD,turn_guidance.clarification(Q,{},[step]))
        for text in ('不要反问，直接做开发板','继续做板子','做一个六层开发板并查器件',Q+'，保存','派给原理图工序'):
            self.assertIsNone(turn_guidance.clarification(text,{},[step]))
        for ctx in (dict(drawing='current'),dict(shared=dict(record_count=1)),dict(progress={'P1':'done'})):
            self.assertIsNone(turn_guidance.clarification(Q,ctx,[step]))

    def test_invalid_then_wish_corrected_once(self):
        self.http.side_effect = [stream(text_call('engineering_decide',args)) for args in (INVALID,WISH)]
        result = self.ask()
        self.assertEqual(self.http.call_count,2)
        self.assertNotIn('reason',result)
        self.assertIn('六层',result['answer'])
        self.assertEqual([s['status'] for s in result['steps']],['error','DRAFT'])
        correction = self.sent()[1]['input'][0]['content']
        self.assertIn('只允许一次更正',correction)
        self.assertIn('{"mode":"wish","text":',correction)
        self.assertNotIn('private',str(self.sent()[1]))
        diag, = self.events('tool_diagnostic')
        self.assertEqual(diag['extra'],1)
        self.assertEqual(diag['types'],dict(text='string',mode='string'))
        self.assertNotIn('private',str(diag))

    def test_repeated_invalid_never_replays_or_loops(self):
        self.http.side_effect = [stream(text_call('engineering_decide',args))
                                 for args in (INVALID,dict(text=Q))]
        result = self.ask()
        self.assertEqual(result['reason'],'invalid_arguments')
        self.assertEqual(self.http.call_count,2)
        self.assertNotIn('private',str(result))
        self.assertEqual([s['code'] for s in result['steps']],['invalid_arguments']*2)

    def test_failed_protocol_keeps_previous_questions_not_bad_prose(self):
        q = Q+'，还想了解走线'
        self.http.side_effect = [stream(text_call('workflow_plan',dict(text=q))),
                                 stream(text_call('engineering_decide',INVALID)),stream(BAD),stream(BAD)]
        result = self.ask(q)
        self.assertEqual(result['reason'],'protocol_mismatch')
        self.assertEqual(result['status'],'unverified')
        self.assertEqual(len(result['steps']),2)
        answer = result['answer'].split('执行回执')[0]
        self.assertIn('待确认',answer)
        self.assertIn('供电',answer)
        self.assertIn('未执行',answer)
        self.assertNotIn('private',str(result))
        diags = self.events('tool_diagnostic')
        self.assertEqual([d['shape'] for d in diags],['dsml','dsml','structured'])
        self.assertNotIn('private',str(diags))
        self.assertEqual(len(self.events('protocol_recovery')),1)

    def test_auto_native_keeps_pairing_not_invalid_arguments(self):
        self.profile.update(protocol='chat',stream=False,tool_mode='auto')
        health.record_probe(self.profile,True)
        self.http.side_effect = [native('bad',INVALID),native('good',WISH)]
        result = self.ask()
        self.assertNotIn('reason',result)
        self.assertIn('功能',result['answer'])
        first,second = self.sent()
        self.assertIn('tools',first)
        self.assertEqual(second['messages'][-1]['tool_call_id'],'bad')
        self.assertEqual(second['messages'][-2]['tool_calls'][0]['function']['arguments'],'{}')
        self.assertNotIn('private',str(second))
        self.assertEqual(self.events('tool_diagnostic')[0]['mode'],'native')

    def test_approval_freezes_both_auto_choices(self):
        self.profile.update(tool_mode='auto',base_url='https://example.invalid/v1')
        for use_native in (False,True):
            if use_native:
                self.profile.update(protocol='chat',stream=False)
            with patch.object(health,'prefers_native',return_value=use_native) as preference:
                pending = self.ask()
                self.assertTrue(pending['resumable'])
                preference.assert_called_once()
                preference.return_value = not use_native
                row, = [a for a in dashboard('security_view','demo','project')['approvals'] if a.get('resumable')]
                dashboard('security_decide','demo','project',encode(dict(id=row['id'],choice='once')))
                if use_native:
                    self.http.side_effect = [native('good',WISH)]
                else:
                    self.http.side_effect = [stream(text_call('workflow_plan',dict(text=Q)))]
                dashboard('continue_run','demo','project',row['id'])
                preference.assert_called_once()
                self.assertEqual('tools' in self.sent()[-1],use_native)

    def test_diagnostic_timeline_never_echoes_unknown_fields_or_values(self):
        data = dict(reason='private',shape='private',mode='text',tool='lookup_record',extra=2,
                    missing=['private','key'],types=dict(key='private',version='integer',private='string'),
                    value='private',step=True)
        safe = operations._audit_detail('tool_diagnostic',data)
        self.assertEqual(safe,dict(mode='text',tool='lookup_record',extra=2,missing=['key'],types=dict(version='integer')))
        self.assertNotIn('private',str(operations._audit_detail('tool_diagnostic',dict(data,tool='private'))))
