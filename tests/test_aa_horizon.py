"""Offline, advisory AA-25..28 scheduling and V compatibility."""
from copy import deepcopy
from itertools import combinations
import json
import unittest

from reda.caba import decision, horizon, planner


def claim(key, *parents, hard=True, status='unknown', mass=1):
    return dict(id=key, requires=list(parents), hard=hard, status=status, mass=mass)


def experiment(key, cost, *ids):
    return dict(id=key, cost=cost, claim_ids=list(ids))


class Selection(unittest.TestCase):
    def test_lookahead_beats_cheapest_first_when_chain_fits(self):
        cells = [claim('quick', mass=3), claim('setup', hard=False), claim('critical', 'setup', mass=9)]
        tests = [experiment('quick', 1, 'quick'), experiment('measure', 2, 'critical'),
                 experiment('prepare', 2, 'setup')]
        plan = horizon.schedule(cells, tests, 4)
        self.assertEqual(plan['selected'], 'prepare')
        self.assertEqual(plan['sequence'], ['prepare', 'measure'])
        self.assertEqual(plan['steps'][1]['requires'], ['setup'])
        self.assertEqual(plan['blocked_by'], {'critical': ['setup']})
        self.assertEqual(plan['remaining'], 0)
        self.assertFalse(plan['truncated'])
        self.assertFalse(plan['authorized'])
        self.assertIsNone(plan['stop'])
        self.assertNotIn('probability', json.dumps(plan))
        self.assertEqual(horizon.schedule(cells, tests, 3)['sequence'], ['quick', 'prepare'])

    def test_coverage_matches_subset_oracle_and_does_not_double_count(self):
        cells = [claim(k, mass=i) for i, k in enumerate('abcd', 1)]
        tests = [experiment('ab', 2, 'a', 'a', 'b'), experiment('bc', 2, 'b', 'c'),
                 experiment('ad', 2, 'a', 'd'), experiment('abc', 3, 'a', 'b', 'c'),
                 experiment('d', 3, 'd')]
        for budget in range(9):
            options = []
            for size in range(len(tests) + 1):
                for subset in combinations(tests, size):
                    spent = sum(t['cost'] for t in subset)
                    ids = {k for t in subset for k in t['claim_ids']}
                    if spent <= budget:
                        mass = sum(c['mass'] for c in cells if c['id'] in ids)
                        options.append((mass, len(ids), -spent, -size))
            plan = horizon.schedule(cells, tests, budget)
            covered = [k for s in plan['steps'] for k in s['claim_ids']]
            self.assertEqual(len(set(covered)), len(covered))
            self.assertEqual((sum(s['gain'][1] for s in plan['steps']), len(covered),
                              -plan['total_cost'], -len(plan['steps'])), max(options))
            self.assertEqual(plan['remaining'], budget - plan['total_cost'])

    def test_hard_priority_and_free_experiments(self):
        cells = [claim('hard'), claim('soft', hard=False, mass=999)]
        tests = [experiment('free', 0, 'soft'), experiment('required', 1, 'hard')]
        self.assertEqual(horizon.schedule(cells, tests, 1)['sequence'], ['required', 'free'])
        self.assertEqual(horizon.schedule(cells, tests, 0)['sequence'], ['free'])
        self.assertEqual(horizon.schedule(cells, tests[1:], 0)['stop'], 'budget_exhausted')

    def test_partial_target_cannot_supply_its_own_prerequisite(self):
        cells = [claim('a'), claim('b', 'a')]
        together = experiment('both', 1, 'a', 'b')
        plan = horizon.schedule(cells, [together], 10)
        self.assertEqual(plan['sequence'], ['both'])
        self.assertEqual(plan['steps'][0]['claim_ids'], ['a'])
        plan = horizon.schedule(cells, [together, experiment('a', 1, 'a')], 2)
        self.assertEqual(plan['sequence'], ['a', 'both'])
        self.assertEqual(plan['steps'][1]['claim_ids'], ['b'])

    def test_fractional_budget_replay_and_stable_ties(self):
        cells = [claim('a'), claim('b', 'a'), claim('c', 'a')]
        tests = [experiment('y', .2, 'b', 'c'), experiment('x', .2, 'c', 'b'),
                 experiment('start', .1, 'a')]
        before = deepcopy((cells, tests))
        plan = horizon.schedule(cells, tests, .3)
        self.assertEqual(before, (cells, tests))
        self.assertEqual(plan['sequence'], ['start', 'x'])
        self.assertEqual(plan['total_cost'], .3)
        self.assertEqual(plan['remaining'], 0)
        self.assertEqual(plan, horizon.schedule(cells[::-1], tests[::-1], .3))
        self.assertEqual(plan, json.loads(json.dumps(plan, allow_nan=False)))

    def test_larger_search_reports_pruning_and_respects_budget(self):
        cells = [claim(str(i)) for i in range(16)]
        tests = [experiment(str(i), 1, str(i)) for i in range(16)]
        plan = horizon.schedule(cells, tests, 5)
        self.assertTrue(plan['truncated'])
        self.assertEqual(len(set(plan['sequence'])), 5)
        self.assertEqual(plan['total_cost'], 5)

    def test_independent_tests_that_fit_do_not_require_pruning(self):
        cells = [claim(str(i)) for i in range(256)]
        tests = [experiment(str(i), 10**13, str(i)) for i in range(256)]
        plan = horizon.schedule(cells, tests, 256 * 10**13)
        self.assertFalse(plan['truncated'])
        self.assertEqual(len(plan['sequence']), 256)
        self.assertEqual(plan['remaining'], 0)

    def test_no_choices_and_invalid_data(self):
        cells = [claim('a'), claim('b', 'a')]
        self.assertEqual(horizon.schedule(cells, [], 1)['stop'], 'no_candidates')
        self.assertEqual(horizon.schedule(cells, [experiment('child', 1, 'b')], 1)['stop'],
                         'missing_evidence')
        done = horizon.schedule([claim('ok', status='supported')], [], 0)
        self.assertIsNone(done['selected'])
        self.assertEqual(done['stop'], 'satisfied')
        for bad in (True, -1, float('inf'), float('nan'), '1'):
            with self.assertRaises(ValueError):
                horizon.schedule(cells, [], bad)
            with self.assertRaises(ValueError):
                horizon.schedule(cells, [experiment('x', bad, 'a')], 1)
            with self.assertRaises(ValueError):
                horizon.schedule([claim('a', mass=bad)], [], 1)
        for bad in ([claim('a', 'b')], [claim('a', 'a')], [claim('a', 'b'), claim('b', 'a')],
                    [claim('a', hard=1)], [claim('a', status='ok')], cells + cells):
            with self.assertRaises(ValueError):
                horizon.schedule(bad, [], 1)
        for bad in ([experiment('x', 1, 'other')], [experiment('x', 1)],
                    [experiment('x', 1, 'a')] * 2):
            with self.assertRaises(ValueError):
                horizon.schedule(cells, bad, 1)


