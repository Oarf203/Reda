"""AM-18. A CLI timeout cannot attest to a drawing or trigger another attempt."""
from contextlib import contextmanager
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from reda.model import orchestrator
from reda.model.receipts import _compact
from reda.ops import driver
from reda.schematic import native, workflow
from tests.eda import test_ac15_16_schematic as fixture


class NativeTimeout(unittest.TestCase):
    def setUp(self):
        self.editor, self.call = native.editor, driver.call
        self.c = c = fixture.Native()
        self.addCleanup(c.doCleanups)
        c.setUp()
        self.root = c.root
        self.calls = []

    @contextmanager
    def scripted(self, action='devices', failure='REQUEST_TIMEOUT'):
        # Exercise the real CLI reply parser, session ownership and teardown.
        def run(argv,**kwargs):
            op = argv[1]
            if op=='open':
                path = Path(argv[argv.index('--path')+1])
                self.assertTrue(path.is_relative_to(self.root/'native-attempts'))
                reply = dict(ok=True,value=dict(sessionId='owned',path=str(path)))
            elif op=='session':
                self.assertEqual(argv[2:],['close','--session','owned','--destroy'])
                reply = dict(ok=True,value={})
            else:
                self.assertEqual(op,'invoke')
                args = json.loads(argv[argv.index('--args')+1])
                op = args['action']
                if op!=action:
                    self.assertEqual(op,'devices')
                    reply = dict(ok=True,value=dict(devices={'C123':self.c.device},board=True,
                        missing={k:[] for k in ('library','source','export','pcb')}))
                else:
                    if failure=='process':
                        self.calls.append(op)
                        raise subprocess.TimeoutExpired(argv,105)
                    reply = dict(ok=False,error=dict(code=failure,message='internal diagnostic',
                        cause=dict(executionState='UNKNOWN_OR_STILL_RUNNING',invocationId='private-id')))
            self.calls.append(op)
            return subprocess.CompletedProcess(argv,int(not reply['ok']),json.dumps(reply).encode(),b'')
        with patch.object(native,'editor',self.editor), patch.object(driver,'call',self.call), \
                patch.object(driver,'cli_path',return_value='local-editor'), patch.object(subprocess,'run',side_effect=run):
            yield

    def test_request_timeout_stops_the_turn_and_keeps_only_safe_details(self):
        def ask(context,prompt):
            self.assertFalse(self.calls,'no further model requests after timeout')
            return dict(answer=json.dumps(dict(tool='draw_native',args=dict(mode='source'))))
        with self.scripted():
            out = orchestrator.respond(self.root,'P4',{},ask,None,question='绘制工程副本',
                                       profile=dict(tool_mode='text'))
        self.assertEqual((out['status'],out['reason']),('unverified','native_timeout'))
        self.assertIn('器件库',out['answer'])
        self.assertIn('超时',out['answer'])
        self.assertNotIn('private-id',str(out))
        self.assertNotIn('internal diagnostic',str(out))
        self.assertEqual(self.calls,['open','devices','session'])
        self.assertFalse((self.root/workflow.POINTER).exists())
        step, = out['steps']
        result = step['result']
        self.assertEqual((step['status'],result['next']),('BLOCKED','audit_native'))
        self.assertEqual(result['native_timeout']['action'],'devices')
        self.assertFalse(result['authorized'])
        short = _compact(dict(result,missing=['x'*3500]),'draw_native')
        self.assertEqual(short['native_timeout'],result['native_timeout'])
        self.assertEqual(short['next'],'audit_native')
        progress = (self.root/'.pipeline/drawing.json').read_text(encoding='utf8')
        self.assertNotIn('private-id',progress)

    def test_killed_placement_leaves_the_previous_version_intact(self):
        old = self.c.build()
        path = self.root/workflow.POINTER
        before = path.read_bytes()
        with self.scripted('place','process'):
            result = self.c.build(previous=old['revision'])
        self.assertEqual(self.calls,['open','devices','place','session'])
        self.assertEqual(result['status'],'BLOCKED')
        self.assertEqual(result['next'],'audit_native')
        self.assertEqual(result['native_timeout'],dict(action='place',page=1))
        self.assertIn('第 1 页',result['reason'])
        self.assertIn('试放',result['reason'])
        self.assertNotIn('重新绘制',str(result['missing']))
        self.assertEqual(path.read_bytes(),before)
        self.assertEqual(workflow.inspect(self.root)['manifest'],old['manifest'])
        self.assertFalse((self.root/'reviews').exists())

    def test_other_editor_errors_are_not_misclassified(self):
        with self.scripted(failure='EXECUTION_ERROR'):
            result = self.c.build()
        self.assertEqual(result['status'],'BLOCKED')
        self.assertNotIn('native_timeout',result)
        self.assertNotEqual(result['next'],'audit_native')
        self.assertEqual(self.calls,['open','devices','session'])
