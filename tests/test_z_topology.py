"""仅使用内存自建几何和网表，禁止依赖样板、编辑器或外部文件。"""
from copy import deepcopy
import json
from random import Random
import unittest

from reda.understanding.topology import compare, reconstruct


def wire(a, b, page='A', **kw):
    return dict(a=list(a), b=list(b), page=page, **kw)


def at(x=0, y=0, page='A', **kw):
    return dict(page=page, point=[x, y], **kw)


def pin(n, x=0, y=0, page='A', **kw):
    return at(x, y, page, ref='U1', pin=str(n), **kw)


def label(text, x=0, y=0, page='A', scope='local', **kw):
    return at(x, y, page, text=text, scope=scope, **kw)


def assignment(n, net, ref='U1', **kw):
    return dict(ref=ref, pin=str(n), net=net, **kw)


class Topology(unittest.TestCase):
    def graph(self, segments, **kw):
        data = dict(segments=segments, **kw)
        original = deepcopy(data)
        result = reconstruct(data)
        self.assertEqual(data, original)
        self.assertEqual(result, json.loads(json.dumps(result, allow_nan=False)))
        self.assertTrue(all(type(i) is str for i in result['issues']))
        bounds = result['bounds']
        self.assertIsNotNone(bounds, result)
        self.assertEqual(bounds['lower'], [n['segments'] for n in result['nets']])
        for group in bounds['lower']:
            self.assertTrue(any(set(group) <= set(g) for g in bounds['upper']))
        return result

    def test_crossings_split_and_unsplit_same_bounds(self):
        r = Random(13)
        for dx, dy in [(10, 0), (2, 7)]:
            for horizontal, vertical in [(1, 1), (1, 2), (2, 1), (2, 2)]:
                rows, groups = [], []
                for x, y, count in [(dx, dy, horizontal), (-dy, dx, vertical)]:
                    coords = [(-x, -y)] + [(0, 0)]*(count-1) + [(x, y)]
                    groups.append(list(range(len(rows), len(rows)+count)))
                    for a, b in zip(coords, coords[1:]):
                        if r.randrange(2):
                            a, b = b, a
                        rows.append(wire(a, b, group='shared'))
                for marker in [[], [at(confirmed=False)], [at(page='B')], [at(kind='unknown')],
                               [at(confidence=.99)], [at(candidate=True)], [at(kind='dot')]]:
                    out = self.graph(rows, junctions=marker, pins=[pin(1)])
                    self.assertEqual(out['bounds'], dict(lower=groups, upper=[list(range(len(rows)))],
                                                         min_nets=1, max_nets=2))
                    self.assertIsNone(out['pins'][0]['net'])
                    self.assertEqual(out['candidates'][0]['kind'], 'crossing')
                    self.assertEqual(out['candidates'][0]['point'], [0, 0])
                    self.assertEqual(out['status'], 'unverified')
                for marker in [at(), at(confirmed=True)]:
                    out = self.graph(rows, junctions=[marker], pins=[pin(1)], labels=[label('S')])
                    self.assertEqual(out['status'], 'pass', out)
                    self.assertEqual(out['pins'], [assignment(1, 'S')])
                    self.assertEqual(out['bounds']['lower'], [list(range(len(rows)))])

    def test_endpoint_tee_diagonal_and_fractional_contact(self):
        segs = [wire((0, 0), (1.4, 2.8), group='w1'), wire((.7, 1.4), (8, 0)),
                wire((8, 0), (8, 9)), wire((8, 9.000000001), (9, 9), group='w1', net='B')]
        result = self.graph(segs, pins=[pin(1), pin(2, 8, 9), pin(3, 9, 9)],
                            labels=[label('A', .1, .2)])
        self.assertEqual(result['status'], 'pass', result)
        self.assertEqual(result['bounds']['lower'], [[0, 1, 2], [3]])
        self.assertEqual(result['pins'], [assignment(1, 'A'), assignment(2, 'A'), assignment(3, 'B')])

    def test_near_dot_does_not_snap_to_nonintegral_crossing(self):
        segs = [wire((0, 0), (1, 0)), wire((0, -1), (1, 2))]
        r = self.graph(segs, junctions=[at(.333333333)])
        self.assertEqual(r['bounds']['lower'], [[0], [1]])
        self.assertAlmostEqual(r['candidates'][0]['point'][0], 1/3)
        self.assertIn('ORPHAN_JUNCTION', str(r['issues']))

    def test_overlap_and_zero_are_not_bridges(self):
        segs = [wire((0, 0), (4, 0)), wire((2, 0), (5, 0)),
                wire((3, 0), (3, 0), net='Z', group='zero')]
        r = self.graph(segs, pins=[pin(1, 3)])
        self.assertEqual(r['bounds']['lower'], [[0], [1]])
        self.assertEqual(r['bounds']['upper'], [[0, 1]])
        self.assertEqual(len(r['candidates']), 1)
        self.assertEqual(r['zero_length'], [at(3, segment=2, group='zero', net='Z')])
        self.assertIn('ZERO_LENGTH', str(r['issues']))
        self.assertIsNone(r['pins'][0]['net'])
        self.assertEqual(self.graph(segs, junctions=[at(3)])['bounds']['lower'], [[0, 1]])
        self.assertEqual(self.graph(segs[-1:])['nets'], [])

    def test_label_and_pin_must_have_unique_anchor(self):
        segs = [wire((-1, 0), (1, 0), net='A'), wire((0, -1), (0, 1), net='B')]
        r = self.graph(segs, labels=[label('C'), label('D', 7, 8)],
                       pins=[pin(1, -1), pin(2, 0, 1), pin(3), pin(4, 5, 6)])
        self.assertEqual([p['net'] for p in r['pins']], ['A', 'B', None, None])
        self.assertEqual(r['status'], 'unverified')
        for code in ['AMBIGUOUS_LABEL', 'LABEL_OFF_WIRE', 'AMBIGUOUS_PIN', 'PIN_OFF_WIRE']:
            self.assertIn(code, str(r['issues']))

    def test_local_global_and_unknown_scope(self):
        segs = [wire((0, 0), (1, 0), page=p) for p in ('A', 'B')]
        pins = [pin(1, name=''), pin(2, page='B', name='')]
        for x, y in [('local', 'sheet'), ('page', 'local'), ('local', 'global')]:
            r = self.graph(segs, pins=pins, labels=[label('S', scope=x), label('S', page='B', scope=y)])
            self.assertEqual(r['bounds']['lower'], [[0], [1]])
            self.assertEqual(r['pins'], [assignment(1, 'A::S'), assignment(2, 'B::S')])
        r = self.graph(segs, pins=pins, labels=[label('S', scope='global'),
                                                label('S', page='B', scope='project')])
        self.assertEqual(r['bounds']['lower'], [[0, 1]])
        self.assertEqual(r['pins'], [assignment(1, 'S'), assignment(2, 'S')])
        r = self.graph(segs, pins=pins, labels=[label('S', scope='unknown'), label('S', page='B')])
        self.assertEqual(r['bounds']['lower'], [[0], [1]])
        self.assertEqual(r['bounds']['upper'], [[0, 1]])
        self.assertIsNone(r['pins'][0]['net'])

    def test_reciprocal_ports_and_local_labels(self):
        segs = [wire((0, 0), (1, 0), page=p) for p in ('parent', 'parent/left', 'parent/right')]
        labels = [label('OUT', page='parent', scope='port', target_page='parent/left'),
                  label('OUT', page='parent/left', scope='hierarchical', target_page='parent'),
                  label('OUT', page='parent/right', scope='port', target_page='parent')]
        result = self.graph(segs, labels=labels)
        self.assertEqual(result['bounds']['lower'], [[0, 1], [2]])
        self.assertIn('UNPAIRED_PORT', str(result['issues']))
        segs = [wire((0, 0), (1, 0)), wire((3, 0), (4, 0))]
        r = self.graph(segs, labels=[label('Q'), label('Q', 4, scope='sheet')])
        self.assertEqual(r['bounds']['lower'], [[0, 1]])

    def test_conflicting_names_never_bridge_unrelated_wires(self):
        segs = [wire((0, 0), (1, 0), net='A'), wire((3, 0), (4, 0), net='B'),
                wire((6, 0), (7, 0), net='A'), wire((7, 0), (8, 0), net='B')]
        r = self.graph(segs, pins=[pin(1), pin(2, 3), pin(3, 7)])
        self.assertEqual(r['status'], 'fail')
        self.assertEqual(r['bounds']['lower'], [[0], [1], [2, 3]])
        self.assertEqual(r['nets'][2]['names'], ['A', 'B'])
        self.assertEqual([p['net'] for p in r['pins'][:2]], ['A', 'B'])
        self.assertIsNone(r['pins'][2]['net'])
        self.assertIn('CONFLICTING_NET', str(r['issues']))

    def test_projected_unknown_and_one_sided_port_are_not_pin_assignments(self):
        seg = wire((0, 0), (2, 0))
        for tags in [[label('X', scope='port', target_page='B')],
                     [label('X', scope='global', binding='near')], [label('unknown')],
                     [label('X', confirmed=False)]]:
            g = self.graph([seg], labels=tags, pins=[pin(1)])
            self.assertIsNone(g['pins'][0]['net'])
            self.assertEqual(g['status'], 'unverified')
        g = self.graph([dict(seg, net='S')], pins=[pin(1, evidence='inferred', name='GPIO')])
        self.assertEqual(g['pins'][0], dict(ref='U1', pin='1', net=None, name='GPIO',
                                            candidate_segments=[0]))
        self.assertFalse(g['nets'][0]['pins'])
        self.assertEqual(compare([assignment(1, 'S')], g['pins'])['status'], 'unverified')

    def test_unconfirmed_rows_cannot_produce_a_verified_netlist(self):
        seg = wire((0, 0), (1, 0), net='Q')
        result = reconstruct(dict(segments=[dict(seg, confirmed=False)], pins=[pin(1)]))
        self.assertIsNone(result['bounds'])
        self.assertIn('UNCONFIRMED_SEGMENT', str(result['issues']))
        g = self.graph([seg], pins=[pin(1, confirmed=False)])
        self.assertIsNone(g['pins'][0]['net'])
        self.assertEqual(g['status'], 'unverified')
        for evidence in [dict(confirmed=False), dict(evidence='inferred')]:
            rows = [assignment(1, 'Q', **evidence)]
            self.assertEqual(compare(rows, rows)['status'], 'unverified')

    def test_local_names_cannot_alias_literal_or_ambiguous_flat_names(self):
        segs = [wire((0, 0), (1, 0), page=p, net='S') for p in ('A', 'B')]
        segs.append(wire((8, 0), (9, 0), net='A::S'))
        out = self.graph(segs, pins=[pin(1), pin(2, page='B'), pin(3, 8)])
        self.assertEqual(out['status'], 'unverified')
        self.assertEqual([p['net'] for p in out['pins']], [None, 'B::S', 'A::S'])

    def test_bus_fanout_never_bridged_even_with_dot(self):
        branch = [wire((2, 0), (2, 1), net='D[0]'), wire((2, 0), (2, -1), net='D[1]')]
        segs = [wire((0, 0), (2, 0), bus=True, group='bus'),
                wire((2, 0), (4, 0), group='bus')] + branch
        out = self.graph(segs, junctions=[at(2)], labels=[label('D[0:1]', 2)])
        self.assertEqual(out['bounds']['lower'], [[2], [3]])
        self.assertEqual(out['candidates'][0]['kind'], 'bus_contact')
        out = self.graph(branch, labels=[label('D[0:1]', 2)])
        self.assertEqual(out['nets'], [])

    def test_bus_bits_and_trunk_are_not_a_scalar_net(self):
        ends = [wire((1, 0), (1, 2), net='D[0]'), wire((3, 0), (3, 2), net='D[1]')]
        for attrs, labels in [({'net': 'D[3:0]'}, []), ({}, [label('D[3..0]')]),
                              ({'bus': True}, [label('D<3:0>')])]:
            segs = [wire((0, 0), (4, 0), **attrs)] + ends
            r = self.graph(segs, labels=labels, pins=[pin(1, 1, 2), pin(2, 3, 2), pin(3)])
            self.assertEqual(r['bounds']['lower'], [[1], [2]])
            self.assertEqual(r['buses'][-1]['members'], ['D[3]', 'D[2]', 'D[1]', 'D[0]'])
            self.assertEqual([p['net'] for p in r['pins']], ['D[0]', 'D[1]', None])
            self.assertEqual(r['status'], 'unverified')
        for name in ['D[xx:2]', 'D[0:9999999]', 'DATA[bad]']:
            self.assertFalse(self.graph([wire((0, 0), (1, 0), net=name)])['nets'])

    def test_duplicate_pins_and_explicit_nc(self):
        segs = [wire((0, 0), (3, 3), net='S')]
        r = self.graph(segs, pins=[pin(1), pin(1, 1, 1), pin(2, 3, 3, nc=True), pin(3, 4, nc=True)])
        self.assertEqual(r['status'], 'fail')
        self.assertEqual([p['net'] for p in r['pins']], [None, None, None, ''])
        self.assertTrue(r['pins'][-1]['nc'])
        self.assertIn('CONNECTED_NC', str(r['issues']))

    def test_reject_invalid_input_and_resource_exhaustion(self):
        seg = wire((0, 0), (1, 0))
        for data in [None, [], {}, dict(pins='x'), dict(segments=[None]),
                     dict(segments=[dict(seg, page=' ')]), dict(segments=[dict(seg, net={})]),
                     dict(junctions=[at(confirmed='yes')]), dict(pins=[at(ref=[], pin='1')]),
                     dict(labels=[label('S', scope={})]), dict(labels=[label('A'*257)]),
                     dict(labels=[label('D[0:999999]')]), dict(segments=[seg]*12001),
                     dict(segments=[wire((0, i), (9, i)) for i in range(1200)]),
                     dict(segments=[seg]*300)]:
            result = reconstruct(data)
            self.assertNotEqual(result['status'], 'pass')
            self.assertEqual(result['pins'], [])
            self.assertFalse(result['nets'])
            self.assertTrue(result['issues'])
            json.dumps(result, allow_nan=False)
        for x in [None, True, float('inf'), float('nan'), 10**800, 1e-10, {}, []]:
            out = reconstruct(dict(segments=[wire((x, 1), (2, 0))]))
            self.assertIsNone(out['bounds'])
            json.dumps(out, allow_nan=False)

    def test_sparse_and_bounded_output(self):
        rows = [wire((3*i, 0), (3*i+1, 0)) for i in range(1800)]
        out = reconstruct(dict(segments=rows))
        self.assertEqual(len(out['nets']), len(rows))
        self.assertLess(len(out['issues']), 150)
        self.assertEqual(out['status'], 'unverified')


