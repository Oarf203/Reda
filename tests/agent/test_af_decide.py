"""AF-13/21. Model calls only, using a temporary offline project for dispatch."""
from copy import deepcopy
from importlib.util import find_spec
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from reda import caba
from reda.core import security
from reda.core.digest import fingerprint
from reda.model import agent_tasks, decide_args, native, orchestrator, stage_tools, tool_registry as registry
from reda.pipeline import stages


TOOL = 'engineering_decide'
WISH = dict(mode='wish',text='做一个 Type-C 供电的呼吸灯')
EXAMPLE = '{"mode":"wish","text":"用户原话"}'


def forms(body):
    plain = body, dict(params=body), dict(params=json.dumps(body,indent=2))
    if 'mode' not in body:
        return plain
    fields = {k:v for k,v in body.items() if k!='mode'}
    return (*plain,dict(mode=body['mode'],params=fields),dict(mode=body['mode'],params=json.dumps(fields)),
            dict(mode=body['mode'],params=body))


def call(raw,name=TOOL):
    return dict(type='function',id='a',function=dict(name=name,arguments=raw))


class DecideContract(unittest.TestCase):
    def setUp(self):
        self.tools = native.definitions([TOOL],{})

    def test_only_flat_calls_are_advertised_for_all_modes(self):
        fn = self.tools[0]['function']
        self.assertIn(EXAMPLE,fn['description'])
        self.assertNotIn('params',fn['description'])
        schema = fn['parameters']
        self.assertEqual(schema['type'],'object')
        self.assertFalse(schema['additionalProperties'])
        self.assertEqual(schema['required'],['mode'])
        self.assertFalse({'oneOf','anyOf','allOf'} & schema.keys())
        props = schema['properties']
        self.assertNotIn('params',props)
        self.assertEqual(set(props),set().union(*decide_args.FIELDS.values(),{'mode','example'}))
        self.assertEqual(props['design']['type'],'object')
        self.assertIn('wish',props['mode']['enum'])
        self.assertEqual(props['text']['type'],'string')
        self.assertEqual(props['local']['type'],'boolean')
        self.assertEqual(set(props),{f.rstrip('?') for f in registry.TOOLS[TOOL].fields.split()})

    def test_same_canonical_input_without_mutation(self):
        body = dict(WISH,local=False,limit=2,parts=['ABC-123'],answers={
            'runtime':'只接线','pricing':dict(token='old',text='10块',status='user_draft')})
        expected = registry.validate(TOOL,body)
        self.assertEqual(set(expected),{'params'})
        self.assertEqual(json.loads(expected['params']),body)
        for args in (*forms(body),dict(params=json.dumps(body,sort_keys=True,ensure_ascii=False))):
            original = deepcopy(args)
            text = json.dumps(dict(tool=TOOL,args=args))
            self.assertEqual(stage_tools.request_from(text),(TOOL,expected))
            self.assertEqual(native.parse([call(json.dumps(args))],self.tools),(TOOL,expected))
            self.assertEqual(registry.validate(TOOL,args),expected)
            self.assertEqual(args,original)
        self.assertEqual(registry.validate(TOOL,expected),expected)

    def test_split_inputs_and_equivalent_repeated_values_are_lossless(self):
        body = dict(mode='knowledge',design={'text':'ESP32-S3','confirmed':{'usb':True}},max_cost=4)
        expected = registry.validate(TOOL,body)
        for args in (dict(design=body['design'],params={'mode':'knowledge','max_cost':4}),
                     dict(mode='knowledge',max_cost=4,params=json.dumps(body)),
                     dict(design=dict(reversed(list(body['design'].items()))),params=body)):
            original = deepcopy(args)
            self.assertEqual(native.parse([call(json.dumps(args))],self.tools),(TOOL,expected))
            self.assertEqual(stage_tools.request_from(json.dumps(dict(tool=TOOL,args=args))),(TOOL,expected))
            self.assertEqual(args,original)

    def test_all_conflicts_rejected_without_overwriting_or_exposing_values(self):
        for inner,outer in [(WISH,dict(mode='knowledge')), (WISH,dict(text='private')),
                            (dict(WISH,local=True),dict(local=1)),
                            (dict(WISH,answers={'a':'yes'}),dict(answers={'b':'no'})),
                            (dict(mode='knowledge',facts={'a':[1]}),dict(facts={'a':[True]}))]:
            for payload in (inner,json.dumps(inner)):
                with self.subTest(outer=outer), self.assertRaisesRegex(registry.InvalidArguments,'冲突') as error:
                    registry.validate(TOOL,dict(outer,params=payload))
                self.assertNotIn('private',str(error.exception))

    def test_merged_input_cannot_bypass_validation(self):
        for args in (dict(mode='wish',params={'text':'LED'},authorized=True),
                     dict(mode='wish',params={'text':'LED','external':'remote'}),
                     dict(mode='wish',params={'text':'LED'},limit=True),
                     dict(mode='wish',params={'example':True},text='LED'),
                     dict(mode='wish',params={'params':WISH}),
                     dict(mode='wish',params='{"text":"1","text":"2"}'),
                     dict(mode='wish',params='{"text":"LED","limit":NaN}'),
                     dict(revision='x',params={}),
                     dict(mode='knowledge',design={'text':'a'*32000},params={'facts':{'b':'x'*32000}})):
            with self.subTest(keys=list(args)), self.assertRaises(registry.InvalidArguments):
                registry.validate(TOOL,args)

    def test_modes_and_legacy_project(self):
        for params in ('{}',{},dict(revision='prior')):
            expected = json.loads(params) if isinstance(params,str) else params
            checked = registry.validate(TOOL,dict(params=params))
            self.assertEqual(json.loads(decide_args.model_arguments(checked)),dict(expected,mode='project'))
            self.assertEqual(json.loads(checked['params']),expected)
        for mode in ('wish','knowledge','decision','parts','strategy','assembly','copper','study','propose'):
            with self.subTest(mode=mode):
                request = dict(mode=mode,example=True)
                registry.validate(TOOL,request)
                if mode=='copper' and not find_spec('shapely'):
                    continue
                body = dict(mode=mode,**caba.evaluate(request)['example'])
                for args in forms(body):
                    self.assertEqual(json.loads(registry.validate(TOOL,args)['params']),body)
        body = dict(mode='knowledge',design=dict(text='LED'),adaptive=dict(policy='shadow'))
        self.assertEqual(json.loads(registry.validate(TOOL,body)['params']),body)

    def test_strict_native_parse_rejects_bad_envelopes_and_fields(self):
        invalid = [{},dict(text='LED'),dict(params=WISH,mode='project'),dict(params='{}',text='LED'),
                   dict(params=dict(params=WISH)),dict(params=[]),dict(params=None),dict(params=1),
                   dict(params='null'),dict(params='[]'),dict(params='"{\\"mode\\":\\"wish\\"}"'),
                   dict(params='{'),dict(params='{}'+' '*64000),dict(mode='project',revision='a'*64000),
                   dict(params='{"mode":"wish","mode":"project"}'),
                   dict(params='{"mode":"wish","text":"x","answers":{"a":"1","a":"2"}}')]
        for body in (dict(mode='unknown'),dict(mode=[]),dict(mode=' '),dict(mode='wish'),
                     dict(WISH,text='\0'),dict(WISH,text='   '),dict(WISH,text='a'*8001),
                     dict(WISH,text=3),dict(WISH,local='false'),dict(WISH,limit=True),
                     dict(WISH,parts='C1'),dict(WISH,answers=[]),dict(WISH,example=True),
                     dict(WISH,answers=dict(runtime=dict(token='a',text='x',status='authorized'))),
                     dict(WISH,actor='project'),dict(WISH,authorized=True),dict(WISH,external='remote'),
                     dict(mode='project',example=True),dict(mode='project',unlisted=1),
                     dict(mode='project',revision=True),dict(mode='project',board=dict(source='x',actor='a')),
                     dict(mode='strategy',approval=True),dict(mode='assembly',write=True)):
            invalid.extend(forms(body))
        for args in invalid:
            with self.subTest(args=str(args)[:80]), self.assertRaises(registry.InvalidArguments):
                native.parse_batch([call(json.dumps(args))],self.tools,1)

    def test_correction_requires_one_authorized_decision_object(self):
        invalid = call('{"text":"LED"}')
        with self.assertRaises(ValueError):
            native.parse_batch([invalid],[],1,allow_read_correction=True)
        for raw in ('null','[]','{"mode":"wish","mode":"project"}','{"mode":"study","limit":NaN}'):
            with self.assertRaises(ValueError):
                native.parse_batch([call(raw)],self.tools,1,allow_read_correction=True)
        tools = native.definitions([TOOL,'shared_status'],{})
        read = dict(call('{}','shared_status'),id='b')
        with self.assertRaises(registry.InvalidArguments):
            native.parse_batch([read,invalid],tools,2,allow_read_correction=True)
        self.assertEqual(native.parse_batch([invalid],tools,2,allow_read_correction=True),
                         [(TOOL,dict(text='LED'))])

    def test_duplicate_keys_at_any_depth(self):
        for raw in ('{"mode":"project","mode":"wish"}','{"params":{},"params":{}}',
                    '{"params":{"mode":"wish","text":"A","text":"B"}}',
                    '{"mode":"wish","text":"A","answers":{"a":"x","a":"y"}}'):
            with self.assertRaises(ValueError):
                stage_tools.request_from('{"tool":"engineering_decide","args":'+raw+'}')
            with self.assertRaises(ValueError):
                native.parse([call(raw)],self.tools)

    def test_excessive_depth_is_a_protocol_error(self):
        with patch.object(json,'loads',side_effect=RecursionError):
            with self.assertRaises(ValueError):
                stage_tools.request_from('{}')
            with self.assertRaises(ValueError):
                native.parse_batch([call('{}')],self.tools,1,allow_read_correction=True)

    def test_nonfinite_values_rejected_at_both_json_boundaries(self):
        for value in (float('nan'),float('inf')):
            for args in forms(dict(mode='knowledge',facts={'x':value})):
                with self.assertRaises(registry.InvalidArguments):
                    registry.validate(TOOL,args)
                with self.assertRaises(ValueError):
                    native.parse([call(json.dumps(args))],self.tools)

    def test_no_other_tool_or_batch_widens(self):
        self.assertNotIn(TOOL,registry.BATCH_READS)
        with self.assertRaises(ValueError):
            native.parse([call(json.dumps(WISH))],[])
        with self.assertRaises(ValueError):
            native.parse_batch([call(json.dumps(WISH)),dict(call('{"mode":"project"}'),id='b')],
                               self.tools,2,allow_read_correction=True)
        for name in ('workflow_apply','hardware_pcb_apply','sim_run','engineering_search','engineering_sweep'):
            for args in (WISH,dict(params=WISH)):
                with self.subTest(name=name), self.assertRaises(registry.InvalidArguments):
                    native.parse_batch([call(json.dumps(args),name)],native.definitions([name],{}),
                                       1,allow_read_correction=True)


