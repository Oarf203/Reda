"""AA-29..31. Offline project protection and independent full-board checks."""
from copy import deepcopy
from dataclasses import replace
from importlib.util import find_spec
import json
import unittest
from unittest.mock import patch

if find_spec('shapely'):
    from shapely import affinity, box
    from reda.pcb import assurance, strategy
    from reda.pcb.geometry import track, via


@unittest.skipUnless(find_spec('shapely'), 'requires requirements-pcb.txt')
class Assurance(unittest.TestCase):
    def setUp(self):
        parts = dict(A=[40, 60], B=[320, 60], C=[40, 180], D=[320, 180])
        self.data = dict(outline=[0, 0, 400, 240], parts=parts,
                         pads=[dict(ref=k, pin='1', net='S' if k in 'AB' else 'H',
                                    center=v, size=[10, 10], layers=[1]) for k, v in parts.items()],
                         traces=[dict(net='H', layer=1, width=6, points=[parts['C'], parts['D']])],
                         locked=['A'], locked_nets=['H'], keepouts=[[180, 105, 220, 125]])
        self.board, self.rules = strategy._board(self.data, dict(movable=['B']))
        self.board.placements = {k: dict(x=x, y=y, angle=0, layerId=1)
                                 for k, (x, y) in self.board.parts.items()}
        self.board.copper = [replace(p, anchor=p.center, pad_id='a') if p.kind == 'pad' else p
                             for p in self.board.copper]
        self.move = dict(op='place_components', ref='B', x=280, y=60)
        self.route = dict(op='route_pcb', net='S', layer=1, width=6, points=[[40, 60], [280, 60]])
        self.steps = [self.move, self.route]

    def check(self, status, *, after=None, steps=None, rules=None, dimension=None):
        if steps is None:
            steps = self.steps
        if after is None:
            after = strategy._replay(self.board, steps)
        result = assurance.verify(self.board, after, self.rules if rules is None else rules, steps)
        json.dumps(result, allow_nan=False)
        self.assertIs(result['release'], False)
        self.assertEqual(result['status'], status, result)
        self.assertEqual(bool(result['failures']), status == 'FAIL')
        if dimension:
            self.assertEqual(result['dimensions'][dimension]['status'], status, result)
        return result

    def test_clean_independent_audit_no_mutation_or_cache(self):
        after = strategy._replay(self.board, self.steps)
        self.rules['_scope'] = object()
        after._index = object()
        saved = deepcopy((self.board, after, self.steps))
        with patch.object(assurance.audit, 'audit', wraps=assurance.audit.audit) as run:
            report = self.check('PASS', after=after)
            run.assert_called_once()
            checked, rules = run.call_args.args
            self.assertIsNone(checked._index)
            self.assertNotIn('_scope', rules)
        self.assertIsNotNone(after._index)
        self.assertEqual(saved, (self.board, after, self.steps))
        self.assertEqual(report['audit']['nets']['S']['length_mil'], 240)
        self.assertEqual(report['dimensions']['copper']['retained'], 1)
        self.assertEqual(report, self.check('PASS', after=after))

    def test_native_roundoff_direction_and_multiplicity(self):
        after = deepcopy(strategy._replay(self.board, self.steps))
        after.move('B', 280 + 1e-10, 60)
        after.copper[-1] = track('S', 1, [280 + 1e-10, 60], [40, 60], 6)
        after.copper.reverse()
        self.check('PASS', after=after)
        after.copper.append(after.copper[0])
        self.check('FAIL', after=after, dimension='copper')
        after.copper.pop()
        after.move('B', 280.0001, 60)
        self.check('FAIL', after=after, dimension='placement')

    def test_immutable_project_and_lock_state(self):
        for field, value, dim in (
            ('locked', set(), 'locks'), ('locked_nets', set(), 'locks'),
            ('outline', self.board.outline.difference(box(100, 90, 110, 100)), 'mechanical'),
            ('keepouts', [box(180, 105, 221, 125)], 'mechanical'),
            ('physical', [dict(id=1, zIndex=3)], 'rules'), ('layers', (1, 3, 2), 'rules'),
            ('routable', (1,), 'rules'), ('rules', dict(min_width=2), 'rules'),
            ('coordinate_profile', dict(bottom_flip='y'), 'rules'),
            ('pours', [dict(id='x')], 'copper'), ('fills', [('H', 1, box(1, 1, 2, 2))], 'copper')
        ):
            with self.subTest(field=field):
                after = strategy._replay(self.board, self.steps)
                setattr(after, field, value)
                self.check('FAIL', after=after, dimension=dim)

    def test_only_translation_of_entire_pad_is_allowed(self):
        for changes in (dict(center=(281, 60)), dict(anchor=(279, 60)), dict(layers=(2,)),
                        dict(shape=box(274, 55, 286, 65)), dict(shape=box(275, 55, 285, 65)
                        .difference(box(276, 56, 277, 57)))):
            with self.subTest(fields=list(changes)):
                after = strategy._replay(self.board, self.steps)
                after.copper[1] = replace(after.copper[1], **changes)
                self.check('FAIL', after=after, dimension='pad_geometry')
        for changes in (dict(pin='2'), dict(pad_id='b'), dict(net='H'), dict(ref='C')):
            after = strategy._replay(self.board, self.steps)
            after.copper[1] = replace(after.copper[1], **changes)
            self.check('FAIL', after=after, dimension='pin_nets')
        for changes in (dict(angle=90), dict(layerId=2), dict(x=320)):
            after = strategy._replay(self.board, self.steps)
            after.placements['B'].update(changes)
            self.check('FAIL', after=after, dimension='placement')

    def test_undeclared_move_and_existing_copper_tampering(self):
        after = strategy._replay(self.board, self.steps)
        self.check('FAIL', after=after, steps=[self.route], dimension='placement')
        self.check('FAIL', after=after, steps=[self.move], dimension='copper')
        held = after.copper[-2]
        for c in (replace(held, width=8), replace(held, width=float('nan')),
                  replace(held, path=((41, 180), (320, 180))),
                  replace(held, shape=affinity.translate(held.shape, 0, .01)),
                  via('H', (200, 180), 24, (1, 2))):
            after.copper[-2] = c
            self.check('FAIL', after=after, dimension='copper')
        after.copper.pop(-2)
        self.check('FAIL', after=after, dimension='copper')

    def test_invalid_or_unauthorized_steps(self):
        valid = strategy._replay(self.board, self.steps)
        for bad in ([None], [{}], [dict(op='sync_pcb')], [dict(self.move, angle=0)],
                    [self.move, self.move], [dict(self.move, x=float('nan'))],
                    [dict(self.route, layer=True)], [dict(self.route, width=8)],
                    [dict(self.route, points=[[0, 0], [0, 0]])],
                    [dict(op='remove_routes', net='H')], [dict(self.route, net='H')],
                    [dict(self.route, net='UNKNOWN')], [self.route]*65):
            with self.subTest(steps=str(bad)[:100]):
                self.check('FAIL', after=valid, steps=bad, dimension='operations')
        for options in (dict(movable=[]), dict(fixed=['B']), dict(strategy=dict(roles={'B': 'mount'})),
                        dict(route=['H']), dict(signal_layers=[2]), dict(net_widths={'S': 8})):
            self.check('FAIL', rules=dict(self.rules, **options), dimension='operations')
        self.board.locked.add('B')
        self.check('FAIL', dimension='locks')
        self.board.locked.remove('B')
        self.board.copper[1] = replace(self.board.copper[1], layers=(1, 2))
        self.check('FAIL', dimension='operations')

    def test_ripup_ordinary_and_strategy_protection(self):
        self.board.copper.append(track('S', 1, (40, 60), (320, 60), 6))
        steps = [dict(op='remove_routes', net='S'), *self.steps]
        self.check('FAIL', steps=steps, dimension='operations')
        r = dict(self.rules, reroute=['S'])
        self.check('PASS', steps=steps, rules=r)
        self.check('FAIL', steps=steps, rules=dict(r, strategy={}), dimension='operations')
        self.check('FAIL', steps=steps[:1], rules=r, dimension='operations')
        self.check('FAIL', steps=self.steps, rules=r, dimension='operations')
        self.board.locked_nets.add('S')
        self.check('FAIL', steps=steps, rules=r, dimension='operations')

    def test_mechanical_target_zone_and_region(self):
        change = dict(schema='reda.mechanical.changes.v1', snapshot='s', unit='mm',
                      moves={'B': [7.112, 1.524]}, keepouts=[])
        r = dict(self.rules, movable=[], mechanical=change)
        self.check('PASS', rules=r)
        self.check('FAIL', rules=dict(r, mechanical=dict(change, moves={'B': [7, 1.524]})),
                   dimension='mechanical')
        self.check('FAIL', rules=dict(r, zones={'B': [280, 30, 360, 100]}), dimension='placement')
        self.check('FAIL', rules=dict(r, strategy=dict(region=[20, 20, 300, 90])), dimension='placement')
        self.check('FAIL', rules=dict(r, strategy=dict(region=[60, 20, 360, 90])), dimension='operations')

    def test_vias_and_drill_evidence(self):
        step = dict(op='add_via', x=160, y=60, net='S', diameter=24, drill=12)
        steps = [*self.steps, step]
        self.check('UNVERIFIED', steps=steps, dimension='copper')
        after = strategy._replay(self.board, steps)
        self.check('FAIL', steps=[*self.steps, dict(step, drill=10)], after=after, dimension='operations')
        after.copper[-1] = via('S', (160, 60), 24, (1, 2), drill=4)
        self.check('FAIL', after=after, steps=steps, dimension='copper')
        after.copper[-1] = via('S', (161, 60), 24, (1, 2))
        self.check('FAIL', after=after, steps=steps, dimension='copper')

    def test_audit_is_independent_of_operation_match(self):
        steps = [self.move, dict(self.route, points=[[40, 60], [60, 180], [280, 60]])]
        report = self.check('FAIL', steps=steps, dimension='audit')
        self.assertEqual(report['dimensions']['operations']['status'], 'PASS')
        self.assertIn('铜箔相交', str(report['failures']))
        self.assertEqual(self.check('FAIL', steps=[])['audit']['open'], ['S'])

    def test_unknowns_on_both_sides_survive_and_failure_wins(self):
        self.board.unknown.add('原板几何缺证')
        after = strategy._replay(self.board, self.steps)
        after.unknown = {'候选几何缺证'}
        report = self.check('UNVERIFIED', after=after)
        self.assertEqual(set(report['unknown']), self.board.unknown | after.unknown)
        after.locked = set()
        self.assertIn('原板几何缺证', self.check('FAIL', after=after)['unknown'])
        report = self.check('UNVERIFIED', steps=[])
        self.assertEqual(report['audit']['open'], ['S'])
        with patch.object(assurance.audit, 'audit', side_effect=ValueError('检查预算不足')):
            self.check('UNVERIFIED', dimension='audit')


    def test_fill_cache_evidence_is_not_connectivity_proof(self):
        self.board.fill_evidence = [dict(line=23, id='p', complete=True, connectivity_proof=False)]
        after = deepcopy(strategy._replay(self.board, self.steps))
        after.fill_evidence[0]['line'] = 21
        self.check('UNVERIFIED', after=after, dimension='copper')
        after.fill_evidence[0]['connectivity_proof'] = True
        self.check('FAIL', after=after, dimension='copper')

    def test_incomplete_board_and_cancelled_audit(self):
        from reda.core import security
        self.board.outline = None
        self.check('UNVERIFIED', dimension='mechanical')
        with patch.object(assurance.audit, 'audit', side_effect=security.AccessDenied('stopped')):
            with self.assertRaises(security.AccessDenied):
                assurance.verify(self.board, strategy._replay(self.board, self.steps), self.rules, self.steps)

    def test_lceda_candidate_readback_matches_planning_replay(self):
        from tests.pcb import test_pcb
        from reda.pcb import service

        case = test_pcb.PCB()
        self.addCleanup(case.doCleanups)
        case.setUp()
        change = dict(schema='reda.mechanical.changes.v1', snapshot=case.base['snapshot'],
                      unit='mm', moves={'R1': [6.351, 2.54]}, keepouts=[[3, 4, 4, 5]])
        opts = dict(mechanical=change, net_widths={'SIG': 7})
        _, before, rules, _ = service.load(case.project, **case.base, options=opts)
        plan = case.call(options=opts)
        steps = plan['steps']
        self.assertEqual([s['op'] for s in steps], ['place_components', 'route_pcb'])
        replay = assurance.verify(before, strategy._replay(before, steps), rules, steps)
        self.assertEqual(replay['status'], 'PASS', replay)
        saved = case.call('pcb_apply', plan_id=plan['id'], options=opts)
        follow = dict(opts, mechanical=dict(change, snapshot=saved['snapshot'], moves={}))
        _, after, _, _ = service.load(case.project, saved['source'], saved['snapshot'], follow)
        self.assertEqual(replay, assurance.verify(before, after, rules, steps))
