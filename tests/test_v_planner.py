"""V planning across real decision cards, without plugins, executors or a ledger."""
from copy import deepcopy
import json
import unittest

from reda.caba import boundaries, decision, planner


def claim(key, requires=(), **fields):
    return dict(id=key, target=key, criterion='within limits', condition='rated',
                requires=list(requires), **fields)


def evidence(key, direction='support', **fields):
    return dict(dict(id=key, claim=key, snapshot='s', source='manual', locator='p.2',
                     scope='datasheet', condition='rated', direction=direction), **fields)


def review(*claims, **fields):
    return decision.evaluate(dict(snapshot='s', claims=list(claims), **fields))


def proposal(name, *targets, compute=1, kind='inspect_part_fit', **fields):
    return dict(dict(id=name, key=name, plugin='experiment', intent='verify',
                     actions=[dict(type=kind, params={})], claim_ids=list(targets),
                     risk='low', cost=dict(compute=compute), access='read',
                     context_digest='ctx', assumptions=[], expected_effects=[],
                     constraints_ref=[], suggested_checks=[], rollback_policy='none',
                     provenance={}), **fields)


def receipt(name, outcome, **fields):
    return dict(dict(snapshot='s', proposal_id=name, outcome=outcome, cost=dict(compute=2),
                     context_digest='ctx', key=name), **fields)


class Frontier(unittest.TestCase):
    def test_hard_descendant_and_union_of_diamond(self):
        graph = review(claim('a', hard=False), claim('b', hard=False),
                       claim('join', ['a', 'b'], weight=4), claim('end', ['join']),
                       claim('soft', hard=False, weight=100))
        result = planner.plan(graph, [proposal('child', 'end'), proposal('soft', 'soft'),
                                      proposal('both', 'a', 'b', 'a', compute=5)])
        self.assertEqual(result['verify'], ['a', 'b', 'soft'])
        self.assertEqual(result['ranked'], ['both', 'soft'])
        self.assertEqual(result['reasons']['child']['reason'], 'blocked')
        both = result['reasons']['both']
        self.assertEqual(both['affected'], ['a', 'b', 'end', 'join'])
        self.assertEqual(both['gain'], [0, 7])
        self.assertEqual(both['hard_blockers'], ['end', 'join'])
        part = planner.plan(graph, [proposal('one', 'a')])['reasons']['one']
        self.assertEqual(part['affected'], ['a', 'end', 'join'])
        self.assertEqual(part['unlockable'], ['a'])
        self.assertEqual(part['gain'], [0, 1])

    def test_refuted_supply_stays_in_repair_during_read_only_screen(self):
        graph = review(claim('U2', unit='V', version='r3'), claim('study', ['U2']),
                       evidence=[evidence('U2', 'refute', version='r3'),
                                 evidence('U2', 'refute', version='r2', id='old')])
        result = planner.plan(graph, [proposal('screen', 'U2'), proposal('sweep', 'study'),
                                      proposal('change', 'U2', intent='repair', access='copy')])
        self.assertEqual(result['verify'], [])
        self.assertEqual(result['repair'], ['U2'])
        self.assertEqual(result['hard_failure_count'], 1)
        self.assertEqual(result['reasons']['screen']['repair_mass'], 1)
        self.assertEqual(result['reasons']['screen']['gain'], [0, 1])
        self.assertEqual(result['selected'], 'screen')
        self.assertEqual(result['gated'], ['change'])
        self.assertEqual(result['counterexamples'][0]['evidence'], ['U2'])
        self.assertEqual(result['counterexamples'][0]['version'], 'r3')
        self.assertFalse(result['authorized'])

    def test_preview_repair_for_unknown_and_conflict(self):
        for rows in ([], [evidence('gap'), evidence('gap', 'refute', id='opposite')]):
            with self.subTest(evidence=rows):
                graph = review(claim('gap'), evidence=rows)
                move = proposal('preview', 'gap', intent='repair', kind='place_near')
                result = planner.plan(graph, [move])
                self.assertEqual(result['selected'], 'preview')
                self.assertEqual(result['verify'], ['gap'])
                self.assertEqual(result['repair'], [])
                self.assertEqual(result['counterexamples'], [])
                self.assertFalse(result['authorized'])

    def test_withdrawal_then_revalidation_with_unrelated_branch(self):
        cells = [claim('a'), claim('b', ['a']), claim('c', ['b']), claim('other')]
        receipts = [evidence(cell['id']) for cell in cells]
        original = review(*cells, evidence=receipts)
        changed = review(*cells, evidence=receipts, baseline=original['revisions'], withdrawn=['a'])
        result = planner.plan(changed, [])
        self.assertEqual(result['verify'], ['a'])
        self.assertEqual(result['blocked_by'], {'b': ['a'], 'c': ['b']})
        self.assertEqual(result['affected'], ['a', 'b', 'c'])
        restored = review(*cells, evidence=receipts, baseline=changed['revisions'])
        self.assertEqual(planner.plan(restored, [])['stop'], 'satisfied')
        again = planner.plan(restored, [], state=dict(invalidated=['b']))
        self.assertEqual(again['invalidated'], ['b', 'c'])
        self.assertEqual(again['verify'], ['b'])
        self.assertEqual(restored['cards']['b']['verdict'], 'supported')

    def test_removed_claim_does_not_count_as_completion(self):
        old = review(claim('a'), claim('b'))
        graph = review(claim('a'), baseline=old['revisions'], evidence=[evidence('a')])
        self.assertEqual(planner.plan(graph, [])['stop'], 'criteria_removed')

    def test_no_proposal_and_no_eligible_target_are_distinct(self):
        graph = review(claim('copper'), claim('route', ['copper']))
        self.assertEqual(planner.plan(graph, [])['stop'], 'no_candidates')
        result = planner.plan(graph, [proposal('reroute', 'route'), proposal('bad', 'z')])
        self.assertEqual(result['stop'], 'missing_evidence')
        self.assertIsNone(result['selected'])
        self.assertEqual(result['reasons']['bad']['reason'], 'invalid_targets')
        local = proposal('read', 'copper', kind='inspect_local_copper')
        self.assertEqual(planner.plan(graph, [local])['selected'], 'read')


