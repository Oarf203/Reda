"""Offline replay of chronological, compact turn receipts."""
from copy import deepcopy
import json
import unittest

from reda.caba.turn_progress import assess
from reda.core.pagination import page


def step(tool, result, status='completed', **metadata):
    return dict(tool=tool, status=status, result=result, **metadata)


class TurnProgress(unittest.TestCase):
    def test_empty_and_replay_have_no_side_effects_or_payload(self):
        self.assertEqual(assess([])['action'], 'continue')
        rows = [step('private-tool', dict(value='私有正文', missing=['私有目标']),
                     targets=['private-file'], query='private-query'),
                step('private-tool', dict(error='私有错误'), 'error', code='private-code')]
        original = deepcopy(rows)
        report = assess(rows)
        self.assertEqual(assess(json.loads(json.dumps(rows))), report)
        self.assertEqual(rows, original)
        self.assertFalse(report['authorized'])
        self.assertFalse({'status', 'verdict', 'verified', 'proof'} & report.keys())
        self.assertTrue(all(type(v) in (int, bool, str) for v in report.values()))
        self.assertRegex(report['reason'], r'^[a-z_]{1,24}$')
        self.assertNotRegex(json.dumps(report, ensure_ascii=False), '私有|private')
        self.assertEqual(assess(rows[:1])['new_evidence'], 1)

    def test_repeated_numeric_value_ignores_cost_order_and_handles(self):
        rows = [step('python_calc', dict(value=3, stats=dict(at=10), query_id='one'))]
        for i in range(1, 5):
            rows.append(step('python_calc', dict(query_id=str(i), stats=dict(at=i),
                        value=3.0, evidence_id=str(i), elapsed_ms=i, timestamp=i),
                        ms=i, parallel=True, attempts=i, args=dict(code=str(i))))
        self.assertEqual(assess(rows[:2])['action'], 'continue')
        self.assertEqual(assess(rows[:3])['action'], 'redirect')
        report = assess(rows)
        self.assertEqual((report['action'], report['stagnant']), ('stop', 4))
        self.assertEqual((report['new_evidence'], report['evidence_count']), (0, 1))
        self.assertEqual(report['cycle_length'], 1)
        changed = assess(rows + [step('python_calc', dict(value=0))])
        self.assertEqual((changed['action'], changed['new_evidence'], changed['stagnant']),
                         ('continue', 1, 0))

    def test_handles_and_errors_never_add_observations(self):
        rows = [step('query_detail', dict(query_id=str(i), ms=i, time=i)) for i in range(2)]
        rows += [step('draft_edit', dict(error='x', value=1)),
                 step('draft_edit', dict(path='a'), 'failed'),
                 step('file_read', dict(sha256='new'), 'stale'),
                 step('board_query', dict(boards=[]), 'no_match')]
        report = assess(rows)
        self.assertEqual((report['action'], report['evidence_count']), ('stop', 0))
        self.assertEqual((report['stagnant'], report['errors']), (len(rows), 4))
        self.assertGreater(report['unresolved'], 0)
        self.assertEqual(assess(rows + [step('file_read', dict(excerpt='ok'))])['action'], 'continue')

    def test_failure_recovery_and_unrelated_errors_without_a_cycle(self):
        rows = [step(name, dict(error='x'), 'error') for name in
                ('file_read', 'read_input', 'board_query', 'draft_read')]
        report = assess(rows)
        self.assertEqual((report['action'], report['reason'], report['cycle_length']),
                         ('stop', 'no_gain', 0))
        recovered = assess(rows + [step('file_read', dict(excerpt='ok'))])
        self.assertEqual((recovered['action'], recovered['unresolved']), ('continue', 3))

    def test_failed_device_rows_do_not_turn_cached_hits_into_new_evidence(self):
        bad = dict(status='timeout', error='x', query='A', codes=[])
        hit = dict(status='ok', query='B', codes=['C1'])
        rows = [step('find_devices', dict(results=[bad], pending_queries=['A']))]
        self.assertEqual(assess(rows)['evidence_count'], 0)
        for i in range(5):
            results = [dict(bad, error=str(i)), dict(hit, from_query_id=str(i))]
            rows.append(step('find_devices', dict(results=results, query_id=str(i), pending_queries=['A'])))
        report = assess(rows)
        self.assertEqual((report['action'], report['evidence_count'], report['unresolved']),
                         ('stop', 1, 1))
        rows.append(step('find_devices', dict(results=[hit, dict(status='ok', codes=['C2'])])))
        self.assertEqual(assess(rows)['action'], 'continue')

    def test_abab_and_chained_one_based_reuse(self):
        a = step('shared_status', dict(records=[dict(key='V', version=1)]))
        b = step('lookup_record', dict(value=1), targets=['V'])
        rows = [a, b, dict(a, reused=True, reused_from=1, result={}),
                dict(b, reused=True, reused_from=2, result=dict(value=99))]
        report = assess(rows)
        self.assertEqual((report['action'], report['cycle_length']), ('redirect', 2))
        self.assertEqual((report['new_evidence'], report['evidence_count'], report['reused']),
                         (0, 2, 2))
        rows += [dict(a, reused=True, reused_from=3), dict(b, reused=True, reused_from=4)]
        report = assess(rows)
        self.assertEqual((report['action'], report['cycle_length']), ('stop', 2))
        for index in (0, -1, 45, True, None):
            self.assertEqual(assess([dict(b, reused=True, reused_from=index)])['new_evidence'], 0)

    def test_cycle_needs_a_repeated_result_and_can_be_longer_than_two(self):
        a = step('engineering_search', dict(query_id='A', local=[1]))
        b = step('file_search', dict(matches=[dict(path='x')]))
        c = step('python_calc', dict(value=1))
        again = dict(a, result=dict(query_id='B', local=[1]))
        self.assertEqual(assess([a, b, again, b])['cycle_length'], 2)
        report = assess([a, b, c, again, b, c])
        self.assertEqual((report['action'], report['cycle_length']), ('redirect', 3))
        for changed in (dict(b, result=dict(matches=[dict(path='y')])), dict(b, targets=['new'])):
            report = assess([a, b, again, changed])
            self.assertEqual((report['action'], report['cycle_length']), ('continue', 0))

    def test_progress_in_pages_and_targets_even_with_identical_text(self):
        for rows in (
            [step('query_detail', page('x'*7200, 'digest', i*1200)) for i in range(6)],
            [step('read_input', dict(file='a', start_byte=i, end_byte=i+1, excerpt='x',
                  next=dict(excerpt='token'))) for i in range(6)],
            [step('board_query', dict(page=dict(field='matches', start=0, end=0),
                  fragment=dict(offset=i, text='x'))) for i in range(6)],
            [step('file_read', dict(sha256='digest'), targets=[str(i)]) for i in range(6)],
            [step('board_query', dict(boards=[dict(match_count=1)]), query=f'U{i}') for i in range(6)],
        ):
            with self.subTest(tool=rows[0]['tool']):
                report = assess(rows)
                self.assertEqual((report['action'], report['evidence_count']), ('continue', len(rows)))
        same = [step('read_input', dict(excerpt='x', end_byte=1, next=dict(excerpt=str(i))))
                for i in range(5)]
        self.assertEqual(assess(same)['action'], 'stop')

    def test_board_query_aliases_and_replayed_pages_stall(self):
        rows = [step('board_query', dict(boards=[dict(file='a', cached=bool(i))],
                     page=dict(field='matches', start=0, end=2, total=8),
                     next=dict(matches=str(i))), query=query)
                for i, query in enumerate(['U1', ' u1', 'U1 ', 'u1', ' U1 '])]
        self.assertEqual(assess(rows)['evidence_count'], 1)
        self.assertEqual(assess(rows)['action'], 'stop')
        rows.append(step('board_query', dict(boards=[dict(file='a')],
                         page=dict(field='matches', start=2, end=4, total=8)), query='U1'))
        self.assertEqual(assess(rows)['action'], 'continue')

    def test_successful_writes_break_stagnation_but_lookups_and_noops_do_not(self):
        read = step('file_read', dict(sha256='old'))
        for write in (step('draft_edit', dict(sha256='new')),
                      step('request_change', dict(id='one'), 'proposed'),
                      step('publish_record', dict(key='V', version=1)),
                      step('draw_draft', dict(file='a.svg', sha256='digest'), 'UNVERIFIED')):
            with self.subTest(tool=write['tool']):
                report = assess([write] + [read]*5 + [write])
                self.assertEqual((report['action'], report['stagnant'], report['cycle_length']),
                                 ('continue', 0, 0))
                self.assertEqual(report['new_evidence'], 0)
        for row in (step('draft_repair', dict(changed=False), 'PASS'),
                    step('find_devices', dict(results=[dict(codes=['C1'])]))):
            self.assertEqual(assess([row]*5)['action'], 'stop')

    def test_outstanding_counts_are_replaced_per_target_and_not_recounted_on_reuse(self):
        a = step('engineering_decide', dict(blockers=['a', 'b'], questions=['b']), targets=['A'])
        b = step('engineering_decide', dict(counts=dict(missing=3)), targets=['B'])
        rows = [a, b, dict(a, reused=True, reused_from=1)]
        self.assertEqual(assess(rows)['unresolved'], 5)
        rows.append(dict(a, result=dict(blockers=[])))
        self.assertEqual(assess(rows)['unresolved'], 3)
        rows.append(dict(b, result=dict(counts=dict(missing=0))))
        self.assertEqual(assess(rows)['unresolved'], 0)
        rows.append(step('shared_status', dict(changes=[dict(status='proposed'), dict(status='closed')])))
        self.assertEqual(assess(rows)['unresolved'], 1)
        rows.append(step('shared_status', dict(truncated=True, changes=[], open_change_count=4)))
        self.assertEqual(assess(rows)['unresolved'], 4)

    def test_four_native_memory_lookups_remain_answerable(self):
        # Distinct searches can all return the same empty page in the wire loop.
        rows = [step('memory_search', dict(matches=0, results=[], next_offset=None))]*4
        self.assertNotEqual(assess(rows)['action'], 'stop')
