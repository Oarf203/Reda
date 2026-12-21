"""CABA session persistence in isolated, disposable projects."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

from reda.caba import ledger
from reda.core.database import session


class Ledger(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.project = self.root / '工程 #1'
        self.project.mkdir()
        self.path = self.project / '.pipeline/caba.sqlite3'
        self.payload = {'goals': [{'kind': 'inspect_local_copper'}]}
        self.cost = {'compute': 1}
        self.receipt = dict(execution_id='e', proposal_id='p', receipt_id='rc',
                            history={'key': 'copper', 'outcome': 'unknown'})

    def start(self, budget=None):
        return ledger.start(self.project, 'r', 's', self.payload, budget)

    def begin(self, execution='e'):
        return ledger.begin(self.project, 'r', execution, 'p', self.cost)

    def finish(self):
        return ledger.finish(self.project, 'r', 'e', self.receipt, self.cost)

    def events(self):
        with session(self.path, readonly=True) as db:
            return [kind for (kind,) in db.execute('SELECT kind FROM events ORDER BY seq')]

    def test_absent_reads_and_invalid_transitions_do_not_create(self):
        for existing in (False, True):
            if existing:
                self.path.parent.mkdir()
            self.assertEqual(ledger.recent(self.project), [])
            self.assertEqual(ledger.history(self.project), [])
            for call in (ledger.get, ledger.pause):
                with self.assertRaises(ValueError):
                    call(self.project, 'r')
            with self.assertRaises(ValueError):
                ledger.resume(self.project, 'r', 's')
            with self.assertRaises(ValueError):
                self.begin()
            with self.assertRaises(ValueError):
                self.finish()
            self.assertEqual(self.path.parent.exists(), existing)
            self.assertFalse(self.path.exists())

    def test_readonly_snapshot_and_start_replay(self):
        initial = self.start({'compute': 2})
        self.assertEqual(initial['status'], 'running')
        self.assertEqual(initial['payload'], self.payload)
        self.assertEqual(initial['receipts'], [])
        self.assertIsNone(initial['pending'])
        self.begin()
        done = self.finish()
        self.assertEqual(done, self.start({'compute': 2}))
        for snap, payload, budget in [('other', self.payload, {'compute': 2}),
                                      ('s', {}, {'compute': 2}), ('s', self.payload, {})]:
            with self.assertRaises(ValueError):
                ledger.start(self.project, 'r', snap, payload, budget)
        before = self.path.read_bytes(), self.path.stat().st_mtime_ns
        done['payload'].clear()
        done['receipts'][0].clear()
        self.assertEqual(ledger.get(self.project, 'r')['payload'], self.payload)
        self.assertEqual(ledger.history(self.project), [self.receipt['history']])
        self.assertEqual(ledger.recent(self.project)[0]['spent'], self.cost)
        self.assertEqual(before, (self.path.read_bytes(), self.path.stat().st_mtime_ns))
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        self.assertEqual(self.events(), ['start', 'begin', 'finish'])

    def test_crash_pause_manual_settlement_and_snapshot(self):
        self.start()
        # Simulate process death between the durable intent and a returned result.
        subprocess.run([sys.executable, '-B', '-X', 'utf8', '-c',
                        "import os, sys; from reda.caba import ledger; "
                        "ledger.begin(sys.argv[1], 'r', 'e', 'p', {'compute':1}); os._exit(0)",
                        str(self.project)], check=True, cwd=Path(__file__).resolve().parents[1])
        pending = dict(execution_id='e', proposal_id='p', cost=self.cost)
        self.assertEqual(self.start()['pending'], pending)
        self.assertEqual(ledger.recent(self.project)[0]['pending'], pending)
        self.assertEqual(ledger.history(self.project), [])
        for execution in ('e', 'e2'):
            with self.assertRaises(ValueError):
                self.begin(execution)
        for _ in range(2):
            view = ledger.pause(self.project, 'r')
            self.assertEqual(view['pending'], pending)
            self.assertEqual(view['status'], 'paused')
        with self.assertRaises(ValueError):
            ledger.resume(self.project, 'r', 's')
        with self.assertRaises(ValueError):
            ledger.finish(self.project, 'r', 'other', {'ok': True}, self.cost)
        done = self.finish()
        self.assertEqual(done['status'], 'paused')
        self.assertIsNone(done['pending'])
        with self.assertRaises(ValueError):
            self.begin('e2')
        with self.assertRaises(ValueError):
            ledger.resume(self.project, 'r', 'other')
        for _ in range(2):
            self.assertEqual(ledger.resume(self.project, 'r', 's')['status'], 'running')
        self.assertEqual(self.events(), ['start', 'begin', 'pause', 'finish', 'resume'])

    def test_replay_conflict_and_stale_finish_during_next_execution(self):
        self.start()
        self.begin()
        done = self.finish()
        self.assertEqual(self.finish(), done)
        with self.assertRaises(ValueError):
            self.begin()
        for receipt, cost in [(dict(self.receipt, changed=True), self.cost),
                              (self.receipt, {'compute': 0})]:
            with self.assertRaises(ValueError):
                ledger.finish(self.project, 'r', 'e', receipt, cost)
        next_view = self.begin('next')
        self.assertEqual(self.finish(), next_view)
        for receipt in (self.receipt, {'run_id': 'other'}, {'proposal_id': 'another'},
                        {'receipt_id': 'rc'}):
            with self.assertRaises(ValueError):
                ledger.finish(self.project, 'r', 'next', receipt, self.cost)
        self.assertEqual(ledger.get(self.project, 'r'), next_view)
        self.assertEqual(self.events(), ['start', 'begin', 'finish', 'begin'])

    def test_five_limits_reservation_release_and_actual_overrun(self):
        limits = dict(minutes=2, money=0.3, delay_s=4, compute=8, tokens=30)
        self.start({'limits': limits, 'attempts': 10})
        for key, limit in limits.items():
            with self.subTest(key=key), self.assertRaises(ValueError):
                ledger.begin(self.project, 'r', 'e', 'p', {key: limit + 1})
        view = ledger.begin(self.project, 'r', 'e', 'p', limits)
        self.assertEqual(view['reserved'], limits)
        self.assertEqual(view['spent'], {})
        with self.assertRaises(ValueError):
            self.finish()
        self.assertEqual(ledger.get(self.project, 'r'), view)
        actual = dict(limits, money=0.1, compute=0)
        done = ledger.finish(self.project, 'r', 'e', self.receipt, actual)
        self.assertEqual(done['reserved'], {})
        self.assertEqual(done['spent'], actual)
        ledger.begin(self.project, 'r', 'e2', 'p2', {'money': 0.2, 'compute': 8})
        done = ledger.finish(self.project, 'r', 'e2', {'ok': True}, {'money': 0.2, 'compute': 9})
        self.assertEqual(done['spent'], dict(limits, compute=9))
        self.assertIsNone(done['pending'])
        with self.assertRaises(ValueError):
            ledger.begin(self.project, 'r', 'e3', 'p3', {'compute': 0})

    def test_missing_limit_and_attempt_cap(self):
        self.start({'limits': {'compute': 1}, 'attempts': 1})
        with self.assertRaises(ValueError):
            ledger.begin(self.project, 'r', 'e', 'p', {'money': 1})
        self.begin()
        ledger.finish(self.project, 'r', 'e', self.receipt, {'compute': 0})
        with self.assertRaises(ValueError):
            self.begin('other')

    def test_scales_do_not_override_limits(self):
        self.start(dict(limits=dict(compute=1, money=0), scales=dict(money=1, minutes=1)))
        with self.assertRaises(ValueError):
            ledger.begin(self.project, 'r', 'e', 'p', dict(compute=1, minutes=2, money=1))
        estimate = dict(compute=1, minutes=2)
        ledger.begin(self.project, 'r', 'e', 'p', estimate)
        done = ledger.finish(self.project, 'r', 'e', self.receipt, estimate)
        self.assertEqual(done['spent'], estimate)
        with self.assertRaises(ValueError):
            self.begin('another')

    def test_racing_distinct_executions_have_one_reservation(self):
        self.start({'compute': 1})
        barrier = Barrier(4)

        def reserve(execution):
            barrier.wait(timeout=10)
            try:
                return self.begin(execution)['pending']
            except ValueError:
                return None

        with ThreadPoolExecutor(max_workers=4) as pool:
            claims = list(filter(None, pool.map(reserve, ['a', 'b', 'c', 'd'])))
        self.assertEqual(claims, [ledger.get(self.project, 'r')['pending']])
        self.assertEqual(self.events(), ['start', 'begin'])
        self.assertEqual(claims[0]['cost'], self.cost)

    def test_invalid_cost_json_and_approvals(self):
        bad = [{'compute': value} for value in (True, '0', None, -1, 1e13, float('nan'), float('inf'))]
        bad.extend([{'cpu': 1}, []])
        for budget in bad + [{'limits': None}, {'limits': {}, 'typo': 1}]:
            with self.subTest(budget=budget), self.assertRaises(ValueError):
                self.start(budget)
        for data in ({'bad': float('nan')}, {'a': [{'approval': 'grant'}]}, {'b': {1}}, []):
            with self.assertRaises(ValueError):
                ledger.start(self.project, 'r', 's', data)
        self.assertFalse(self.path.exists())
        self.start()
        for cost in bad + [{}, None]:
            with self.assertRaises(ValueError):
                ledger.begin(self.project, 'r', 'e', 'p', cost)
        pending = self.begin()
        for cost in bad + [{}, None]:
            with self.assertRaises(ValueError):
                ledger.finish(self.project, 'r', 'e', self.receipt, cost)
        for data in ({}, {'approval_id': 'grant'}, {'x': {'authorized': True}}):
            with self.assertRaises(ValueError):
                ledger.finish(self.project, 'r', 'e', data, self.cost)
        self.assertEqual(ledger.get(self.project, 'r'), pending)

    def test_tool_coordinates_round_trip_as_json_arrays(self):
        self.start()
        self.begin()
        with self.assertRaises(ValueError):
            ledger.finish(self.project, 'r', 'e', {'raw': ({'approval': 'grant'},)}, self.cost)
        self.receipt['raw'] = {'points': [(40, 100), (350, 100)]}
        done = self.finish()
        self.assertEqual(done['receipts'][0]['raw']['points'], [[40, 100], [350, 100]])
        self.assertEqual(ledger.finish(self.project, 'r', 'e', done['receipts'][0], self.cost), done)

    def test_rollback_between_mutation_and_event(self):
        initial = self.start()
        with patch.object(ledger, '_event', side_effect=RuntimeError), self.assertRaises(RuntimeError):
            self.begin()
        self.assertEqual(ledger.get(self.project, 'r'), initial)
        pending = self.begin()
        with patch.object(ledger, '_event', side_effect=RuntimeError), self.assertRaises(RuntimeError):
            self.finish()
        self.assertEqual(ledger.get(self.project, 'r'), pending)
        self.assertEqual(ledger.history(self.project), [])
        self.finish()
        self.assertEqual(self.events(), ['start', 'begin', 'finish'])

    def test_concurrent_start_begin_and_finish(self):
        def race(call):
            barrier = Barrier(6)
            def worker(_):
                barrier.wait(timeout=10)
                try:
                    return call()
                except ValueError as exc:
                    return exc
            with ThreadPoolExecutor(max_workers=6) as pool:
                return list(pool.map(worker, range(6)))

        self.assertTrue(all(isinstance(v, dict) for v in race(self.start)))
        outcomes = race(self.begin)
        self.assertEqual(sum(isinstance(v, dict) for v in outcomes), 1, outcomes)
        completed = race(self.finish)
        self.assertEqual(completed, [ledger.get(self.project, 'r')] * 6)
        self.assertEqual(completed[0]['spent'], self.cost)
        self.assertEqual(completed[0]['receipts'], [self.receipt])
        self.assertEqual(self.events(), ['start', 'begin', 'finish'])

    def test_recent_and_history_across_runs_and_projects(self):
        self.start()
        self.begin()
        ledger.start(self.project, 'r2', 's2', {'history': {'forged': True}})
        self.assertEqual([v['run_id'] for v in ledger.recent(self.project)], ['r2', 'r'])
        self.finish()
        self.assertEqual([v['run_id'] for v in ledger.recent(self.project)], ['r', 'r2'])
        ledger.begin(self.project, 'r2', 'e', 'other', self.cost)
        rows = [{'key': 'one'}, {'key': 'two'}]
        receipt = {'history': [rows[0], None, rows[1]]}
        ledger.finish(self.project, 'r2', 'e', receipt, self.cost)
        self.assertEqual(ledger.history(self.project), [self.receipt['history'], *rows])
        self.assertEqual(ledger.get(self.project, 'r')['receipts'], [self.receipt])
        self.assertEqual(ledger.history(self.root), [])
        self.assertEqual(ledger.recent(self.root), [])

    def test_reject_hardlinked_database_and_sidecars(self):
        self.path.parent.mkdir()
        outside = self.root / 'other'
        outside.write_bytes(b'untouched')
        for suffix in ('', '-journal', '-wal', '-shm'):
            target = self.path.with_name(self.path.name + suffix)
            target.hardlink_to(outside)
            with self.subTest(suffix=suffix):
                for call in (self.start, lambda: ledger.recent(self.project),
                             lambda: ledger.history(self.project)):
                    with self.assertRaisesRegex(ValueError, '路径'):
                        call()
                self.assertEqual(outside.read_bytes(), b'untouched')
            target.unlink()

    def test_reject_redirected_pipeline(self):
        outside = self.root / 'outside'
        outside.mkdir()
        if sys.platform == 'win32':
            # Junctions exercise the Windows reparse-point check without requiring
            # elevated symlink privileges or Developer Mode.
            subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command',
                            "New-Item -ItemType Junction -Path '.pipeline' "
                            "-Target (Resolve-Path -LiteralPath '../outside').Path "
                            "-ErrorAction Stop | Out-Null"], cwd=self.project,
                           creationflags=subprocess.CREATE_NO_WINDOW, check=True)
            self.addCleanup(self.path.parent.rmdir)
        else:
            self.path.parent.symlink_to(outside, target_is_directory=True)
        self.assertEqual(self.path.parent.resolve(), outside.resolve())
        for call in (self.start, lambda: ledger.get(self.project, 'r'),
                     lambda: ledger.recent(self.project), lambda: ledger.history(self.project)):
            with self.assertRaisesRegex(ValueError, '路径'):
                call()
        self.assertEqual(list(outside.iterdir()), [])