class Ranking(unittest.TestCase):
    def setUp(self):
        self.graph = review(claim('gap'), claim('other', weight=10))
        self.cheap = proposal('a', 'gap', compute=1, confidence=0)
        self.expensive = proposal('b', 'other', compute=2, confidence=1)

    def run_plan(self, **fields):
        return planner.plan(self.graph, [self.expensive, self.cheap], **fields)

    def test_cost_first_until_entire_tier_has_history(self):
        history = [receipt('b', 'supported', snapshot='past')]
        for rows in ([], history):
            result = self.run_plan(history=rows)
            self.assertEqual(result['ranked'], ['a', 'b'])
            self.assertIsNone(result['reasons']['b']['value'])
        history.append(receipt('a', 'supported', snapshot='past'))
        result = self.run_plan(history=history + history)
        self.assertEqual(result['ranked'], ['b', 'a'])
        self.assertEqual(result['reasons']['b']['basis']['samples'], 1)
        self.assertGreater(result['reasons']['b']['value'], result['reasons']['a']['value'])

    def test_exact_counterexample_only_for_same_method_id_snapshot_context(self):
        row = receipt('a', 'refuted')
        result = self.run_plan(history=[row])
        self.assertEqual(result['ranked'], ['b'])
        self.assertEqual(result['reasons']['a']['reason'], 'counterexample')
        for change in (dict(snapshot='old'), dict(context_digest='different'),
                       dict(proposal_id='alternative'), dict(key='other_method'),
                       dict(outcome='unknown'), dict(context_digest='')):
            with self.subTest(change=change):
                self.assertEqual(self.run_plan(history=[dict(row, **change)])['ranked'], ['a', 'b'])
        self.assertIn('a', self.run_plan(history=[row, receipt('a', 'supported')])['ranked'])
        self.assertNotIn('a', self.run_plan(history=[row, receipt('a', 'unknown')])['ranked'])
        self.cheap.pop('context_digest')
        self.assertIn('a', self.run_plan(history=[row])['ranked'])
        self.assertNotIn('a', self.run_plan(history=[row], state={'context_digest': 'ctx'})['ranked'])

    def test_review_context_takes_precedence_over_an_older_trial(self):
        self.graph['context_digest'] = 'new'
        row = receipt('a', 'refuted')
        self.assertIn('a', self.run_plan(history=[row])['ranked'])
        self.cheap['context_digest'] = 'new'
        same = self.run_plan(history=[dict(row, context_digest='new')])
        self.assertNotIn('a', same['ranked'])
        self.assertEqual(same['reasons']['a']['context_digest'], 'new')

    def test_inconclusive_receipt_can_lower_value_but_cannot_ban(self):
        previous = [receipt('a', 'unknown'), receipt('b', 'refuted', snapshot='past')]
        result = self.run_plan(history=previous)
        self.assertEqual(result['ranked'], ['b', 'a'])
        self.assertEqual(result['reasons']['a']['value'], 0)
        self.assertEqual(result['reasons']['b']['probability'], 1)
        self.expensive['intent'] = 'repair'
        self.assertEqual(self.run_plan(history=previous)['ranked'], ['a', 'b'])

    def test_missing_input_is_a_gap_and_never_a_failure(self):
        self.cheap.update(needs_input=True, input_kind='parts')
        result = self.run_plan()
        self.assertEqual(result['reasons']['a']['reason'], 'missing_input')
        self.assertEqual(result['ranked'], ['b'])
        self.assertFalse(result['hard_failures'])

    def test_all_five_limits_and_no_double_charge(self):
        limits = {key: 10 for key in decision.RESOURCES}
        for key in limits:
            with self.subTest(key=key):
                cost = dict(compute=1)
                cost[key] = 3
                item = proposal('x', 'gap', cost=cost)
                result = planner.plan(self.graph, [item], budget=dict(limits=limits),
                                      state=dict(spent={key: 8}))
                self.assertEqual(result['stop'], 'budget_exhausted')
                self.assertEqual(result['reasons']['x']['dimensions'], [key])
        result = self.run_plan(budget=dict(limits=dict(compute=5)), state=dict(spent=dict(compute=4)),
                               history=[receipt('a', 'supported')])
        self.assertEqual(result['ranked'], ['a'])
        self.assertEqual(result['remaining'], {'compute': 1})

    def test_scale_cost_validation_and_fractional_limit(self):
        item = proposal('x', 'gap', cost=dict(compute=4, minutes=0.1))
        budget = dict(limits=dict(compute=10, minutes=0.3), scales=dict(compute=8, minutes=1))
        result = planner.plan(self.graph, [item], budget, dict(spent=dict(minutes=0.2)))
        self.assertAlmostEqual(result['reasons']['x']['normalized'], 0.6)
        self.assertEqual(planner.plan(self.graph, [item])['reasons']['x']['reason'], 'missing_scale')
        for cost in (None, {}, dict(compute=True), dict(compute=-1), dict(compute=float('nan')),
                     dict(compute=1, invalid=1)):
            self.assertIsNone(planner.plan(self.graph, [dict(item, cost=cost)])['selected'])

    def test_copy_paid_and_missing_access_require_approval(self):
        paid = dict(self.cheap, cost=dict(compute=1, money=1))
        for item in (dict(self.cheap, access='copy'), dict(self.cheap, access=None), paid):
            result = planner.plan(self.graph, [item], dict(limits=dict(compute=4, money=2)))
            self.assertEqual(result['stop'], 'approval_required')
            self.assertIsNone(result['selected'])
            self.assertFalse(result['authorized'])

    def test_stop_conditions(self):
        budget = dict(attempts=3, elapsed_s=2, stagnant=1)
        for state, reason in [(dict(cancelled=True), 'cancelled'), (dict(tool_failed=True), 'tool_failed'),
                              (dict(attempts=3), 'attempt_limit'), (dict(elapsed_s=2), 'timeout'),
                              (dict(stagnant=1), 'no_gain'),
                              (dict(signature='a', visited=['a']), 'repeated_state')]:
            with self.subTest(state=state):
                result = self.run_plan(budget=budget, state=state)
                self.assertEqual(result['stop'], reason)
                self.assertIsNone(result['selected'])

    def test_replay_is_deterministic_and_does_not_mutate_inputs(self):
        args = [self.graph, [self.cheap, self.expensive], {}, {}, [receipt('a', 'supported')]]
        before = deepcopy(args)
        first = planner.plan(*args)
        self.assertEqual(args, before)
        args[1].reverse()
        self.assertEqual(first, planner.plan(*args))
        self.assertEqual(json.loads(json.dumps(first, allow_nan=False)), first)


