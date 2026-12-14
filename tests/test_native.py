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

    def test_catalog_matches_plugin_list_and_isolates_stages(self):
        from reda.model import library, tool_registry
        from reda.pipeline import stages
        union = set()
        for stage in ('project',*stages.IDS):
            def inspect(ctx,guide):
                names = ctx['_allowed']
                self.assertCountEqual(names,library.manage(self.project,stage)['tools'])
                self.assertEqual('move_candidate' in names,stage=='P6')
                self.assertEqual('check_drc' in names,stage=='P8')
                self.assertEqual('delegate' in names,stage=='project')
                self.assertNotIn('reda_probe',names)
                union.update(names)
                return dict(answer='ok')
            orchestrator.respond(self.project,stage,{},inspect,None,profile=dict(tool_mode='native'))
        self.assertEqual(union,set(tool_registry.TOOLS)-{'reda_probe'})

    def test_policy_preview_inherits_parent_without_consuming_approval(self):
        from reda.core import security
        security.manage(self.project,'project','security_policy',dict(mode='read'))
        def inspect(ctx,guide):
            self.assertNotIn('move_candidate',ctx['_allowed'])
            self.assertNotIn('check_review',ctx['_allowed'])
            self.assertIn('verify_placement',ctx['_allowed'])
            return dict(answer='ok')
        with security.session(self.project,'project'), security.session(self.project,'P6'):
            orchestrator.respond(self.project,'P6',{},inspect,None,profile=dict(tool_mode='native'))
        with security.session(self.project,'P6'):
            def request():
                security.authorize(self.project,'P6','project','publish_record',{'key':'x'})
            with self.assertRaisesRegex(ValueError,'待审批'): request()
            row, = security.manage(self.project,'P6','security_view',{})['approvals']
            security.manage(self.project,'P6','security_decide',dict(id=row['id'],choice='once'))
            orchestrator.respond(self.project,'P6',{},lambda *_:dict(answer='ok'),None)
            self.assertEqual(security.manage(self.project,'P6','security_view',{})['approvals'][0]['state'],'once')
            request()
            with self.assertRaisesRegex(ValueError,'待审批'): request()

    def test_text_scope_and_live_plugin_switch(self):
        from reda.model import library
        def infer(ctx,guide):
            self.assertNotIn('memory_search',guide)
            self.assertNotIn('memory_search',ctx['capabilities']['tools'])
            if 'receipts' in ctx:
                self.assertNotIn('board_query',guide)
                self.assertNotIn('board_query',ctx['capabilities']['tools'])
                return dict(answer='done')
            self.assertIn('board_query',guide)
            library.manage(self.project,'P6',dict(action='set',skills=[],disabled=['board_query']))
            return dict(answer='{"tool":"board_query","args":{}}')
        with patch('reda.model.stage_tools.execute') as execute:
            response=orchestrator.respond(self.project,'P6',{},infer,None,profile=dict(data_scope='stage'))
        execute.assert_not_called()
        self.assertIn('停用',response['steps'][0]['result']['error'])

    def test_contract_rejects_invalid_text_and_native_arguments(self):
        from reda.model import stage_tools
        for name,args in [('memory_search',dict(kind='turns',offset=-1)),
                          ('memory_search',dict(kind='records',id=1)),
                          ('memory_search',dict(kind='invalid')),
                          ('lookup_record',dict(key='x',version=True)),
                          ('lookup_record',dict(key='x',version=2**63)),
                          ('shared_status',dict(extra='x'))]:
            with self.subTest(name=name,args=args):
                fn=dict(name=name,arguments=json.dumps(args))
                with self.assertRaises(ValueError):
                    native.parse([dict(type='function',id='a',function=fn)],native.definitions([name],{}))
                replies=iter([dict(answer=json.dumps(dict(tool=name,args=args))),dict(answer='done')])
                with patch.object(stage_tools,'execute') as execute,patch('reda.model.recall.retrieve') as retrieve:
                    result=orchestrator.respond(self.project,'P6',{},lambda *_:next(replies),None)
                execute.assert_not_called()
                retrieve.assert_not_called()
                self.assertEqual(result['steps'][0]['status'],'error')
        for raw in ('{"tool":"board_query","args":{"query":"a","query":"b"}}',
                    '{"tool":"shared_status","args":{},"extra":1}'):
            with self.assertRaises(ValueError): stage_tools.request_from(raw)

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

    def test_parallel_reads_share_identity_and_preserve_order(self):
        import threading
        from reda.core import security
        from reda.model import stage_tools
        files = ['placement.json','reviews/P6.json']
        for file in files:
            path = self.project/file
            path.parent.mkdir(exist_ok=True)
            path.write_text(file)
        calls = [('read_input',dict(file=f)) for f in files]
        gate = threading.Barrier(2,timeout=5)
        finished = threading.Event()
        order = []
        original = stage_tools._execute
        def read(project,stage,name,args,snapshot):
            self.assertEqual(security.ACTIVE.get(),identity)
            gate.wait()
            if args['file']==files[0]:
                self.assertTrue(finished.wait(5))
            value = original(project,stage,name,args,snapshot)
            order.append(args['file'])
            finished.set()
            return value
        def infer(ctx,guide):
            if not ctx['_wire']:
                return dict(answer='',calls=calls,assistant=dict(tool_calls=[dict(id='a'),dict(id='b')]))
            results=ctx['_wire'][1:]
            self.assertEqual([r['tool_call_id'] for r in results],['a','b'])
            self.assertEqual([json.loads(r['content'])['excerpt'] for r in results],files)
            return dict(answer='done')
        with security.session(self.project,'project','run'),security.session(self.project,'P6'):
            identity = security.ACTIVE.get()
            expected = [stage_tools.execute(self.project,'P6',name,args) for name,args in calls]
            with patch.object(stage_tools,'_execute',side_effect=read):
                result=orchestrator.respond(self.project,'P6',{},infer,None,profile=dict(tool_mode='native',batch_reads=True))
        self.assertEqual(order,files[::-1])
        self.assertEqual([s['result'] for s in result['steps']],expected)
        self.assertTrue(all(s['parallel'] for s in result['steps']))

    def test_four_reads_use_two_pairs_and_one_spare_retry(self):
        import threading
        from reda.model import stage_tools
        files = ['placement.json','reviews/P6.json']
        for file in files:
            path = self.project/file
            path.parent.mkdir(exist_ok=True)
            path.write_text(file)
        calls = [('board_query',dict(query='U2')),('read_input',dict(file=files[0])),
                 ('board_query',dict(query='R1')),('read_input',dict(file=files[1]))]
        gate = threading.Barrier(2,timeout=5)
        lock = threading.Lock()
        active,peak = 0,0
        tried = set()
        original = stage_tools._execute
        def read(project,stage,name,args,snapshot):
            nonlocal active,peak
            key = args.get('query') or args['file']
            with lock:
                active += 1
                peak = max(peak,active)
                first = key not in tried
                tried.add(key)
            try:
                if first:
                    gate.wait()
                    if name=='board_query':
                        raise TimeoutError()
                return original(project,stage,name,args,snapshot)
            finally:
                with lock: active -= 1
        def infer(ctx,guide):
            if not ctx['_wire']:
                return dict(answer='',calls=calls,assistant=dict(tool_calls=[dict(id=k) for k in 'abcd']))
            self.assertEqual(ctx['_allowed'],[])
            self.assertEqual([r['tool_call_id'] for r in ctx['_wire'][1:]],list('abcd'))
            return dict(answer='done')
        with patch.object(stage_tools,'_execute',side_effect=read) as spy:
            result=orchestrator.respond(self.project,'P6',{},infer,None,
                                        profile=dict(tool_mode='native',batch_reads=True,max_tools=5))
        self.assertEqual((active,peak,spy.call_count),(0,2,5))
        self.assertEqual([s['attempts'] for s in result['steps']],[2,1,1,1])
        self.assertEqual(result['steps'][2]['code'],'transient_read')
        self.assertEqual(result['steps'][3]['file'],files[1])

    def test_approval_serializes_pair_and_stops_before_second_call(self):
        from reda.core import security
        security.manage(self.project,'P6','security_policy',dict(mode='custom',rules={'read':'ask','analysis':'allow'}))
        calls=[('read_input',dict(file='placement.json')),('board_query',{})]
        def infer(ctx,guide):
            return dict(answer='',calls=calls,assistant=dict(tool_calls=[dict(id='a'),dict(id='b')]))
        with security.session(self.project,'P6'),patch('reda.model.stage_tools._execute') as execute:
            result=orchestrator.respond(self.project,'P6',{},infer,None,profile=dict(tool_mode='native',batch_reads=True))
        execute.assert_not_called()
        self.assertEqual(result['reason'],'approval_required')
        self.assertEqual(len(result['steps']),1)
        self.assertNotIn('parallel',result['steps'][0])

    def test_batch_deadline_stops_between_calls(self):
        clock = [0]
        def execute(*args):
            clock[0] = 301
            return {}
        def infer(ctx,guide):
            return dict(answer='',calls=[('shared_status',{}),('read_input',dict(file='x'))],
                        assistant=dict(tool_calls=[dict(id='one'),dict(id='two')]))
        profile=dict(tool_mode='native',batch_reads=True)
        with patch('reda.model.orchestrator.time.monotonic',side_effect=lambda:clock[0]), \
             patch('reda.model.stage_tools.execute',side_effect=execute) as spy:
            result=orchestrator.respond(self.project,'P0',{},infer,None,profile=profile)
        self.assertEqual(spy.call_count,1)
        self.assertIn('时间上限',result['answer'])
        self.assertEqual(len(result['steps']),1)

    def test_duplicate_batch_signature_blocks_first_execution(self):
        def infer(ctx,guide):
            return dict(answer='',calls=[('shared_status',{})]*2,
                        assistant=dict(tool_calls=[dict(id='one'),dict(id='two')]))
        with patch('reda.model.stage_tools.execute') as execute:
            result=orchestrator.respond(self.project,'P0',{},infer,None,profile=dict(tool_mode='native',batch_reads=True))
        execute.assert_not_called()
        self.assertIn('重复',result['answer'])

    def test_temporary_read_retry_spends_budget_and_returns_one_result(self):
        def infer(ctx,guide):
            if not ctx['_wire']:
                return dict(answer='',call=('board_query',{'query':'U2'}),assistant=dict(tool_calls=[dict(id='pin')]))
            self.assertEqual(ctx['_allowed'],[])
            self.assertEqual(len(ctx['_wire']),2)
            self.assertEqual(ctx['_wire'][1]['tool_call_id'],'pin')
            return dict(answer='done')
        profile=dict(tool_mode='native',max_tools=2)
        with patch('reda.model.stage_tools.execute',side_effect=[TimeoutError(),dict(boards=[])]) as execute:
            result=orchestrator.respond(self.project,'P6',{},infer,None,profile=profile)
        self.assertEqual(execute.call_count,2)
        step,=result['steps']
        self.assertEqual((step['status'],step['attempts'],step['retry_reason']),('no_match',2,'transient_read'))
        event,=dashboard('timeline','demo','P6')['events']
        self.assertEqual(event['detail']['attempts'],2)

    def test_temporary_read_cannot_spend_second_call_budget(self):
        def infer(ctx,guide):
            if ctx['_wire']:
                self.assertEqual([m['tool_call_id'] for m in ctx['_wire'][1:]],['a','b'])
                return dict(answer='done')
            return dict(answer='',calls=[('board_query',dict(query=q)) for q in ('A','B')],
                        assistant=dict(tool_calls=[dict(id='a'),dict(id='b')]))
        profile=dict(tool_mode='native',batch_reads=True,max_tools=2)
        with patch('reda.model.stage_tools.execute',side_effect=[TimeoutError(),dict(boards=[])]) as execute:
            result=orchestrator.respond(self.project,'P6',{},infer,None,profile=profile)
        self.assertEqual([c.args[3]['query'] for c in execute.call_args_list],['A','B'])
        self.assertEqual(result['steps'][0]['code'],'transient_read')
        self.assertEqual([s['attempts'] for s in result['steps']],[1,1])

    def test_only_transient_read_retries_once(self):
        import errno
        for exc,code,count in [(OSError(errno.EBUSY,'busy'),'transient_read',2),
                               (PermissionError(),'access_denied',1),(FileNotFoundError(),'missing_input',1),
                               (ValueError('transient_read'),'tool_failed',1)]:
            replies=iter([dict(answer='{"tool":"read_input","args":{"file":"checks/placement.json"}}'),dict(answer='done')])
            with self.subTest(code=code),patch('reda.model.stage_tools.execute',side_effect=exc) as execute:
                result=orchestrator.respond(self.project,'P6',{},lambda *_:next(replies),None)
                self.assertEqual(execute.call_count,count)
                self.assertEqual(result['steps'][0]['code'],code)
                self.assertIn('hint',result['steps'][0]['result'])

    def test_retry_rechecks_plugin_and_deadline(self):
        from reda.model import library
        for stop in ('deadline','disable'):
            clock=[0]
            def fail(*args,**kwargs):
                if stop=='deadline': clock[0]=301
                else: library.manage(self.project,'P6',dict(action='set',skills=[],disabled=['board_query']))
                raise TimeoutError()
            replies=iter([dict(answer='{"tool":"board_query","args":{}}'),dict(answer='done')])
            with patch('reda.model.orchestrator.time.monotonic',side_effect=lambda:clock[0]), \
                 patch('reda.model.stage_tools.execute',side_effect=fail) as execute:
                result=orchestrator.respond(self.project,'P6',{},lambda *_:next(replies),None)
            execute.assert_called_once()
            if stop=='deadline': self.assertIn('时间上限',result['answer'])
            else: self.assertEqual(result['steps'][0]['code'],'access_denied')

    def test_pending_approval_stops_before_followup(self):
        from reda.core import security
        replies=iter([dict(answer='{"tool":"publish_record","args":{"key":"R","value":"v","evidence":"test"}}')])
        with security.session(self.project,'P6'):
            result=orchestrator.respond(self.project,'P6',{},lambda *_:next(replies),None)
        self.assertEqual(result['reason'],'approval_required')
        self.assertEqual(len(security.manage(self.project,'P6','security_view',{})['approvals']),1)

    def test_budget_and_repeat(self):
        def infer(ctx,guide):
            return dict(answer='{"tool":"shared_status","args":{}}',usage={'total':10})
        with patch('reda.model.stage_tools.execute',return_value={}) as execute:
            for limits,marker in [({'max_tokens_total':10},'Token'),({'max_tools':1},'额度'),({},'重复')]:
                result=orchestrator.respond(self.project,'P0',{},infer,None,profile=limits)
                self.assertIn(marker,result['answer'])
            self.assertEqual(execute.call_count,2)
