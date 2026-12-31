import io
import json
import os
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from reda.model.streaming import decode_events


def stream(*frames):
    return io.BytesIO(b':ping\n\n' + b''.join(
        b'event: '+frame['type'].encode()+b'\r\ndata: '+json.dumps(frame).encode()+b'\r\n\r\n'
        for frame in frames))


class EventTests(unittest.TestCase):
    def test_responses_split_call(self):
        item = dict(type='function_call',id='fc1',call_id='C',name='board_query',arguments='')
        data = stream(dict(type='response.output_item.added',output_index=1,item=item),
                      dict(type='response.function_call_arguments.delta',output_index=1,delta='{"query":'),
                      dict(type='response.function_call_arguments.delta',output_index=1,delta='"R1"}'),
                      dict(type='response.completed',response=dict(status='completed',usage=dict(input_tokens=5))))
        result = decode_events(data,'responses','P6')
        self.assertEqual(result['output'], [dict(item,arguments='{"query":"R1"}')])
        self.assertEqual(result['usage']['input_tokens'],5)

    def test_responses_terminal_is_not_duplicated(self):
        final = dict(status='completed',output=[dict(type='message',content=[dict(type='output_text',text='ok')])])
        data = stream(dict(type='response.output_text.delta',delta='ok'),
                      dict(type='response.completed',response=final))
        with patch.dict(os.environ,REDA_STREAM_SCOPE='P1'),redirect_stdout(io.StringIO()) as out:
            self.assertEqual(decode_events(data,'responses','P1'),final)
            self.assertEqual(json.loads(out.getvalue()),dict(delta='ok'))

    def test_messages_text_and_tool(self):
        start = dict(type='message_start', message=dict(role='assistant', usage=dict(input_tokens=7,output_tokens=1)))
        frames = [start,dict(type='content_block_start',index=0,content_block=dict(type='text',text='')),
                  dict(type='content_block_delta',index=0,delta=dict(type='text_delta',text='查一下')),
                  dict(type='content_block_stop',index=0),
                  dict(type='content_block_start',index=1,content_block=dict(type='tool_use',id='T',name='board_query',input={})),
                  dict(type='content_block_delta',index=1,delta=dict(type='input_json_delta',partial_json='{"query":')),
                  dict(type='content_block_delta',index=1,delta=dict(type='input_json_delta',partial_json='"U1"}')),
                  dict(type='content_block_stop',index=1),
                  dict(type='message_delta',delta=dict(stop_reason='tool_use'),usage=dict(output_tokens=8)),
                  dict(type='message_stop')]
        with patch.dict(os.environ,REDA_STREAM_SCOPE='P2'),redirect_stdout(io.StringIO()) as out:
            result = decode_events(stream(*frames),'messages','P1')
            self.assertEqual(out.getvalue(),'')
        self.assertEqual(result['content'][0]['text'],'查一下')
        self.assertEqual(result['content'][1],dict(type='tool_use',name='board_query',input=dict(query='U1'),id='T'))
        self.assertEqual(result['usage'],dict(input_tokens=7,output_tokens=8))
        with self.assertRaises(ValueError):
            decode_events(stream(*frames[:-1]),'messages','P1')

    def test_rejects_error_incomplete_and_bad_arguments(self):
        start = dict(type='message_start',message={})
        for protocol, frames in [
                ('responses',[dict(type='response.output_text.delta',delta='partial')]),
                ('responses',[dict(type='response.incomplete')]),
                ('responses',[dict(type='response.failed')]),
                ('responses',[dict(type='response.completed',response=dict(output=[dict(type='function_call',arguments='{')]))]),
                ('messages',[start,dict(type='error',error=dict(type='overloaded_error'))]),
                ('messages',[start,dict(type='message_delta',delta=dict(stop_reason='max_tokens')),dict(type='message_stop')]),
                ('messages',[start,dict(type='message_delta',delta=dict(stop_reason='tool_use')),dict(type='message_stop')]),
                ('messages',[start,dict(type='content_block_start',index=0,content_block=dict(type='tool_use',input={})),
                             dict(type='message_delta',delta=dict(stop_reason='tool_use')),dict(type='message_stop')])]:
            with self.subTest(frames=frames), self.assertRaises(ValueError):
                decode_events(stream(*frames),protocol,None)

    def test_guard_and_size(self):
        with patch('reda.core.security.checkpoint',side_effect=ValueError('stopped')), self.assertRaisesRegex(ValueError,'stopped'):
            decode_events(stream(dict(type='message_start',message={})),'messages',None)
        with self.assertRaisesRegex(ValueError,'超过限制'):
            decode_events(io.BytesIO(b':'*8_000_001),'responses',None)
