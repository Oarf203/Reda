"""Offline AA-06..10 contract and negative cases."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from reda.references.topology import retrieve


def stage(suffix, a, b):
    return {
        'U' + suffix: dict(role='driver', pins={'OUT': a, 'V': 'VCC', 'G': 'GND'}),
        'R' + suffix: dict(role='series', pins={'1': a, '2': b}),
        'Q' + suffix: dict(role='switch', pins={'G': b, 'S': 'GND'}),
    }


def sample(name='bridge'):
    return dict(id=name, parts=stage('9', 'a', 'b'),
                groups=[['U9', 'R9', 'Q9']], near=[['U9', 'R9']])


class ReferenceTopology(unittest.TestCase):
    def setUp(self):
        self.design = dict(parts=stage('1', 'DRIVE', 'GATE'))

    def rejected(self, case, reason, design=None):
        result = retrieve(self.design if design is None else design, [case])
        for key in ('matches', 'groups', 'near', 'recommendations'):
            self.assertEqual(result[key], [])
        self.assertEqual([r['reason'] for r in result['rejected']], [reason])
        return result['rejected'][0]

    def test_renamed_parts_and_nets_are_pure_review_only_hints(self):
        case = sample()
        before = deepcopy((self.design, case))
        with patch('builtins.open', side_effect=AssertionError), \
                patch('socket.socket', side_effect=AssertionError):
            result = retrieve(self.design, [case])
        self.assertEqual(before, (self.design, case))
        self.assertEqual(json.loads(json.dumps(result, allow_nan=False)), result)
        self.assertFalse(result['authorized'])
        self.assertTrue(result['review_required'])
        self.assertEqual(result['groups'], [['Q1', 'R1', 'U1']])
        self.assertEqual(result['near'], [['R1', 'U1']])
        match, = result['matches']
        self.assertEqual(match['fingerprint'], result['fingerprint'])
        self.assertEqual(match['mapping'], {'R9': 'R1', 'U9': 'U1', 'Q9': 'Q1'})
        self.assertEqual((match['score'], match['roles'], match['topology']), (1, 1, 1))
        self.assertEqual(result['recommendations'], [
            dict(kind='group', case_id='bridge', refs=result['groups'][0], status='review_required'),
            dict(kind='near', case_id='bridge', refs=result['near'][0], status='review_required'),
        ])
        result['near'][0].clear()
        self.assertEqual(result['recommendations'][1]['refs'], ['R1', 'U1'])
        self.assertEqual(before, (self.design, case))

    def test_partition_rails_open_and_high_fanout_are_not_local_links(self):
        extras = {'J' + str(i): dict(role='port', pins={'1': 'BUS', '2': 'GND',
                                                        '3': 'VCC', '4': '', '5': 'NC'})
                  for i in range(9)}
        self.design['parts'].update(extras)
        result = retrieve(self.design, [])
        self.assertEqual(len(result['subgraphs']), 10)
        self.assertIn(['Q1', 'R1', 'U1'], [s['refs'] for s in result['subgraphs']])
        self.assertEqual(result['groups'], [])
        self.assertEqual(result['near'], [])
        self.assertEqual(retrieve(self.design, [sample()])['near'], [['R1', 'U1']])
        case = dict(id='rail', parts=extras, near=[['J1', 'J2']])
        self.rejected(case, 'cross_block')

    def test_global_fingerprint_includes_rail_sharing_and_is_order_independent(self):
        parts = self.design['parts']
        parts['J1'] = dict(role='connector', pins={'1': 'VCC', '2': 'GND'})
        first = retrieve(self.design, [])
        reversed_parts = {r: dict(p, pins=dict(reversed(p['pins'].items())))
                          for r, p in reversed(parts.items())}
        self.assertEqual(first, retrieve(dict(parts=reversed_parts), []))
        parts['J1']['pins']['1'] = 'VDD'
        second = retrieve(self.design, [])
        self.assertEqual(first['subgraphs'], second['subgraphs'])
        self.assertNotEqual(first['fingerprint'], second['fingerprint'])

    def test_cut_bus_external_context_and_cross_block_net_bijection(self):
        def board():
            parts = stage('1', 'a', 'b')
            parts.update(stage('2', 'c', 'd'))
            parts['Q2']['role'] = 'secondary'
            for i in range(1, 5):
                parts.setdefault('U' + str(i), dict(role='driver', pins={}))
                parts['U' + str(i)]['pins']['SYNC'] = 'X' if i < 3 else 'Y'
            for i in range(14):
                parts[f'J{i}'] = dict(role='port', pins={'1': 'X' if i < 7 else 'Y'})
            return dict(parts=parts)
        case = dict(board(), id='bus', near=[['U1', 'R1'], ['U2', 'R2']])
        target = board()
        self.assertEqual(len(retrieve(target, [case])['near']), 2)
        target['parts']['J1']['role'] = 'output'
        self.rejected(case, 'domain_mismatch', target)
        target = board()
        target['parts']['U2']['pins']['SYNC'] = 'Y'
        target['parts']['U3']['pins']['SYNC'] = 'X'
        self.rejected(case, 'topology_mismatch', target)

    def test_pin_swap_and_domain_changes_are_not_authorized_by_similarity(self):
        case = sample()
        case['parts']['R9']['pins'] = {'1': 'b', '2': 'a'}
        row = self.rejected(case, 'topology_mismatch')
        self.assertEqual(row['roles'], 1)
        self.assertLess(row['topology'], 1)
        self.assertNotEqual(retrieve(case, [])['fingerprint'], retrieve(self.design, [])['fingerprint'])
        case = sample()
        case['parts']['U9']['pins']['V'] = '12V'
        self.assertEqual(self.rejected(case, 'domain_mismatch')['score'], 1)
        case['parts']['U9']['pins']['V'] = 'GND'
        self.rejected(case, 'topology_mismatch')

    def test_structural_role_disambiguation_and_symmetric_refusal(self):
        def tree(pin):
            return {'U1': dict(role='controller', pins={'a': 'x', 'b': pin}),
                    'R1': dict(role='pull', pins={'1': 'x', '2': 'GND'}),
                    'R2': dict(role='pull', pins={'1': pin, '2': 'GND'})}
        case = dict(id='tree', parts=tree('y'), near=[['U1', 'R2']])
        target = tree('y')
        target['R1'], target['R2'] = target['R2'], target['R1']
        self.assertEqual(retrieve(dict(parts=target), [case])['near'], [['R1', 'U1']])
        case['parts'] = tree('x')
        self.rejected(case, 'ambiguous_role', dict(parts=tree('x')))
        self.design['parts'].update(stage('2', 'in2', 'out2'))
        self.rejected(sample(), 'ambiguous_block')

    def test_hybrid_ranking_limit_ties_and_dedup(self):
        a, z, partial = sample('a'), sample('z'), sample('partial')
        partial['parts']['C1'] = dict(role='decoupling', pins={'1': 'VCC', '2': 'GND'})
        cases = [z, partial, a]
        result = retrieve(self.design, cases)
        self.assertEqual(result, retrieve(self.design, cases[::-1]))
        self.assertEqual([m['id'] for m in result['matches']], ['a', 'z', 'partial'])
        last = result['matches'][-1]
        self.assertLess(last['score'], 1)
        self.assertAlmostEqual(last['score'], 0.7 * last['topology'] + 0.3 * last['roles'], places=5)
        self.assertEqual(len(result['near']), 1)
        self.assertEqual(len(result['groups']), 1)
        one = retrieve(self.design, cases, limit=1)
        self.assertEqual([m['id'] for m in one['matches']], ['a'])
        self.assertEqual({r['case_id'] for r in one['recommendations']}, {'a'})

    def test_all_constraints_must_be_known_and_covered(self):
        need = dict(input_v=[3, 5], layers=4, isolated=True, package='QFN')
        self.design['constraints'] = need
        case = sample()
        self.rejected(case, 'missing_constraint')
        case['constraints'] = dict(need, input_v=[2.9, 5])
        result = retrieve(self.design, [case])
        self.assertEqual(result['matches'][0]['conditions'], sorted(need))
        for update, reason in [
            (dict(input_v=[3.1, 6]), 'constraint_range'),
            (dict(input_v=[2, 4.99]), 'constraint_range'),
            (dict(input_v=4), 'constraint_range'),
            (dict(package='SOIC'), 'constraint_mismatch'),
            (dict(isolated=False), 'constraint_mismatch'),
            (dict(isolated=1), 'constraint_type'),
            (dict(layers='4'), 'constraint_type'),
            (dict(load_a=1), 'missing_constraint'),
        ]:
            with self.subTest(update=update):
                case['constraints'] = dict(need, **update)
                self.rejected(case, reason)
        for bad in (float('inf'), float('nan'), None, 'unknown', [1, True], [5, 4], {}, 10**400):
            case['constraints'] = dict(need, input_v=bad)
            self.rejected(case, 'invalid_constraint_value')

    def test_cases_cannot_inject_instructions_or_malformed_data(self):
        bad = [None, 'https://invalid', {'path': 'case.json'}, dict(sample(), id='../board'),
               dict(sample(), actions=['move']), dict(sample(), authorized=True),
               dict(sample(), near=[['U9', 'R9', 23]]), dict(sample(), groups=[[[], 'R9']]),
               dict(sample(), parts={'U9': dict(role='driver', pins={}, x=7, y=3)}),
               dict(sample(), constraints={'input_v': {'x': 1}}),
               dict(sample(), parts={'J1': dict(role='driver', pins={'1': []})})]
        for i, case in enumerate(bad):
            if type(case) is dict and case.get('id') == 'bridge':
                case['id'] = 'bad' + str(i)
        result = retrieve(self.design, bad + [sample()])
        self.assertEqual(len(result['rejected']), len(bad))
        self.assertEqual([m['id'] for m in result['matches']], ['bridge'])
        self.assertNotIn('move', json.dumps(result))
        self.assertNotIn('https', json.dumps(result))

    def test_malformed_or_conflicting_patterns_cannot_partially_escape(self):
        case = sample()
        for pair, reason in [(['U9', 'R0'], 'invalid_refs'), (['R9', 'R9'], 'invalid_refs'),
                             (['U9', 'Q9'], 'no_local_net'), (['R9', 'U9'], 'invalid_patterns')]:
            self.rejected(dict(case, near=case['near'] + [pair]), reason)
        self.rejected(dict(case, groups=[['U9', 'R9'], ['R9', 'Q9']]), 'overlapping_groups')
        self.rejected(dict(case, groups=[], near=[]), 'invalid_patterns')
        conflict = dict(sample('b'), groups=[['U9', 'R9']], near=[['R9', 'Q9']])
        result = retrieve(self.design, [conflict, sample('a'), sample('c')], limit=2)
        self.assertEqual(result['near'], [['R1', 'U1']])
        self.assertEqual([m['id'] for m in result['matches']], ['a', 'c'])
        self.assertEqual(result['rejected'][0]['reason'], 'group_conflict')

    def test_duplicate_identity_and_request_bounds(self):
        result = retrieve(self.design, [sample(), sample()])
        self.assertEqual([r['reason'] for r in result['rejected']], ['duplicate_id'] * 2)
        self.assertEqual(result['near'], [])
        for limit in (True, -1, 0, 33, 1.0):
            with self.assertRaises(ValueError):
                retrieve(self.design, [], limit)
        for cases in ('cases.json', {}, [sample()] * 129):
            with self.assertRaises(ValueError):
                retrieve(self.design, cases)
        with self.assertRaises(ValueError):
            retrieve(dict(parts={}), [])


if __name__ == '__main__':
    unittest.main()
