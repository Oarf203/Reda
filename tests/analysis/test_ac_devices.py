"""AC-12. The real seed, session verification, adapter arguments and cleanup, with a fake CLI."""
import json
import os
from pathlib import Path
from subprocess import TimeoutExpired
import tempfile
import unittest
from unittest.mock import patch

from reda.core import security
from reda.schematic import native


def reply(code, mpn='EX100QDR'):
    device = dict(code=code,mpn=mpn,package='Q4E',pins={'1':'GND','2':'VDD'})
    return dict(devices={code:device},board=True,missing={'library':[]})


class Batch(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ,REDA_CONFIG_HOME=root,REDA_EDA_SMOKE='0'))
        self.enterContext(patch('socket.socket',side_effect=AssertionError('network')))
        self.calls = []
        self.now = 0
        self.enterContext(patch.object(native,'monotonic',side_effect=lambda: self.now))
        self.driver = self.enterContext(patch.object(native.driver,'call',side_effect=self.fake))
        self.answer = lambda q: reply('C100')
        self.enterContext(security.session(Path(root),'P3'))

    def fake(self, action, *args, timeout=45):
        self.calls.append(action)
        if action=='open':
            self.assertEqual(args[:2],('--headless','--path'))
            self.manifest = Path(args[-1])
            self.assertTrue(self.manifest.is_file())
            self.open_timeout = timeout
            return dict(sessionId='owned',path=str(self.manifest))
        if action=='session':
            self.assertEqual(args,('close','--session','owned','--destroy'))
            self.assertTrue(self.manifest.exists())
            return {}
        self.assertEqual(action,'invoke')
        self.assertEqual(args[:3],('--session','owned','--code-file'))
        self.assertEqual(args[3].name,'native.js')
        params = json.loads(args[args.index('--args')+1])
        if params['action']=='ready':
            self.calls[-1] = 'ready'
            self.assertEqual(set(params),{'action','pcb','page','live'})
            self.assertFalse(params['live'])
            return self.ready(timeout)
        self.assertEqual(params['action'],'lookup')
        self.assertEqual(set(params),{'query','action','pcb','page','live'})
        self.assertFalse(params['live'])
        self.cli_timeout = args[args.index('--timeout')+1]
        self.process_timeout = timeout
        return self.answer(params['query'])

    def ready(self,timeout):
        return dict(ready=True,board=True)

    def test_ready_does_not_consume_first_item_timeout_or_extend_deadline(self):
        def wait(timeout):
            self.assertLessEqual(timeout,25)
            self.now += 11
            return dict(ready=True,board=True)
        self.ready = wait
        def answer(query):
            self.assertEqual(self.process_timeout,14)
            self.now += 12
            return dict(reply(query),timings_ms=dict(library=90,geometry=290,private='hidden'))
        self.answer = answer
        result = native.find_devices(['C1'],timeout_s=25)
        self.assertEqual(result['outcome'],'complete')
        self.assertEqual(result['results'][0]['status'],'ok')
        self.assertEqual(result['timings_ms'],dict(open=0,ready=11000,lookup=12000,close=0,
                                                    library=90,geometry=290))
        self.assertNotIn('hidden',str(result))

    def test_timeout_before_first_code_and_after_ready_both_stop_the_batch(self):
        for phase in ('ready','lookup'):
            self.calls.clear()
            def fail(_):
                raise native.driver.RequestTimeout('diagnostic')
            with patch.object(self,phase if phase=='ready' else 'answer',side_effect=fail):
                result = native.find_devices(['C1','C2','C3','C4'])
            self.assertEqual(result['stop_phase'],phase)
            self.assertEqual(result['counts'],dict(timeout=1,skipped=3))
            self.assertEqual(result['outcome'],'timeout')
            self.assertEqual(result['stop_reason'],'request_timeout')
            self.assertEqual([r['status'] for r in result['results']],['timeout']+['skipped']*3)
            self.assertFalse(result['devices'])
            self.assertEqual(self.calls,['open','ready']+(['invoke'] if phase=='lookup' else [])+['session'])
            self.assertFalse(self.manifest.exists())

    def test_ready_must_confirm_board_before_lookup(self):
        self.ready = lambda timeout: dict(ready=True,board=False)
        with self.assertRaisesRegex(ValueError,'隔离会话'):
            native.find_devices(['C123'])
        self.assertEqual(self.calls,['open','ready','session'])

    def test_one_owner_dedup_query_and_device(self):
        seen = []
        self.answer = lambda q: seen.append(q) or reply('C100')
        result = native.find_devices('[" c100 ","C100","Ex100QDR","ex100qdr"]',timeout_s=10)
        self.assertEqual(seen,['C100','Ex100QDR'])
        self.assertEqual(self.calls,['open','ready','invoke','invoke','session'])
        self.assertEqual(list(result['devices']),['C100'])
        self.assertEqual([r['codes'] for r in result['results']],[['C100'],['C100']])
        self.assertFalse(result['partial'] or result['authorized'] or self.manifest.parent.exists())
        self.assertEqual((result['requested'],result['unique']),(4,2))
        self.assertEqual(self.open_timeout,10)
        self.assertLess(self.cli_timeout,self.process_timeout*1000)
        self.assertLessEqual(self.process_timeout,10)

    def test_numeric_connector_dimensions_and_invalid_term_position(self):
        for bad in ('2*P','*20','secret-2*20','1*2/board','3×4.pdf'):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, '第 2 个'):
                native.find_devices(['C100', bad])
        self.driver.assert_not_called()
        seen = []
        self.answer = lambda q: seen.append(q) or reply('C100')
        result = native.find_devices(['2.54 2*20P 排母','2.54 2×20P 排母','2.54 2X20P 排母','C100'])
        self.assertEqual((result['requested'], result['unique']), (4, 2))
        self.assertEqual(seen, ['2.54 2x20P 排母', 'C100'])
        native.lookup('1×8P')
        self.assertEqual(seen[-1], '1x8P')

    def test_partial_failures_and_empty_read(self):
        def answer(query):
            if query=='C2':
                raise ValueError('CLI error · private log')
            if query=='C3':
                raise TimeoutError()
            if query=='C4':
                return dict(devices={})
            if query=='C5':
                return reply('C77')
            return reply(query)
        self.answer = answer
        result = native.find_devices(['C1','C2','C3','C4','C5','C6'])
        self.assertEqual([r['status'] for r in result['results']],
                         ['ok','error','timeout','not_found','error','ok'])
        self.assertEqual(set(result['devices']),{'C1','C6'})
        self.assertNotIn('private log',str(result))
        self.assertTrue(result['partial'] and result['timed_out'])
        self.assertEqual(self.calls.count('session'),1)

    def test_conflicting_code_is_quarantined(self):
        self.answer = lambda q: reply('C1',q)
        result = native.find_devices(['EX100QDR','EX100CDR'])
        self.assertEqual(result['conflicts'],['C1'])
        self.assertFalse(result['devices'])
        self.assertTrue(all(r['status']=='conflict' and not r['codes'] for r in result['results']))

    def test_killed_cli_stops_without_replay(self):
        def answer(query):
            if query=='C1':
                return reply('C1')
            raise ValueError('invoke timed out') from TimeoutExpired('invoke',2)
        self.answer = answer
        result = native.find_devices(['C1','C2','C3'],per_query_s=2)
        self.assertEqual([r['status'] for r in result['results']],['ok','timeout','skipped'])
        self.assertEqual(self.calls,['open','ready','invoke','invoke','session'])
        self.assertEqual(self.process_timeout,2)
        self.assertFalse(self.manifest.exists())

    def test_server_reports_a_request_may_still_be_running(self):
        def answer(query):
            if query=='C1':
                return reply(query)
            raise native.driver.RequestTimeout('diagnostic')
        self.answer = answer
        result = native.find_devices(['C1','C2','C3'])
        self.assertEqual(self.calls,['open','ready','invoke','invoke','session'])
        self.assertEqual(result['stop_reason'],'request_timeout')
        self.assertEqual([r['status'] for r in result['results']],['ok','timeout','skipped'])
        self.assertEqual(list(result['devices']),['C1'])
        self.assertEqual(result['pending_queries'],['C2','C3'])
        self.assertNotIn('diagnostic',str(result))

    def test_deadline_discards_late_reply(self):
        def answer(query):
            self.now += 3
            return reply(query)
        self.answer = answer
        result = native.find_devices(['C1','C2','C3'],timeout_s=5)
        self.assertEqual(list(result['devices']),['C1'])
        self.assertEqual([r['status'] for r in result['results']],['ok','timeout','skipped'])
        self.assertEqual(self.process_timeout,2)
        self.assertEqual(self.calls[-1],'session')

    def test_item_deadline_preserves_next_query(self):
        def answer(query):
            if query=='C1':
                self.now += 3
            return reply(query)
        self.answer = answer
        result = native.find_devices(['C1','C2'],timeout_s=10,per_query_s=2)
        self.assertEqual(list(result['devices']),['C2'])
        self.assertEqual([r['status'] for r in result['results']],['timeout','ok'])

    def test_denial_approval_and_unexpected_error_propagate_after_close(self):
        for exc in (security.AccessDenied,security.ApprovalRequired,PermissionError,RuntimeError):
            self.calls.clear()
            def answer(query):
                raise exc('stop')
            self.answer = answer
            with self.assertRaises(exc):
                native.find_devices(['C1','C2'])
            self.assertEqual(self.calls,['open','ready','invoke','session'])
            self.assertFalse(self.manifest.exists())

    def test_unverified_session_never_invoked_or_closed(self):
        self.driver.side_effect = None
        self.driver.return_value = dict(sessionId='foreign',path='different')
        with self.assertRaisesRegex(ValueError,'归属'):
            native.find_devices(['C1'])
        self.assertEqual(self.driver.call_count,1)

    def test_changed_document_stops_and_closes(self):
        for bad in (dict(error='Unexpected schematic'),dict(devices={},board=False)):
            self.calls.clear()
            self.answer = lambda q: bad
            with self.assertRaisesRegex(ValueError,'隔离会话'):
                native.find_devices(['C1','C2'])
            self.assertEqual(self.calls,['open','ready','invoke','session'])

    def test_stage_dispatch(self):
        from reda.model import stage_tools
        from reda.pipeline import stages
        root = Path(os.environ['REDA_CONFIG_HOME'])
        stages.init(root)
        data = stage_tools.execute(root,'P3','find_devices',dict(queries='["C100","C100"]'))
        self.assertEqual(data['unique'],1)
        self.assertEqual(self.calls,['open','ready','invoke','session'])

    def test_reject_invalid_batch_before_launch(self):
        for queries in ([],['C1']*33,['C1',True],[''],['https://example.invalid'],['a\nb'],
                        ['api-key'],['TOKEN'],['../a'],['a'*81],{'session':'other'},'C1'):
            with self.subTest(queries=queries),self.assertRaises(ValueError):
                native.find_devices(queries)
        for value in (True,0,181,float('nan'),'1'):
            with self.assertRaises(ValueError):
                native.find_devices(['C1'],timeout_s=value)
        self.driver.assert_not_called()

    def test_legacy_lookup_receipt_and_timeout_unchanged(self):
        self.assertEqual(native.lookup(' C100 '),reply('C100'))
        self.assertEqual(self.calls,['open','invoke','session'])
        self.assertEqual((self.open_timeout,self.cli_timeout,self.process_timeout),(75,90000,105))