class ConflictsAndReplay(unittest.TestCase):
    def test_group_shared_roots_and_keep_repair_separate(self):
        cells = [claim('a', hard=False), claim('b', status='refuted', hard=False),
                 claim('join', 'b', 'a'), claim('end', 'a', 'join')]
        tests = [experiment('check', 1, 'a', 'b'), experiment('later', 1, 'join')]
        plan = horizon.schedule(cells, tests, 2)
        self.assertEqual(plan['conflict_sets'], [
            dict(roots=['a', 'b'], blockers=['end', 'join'], verify=['a'], repair=['b'])])
        self.assertEqual(plan['sequence'], ['check'])
        self.assertEqual(plan['steps'][0]['repair_mass'], 1)
        self.assertEqual(plan['steps'][0]['gain'], [0, 1])
        self.assertEqual(plan['repair'], ['b'])

    def test_exact_snapshot_failure_does_not_relabel_or_charge(self):
        tests = [experiment('x', 1, 'a'), experiment('alt', 2, 'a')]
        failed = dict(snapshot='s', experiment_id='x', outcome='failed', cost=100)
        def run(*rows, snapshot='s'):
            return horizon.schedule([claim('a')], tests, 2, history=rows, snapshot=snapshot)

        plan = run(failed, failed, dict(failed, outcome='unknown'))
        self.assertEqual(plan['failure_memory'], ['x'])
        self.assertEqual(plan['sequence'], ['alt'])
        self.assertEqual(plan['verify'], ['a'])
        self.assertEqual(plan['total_cost'], 2)
        self.assertEqual(run(failed, snapshot='other')['selected'], 'x')
        self.assertEqual(run(failed, dict(failed, outcome='supported'))['selected'], 'x')
        self.assertEqual(run(dict(failed, snapshot=''), snapshot='')['selected'], 'x')
        self.assertEqual(run(dict(failed, claim_ids=['other']))['selected'], 'x')
        self.assertEqual(run(dict(failed, context_digest='other'))['selected'], 'x')

    def test_incremental_change_propagates_and_only_forgets_affected_failures(self):
        cells = [claim('a', status='supported'), claim('b', 'a', status='supported'),
                 claim('c', 'a', 'b', status='refuted'), claim('unrelated'),
                 claim('unchanged', status='supported')]
        tests = [experiment(k, 1, k) for k in ('a', 'b', 'c', 'unrelated', 'unchanged')]
        events = [dict(snapshot='s', experiment_id=k, outcome='refuted') for k in ('c', 'unrelated')]
        events += [dict(snapshot='s', invalidated=['a']), dict(snapshot='old', invalidated=['unchanged'])]
        before = deepcopy((cells, tests, events))
        plan = horizon.schedule(cells, tests, 10, history=events, snapshot='s')
        self.assertEqual(horizon.invalidate(cells, ['a']), ['a', 'b', 'c'])
        self.assertEqual(plan['invalidated'], ['a', 'b', 'c'])
        self.assertEqual(plan['failure_memory'], ['unrelated'])
        self.assertEqual(plan['repair'], [])
        self.assertEqual(plan['sequence'], ['a', 'b', 'c'])
        self.assertEqual(before, (cells, tests, events))
        events.append(events[0])
        self.assertEqual(horizon.schedule(cells, tests, 10, history=events, snapshot='s')['sequence'],
                         ['a', 'b'])

    def test_v_plan_is_unchanged_and_accepts_the_same_grouping(self):
        cells = [claim('a', hard=False), claim('b', 'a')]
        data = [dict(c, target=c['id'], criterion='check', condition='rated') for c in cells]
        review = decision.evaluate(dict(claims=data, snapshot='s'))
        plan = planner.plan(review, [])
        before = deepcopy(plan)
        self.assertEqual(planner.conflict_sets(plan), horizon.schedule(cells, [], 0)['conflict_sets'])
        self.assertEqual(plan, before)
        self.assertNotIn('sequence', plan)


if __name__ == '__main__':
    unittest.main()
