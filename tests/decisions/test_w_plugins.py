"""Pure plugin and composition tests, independent of host registration or executors."""
import json
import unittest
from copy import deepcopy
from itertools import product

from reda.generation.composition import compose
from reda.generation.plugins import generate


KINDS = (
    'ask_requirement', 'derive_constraints', 'search_reference', 'select_topology',
    'inspect_part_fit', 'plan_schematic', 'choose_process', 'place_near',
    'plan_route', 'inspect_local_copper', 'check_assembly', 'run_study',
    'repair_claim', 'combine_candidates',
)
PLACEMENT = dict(target='R1', reference='J1', constraint_ref='fixture-distance')


def request(verdict='unknown'):
    card = dict(claim=dict(id='rail', target='U2', criterion='供电在推荐范围内', condition='cold'),
                hard=True, verdict=verdict, blocked_by=[])
    return dict(snapshot='s1', context_digest='d1', cards={'rail': card}, goals=[], llm=[],
                available=['wish', 'parts', 'strategy', 'copper', 'board', 'assembly', 'study'],
                limits=dict(parallel=2, k=1, top=3, timeout_ms=500))


def goal(kind, **params):
    return dict(kind=kind, claim_ids=['rail'], params=params)


def one(kind, req, **params):
    row, = generate(kind, req, [goal(kind, **params)])
    return row


class Plugins(unittest.TestCase):
    def test_all_actions_are_independent_json_previews(self):
        fields = set('plugin intent claim_ids actions cost risk assumptions expected_effects '
                     'constraints_ref suggested_checks rollback_policy provenance hypothesis'.split())
        req = request()
        hypotheses, checks = set(), set()
        for kind in KINDS:
            with self.subTest(kind=kind):
                params = PLACEMENT if kind == 'place_near' else {}
                goals = [goal(kind, **params)]
                original = deepcopy((req, goals))
                row, = generate(kind, req, goals)
                self.assertEqual([row], generate(kind, req, goals))
                self.assertEqual(json.loads(json.dumps(row, allow_nan=False)), row)
                self.assertEqual(set(row), fields)
                self.assertEqual(row['actions'], [dict(type=kind, params=params)])
                self.assertEqual(row['claim_ids'], ['rail'])
                self.assertIn(row['intent'], ('verify', 'repair'))
                self.assertIn(row['risk'], ('low', 'medium', 'high'))
                self.assertGreater(row['cost']['compute'], 0)
                self.assertTrue(row['expected_effects'] and row['assumptions'] and row['suggested_checks'])
                self.assertFalse(row['provenance']['via_llm'])
                hypotheses.add(row['hypothesis'])
                checks.add(tuple(row['suggested_checks']))
                row['actions'][0]['params'].clear()
                row['claim_ids'].clear()
                self.assertEqual((req, goals), original)
        self.assertEqual(len(hypotheses), 14)
        self.assertEqual(len(checks), 14)

    def test_every_goal_survives_even_with_duplicates_and_k_one(self):
        req = request('supported')
        req['cards']['rail']['blocked_by'] = ['upstream']
        kind = 'inspect_part_fit'
        first = goal(kind, ref='U2', choice='A')
        goals = [first, dict(first, via_llm=True), goal(kind, ref='U3', net='+3V3')]
        rows = generate(kind, req, goals)
        self.assertEqual([row['actions'][0]['params'] for row in rows], [g['params'] for g in goals])
        self.assertEqual([row['provenance']['via_llm'] for row in rows], [False, True, False])
        self.assertIn('upstream_claims', rows[0]['suggested_checks'])
        rows[0]['actions'][0]['params']['ref'] = 'X'
        self.assertEqual(rows[1]['actions'][0]['params'], first['params'])

    def test_no_implicit_combinations_or_defaults(self):
        req = request()
        req['goals'] = [goal('check_assembly'), goal('plan_route')]
        req['llm'] = [goal('combine_candidates')]
        for kind in KINDS:
            self.assertEqual(generate(kind, req, []), [])
        combined = one('combine_candidates', req, choice='A')
        self.assertIn('package_process_fit', combined['suggested_checks'])
        self.assertIn('placement_envelope', combined['suggested_checks'])
        self.assertIn('net_layer_consistency', combined['suggested_checks'])

    def test_placement_preserves_rule_without_assuming_distance(self):
        row = one('place_near', request(), **PLACEMENT)
        self.assertEqual(row['constraints_ref'], ['fixture-distance'])
        self.assertEqual(row['intent'], 'repair')
        self.assertTrue({'distance', 'locked_unchanged', 'native_drc'} <= set(row['suggested_checks']))
        for value in PLACEMENT.values():
            self.assertIn(value, row['hypothesis'])
        self.assertNotIn('65', row['hypothesis'])

    def test_supply_refutation_changes_strategy_and_keeps_original_failure(self):
        initial = one('inspect_part_fit', request())
        req = request('refuted')
        for kind in ('inspect_part_fit', 'repair_claim'):
            row = one(kind, req)
            self.assertIn('U2', row['hypothesis'])
            self.assertIn('替代料', row['hypothesis'])
            self.assertEqual((row['intent'], row['risk']), ('repair', 'high'))
            self.assertTrue({'full_mpn', 'supply_connection', 'recommended_range',
                             'replay_counterexample'} <= set(row['suggested_checks']))
            self.assertGreater(row['cost']['compute'], initial['cost']['compute'])
        self.assertEqual(req['cards']['rail']['verdict'], 'refuted')

    def test_conflicting_local_copper_and_missing_input(self):
        req = request('conflict')
        req['available'].remove('copper')
        row = one('inspect_local_copper', req, net='GND')
        self.assertEqual(row['intent'], 'verify')
        self.assertIn('GND', row['hypothesis'])
        self.assertTrue({'reconcile_sources', 'input_scope', 'annular_ring', 'adjacent_traces',
                         'same_net_vias', 'layer_span'} <= set(row['suggested_checks']))
        self.assertIn('未知', row['expected_effects'][0])
        self.assertIn('copper', ''.join(row['assumptions']))

    def test_unsafe_or_extra_parameters_never_reach_actions(self):
        for kind, params in [
            ('apply', {}), ('place_near', dict(target='R1', reference='J1')),
            ('place_near', dict(PLACEMENT, x=3)), ('repair_claim', dict(authorized=True)),
            ('run_study', dict(formula='x+y')), ('plan_route', dict(net='GND\n')),
            ('plan_schematic', dict(ref='../U1')), ('check_assembly', dict(choice=None)),
            ('inspect_part_fit', dict(ref='x' * 129)), ('search_reference', dict(ref='x..y')),
        ]:
            with self.subTest(kind=kind, params=params), self.assertRaises(ValueError):
                one(kind, request(), **params)

    def test_full_length_parameters_fit_host_text_limits(self):
        params = dict(ref='U' * 128, net='+' * 128, choice='X' * 128, constraint_ref='距' * 128)
        for kind in KINDS:
            args = {key: 'R' * 128 for key in PLACEMENT} if kind == 'place_near' else params
            row = one(kind, request('conflict'), **args)
            self.assertEqual(row['actions'][0]['params'], args)
            self.assertLessEqual(len(row['hypothesis']), 1024)
            for key in ('assumptions', 'expected_effects', 'constraints_ref', 'suggested_checks'):
                self.assertTrue(all(0 < len(text) <= 256 for text in row[key]))