class DecideDispatch(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ,REDA_CONFIG_HOME=str(root/'config'),
            REDA_PROJECTS=str(root/'projects'),REDA_REFERENCE_ROOTS=''))
        self.enterContext(patch('socket.socket.connect',side_effect=AssertionError('offline')))
        self.project = root/'projects'/'demo'
        stages.init(self.project)

    def turn(self,*args,stage='project',readonly=False,scope='full',protocol='text'):
        replies = iter(args)
        def infer(ctx,guide):
            self.wire = ctx.get('_wire',[])
            args = next(replies,None)
            if args is None:
                return dict(answer='完成')
            if protocol=='text':
                return dict(answer=json.dumps(dict(tool=TOOL,args=args)))
            calls = [dict(call(json.dumps(args)),id=str(len(self.wire)+1))]
            parsed, = native.parse_batch(calls,native.definitions(ctx['_allowed'],{}),
                                         ctx['_batch_limit'],allow_read_correction=True)
            return dict(answer='',call=parsed,assistant=dict(role='assistant',content=None,tool_calls=calls))
        return orchestrator.respond(self.project,stage,{},infer,None,readonly=readonly,
                                    profile=dict(tool_mode=protocol,data_scope=scope))

    def test_real_wish_and_guard_have_the_same_input(self):
        with patch.object(security,'guard',wraps=security.guard) as guard:
            for protocol in ('text','native'):
                for args in forms(WISH):
                    result = self.turn(args,protocol=protocol)['steps'][0]['result']
                    self.assertEqual(result['input_digest'],fingerprint(WISH))
                    self.assertEqual(result['questions'][0]['field'],'runtime')
                    self.assertFalse(result['authorized'])
                    self.assertTrue(result['evidence_id'])
                    if protocol=='native':
                        fn = self.wire[0]['tool_calls'][0]['function']
                        self.assertEqual(json.loads(fn['arguments']),WISH)
        payloads = [c.args[4] for c in guard.call_args_list if c.args[2:4]==('analysis',TOOL)]
        self.assertEqual(payloads,[registry.validate(TOOL,WISH)]*(2*len(forms(WISH))))

    def test_duplicate_forms_do_not_repeat_work(self):
        for protocol in ('native','text'):
            result = self.turn(dict(mode='wish',params={'text':WISH['text']}),dict(params=json.dumps(WISH)),
                               protocol=protocol)
            self.assertEqual(result['reason'],'duplicate_call')
            self.assertEqual(len(result['steps']),1)

    def test_native_correction_reaches_model_without_running_invalid_call(self):
        with patch.object(caba,'evaluate',wraps=caba.evaluate) as evaluate:
            result = self.turn(dict(text=WISH['text']),WISH,protocol='native')
            evaluate.assert_called_once()
        bad,good = result['steps']
        self.assertEqual(bad['code'],'invalid_arguments')
        self.assertTrue(self.wire[1]['_error'])
        error = json.loads(self.wire[1]['content'])
        self.assertEqual(error['code'],'invalid_arguments')
        self.assertIn(EXAMPLE,error['error'])
        self.assertEqual(good['result']['input_digest'],fingerprint(WISH))

    def test_approval_only_covers_the_same_valid_payload_once(self):
        security.manage(self.project,'project','security_policy',dict(mode='custom',rules={'analysis':'ask'}))
        self.assertEqual(self.turn(WISH)['reason'],'approval_required')
        approval, = security.manage(self.project,'project','security_view',{})['approvals']
        security.manage(self.project,'project','security_decide',dict(id=approval['id'],choice='once'))
        ambiguous = dict(params=WISH,mode='knowledge')
        result = self.turn(ambiguous,dict(mode='wish',params=json.dumps({'text':WISH['text']})),protocol='native')
        bad,good = result['steps']
        self.assertEqual(bad['code'],'invalid_arguments')
        self.assertEqual(good['result']['input_digest'],fingerprint(WISH))
        self.assertEqual(self.turn(dict(params=WISH))['reason'],'approval_required')

    def test_mixed_additions_require_a_new_approval(self):
        security.manage(self.project,'project','security_policy',dict(mode='custom',rules={'analysis':'ask'}))
        self.assertEqual(self.turn(WISH)['reason'],'approval_required')
        approval, = security.manage(self.project,'project','security_view',{})['approvals']
        security.manage(self.project,'project','security_decide',dict(id=approval['id'],choice='once'))
        with patch.object(caba,'evaluate') as evaluate:
            self.assertEqual(self.turn(dict(params=WISH,limit=2))['reason'],'approval_required')
            evaluate.assert_not_called()
        self.assertEqual(self.turn(dict(mode='wish',params=WISH))['steps'][0]['status'],'DRAFT')

    def test_task_plan_subcall_uses_the_same_validation(self):
        steps = [dict(id='draft',tool=TOOL,args=dict(mode='wish',params={'text':WISH['text']}))]
        self.assertEqual(agent_tasks.validate(steps),steps)
        with self.assertRaises(registry.InvalidArguments):
            agent_tasks.validate([dict(steps[0],args=dict(WISH,authorized=True))])
        with self.assertRaises(registry.InvalidArguments):
            agent_tasks.validate([dict(steps[0],args=dict(params=WISH,mode='project'))])
        replies = iter([json.dumps(dict(tool='task_plan',args=dict(steps=json.dumps(steps)))),'完成'])
        result = orchestrator.respond(self.project,'project',{},lambda *_:dict(answer=next(replies)),None)
        self.assertEqual(result['steps'][0]['result']['last']['status'],'DRAFT')

    def test_text_errors_and_scope_are_preserved(self):
        with patch.object(caba,'evaluate') as evaluate:
            for args in (dict(params=WISH,mode='knowledge'),dict(text='LED'),dict(WISH,external='x'),
                         dict(params='{"mode":"wish","mode":"project"}'),dict(params=dict(WISH,actor='x'))):
                self.assertEqual(self.turn(args)['steps'][0]['code'],'invalid_arguments')
            for opts in (dict(stage='P1'),dict(scope='stage'),dict(readonly=True)):
                self.assertEqual(self.turn(WISH,**opts)['steps'][0]['code'],'access_denied')
                self.assertEqual(self.turn(dict(mode='wish',params=WISH),**opts)['steps'][0]['code'],'access_denied')
            security.manage(self.project,'project','security_policy',dict(mode='custom',rules={'analysis':'deny'}))
            self.assertEqual(self.turn(dict(params=WISH))['steps'][0]['code'],'access_denied')
            evaluate.assert_not_called()
