"""V-10/W-10 semantic grouping, including the real read-only sheet planner."""
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from reda.generation.schematic import build
from reda.hardware_ir import read, service
from reda.ops import workspace
from reda.pipeline import stages


R3 = Path(__file__).resolve().parents[1] / 'projects/BREATH-555-R3/BREATH-555-R3/BREATH-555-R3.eprj3'


def _project_bytes(root):
    return {f.relative_to(root): f.read_bytes() for f in root.rglob('*') if f.is_file()}


class Schematic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ir = read(R3.parent.parent, 'BREATH-555-R3/BREATH-555-R3.eprj3')

    def test_real_schematic_plan_is_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            with patch.dict(os.environ, REDA_CONFIG_HOME=str(root/'cfg'), REDA_PROJECTS=str(root)):
                project = root/'demo'
                stages.init(project)
                workspace.adopt(project, R3)
                source = 'engineering/BREATH-555-R3/BREATH-555-R3.eprj3'
                ir = read(project, source)
                before = _project_bytes(project)
                for options in ({}, {'groups': [['U3', 'R1'], ['U1', 'U2']]}):
                    result = build(ir, options)
                    args = dict(source=source, snapshot=ir['snapshot'], groups=result['groups'])
                    plan = service.execute(project, 'schematic_plan', args)
                    self.assertEqual(plan['status'], 'PASS')
                    self.assertFalse(plan['authorized'])
                    self.assertEqual(len(plan['placements']), 36)
                    if options:
                        self.assertEqual([p['ref'] for p in plan['placements'][:5]],
                                         ['U3', 'U3', 'R1', 'U1', 'U2'])
                with self.assertRaisesRegex(ValueError, '快照'):
                    service.execute(project, 'schematic_plan', dict(args, snapshot='old'))
                self.assertEqual(before, _project_bytes(project))
                self.assertEqual(ir, read(project, source))

    def test_grouping_and_intent(self):
        before = deepcopy(self.ir)
        result = build(self.ir)
        self.assertEqual(before, self.ir)
        self.assertEqual(result, json.loads(json.dumps(build(self.ir), allow_nan=False)))
        self.assertEqual(result['status'], 'UNVERIFIED')
        self.assertFalse(result['authorized'])
        self.assertCountEqual([r for group in result['groups'] for r in group], self.ir['components'].keys())
        self.assertTrue(any({'R4', 'U1'} <= set(group) for group in result['groups']))
        cost = result['cost']
        self.assertLess(cost['clustered']['weighted_distance'], cost['baseline']['weighted_distance'])
        self.assertEqual(cost['selected'], 'clustered')
        self.assertIn('no_independent_netlist', {g['code'] for g in result['gaps']})
        self.assertIn('U2.3', result['readability']['unconnected'])
        self.assertTrue(result['local_wires'])
        for wire in result['local_wires']:
            self.assertEqual(len(wire['pins']), 2)
            self.assertNotIn(wire['net'], ('GND', 'BAT', 'USB'))
            self.assertFalse(any(pin.startswith('U3.') for pin in wire['pins']))
        hints = result['labels'] + result['local_wires']
        self.assertCountEqual([row['net'] for row in hints], self.ir['nets'].keys())
        self.assertEqual({row['net']: row['pins'] for row in hints}, self.ir['nets'])

    def test_protected_groups_and_page_capacity(self):
        options = dict(groups=[['U3', 'R1', 'U1'], ['R2']], near=[['R1', 'U2']],
                       max_group_size=2, page_capacity=35)
        result = build(self.ir, deepcopy(options))
        self.assertEqual(result['groups'][:2], options['groups'])
        self.assertTrue(all(len(g) <= 2 for g in result['groups'][2:]))
        self.assertEqual(result['readability']['pages'][0]['overflow'], 1)
        self.assertIn('page_capacity', {g['code'] for g in result['gaps']})
        ir = deepcopy(self.ir)
        for r in ('R1', 'R2'):
            ir['components'][r]['group'] = 'fixed'
        self.assertEqual(set(build(ir)['groups'][0]), {'R1', 'R2'})
        with self.assertRaises(ValueError):
            build(ir, options)

    def test_cross_page_ports_and_ambiguous_units(self):
        ir = deepcopy(self.ir)
        page = ir['pages'][0]
        unit = next(p for p in page['parts'] if p['ref'] == 'U3')
        moved = [p for p in page['parts'] if p['ref'] == 'D1'] + [unit]
        page['parts'] = [p for p in page['parts'] if p not in moved]
        ir['pages'].append(dict(page, page='second', parts=moved))
        result = build(ir, dict(near=[['D1', 'R7']]))
        ports = {p['net']: p for p in result['ports']}
        self.assertEqual({p['page']: p['pins'] for p in ports['RED']['pages']},
                         {page['page']: ['R7.2'], 'second': ['D1.2']})
        self.assertNotIn('RED', {w['net'] for w in result['local_wires']})
        self.assertNotIn('BUF', ports)
        self.assertTrue({'near', 'unknown_pin_page'} <= {g['code'] for g in result['gaps']})
        self.assertFalse(any('D1' in g and 'R7' in g for g in result['groups']))
        self.assertIn('series_led', {b['kind'] for b in result['readability']['split_blocks']})

    def test_locality_does_not_connect_different_nets(self):
        result = build(self.ir, dict(near=[['R1', 'R5']]))
        cost = result['cost']
        self.assertEqual(cost[cost['selected']]['unmet_near'], [])
        self.assertEqual(cost['baseline']['unmet_near'], [['R1', 'R5']])
        self.assertTrue(any({'R1', 'R5'} <= set(group) for group in result['groups']))
        for wire in result['local_wires']:
            self.assertEqual(wire['pins'], self.ir['nets'][wire['net']])

    def test_grid_ceiling_counts_units(self):
        ir = deepcopy(self.ir)
        parts = ir['pages'][0]['parts']
        parts.extend([parts[0]] * 13)
        result = build(ir)
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertIn('grid_capacity', {g['code'] for g in result['gaps']})
        self.assertEqual(result['readability']['pages'][0]['symbols'], 49)

    def test_blocked_and_invalid(self):
        ir = dict(self.ir, pages=[], links=[])
        result = build(ir)
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertFalse(result['local_wires'] or result['ports'] or result['labels'])
        ir = deepcopy(self.ir)
        ir['intent']['pins']['U2.3'] = 'GND'
        with self.assertRaisesRegex(ValueError, '引脚意图'):
            build(ir)
        for bad in ([], {'groups': [['R1'], ['R1']]}, {'groups': [[]]}, {'groups': [['R999']]},
                    {'near': [['R1', 'R1']]}, {'near': ['R1']}, {'page_capacity': True},
                    {'max_group_size': 0}, {'nets': {}}, {'authorized': True}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                build(self.ir, bad)
