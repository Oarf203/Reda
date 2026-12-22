"""AA-15–19. Placement on the same mil geometry consumed by the router."""
from importlib.util import find_spec
import json
import math
import unittest

from reda.pcb import strategy


def board_for(parts, pins=None, **options):
    if pins is None:
        pins = [(k, k, 0, 0) for k in parts]
    pads = [dict(ref=k, pin=str(i), net=net, center=[parts[k][0]+dx, parts[k][1]+dy],
                 layers=[1], size=[10, 10]) for i, (k, net, dx, dy) in enumerate(pins)]
    return strategy._board(dict(parts=parts, outline=[0, 0, 300, 200], pads=pads), options)


def balance(**options):
    return board_for({'J1': [20, 100], 'U1': [150, 100], 'J2': [270, 100]},
                     [('J1', 'L', 0, -10), ('U1', 'L', 0, -10),
                      ('U1', 'R', 0, 10), ('J2', 'R', 0, 10)], movable=['U1'], **options)


@unittest.skipUnless(find_spec('shapely'), 'requires requirements-pcb.txt')
class Hierarchical(unittest.TestCase):
    def place(self, base, r, targets=None, variant=0, **aa):
        from reda.pcb.hierarchical import placement
        work, log = base.clone(), {}
        before = base.parts.copy()
        moves = placement(work, dict(r, _aa=aa, _aa_log=log), variant, targets or {})
        self.assertEqual(base.parts, before)
        self.assertEqual(strategy._replay(base, moves), work)
        self.assertEqual(len({m['ref'] for m in moves}), len(moves))
        json.dumps(log, allow_nan=False)
        return work, moves, log

    def test_fixed_group_member_and_soft_near_without_shared_nets(self):
        board, r = board_for({'X': [20, 60], 'Y': [200, 60], 'Z': [270, 60]},
                             fixed=['X'], movable=['Y', 'Z'])
        for mode in ('light', 'standard', 'full'):
            with self.subTest(mode=mode):
                result = self.place(board, r, mode=mode, groups=[['X', 'Y', 'Z']], near=[['X', 'Y']])
                work, moves, log = result
                self.assertEqual(result, self.place(board, r, mode=mode,
                                                    groups=[['X', 'Y', 'Z']], near=[['X', 'Y']]))
                self.assertEqual(work.parts['X'], board.parts['X'])
                for key in ('near_mil', 'group_span_mil'):
                    self.assertLess(log['after'][key], log['before'][key])
                self.assertGreaterEqual(math.dist(work.parts['X'], work.parts['Y']), 16)
                self.assertTrue(moves)
        work, _, _ = self.place(board, r, {'Y': [230, 110]}, near=[['X', 'Y']])
        self.assertEqual(work.parts['Y'], (230, 110))

    def test_trial_feedback_breaks_equal_hpwl_and_routes(self):
        from reda.pcb.router import route
        from reda.pcb.audit import audit
        board, r = balance()
        for net, direction in [('L', -1), ('R', 1)]:
            work, _, log = self.place(board, r, failed_nets=[net])
            self.assertGreater((work.parts['U1'][0]-150)*direction, 80)
            self.assertEqual(log['before']['hpwl'], log['after']['hpwl'])
            self.assertLess(log['after']['failed_hpwl_mil'], log['before']['failed_hpwl_mil'])
            steps, misses = route(work, dict(r, engine='astar'), 0, [1000])
            self.assertFalse(misses)
            self.assertTrue(steps)
            self.assertFalse(audit(work, r)['failures'])

    def test_exact_window_joint_legalization_and_editor_order(self):
        # A must take B's origin. B has two grid choices and the off-grid zone center.
        board, r = board_for({'A': [60, 60], 'B': [100, 60]}, movable=['A', 'B'],
                             zones={'A': [95, 55, 105, 65], 'B': [105, 55, 125, 65]})
        work, moves, log = self.place(board, r, near=[['A', 'B']])
        self.assertEqual(work.parts, {'A': (100, 60), 'B': (120, 60)})
        self.assertEqual([m['ref'] for m in moves], ['B', 'A'])
        exact = log['exact']
        self.assertFalse(exact['global_optimal'])
        window, = exact['windows']
        self.assertEqual(window['feasible'], 1)
        self.assertGreater(window['combinations'], window['feasible'])
        self.assertIn([120, 60], window['candidates']['B'])
        self.assertTrue(window['optimal'])

    def test_swap_cycle_and_late_failure_are_atomic(self):
        from reda.pcb.hierarchical import placement
        board, r = board_for({'A': [60, 60], 'B': [100, 60], 'C': [190, 60]})
        original = board.clone()
        for targets in ({'A': [100, 60], 'B': [60, 60]},
                        {'A': [50, 60], 'B': [90, 60], 'C': [299, 60]}):
            with self.assertRaisesRegex(ValueError, '没有满足'):
                placement(board, dict(r, _aa={'mode': 'light'}), 0, targets)
            self.assertEqual(board, original)

    def test_all_fixed_sources_preflight(self):
        from dataclasses import replace
        from reda.pcb.geometry import track, via
        from reda.pcb.hierarchical import placement
        for source in ('locked', 'fixed', 'connector', 'locked_net', 'trace', 'via', 'through', 'missing'):
            with self.subTest(source=source):
                board, r = board_for({'A': [30, 60], 'B': [200, 60]})
                if source == 'locked':
                    board.locked.add('B')
                elif source == 'fixed':
                    r['fixed'] = ['B']
                elif source == 'connector':
                    r['strategy'] = dict(roles={'B': source})
                elif source == 'locked_net':
                    board.locked_nets.add('B')
                elif source == 'trace':
                    board.copper.append(track('B', 1, (200, 60), (230, 60), 6))
                elif source == 'via':
                    board.copper.append(via('B', (200, 60), 24, board.layers))
                elif source == 'through':
                    board.copper[-1] = replace(board.copper[-1], layers=(1, 2))
                else:
                    board.copper.pop()
                original = board.clone()
                with self.assertRaisesRegex(ValueError, '固定'):
                    placement(board, r, 1, {'A': [90, 50], 'B': [180, 70]})
                self.assertEqual(board, original)

    def test_real_offset_rotated_pad_cutout_keepout_copper_and_reference(self):
        from dataclasses import replace
        from shapely import Point, Polygon, affinity, box
        from reda.pcb.geometry import CopperIndex, track, via
        from reda.pcb.hierarchical import placement
        board, r = board_for({'A': [20, 100]}, [('A', 'CLK', 12, 0)],
                             reference_nets=['CLK'], net_widths={'CLK': 16},
                             planes={'1': [[0, 0, 250, 200]]}, signal_layers=[1])
        board.outline = Polygon([(0, 0), (300, 0), (300, 200), (180, 200),
                                 (180, 150), (0, 150)]).difference(Point(72, 100).buffer(15))
        board.keepouts = [Point(112, 100).buffer(8)]
        shape = affinity.rotate(box(26, 97, 38, 103), 31)
        board.copper[0] = replace(board.copper[0], shape=shape, anchor=(31, 99))
        board.placements['A'] = dict(x=20, y=100, angle=31, layerId=1)
        board.copper.extend([track('other', 2, (150, 70), (150, 120), 6),
                             via('other', (190, 100), 20, board.layers)])
        board._index = CopperIndex(board)
        for xy in ([60, 100], [100, 100], [138, 100], [178, 100], [231, 100], [130, 170]):
            with self.assertRaisesRegex(ValueError, '没有满足'):
                placement(board, r, 0, {'A': xy})
        work, _, _ = self.place(board, r, {'A': [210.25, 100]})
        pad = work.pads()[0]
        self.assertEqual(pad.anchor, (221.25, 99))
        self.assertEqual(pad.center, (222.25, 100))
        self.assertEqual(work.placements['A']['angle'], 31)
        self.assertEqual(work.placements['A']['x'], 210.25)
        self.assertEqual(work.copper[1:], board.copper[1:])

    def test_electrical_priority_over_feedback_and_near(self):
        board, r = balance(electrical=[dict(kind='bypass', refs=['J1', 'U1'],
                                           max_mil=45, source='test')])
        work, _, _ = self.place(board, r, failed_nets=['R'], near=[['J2', 'U1']])
        self.assertLessEqual(math.dist(work.parts['J1'], work.parts['U1']), 45)

    def test_clearance_channel_estimate_depends_on_stroke(self):
        board, r = balance()
        def pressure(width):
            _, _, log = self.place(board, dict(r, net_widths={'L': width}), {'U1': [50, 100]})
            self.assertTrue(log['routability']['estimate_only'])
            return log['routability']['pressure_mil']
        self.assertGreater(pressure(24), pressure(6))

    def test_density_tracks_net_overlap_and_signal_capacity(self):
        def measure(y, layers):
            parts = {'A': [30, 60], 'B': [270, 60], 'C': [30, y], 'D': [270, y]}
            pins = [(k, 'N1' if k in 'AB' else 'N2', 0, 0) for k in parts]
            board, r = board_for(parts, pins, signal_layers=layers)
            _, _, log = self.place(board, r, {'A': parts['A']})
            return log['routability']
        together = measure(80, [1])
        separate = measure(160, [1])
        both = measure(80, [1, 2])
        self.assertGreater(together['congestion_mil'], separate['congestion_mil'])
        self.assertAlmostEqual(together['peak_utilization'], 2*both['peak_utilization'])

    def test_compare_joint_optimum_to_independent_enumeration(self):
        # Distinct single-pin nets have zero HPWL and no routing demand.
        # These sites are all far enough from the edge to leave two channels.
        from itertools import product
        board, r = board_for({'A': [50, 100], 'B': [220, 100]}, movable=['A', 'B'],
                             zones={'A': [85, 95, 115, 105], 'B': [105, 95, 135, 105]})
        work, _, log = self.place(board, r, near=[['A', 'B']])
        window, = log['exact']['windows']
        scores = []
        for a, b in product((90, 100, 110), (110, 120, 130)):
            distance = abs(b-a)
            if distance < 16:
                continue
            free = distance-16
            cost = 3*distance + max(0, 12-free) + .15*max(0, 24-free)
            scores.append((cost, abs(a-50)+abs(b-220), a, b))
        self.assertEqual(window['combinations'], 9)
        self.assertEqual(len(scores), window['feasible'])
        self.assertEqual(min(scores), (window['cost'], window['travel_mil'],
                                        work.parts['A'][0], work.parts['B'][0]))

    def test_windows_bounded_and_no_implicit_selection(self):
        parts = {str(i): [30+30*i, 90] for i in range(8)}
        board, r = board_for(parts)
        _, moves, _ = self.place(board, r, groups=[list(parts)])
        self.assertFalse(moves)
        for mode in ('light', 'standard', 'full'):
            _, _, log = self.place(board, dict(r, movable=list(parts)), mode=mode, groups=[list(parts)])
            exact = log['exact']
            self.assertGreater(len(exact['windows']), 1)
            self.assertTrue(all(0 < w['combinations'] <= exact['max_combinations']
                                and w['optimal'] for w in exact['windows']))
