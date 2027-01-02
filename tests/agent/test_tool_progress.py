import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from reda.core import security
from reda.model import orchestrator, stage_tools
from reda.pipeline import stages


class ToolProgressTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ,REDA_PROJECTS=str(root/'projects'),REDA_CONFIG_HOME=str(root/'config'),
                                     REDA_STREAM_SCOPE='P6',REDA_TOOL_PROGRESS='1'))
        self.project = root/'projects/demo'
        stages.init(self.project)
        self.layout = self.project/'placement.json'
        self.layout.write_text('private-input')
        self.stream = self.enterContext(redirect_stdout(io.StringIO()))

    def events(self):
        return [json.loads(line)['tool_progress'] for line in self.stream.getvalue().splitlines()]

    def ask(self,tool='read_input',**args):
        request = json.dumps(dict(tool=tool,args=args or dict(file='placement.json')))
        replies = iter([dict(answer=request),dict(answer='ok')])
        return orchestrator.respond(self.project,'P6',{},lambda *_:next(replies),None)

    def test_only_streams_for_opted_in_current_stage(self):
        for env in [dict(REDA_STREAM_SCOPE='project'),dict(REDA_TOOL_PROGRESS='0')]:
            with patch.dict(os.environ,env):
                self.assertEqual(self.ask()['steps'][0]['status'],'completed')
        self.assertEqual(self.events(),[])

    def test_lookup_stream_reports_coverage_without_terms_or_parts(self):
        from reda.model.tool_progress import Progress
        lookup = dict(unique=4,matched=0,partial=True,stop_phase='ready',counts=dict(timeout=1,skipped=3))
        result = dict(lookup,devices={'C1':'private'},pending_queries=['private'],
                      counts=dict(lookup['counts'],private='hidden'))
        Progress('P6').finish(1,dict(tool='find_devices',status='completed',result=result))
        event, = self.events()
        self.assertEqual(event['lookup'],lookup)
        self.assertNotIn('private',str(event))

    def test_retry_is_one_step_and_does_not_publish_contents(self):
        execute = stage_tools.execute
        def flaky(*args,**kwargs):
            if spy.call_count==1: raise TimeoutError('fixture')
            self.assertEqual(self.events()[-1]['phase'],'retrying')
            return execute(*args,**kwargs)
        with patch.object(stage_tools,'execute',side_effect=flaky) as spy:
            step, = self.ask()['steps']
        events = self.events()
        self.assertEqual([(e['number'],e['phase']) for e in events],[(1,'running'),(1,'retrying'),(1,'finished')])
        self.assertEqual(events[0]['target'],'placement.json')
        self.assertEqual(events[-1]['ms'],step['ms'])
        self.assertEqual(events[-1]['attempts'],2)
        self.assertEqual(step['result']['excerpt'],'private-input')
        self.assertNotIn('private-input',self.stream.getvalue())

    def test_approval_stops_before_write_and_omits_payload(self):
        with security.session(self.project,'P6'),patch.object(stage_tools,'_execute') as write:
            result = self.ask('publish_record',key='CHIP',value='private-value',evidence='private-source')
        write.assert_not_called()
        self.assertEqual(result['reason'],'approval_required')
        self.assertEqual(self.events()[-1]['code'],'approval_required')
        self.assertNotIn('private-',self.stream.getvalue())

    def test_change_retracts_both_parallel_rows_before_final_answer(self):
        def infer(ctx,guide):
            if not ctx['_wire']:
                calls = [('board_query',dict(query='U2.3')),('read_input',dict(file='placement.json'))]
                return dict(answer='',calls=calls,assistant=dict(tool_calls=[dict(id='a'),dict(id='b')]))
            for number in (1,2):
                row = [e for e in self.events() if e['number']==number]
                self.assertEqual([e['phase'] for e in row],['running','returned','finished'])
                self.assertTrue(row[0]['parallel'])
            self.layout.write_text('changed')
            return dict(answer='superseded')
        result = orchestrator.respond(self.project,'P6',{},infer,None,profile=dict(tool_mode='native',batch_reads=True))
        self.assertNotIn('superseded',result['answer'])
        self.assertEqual([(e['number'],e['status']) for e in self.events()[-2:]],[(1,'stale'),(2,'stale')])

    def test_followup_has_new_number_and_no_cursor(self):
        self.layout.write_text('a'*2400)
        def infer(ctx,guide):
            prior = ctx.get('receipts',[])
            if len(prior)==2: return dict(answer='ok')
            args = dict(file='placement.json')
            if prior: args['cursor'] = prior[0]['result']['next']['excerpt']
            return dict(answer=json.dumps(dict(tool='read_input',args=args)))
        result = orchestrator.respond(self.project,'P6',{},infer,None)
        first,one,second,two = self.events()
        self.assertEqual((first['number'],second['number']),(1,2))
        self.assertFalse(first['continuation'])
        self.assertTrue(second['continuation'])
        self.assertTrue(one['more'])
        self.assertFalse(two['more'])
        self.assertEqual(two['end_byte'],2400)
        self.assertNotIn(result['steps'][0]['result']['next']['excerpt'],self.stream.getvalue())

    def test_disconnected_progress_never_retries_a_tool(self):
        with patch('reda.model.tool_progress.print',side_effect=[None,BrokenPipeError()]), \
             patch.object(stage_tools,'execute',wraps=stage_tools.execute) as execute:
            result = self.ask()
        execute.assert_called_once()
        self.assertEqual(result['steps'][0]['status'],'completed')
