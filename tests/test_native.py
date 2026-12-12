import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from reda.engine.dashboard import dashboard
from reda.model import native, orchestrator, streaming


class NativeTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, REDA_CONFIG_HOME=tmp, REDA_PROJECTS=tmp, REDA_TEST='mock'))
        self.project = Path(tmp)/'demo'
        dashboard('create','demo')

    def test_four_calls_and_wire(self):
        dashboard('configure','test','',json.dumps(dict(base_url='http://localhost:12345/v1',
                  model='demo',key_env='REDA_TEST',tool_mode='native')))
        requests=[]
        def respond(req,timeout):
            data=json.loads(req.data)
            i=len(requests)
            requests.append(data)
            if i:
                self.assertEqual(data['messages'][-1]['role'],'tool')
                self.assertEqual(data['messages'][-1]['tool_call_id'],str(i))
                self.assertIn('matches',json.loads(data['messages'][-1]['content']))
            message={'content':'done'}
            if i<4:
                fn=dict(name='memory_search',arguments=json.dumps(dict(kind='turns',query=str(i))))
                message=dict(content=None,tool_calls=[dict(type='function',id=str(i+1),function=fn)])
            stream=io.BytesIO(json.dumps(dict(choices=[dict(message=message)])).encode())
            stream.headers={}
            return stream
        with patch('reda.model.providers.request.build_opener') as opener:
            opener.return_value.open.side_effect=respond
            result=dashboard('ask','demo','project',json.dumps(dict(question='inspect')))
        self.assertTrue(result['answer'].startswith('done'))
        self.assertEqual(len(requests),5)

    def test_split_stream_and_permissions(self):
        frames=[dict(index=0,id='a',function=dict(name='read_',arguments='{"file":')),
                dict(index=0,function=dict(name='input',arguments='"x"}'))]
        raw=b''.join(b'data: '+json.dumps(dict(choices=[dict(delta=dict(tool_calls=[f]))])).encode()+b'\n' for f in frames)
        stream=io.BytesIO(raw+b'data: [DONE]\n')
        stream.headers={'Content-Type':'text/event-stream'}
        _,_,calls=streaming.decode(stream,'P0')
        self.assertEqual(native.parse(calls,native.definitions(['read_input'],{})),('read_input',{'file':'x'}))
        with self.assertRaises(ValueError): native.parse(calls,[])
        stream.seek(0);stream.truncate(len(raw))
        with self.assertRaises(ValueError): streaming.decode(stream,'P0')

    def test_cost_and_deadline_stop_before_action(self):
        def infer(ctx,guide):
            return dict(answer='{"tool":"shared_status","args":{}}',usage={'prompt':10,'completion':5})
        with patch('reda.model.stage_tools.execute') as execute:
            limits=dict(max_cost=0.00001,input_price=1,output_price=2)
            result=orchestrator.respond(self.project,'P0',{},infer,None,profile=limits)
            self.assertIn('费用预算',result['answer'])
            self.assertAlmostEqual(result['usage']['estimated_cost'],0.00002)
            with patch('reda.model.orchestrator.time.monotonic',side_effect=[0,301]):
                result=orchestrator.respond(self.project,'P0',{},infer,None)
            self.assertIn('时间上限',result['answer'])
            execute.assert_not_called()

    def test_long_native_receipt_is_json(self):
        def infer(ctx,guide):
            if ctx['_wire']:
                self.assertTrue(json.loads(ctx['_wire'][-1]['content'])['truncated'])
                return dict(answer='done')
            return dict(answer='',call=('shared_status',{}),assistant={'tool_calls':[{'id':'1'}]})
        with patch('reda.model.stage_tools.execute',return_value={'text':'x'*10000}):
            result=orchestrator.respond(self.project,'P0',{},infer,None,profile={'tool_mode':'native'})
            self.assertTrue(result['answer'].startswith('done'))

    def test_budget_and_repeat(self):
        def infer(ctx,guide):
            return dict(answer='{"tool":"shared_status","args":{}}',usage={'total':10})
        with patch('reda.model.stage_tools.execute',return_value={}) as execute:
            for limits,marker in [({'max_tokens_total':10},'Token'),({'max_tools':1},'额度'),({},'重复')]:
                result=orchestrator.respond(self.project,'P0',{},infer,None,profile=limits)
                self.assertIn(marker,result['answer'])
            self.assertEqual(execute.call_count,2)