class Boundaries(unittest.TestCase):
    def test_conditional_ccm_enclosure_and_witness_are_not_evidence(self):
        model = dict(inputs=dict(vin=[20, 20], drop=[0.5, 1]),
                     expr=['/', 383.8, ['*', 44, ['-', 'vin', 'drop']]], allowed=[None, 0.45])
        graph = review(claim('duty', boundary=model))
        result = planner.plan(graph, [])
        row = result['boundaries']['duty']
        self.assertEqual(row['status'], 'overlap')
        self.assertEqual(row['counterexample']['point'], {'vin': 20, 'drop': 1})
        self.assertAlmostEqual(row['counterexample']['value'], 383.8 / (44 * 19))
        self.assertEqual(result['verify'], ['duty'])
        self.assertEqual(result['counterexamples'], [])
        self.assertEqual(graph['coverage']['scope'], 'discrete_claims_only')

    def test_closed_endpoints_negative_products_and_disjoint_interval(self):
        inside = boundaries.propagate(dict(inputs={'x': [-3, 2], 'y': [-4, 1]},
                                           expr=['*', 'x', 'y'], allowed=[-8, 12]))
        self.assertEqual(inside['interval'], [-8, 12])
        self.assertEqual(inside['status'], 'inside')
        failed = boundaries.propagate(dict(interval=[1, 2], allowed=[3, None]))
        self.assertEqual(failed['status'], 'outside')
        self.assertEqual(failed['counterexample']['side'], 'below')

    def test_loose_enclosure_does_not_invent_a_counterexample(self):
        result = boundaries.propagate(dict(inputs={'x': [0, 3]}, expr=['-', 'x', 'x'], allowed=[0, 0]))
        self.assertEqual(result['status'], 'overlap')
        self.assertIsNone(result['counterexample'])

    def test_decimal_endpoints_remain_inclusive_and_negative_divisor_works(self):
        exact = boundaries.propagate(dict(inputs={}, expr=['+', 0.1, 0.2], allowed=[0.3, 0.3]))
        self.assertEqual(exact['status'], 'inside')
        negative = boundaries.propagate(dict(inputs=dict(x=[-4, -2]), expr=['/', 8, 'x'],
                                             allowed=[-4, -2]))
        self.assertEqual(negative['interval'], [-4, -2])

    def test_invalid_boundary_is_local_and_denominator_crossing_zero_is_unknown(self):
        singular = dict(inputs={'x': [-1, 1]}, expr=['/', 1, 'x'], allowed=[None, 5])
        graph = review(claim('a', boundary=singular), claim('b', boundary={'interval': [2, 1]}))
        result = planner.plan(graph, [proposal('preview', 'a')])
        self.assertEqual(result['selected'], 'preview')
        self.assertEqual(result['boundaries']['a']['reason'], 'division_by_zero_interval')
        self.assertEqual(result['boundaries']['b']['reason'], 'invalid_boundary')
        self.assertEqual(result['repair'], [])


if __name__ == '__main__':
    unittest.main()