class Consistency(unittest.TestCase):
    def test_exact_physical_keys_and_no_mutation(self):
        rows = [assignment(1, 'Q'), assignment('01', 'Q'), assignment('A.1', 'S', 'V'),
                assignment(1, 'D', 'V.A'), assignment(2, '', nc=True)]
        result = compare(rows, list(reversed(rows)))
        self.assertEqual(result['status'], 'pass')
        self.assertEqual(result['differences'], [])
        self.assertEqual(result['actual_pins'], len(rows))
        json.dumps(result, allow_nan=False)

    def test_split_merge_extra_missing_and_rename(self):
        left = [assignment(i, net) for i, net in enumerate(['A', 'A', 'B', 'C', 'D'])]
        right = [assignment(i, net) for i, net in enumerate(['A', 'B', 'B', 'c'])]
        right.append(assignment(5, 'D'))
        r = compare(left, right)
        self.assertEqual(r['status'], 'fail')
        self.assertEqual(r['splits'], [dict(net='A', nets=['A', 'B'])])
        self.assertEqual(r['merges'], [dict(net='B', nets=['A', 'B'])])
        self.assertEqual([d['code'] for d in r['differences']],
                         ['NET_MISMATCH', 'NET_MISMATCH', 'MISSING_PIN', 'EXTRA_PIN'])
        self.assertEqual(r['difference_count'], 4)

    def test_no_empty_unknown_duplicate_or_malformed_pass(self):
        for rows in [[], None, [None], [dict(ref='R', pin=True, net='A')],
                     [assignment(1, '')], [assignment(1, None)], [assignment(1, [])],
                     [assignment(1, 'UNKNOWN')], [assignment(1, '?')], [assignment(1, 'S[3:0]')],
                     [assignment(1, 'A', nc=True)], [assignment(1, 'N')]*2,
                     [assignment(1, 'A')]*12001, [assignment(1, '\ud800')]]:
            r = compare(rows, rows)
            self.assertNotEqual(r['status'], 'pass')
            self.assertTrue(r['issues'])
            json.dumps(r, allow_nan=False)
        self.assertEqual(compare([assignment(1, None)], [assignment(1, 'A')])
                         ['differences'][0]['code'], 'UNKNOWN_NET')

    def test_difference_count_survives_detail_limit(self):
        rows = [assignment(i, 'Q') for i in range(1300)]
        result = compare(rows, [assignment(2000, 'Q')])
        self.assertEqual(result['difference_count'], 1301)
        self.assertLess(len(result['differences']), 1301)
        self.assertEqual(result['status'], 'fail')


if __name__ == '__main__':
    unittest.main()