def option(key, compute=1, *, requires=None, **cost):
    return dict(id=key, cost=dict(compute=compute, **cost), requires=requires or {})


class Composition(unittest.TestCase):
    def test_forward_backward_requirements_scoped_bans_and_deduplication(self):
        groups = dict(
            part=[option('A', requires={'process': 'fine'}), option('B'), option('B')],
            process=[option('fine'), option('std', requires={'part': 'B'})],
            case=[option('low'), option('tall')])
        before = deepcopy(groups)
        ban = dict(part='B', process='std', case='low')
        result = compose(groups, forbidden=[ban, ban], limit=16)
        expected = [dict(part=p, process=m, case=c)
                    for p, m, c in product(('A', 'B'), ('fine', 'std'), ('low', 'tall'))
                    if (p != 'A' or m == 'fine') and (p, m, c) != ('B', 'std', 'low')]
        self.assertEqual([r['choices'] for r in result['combinations']], expected)
        self.assertEqual(result['duplicates'], 1)
        self.assertEqual(result['pruned'], dict(forbidden=1, incompatible=1, budget=0))
        self.assertEqual(result['stop'], 'exhausted')
        self.assertEqual(groups, before)
        self.assertEqual(len(compose(groups, limit=16)['combinations']), 6)

    def test_lazy_expansion_and_prefix_pruning(self):
        groups = {str(i): [option(str(j)) for j in range(20)] for i in range(24)}
        result = compose(groups, forbidden=[{'0': '0'}], limit=1)
        self.assertEqual(result['expanded'], 25)
        self.assertEqual(result['stop'], 'limit')
        self.assertEqual(result['combinations'][0]['cost'], {'compute': 24})
        cut = compose(groups, max_expansions=10)
        self.assertEqual((cut['expanded'], cut['combinations'], cut['stop']), (10, [], 'expansion_limit'))
        cut = compose(groups, budget={'compute': 0}, max_expansions=7)
        self.assertEqual(cut['pruned']['budget'], 7)
        self.assertEqual(cut['stop'], 'expansion_limit')
        self.assertEqual(compose(groups, limit=0)['expanded'], 0)
        self.assertEqual(compose(groups, max_expansions=0)['expanded'], 0)

    def test_resource_limits_are_independent_and_decimal_exact(self):
        groups = dict(a=[option('A', money=.1)], b=[option('B', money=.2),
                      option('C', 2), option('D', tokens=1), option('E', money=.21)])
        result = compose(groups, budget=dict(money=.3, compute=2))
        self.assertEqual(result['combinations'], [dict(choices={'a': 'A', 'b': 'B'},
                                                        cost=dict(compute=2, money=.3))])
        self.assertEqual(result['pruned']['budget'], 3)
        self.assertEqual(json.loads(json.dumps(result)), result)

    def test_empty_and_incompatible_choices(self):
        for groups in ({}, {'a': []}, {'a': [option('A')], 'b': []}):
            self.assertEqual(compose(groups)['combinations'], [])
        groups = dict(a=[option('A', requires={'c': 'X'})],
                      b=[option('B', requires={'c': 'Y'})], c=[option('X'), option('Y')])
        self.assertEqual(compose(groups)['expanded'], 2)
        self.assertEqual(compose(groups)['combinations'], [])

    def test_malformed_costs_rules_and_limits_rejected(self):
        for bad in (0, -1, True, float('nan'), float('inf')):
            with self.subTest(cost=bad), self.assertRaises(ValueError):
                compose({'a': [option('A', bad)]})
        for changes in (dict(limit=-1), dict(max_expansions=True), dict(forbidden=[{}]),
                        dict(forbidden=[{'a': 'unknown'}]), dict(budget={'unknown': 0})):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                compose({'a': [option('A')]}, **changes)
        for rows in ([option('A'), option('A', 2)], [dict(id='A')],
                     [option('A', requires={'missing': 'x'})]):
            with self.assertRaises(ValueError):
                compose({'a': rows})
