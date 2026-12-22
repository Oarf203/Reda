"""Placement symmetry tests using the real Board.move and Copper geometry."""
from copy import deepcopy
from dataclasses import replace
from importlib.util import find_spec
from itertools import permutations
import json
import unittest

if find_spec('shapely'):
    from shapely import Polygon, box

    from reda.pcb import equivalence
    from reda.pcb.geometry import Board, Copper, track
    from reda.pcb.rules import validate


def fixture(count=2, mode='standard'):
    board = Board(outline=box(0, 0, 500, 500))
    parts, nets = {}, {}
    for i in range(count):
        ref = 'R' + str(i + 1)
        net = 'S' + str(i // 2)
        x, y = 60 + 100 * (i % 2), 60 + 140 * (i // 2)
        board.parts[ref] = (x, y)
        pose = dict(x=x, y=y, angle=0, layerId=1)
        board.placements[ref] = pose.copy()
        parts[ref] = dict(ref=ref, object='obj-' + ref, line=i, instance=str(i),
                          placement=pose, footprint='0603', kind='resistor',
                          mpn='RC0603', value='10k', pins={'1': net, '2': net + 'B'})
        for pin, name, a in [('1', net, x-10), ('2', net+'B', x+10)]:
            nets.setdefault(name, []).append((ref, pin))
            board.copper.append(Copper('pad', name, (1,), box(a-3, y-4, a+3, y+4),
                                       ref, pin, (a, y), anchor=(a, y), pad_id='id' + pin))
    r = validate(dict(movable=list(parts)), dict(components=parts, nets=nets))
    groups = [list(parts)[i:i+2] for i in range(0, count-1, 2)]
    r.update(_aa=dict(mode=mode, exchangeable=groups, groups=[], near=[], failed_nets=[]),
             _aa_parts=parts, _aa_log={})
    return board, r


def placed(board, coords):
    work = board.clone()
    moves = []
    for i, (x, y) in enumerate(coords, 1):
        ref = 'R' + str(i)
        work.move(ref, x, y)
        moves.append(dict(op='place_components', ref=ref, x=x, y=y))
    return work, moves


def pair(board, r, targets=None, xy=((110, 90), (110, 140))):
    def sig(points):
        work, moves = placed(board, points)
        return equivalence.signature(work, r, targets or {}, moves)
    return sig(xy), sig(reversed(xy))


@unittest.skipUnless(find_spec('shapely'), 'requires requirements-pcb.txt')
class Equivalence(unittest.TestCase):
    def distinct(self, b, r, targets=None):
        a, z = pair(b, r, targets)
        self.assertNotEqual(a['key'], z['key'])
        self.assertFalse(a['orbits'])

    def test_proven_transposition_and_routing_order(self):
        for mode in ('light', 'standard', 'full'):
            b, r = fixture(mode=mode)
            r['_aa'].update(near=[['R1', 'R2']], groups=[['R2', 'R1']])
            r['zones'] = dict.fromkeys(b.parts, [0, 0, 250, 200])
            a, z = pair(b, r)
            self.assertEqual(a['orbits'], [['R1', 'R2']])
            self.assertEqual(a['permutations'], 2)
            self.assertEqual(a['key'], z['key'])
            self.assertNotEqual(a['order_key'], z['order_key'])
            self.assertIsInstance(a['key'], str)
            self.assertEqual(len({a['key'], z['key']}), 1)
            json.dumps(a, allow_nan=False)

    def test_no_implicit_permission_or_transitive_closure(self):
        for allowed in ([], [['R1', 'R2'], ['R2', 'R3']], [['R1', 'X']], [['R1', 'R1']]):
            b, r = fixture(3)
            r['_aa'].update(exchangeable=allowed, groups=[['R1', 'R2']])
            self.distinct(b, r)

    def test_identity_pin_and_pose_evidence(self):
        for change in (dict(value='22k'), dict(mpn='other'), dict(footprint='0402'),
                       dict(kind='diode'), dict(pins={}), dict(placement=None),
                       dict(pins={'1': 'S0B', '2': 'S0'}), dict(unknown=True)):
            with self.subTest(change=change):
                b, r = fixture()
                r['_aa_parts']['R1'].update(change)
                self.distinct(b, r)
        b, r = fixture()
        b.placements['R1']['angle'] = 180
        self.distinct(b, r)
        b, r = fixture()
        del r['_aa_parts']
        self.distinct(b, r)

    def test_exact_pad_geometry_and_existing_copper(self):
        for change in (dict(layers=(1, 2)), dict(layers=(2,)), dict(anchor=(50.00000001, 60)),
                       dict(pin='3'), dict(net='wrong'), dict(center=(49.99, 60)),
                       dict(shape=Polygon([(47, 60), (50, 56), (53, 60), (50, 64)]))):
            with self.subTest(change=change):
                b, r = fixture()
                b.copper[0] = replace(b.copper[0], **change)
                self.distinct(b, r)
        b, r = fixture()
        b.copper.append(track('S0', 1, (20, 20), (30, 20), 6))
        self.distinct(b, r)

    def test_locks_targets_roles_and_named_objectives(self):
        for change in (dict(fixed=['R1']), dict(movable=['R2']), dict(_fixed_origins={'R1': (60, 60)}),
                       dict(strategy=dict(roles={'R1': 'connector', 'R2': 'connector'})),
                       dict(strategy=dict(roles={'R1': 'driver'})), dict(fanout={'R1': [0, 10]}),
                       dict(zones={'R1': [0, 0, 200, 200]}), dict(heights_mm={'R2': 1}),
                       dict(mechanical=dict(moves={'R1': [1, 2]})),
                       dict(electrical=[dict(kind='loop', refs=['R1', 'R3'])]),
                       dict(electrical=[dict(kind='pin_loop', refs=['R1', 'R3'],
                                             supply=['R1.1', 'R3.1'], return_pins=['R1.2', 'R3.2'])])):
            with self.subTest(change=change):
                b, r = fixture(3)
                r.update(change)
                self.distinct(b, r)
        for field, name in [('locked', 'R1'), ('locked_nets', 'S0'), ('unknown', 'unsupported')]:
            b, r = fixture()
            getattr(b, field).add(name)
            self.distinct(b, r)
        b, r = fixture()
        self.distinct(b, r, {'R1': (110, 90)})
        for key in ('near', 'groups'):
            b, r = fixture(3)
            r['_aa'][key] = [['R1', 'R3']]
            self.distinct(b, r)

    def test_objective_and_unrelated_state_are_bound(self):
        b, r = fixture(3)
        a, z = pair(b, r, xy=((70, 80), (150, 80)))
        self.assertNotEqual(a['key'], z['key'])  # different travel
        work, moves = placed(b, [(110, 90), (110, 140)])
        def key():
            return equivalence.signature(work, r, {}, moves)['key']
        original = key()
        moves.reverse()
        self.assertEqual(key(), original)
        r['_aa_log']['diagnostics'] = True
        self.assertEqual(key(), original)
        work.move('R3', 60.00000001, 200)
        changed = key()
        self.assertNotEqual(changed, original)
        work.keepouts.append(box(10, 10, 20, 20))
        self.assertNotEqual(key(), changed)
        before = key()
        moves.pop()
        self.assertNotEqual(key(), before)

    def test_unknown_is_labelled_and_never_a_constant(self):
        for extra in (dict(unknown_limit=3), dict(electrical=[dict(kind='unknown')])):
            b, r = fixture()
            r.update(extra)
            a, z = pair(b, r)
            self.assertTrue(a['fallback'])
            self.assertNotEqual(a['key'], z['key'])
        b, r = fixture()
        work, moves = placed(b, [(110, 90), (110, 140)])
        moves[0]['x'] += 1
        self.assertTrue(equivalence.signature(work, r, {}, moves)['fallback'])

    def test_replay_order_and_invalid_coordinates(self):
        b, r = fixture()
        r['_origins'] = b.parts.copy()
        work, moves = placed(b, [(210, 60), (60, 60)])
        legal = equivalence.signature(work, r, {}, moves)
        illegal = equivalence.signature(work, r, {}, moves[::-1])
        self.assertFalse(legal['fallback'])
        self.assertTrue(illegal['fallback'])
        self.assertNotEqual(legal['key'], illegal['key'])
        work.placements['R1']['angle'] = float('nan')
        self.assertTrue(equivalence.signature(work, r, {}, moves)['fallback'])

    def test_traversal_reordered_to_match_physical_positions(self):
        b, r = fixture()
        r['_aa'].update(rounds=2, priority=['S0'])
        first, moves = placed(b, [(110, 90), (110, 140)])
        other, swapped = placed(b, [(110, 140), (110, 90)])
        other.copper = other.copper[2:] + other.copper[:2]
        a = equivalence.signature(first, r, {}, moves)
        z = equivalence.signature(other, r, {}, swapped)
        self.assertFalse(a['fallback'])
        self.assertEqual(a['order_key'], z['order_key'])

    def test_independent_products_parallel_purity_and_coupling(self):
        b, r = fixture(4, 'full')
        before = deepcopy(r)
        points = [(110, 90), (110, 140), (110, 230), (110, 280)]
        keys = set()
        for left in permutations(points[:2]):
            for right in permutations(points[2:]):
                work, moves = placed(b, left + right)
                snapshot = deepcopy((work.parts, work.placements, work.copper, moves))
                result = equivalence.signature(work, r, {}, moves)
                self.assertEqual(result, equivalence.signature(work, r, {}, moves))
                self.assertEqual(snapshot, (work.parts, work.placements, work.copper, moves))
                self.assertEqual(result['partitions'], 2)
                self.assertTrue(result['parallel'])
                self.assertEqual(result['permutations'], 4)
                keys.add(result['key'])
        self.assertEqual(len(keys), 1)
        self.assertEqual(r, before)
        r['pairs'] = [['S0', 'S1']]
        merged = equivalence.signature(work, r, {}, moves)
        self.assertEqual(merged['partitions'], 1)
        self.assertFalse(merged['parallel'])
