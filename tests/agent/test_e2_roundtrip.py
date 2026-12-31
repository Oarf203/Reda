"""Exercise real HTTP serialization and the engine loop using only loopback fixtures."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import tempfile
import threading
import unittest
from unittest.mock import patch

from reda.engine.dashboard import dashboard
from reda.model import providers


class Gateway(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.server.received.append((self.path,json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
        if not self.server.replies:
            self.send_error(400)
            return
        status, body, headers = self.server.replies.pop(0)
        if isinstance(body,list):
            content = b''.join(b'data: '+(b'[DONE]' if frame is None else json.dumps(frame).encode())+b'\n\n' for frame in body)
            mime = 'text/event-stream'
        else:
            content = json.dumps(body).encode()
            mime = 'application/json'
        self.send_response(status)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(content)))
        for k,v in headers.items():
            self.send_header(k,v)
        self.end_headers()
        self.wfile.write(content)


class RoundtripTests(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, REDA_PROJECTS=root,REDA_CONFIG_HOME=root,
                                     REDA_FIXTURE_KEY='local-fixture',REDA_STREAM_SCOPE='',NO_PROXY='127.0.0.1'))
        self.server = HTTPServer(('127.0.0.1',0), Gateway)
        self.server.received, self.server.replies = [], []
        thread = threading.Thread(target=self.server.serve_forever,args=(0.02,),daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join,2)
        self.addCleanup(self.server.shutdown)
        self.base = f'http://127.0.0.1:{self.server.server_port}/v1'
        dashboard('create','sample')

    def configure(self, protocol, name='main', **options):
        profile = dict(base_url=self.base,model=name,key_env='REDA_FIXTURE_KEY',protocol=protocol,tool_mode='native')
        providers.activate(name,{**profile,**options},set_active=name=='main')

    def ask(self):
        return dashboard('ask','sample','P6',json.dumps(dict(question='look up U2')))

    def respond(self,*bodies):
        self.server.replies.extend((200,body,{}) for body in bodies)

    def test_messages_batch_correlates_errors_and_archives_steps(self):
        self.configure('messages',batch_reads=True,max_tools=2)
        self.respond(dict(stop_reason='tool_use',content=[
            dict(type='tool_use',id='a',name='board_query',input=dict(board_file='missing')),
            dict(type='tool_use',id='b',name='board_query',input=dict(query='U2'))]),
            dict(stop_reason='end_turn',content=[dict(type='text',text='done')]))
        self.ask()
        (_,initial),(_,follow)=self.server.received
        self.assertFalse(initial['tool_choice']['disable_parallel_tool_use'])
        self.assertNotIn('tools',follow)
        actions,results=follow['messages'][-2:]
        self.assertEqual([c['id'] for c in actions['content']],['a','b'])
        self.assertEqual([c['tool_use_id'] for c in results['content']],['a','b'])
        self.assertTrue(results['content'][0]['is_error'])
        self.assertNotIn('is_error',results['content'][1])
        self.assertEqual(json.loads(results['content'][1]['content']),dict(boards=[]))
        turn,=dashboard('thread','sample','P6')['turns']
        self.assertEqual(turn['answer'],'done')
        self.assertEqual([s['status'] for s in turn['steps']],['error','no_match'])
        dashboard('handoff','sample','P6',json.dumps(dict(number=1,last=turn['id'],next='review')))
        archived=dashboard('archive','sample','P6','{"number":1}')['turns'][0]
        self.assertEqual(archived['steps'],turn['steps'])

    def test_responses_batch_pairs_each_call_id(self):
        self.configure('responses',batch_reads=True)
        self.respond(dict(status='completed',output=[dict(type='function_call',id='fc'+i,call_id=i,
                     name='board_query',arguments=json.dumps(dict(query=i))) for i in ('A','B')]),
                     dict(status='completed',output=[dict(type='message',content=[dict(type='output_text',text='done')])]))
        self.ask()
        (_,initial),(_,follow)=self.server.received
        self.assertTrue(initial['parallel_tool_calls'])
        items=follow['input'][-4:]
        self.assertEqual([i['type'] for i in items],['function_call']*2+['function_call_output']*2)
        self.assertEqual([i['call_id'] for i in items],['A','B','A','B'])
        self.assertNotIn('receipts',follow['input'][1]['content'])

    def test_chat_batch_interleaved_stream(self):
        self.configure('chat',batch_reads=True)
        parts=[dict(index=i,id=str(i),type='function',function=dict(name='board_query',arguments='{"query":"')) for i in (1,0)]
        suffix=[dict(index=i,function=dict(arguments=f'U{i}"}}')) for i in (0,1)]
        self.respond([dict(choices=[dict(delta=dict(tool_calls=p))]) for p in (parts,suffix)]+[None],
                     dict(choices=[dict(message=dict(content='done'))]))
        answer=self.ask()
        self.assertEqual([s['query'] for s in answer['steps']],['U0','U1'])
        (_,initial),(_,follow)=self.server.received
        self.assertTrue(initial['parallel_tool_calls'])
        actions,first,second=follow['messages'][-3:]
        self.assertEqual([c['id'] for c in actions['tool_calls']],['0','1'])
        self.assertEqual([first['tool_call_id'],second['tool_call_id']],['0','1'])
        self.assertNotIn('_error',first)

    def test_invalid_single_read_can_be_corrected_without_executing_bad_args(self):
        from reda.model import stage_tools
        self.configure('messages',max_tools=2)
        def call(identifier,query):
            return dict(stop_reason='tool_use',content=[dict(type='tool_use',id=identifier,name='board_query',input=dict(query=query))])
        self.respond(call('bad',3),call('fixed','U2.3'),dict(stop_reason='end_turn',content=[dict(type='text',text='done')]))
        with patch.object(stage_tools,'execute',wraps=stage_tools.execute) as execute:
            result=self.ask()
        execute.assert_called_once()
        self.assertEqual(execute.call_args.args[3],{'query':'U2.3'})
        self.assertEqual(result['steps'][0]['code'],'invalid_arguments')
        failed=self.server.received[1][1]['messages'][-1]['content'][0]
        self.assertEqual(failed['tool_use_id'],'bad')
        self.assertTrue(failed['is_error'])
        self.assertIn('query',json.loads(failed['content'])['error'])
        self.assertNotIn('tools',self.server.received[2][1])

    def test_invalid_batch_executes_nothing(self):
        self.configure('messages',batch_reads=True)
        read=dict(type='tool_use',id='a',name='board_query',input=dict(query='U2'))
        other=dict(read,id='b',input=dict(query='C1'))
        write=dict(other,name='move_candidate',input=dict(manifest='demo',ref='C1',x=0,y=0))
        for bad in (write,dict(other,id='a'),dict(other,name='delegate'),dict(other,input=dict(query=1))):
            self.respond(dict(stop_reason='tool_use',content=[read,bad]))
            with self.assertRaises(ValueError): self.ask()
        self.configure('messages',batch_reads=False)
        too_many = dict(stop_reason='tool_use',content=[read,other])
        self.respond(too_many,too_many)
        failed = self.ask()
        self.assertEqual(failed['reason'],'protocol_mismatch')
        self.assertNotIn('steps',failed)
        self.assertFalse(self.server.replies)
        self.configure('messages',batch_reads=True,max_tools=1)
        before = len(self.server.received)
        self.respond(too_many)
        stopped = self.ask()
        self.assertEqual(stopped['reason'],'budget_limit')
        self.assertNotIn('steps',stopped)
        self.assertEqual(len(self.server.received),before+1)
        self.assertFalse(any(e['kind']=='tool' for e in dashboard('timeline','sample')['events']))

    def test_responses_round_trip(self):
        self.configure('responses',base_url=self.base+'/responses/')
        self.respond(dict(status='completed',output=[dict(type='function_call',id='fc_1',call_id='call_1',
                     name='board_query',arguments='{"query":"U2"}')]),
                     dict(status='completed',output=[dict(type='message',content=[dict(type='output_text',text='done')])]))
        self.assertTrue(self.ask()['answer'].startswith('done'))
        (path,initial),(_,follow) = self.server.received
        self.assertEqual(path,'/v1/responses')
        self.assertFalse(initial['parallel_tool_calls'])
        self.assertTrue(any(t['name']=='board_query' and 'parameters' in t for t in initial['tools']))
        call, result = follow['input'][-2:]
        self.assertEqual((call['call_id'],result['call_id']),('call_1','call_1'))
        self.assertEqual(result['type'],'function_call_output')
        self.assertEqual(json.loads(result['output']),{'boards':[]})

    def test_messages_stream_and_followup(self):
        self.configure('messages')
        self.respond([dict(type='message_start',message={'usage':{'input_tokens':12}}),
                      dict(type='content_block_start',index=0,content_block=dict(type='tool_use',id='T',name='board_query',input={})),
                      dict(type='content_block_delta',index=0,delta=dict(type='input_json_delta',partial_json='{"query":"U2"}')),
                      dict(type='content_block_stop',index=0),dict(type='message_delta',delta=dict(stop_reason='tool_use'),usage=dict(output_tokens=4)),
                      dict(type='message_stop')],dict(stop_reason='end_turn',content=[dict(type='text',text='done')]))
        with patch.dict(os.environ,REDA_STREAM_SCOPE='P6'):
            self.assertTrue(self.ask()['answer'].startswith('done'))
        (path,initial),(_,follow) = self.server.received
        self.assertEqual(path,'/v1/messages')
        self.assertTrue(initial['stream'])
        self.assertTrue(initial['tool_choice']['disable_parallel_tool_use'])
        self.assertTrue(any(t['name']=='board_query' and 'input_schema' in t for t in initial['tools']))
        assistant,user = follow['messages'][-2:]
        self.assertEqual(assistant['content'][-1]['input'],dict(query='U2'))
        self.assertEqual(user['content'][0]['tool_use_id'],'T')
        self.assertEqual(json.loads(user['content'][0]['content']),{'boards':[]})
        self.assertEqual(dashboard('timeline','sample')['totals'][0]['prompt'],12)

    def test_cross_protocol_after_tool_keeps_one_receipt(self):
        self.configure('messages','backup')
        self.configure('responses',fallback='backup')
        self.respond(dict(status='completed',output=[dict(type='function_call',call_id='call_test',
                     name='board_query',arguments='{}')]))
        self.server.replies.append((503,{},{}))
        self.respond(dict(stop_reason='end_turn',content=[dict(type='text',text='done')]))
        answer = self.ask()
        self.assertEqual(answer['provider'],'backup')
        self.assertEqual([r[0] for r in self.server.received],['/v1/responses','/v1/responses','/v1/messages'])
        self.assertEqual(self.server.received[-1][1]['messages'][-1]['content'][0]['tool_use_id'],'call_test')
        events = dashboard('timeline','sample')['events']
        self.assertEqual([e['kind'] for e in events],['model','tool','model'])
        self.assertIn('503',events[0]['detail']['fallback_reason'])

    def test_retry_after_skips_primary_then_fixed_probe_recovers(self):
        self.configure('chat','backup')
        self.configure('messages',fallback='backup')
        self.server.replies.append((429,{}, {'Retry-After':'60'}))
        done = dict(choices=[dict(message=dict(content='ok'))])
        self.respond(done,done)
        self.assertEqual(self.ask()['provider'],'backup')
        self.assertGreater(dashboard('model_health')['main']['retry_in'],0)
        self.assertEqual(self.ask()['provider'],'backup')
        self.assertEqual(len(self.server.received),3)
        self.respond(dict(stop_reason='tool_use',content=[dict(type='tool_use',id='probe1',name='reda_probe',input={})]))
        probe = dashboard('model_probe','sample','project','main')
        self.assertTrue(probe['native'])
        self.assertFalse(probe['streamed'])
        self.assertEqual(dashboard('model_health')['main']['retry_in'],0)
        payload = self.server.received[-1][1]
        self.assertNotIn('look up U2',str(payload))
        self.assertEqual([t['name'] for t in payload['tools']],['reda_probe'])

    def test_no_retry_or_execution_on_invalid_tool(self):
        self.configure('chat','backup')
        self.configure('messages',fallback='backup')
        self.respond(dict(stop_reason='tool_use',content=[dict(type='tool_use',id='X',name='delegate',input={})]))
        with self.assertRaisesRegex(ValueError,'未授权'):
            self.ask()
        self.assertEqual(len(self.server.received),1)
        self.assertEqual([e['kind'] for e in dashboard('timeline','sample')['events']],['request_error'])

    def test_incomplete_stream_no_failover(self):
        self.configure('messages','backup')
        self.configure('responses',fallback='backup')
        self.respond([dict(type='response.output_text.delta',delta='partial')])
        with self.assertRaisesRegex(ValueError,'中断'):
            self.ask()
        self.assertEqual(len(self.server.received),1)
        self.assertEqual(dashboard('model_health')['main']['failures'],0)
