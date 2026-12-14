import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from reda.core import security
from reda.core.locks import Busy, writer
from reda.engine.dashboard import dashboard
from reda.model import library, native, orchestrator, stage_tools
from reda.ops import driver, parse_eprj3
from reda.pipeline import stages


def board(x=10, net='VCC'):
    rows = [('DOCHEAD', '', {'docType': 'PCB'})]
    for ref, px in [('R1', x), ('R2', 30), ('H1', 50)]:
        rows += [('COMPONENT', ref, dict(x=px, y=20, angle=0, layerId=1)),
                 ('ATTR', 'd'+ref, dict(key='Designator', parentId=ref, value=ref))]
        if ref != 'H1':
            rows.append(('PAD_NET', json.dumps(['PAD_NET', ref, '1', 'p']), dict(padNet=net)))
    return '\n'.join(json.dumps(dict(type=t, id=k))+'||'+json.dumps(v)+'|' for t,k,v in rows).encode()


class Workspace(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(tempfile, 'tempdir', str(root)))
        self.enterContext(patch.dict(os.environ, REDA_PROJECTS=str(root), REDA_CONFIG_HOME=str(root/'config')))
        self.project = root / 'sample'
        stages.init(self.project)
        self.src = root / 'source/test.eprj3'
        self.pcb = self.src.parent / 'pcb/design.epcb2'
        self.pcb.parent.mkdir(parents=True)
        self.src.write_text('{"format":"folder"}')
        self.pcb.write_bytes(board())
        (self.pcb.parent/'extra.txt').write_text('not a board file')
        self.manifest = dashboard('import_board', 'sample', 'project', str(self.src))['manifest']
        self.imported = (self.project/self.manifest).parent / 'pcb/design.epcb2'
        self.args = dict(manifest=self.manifest, ref='R1', x=15.5, y=20)

    def test_copy_and_incremental_lookup(self):
        self.assertEqual(self.manifest, 'engineering/test/test.eprj3')
        self.assertFalse((self.imported.parent/'extra.txt').exists())
        with self.assertRaises(ValueError):
            dashboard('import_board', 'sample', 'project', str(self.src))
        with patch.object(parse_eprj3, 'read_pcb', wraps=parse_eprj3.read_pcb) as read:
            first = dashboard('project_index', 'sample', 'project', ' r1.1 ')['boards'][0]
            self.assertFalse(first['cached'])
            self.assertEqual(first['manifest'], self.manifest)
            self.assertEqual(first['matches'][0]['net'], 'VCC')
            self.assertEqual(first['related'], ['R1', 'R2'])
            for query, refs in [('vcc', ['R1', 'R2']), ('H1', ['H1']), ('R1', ['R1'])]:
                found = stage_tools.execute(self.project, 'P4', 'board_query', {'query':query})['boards'][0]
                self.assertTrue(found['cached'])
                self.assertEqual([p['ref'] for p in found['placements']], refs)
            self.assertEqual(read.call_count, 1)
            self.imported.write_bytes(board(25, 'GND'))
            updated = dashboard('project_index', 'sample', 'project', 'R1')['boards'][0]
            self.assertNotEqual(first['sha256'], updated['sha256'])
            self.assertEqual(updated['placements'][0]['x'], 25)
            self.assertEqual(updated['matches'][0]['net'], 'GND')
            self.assertEqual(read.call_count, 2)
        self.assertEqual(self.pcb.read_bytes(), board())

    def test_invalid_import_rolls_back(self):
        invalid = self.src.with_name('bad.eprj3')
        invalid.write_text('{}')
        with self.assertRaises(ValueError):
            dashboard('import_board', 'sample', 'project', str(invalid))
        self.assertFalse((self.project/'engineering/bad').exists())

    def test_copy_permissions_and_paths(self):
        with patch.object(driver, 'call') as call:
            for manifest in ['engineering/../test.eprj3', str(self.src), 'candidates/test/test.eprj3', 'engineering/test/other.eprj3']:
                with self.subTest(manifest=manifest), self.assertRaises(ValueError):
                    stage_tools.execute(self.project, 'P6', 'move_candidate', {**self.args, 'manifest': manifest})
            with self.assertRaises(ValueError):
                stage_tools.execute(self.project, 'P4', 'move_candidate', self.args)
            with writer(self.project), self.assertRaises(Busy):
                stage_tools.execute(self.project, 'P6', 'move_candidate', self.args)
            library.manage(self.project, 'P6', dict(action='set', skills=[], disabled=['move_candidate']))
            with self.assertRaisesRegex(ValueError, '未登记'):
                stage_tools.execute(self.project, 'P6', 'move_candidate', self.args)
            security.manage(self.project, 'P6', 'security_policy', {'mode':'read'})
            with self.assertRaisesRegex(ValueError, '拒绝'):
                stage_tools.execute(self.project, 'P6', 'move_candidate', self.args)
            self.assertTrue(stage_tools.execute(self.project, 'P6', 'board_query', {})['boards'])
            call.assert_not_called()

    def test_native_coordinates(self):
        tools = native.definitions(['move_candidate'], {})
        for x in ['15.5', True, None, float('nan'), float('inf'), 10**400, 15.5]:
            fn = dict(name='move_candidate', arguments=json.dumps({**self.args, 'x':x}))
            calls = [dict(type='function', id='step', function=fn)]
            if x == 15.5:
                self.assertEqual(native.parse(calls, tools), ('move_candidate', self.args))
            else:
                with self.subTest(x=x), self.assertRaises(ValueError):
                    native.parse(calls, tools)

    def fake_cli(self, action, *args, **kwargs):
        if action == 'open':
            self.copy = Path(args[-1])
            self.assertFalse(self.copy.is_relative_to(self.project))
            self.assertFalse(self.copy.is_relative_to(self.src.parent))
            return dict(sessionId='fake', path=str(self.copy))
        if action == 'invoke':
            (self.copy.parent/'pcb/design.epcb2').write_bytes(board(15.5))
            return dict(saved=self.saved, count=3)
        self.assertEqual((action, args[0]), ('session', 'close'))

    def test_own_candidate_is_distinct_from_source_snapshot(self):
        self.saved = True
        replies = iter([dict(answer=json.dumps(dict(tool='board_query',args={'query':'R1'}))),
                        dict(answer=json.dumps(dict(tool='move_candidate',args=self.args))),dict(answer='ok')])
        with patch.object(driver,'call',side_effect=self.fake_cli),security.session(self.project,'P6'):
            result = orchestrator.respond(self.project,'P6',{},lambda *_:next(replies),None)
        self.assertTrue(result['answer'].startswith('ok'))
        self.assertEqual(result['steps'][1]['status'],'pass')
        self.assertEqual(self.imported.read_bytes(),board())

    def test_agent_copy_and_readback(self):
        self.saved = True
        replies = iter([dict(answer=json.dumps(dict(tool='move_candidate',args=self.args))), dict(answer='ok')])
        with patch.object(driver, 'call', side_effect=self.fake_cli), security.session(self.project, 'P6'):
            result = orchestrator.respond(self.project, 'P6', {}, lambda *_: next(replies), None)
        receipt = json.loads(result['answer'].splitlines()[-1])['result']
        self.assertTrue(receipt['candidate'].startswith('candidates/'))
        pcb = (self.project/receipt['candidate']).parent/'pcb/design.epcb2'
        self.assertEqual(pcb.read_bytes(), board(15.5))
        self.assertEqual(receipt['changes']['placements'][0]['ref'], 'R1')
        self.assertEqual(driver.sha(pcb), receipt['after'])
        self.assertEqual(driver.sha(self.imported), receipt['before'])
        self.assertEqual(self.imported.read_bytes(), self.pcb.read_bytes())
        boards = dashboard('project_index', 'sample', 'P6', 'R1')['boards']
        self.assertEqual([b['placements'][0]['x'] for b in boards], [10, 15.5])

    def test_background_cannot_move(self):
        replies = iter([dict(answer=json.dumps(dict(tool='move_candidate', args=self.args))), dict(answer='ok')])
        with patch.object(driver, 'call') as call:
            result = orchestrator.respond(self.project, 'P6', {}, lambda *_: next(replies), None, readonly=True)
            self.assertIn('后台分析只允许读取', result['answer'])
            call.assert_not_called()

    def test_agent_timeout_stops_before_model_can_resend(self):
        self.saved = True
        def timeout(action,*args,**kwargs):
            reply = self.fake_cli(action,*args,**kwargs)
            if action=='invoke':
                raise ValueError('REQUEST_TIMEOUT after save')
            return reply
        def ask():
            replies = iter([dict(answer=json.dumps(dict(tool='move_candidate',args=self.args)))])
            return orchestrator.respond(self.project,'P6',{},lambda *_:next(replies),None)
        with patch.object(driver,'call',side_effect=timeout) as cli, security.session(self.project,'P6'):
            first = ask()
            second = ask()
        self.assertEqual([c.args[0] for c in cli.call_args_list],['open','invoke','session'])
        pending, = [e['detail'] for e in dashboard('timeline','sample','P6')['events'] if e['kind']=='edit']
        for result in (first,second):
            self.assertEqual(result['reason'],'reconcile_pending')
            self.assertEqual(result['steps'][0]['result']['operation_id'],pending['operation_id'])
            self.assertNotIn(str(self.copy.parent),result['answer'])
            self.assertIn('禁止重发',result['answer'])
        self.assertFalse((self.project/'candidates').exists())
        self.assertEqual(self.imported.read_bytes(),board())

    def test_timeout_survives_restart_and_blocks_replay(self):
        self.saved = True
        def timeout(action, *args, **kwargs):
            reply = self.fake_cli(action, *args, **kwargs)
            if action == 'invoke':
                raise ValueError('REQUEST_TIMEOUT after save')
            return reply
        with patch.object(driver, 'call', side_effect=timeout):
            with self.assertRaisesRegex(ValueError, 'REQUEST_TIMEOUT.*restored copy'):
                stage_tools.execute(self.project, 'P6', 'move_candidate', self.args)
        self.assertFalse((self.project/'candidates').exists())
        self.assertEqual(self.imported.read_bytes(), board())
        from reda.engine.operations import record
        for i in range(81):
            record(self.project, 'P6', 'tool', {'name':'board_query'})
        with patch.object(driver, 'call') as cli:
            for _ in range(2):
                dashboard('list')
                rows = dashboard('timeline','sample','P6')['events']
                pending, = [e['detail'] for e in rows if e['detail'].get('status')=='reconcile_pending']
                self.assertEqual(pending['before'], driver.sha(self.imported))
                self.assertEqual(pending['ref'], 'R1')
                self.assertEqual(pending['manifest'], self.manifest)
                self.assertEqual(pending['target'], {'x':15.5, 'y':20})
            self.assertFalse(dashboard('timeline','sample','P4')['events'])
            with self.assertRaisesRegex(ValueError, '待核对'):
                stage_tools.execute(self.project,'P6','move_candidate',self.args)
            self.assertEqual((self.project/pending['candidate']).parent.joinpath('pcb/design.epcb2').read_bytes(),board(15.5))
            op = pending['operation_id']
            with writer(self.project), self.assertRaises(Busy):
                dashboard('ack_edit','sample','P6',op)
            with self.assertRaises(ValueError):
                dashboard('ack_edit','sample','P6','../invalid')
            dashboard('ack_edit','sample','P6',op)
            self.assertFalse(any(e['detail'].get('status')=='reconcile_pending'
                                 for e in dashboard('timeline','sample')['events']))
            self.assertFalse((self.project/'candidates').exists())
            cli.assert_not_called()

    def test_crash_after_invoke_leaves_durable_intent(self):
        def crash(action, *args, **kwargs):
            if action=='invoke':
                raise SystemExit('interrupted')
            return self.fake_cli(action,*args,**kwargs)
        with patch.object(driver,'call',side_effect=crash), self.assertRaises(SystemExit):
            stage_tools.execute(self.project,'P6','move_candidate',self.args)
        event, = dashboard('timeline','sample','P6')['events']
        self.assertEqual(event['detail']['status'],'reconcile_pending')
        self.assertEqual(Path(event['detail']['candidate']),self.copy)
        with patch.object(driver,'call') as cli, self.assertRaisesRegex(ValueError,'待核对'):
            stage_tools.execute(self.project,'P6','move_candidate',self.args)
        cli.assert_not_called()

    def test_journal_error_prevents_editor_write(self):
        from reda.ops.edit_journal import EditIntent
        with patch.object(EditIntent,'begin',side_effect=ValueError('journal unavailable')), \
             patch.object(driver,'call',side_effect=self.fake_cli) as cli, \
             self.assertRaisesRegex(ValueError,'journal unavailable'):
            stage_tools.execute(self.project,'P6','move_candidate',self.args)
        self.assertEqual([c.args[0] for c in cli.call_args_list],['open','session'])
        self.assertFalse((self.project/'candidates').exists())

    def test_save_failure_does_not_publish(self):
        self.saved = False
        with patch.object(driver, 'call', side_effect=self.fake_cli), self.assertRaisesRegex(ValueError, 'restored copy'):
            stage_tools.execute(self.project, 'P6', 'move_candidate', self.args)
        self.assertFalse((self.project/'candidates').exists())
        for file in (self.imported, self.pcb):
            self.assertEqual(file.read_bytes(), board())
