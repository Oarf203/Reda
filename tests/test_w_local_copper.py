"""W-12 drill-local witnesses against the real T evaluator."""
from copy import deepcopy
from importlib.util import find_spec
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from reda import hardware_ir

if find_spec('shapely'):
    from reda.caba import evaluate
    from reda.pcb import copper
    from reda.pcb.local_copper import assist


def trace(name, points, layer=1, **kw):
    return dict(id=name, points=points, layer=layer, width=2, net='A', **kw)


def via(name='V', x=0, y=0):
    return dict(id=name, kind='via', center=[x, y], net='A', drill=4, diameter=8)


def board():
    return dict(layers=[1, 2], outline=[-60, -60, 60, 60], domains={'A': 'logic'},
                holes=[dict(id='H', kind='npth', center=[0, 0], drill=8)],
                traces=[trace('cut', [[-40, 0], [40, 0]])])


def stub():
    return dict(board(), holes=[via()], traces=[
        trace('stub', [[0, 0], [.5, 0]]), trace('left', [[-20, 0], [0, 0]]),
        trace('right', [[0, 0], [20, 0]], 2)])


@unittest.skipUnless(find_spec('shapely'), 'requires requirements-pcb.txt')
class LocalCopper(unittest.TestCase):
    def review(self, params):
        result = copper.evaluate(params)
        before = deepcopy((params, result))
        report = assist(params, result)
        self.assertEqual((params, result), before)
        self.assertEqual(report['status'], 'UNVERIFIED', report)
        self.assertFalse(report['authorized'])
        self.assertEqual(len(report['cases']), 1, report)
        json.dumps(report, allow_nan=False)
        return report['cases'][0]

    def test_injected_open_and_neighbor_compensation(self):
        d = board()
        d['pads'] = [dict(id=k, layer=1, net='A', rect=[x-2, -2, x+2, 2])
                     for k, x in [('P1', -40), ('P2', 40)]]
        d['fills'] = [dict(id='plane', layer=2, net='A', rect=[-50, -50, 50, 50])]
        self.assertIn('open', [f['code'] for f in copper.evaluate(d)['findings']])
        broken = self.review(d)
        self.assertEqual((broken['geometry'], broken['local_groups']), ('local_separation', 2))
        d['traces'].append(trace('bypass', [[-9, 0], [-9, 7], [9, 7], [9, 0]]))
        bypass = self.review(d)
        self.assertEqual(bypass['geometry'], 'same_layer_path')
        self.assertEqual(bypass['neighbors'], ['bypass'])
        d['traces'][-1]['domain'] = 'other'
        self.assertEqual(self.review(d)['geometry'], 'local_separation')

    def test_remote_route_is_outside_window(self):
        d = board()
        d['traces'].append(trace('remote', [[-10, 0], [-10, 35], [10, 35], [10, 0]]))
        self.assertEqual(copper.evaluate(d)['networks'][0]['components'], 1)
        self.assertEqual(self.review(d)['geometry'], 'local_separation')

    def test_vertical_path_needs_both_bridges(self):
        d = board()
        # The top trace touches the rims but only the central drill cuts it.
        d['traces'].append(trace('bottom', [[-12, 3.5], [-12, 9], [12, 9], [12, 3.5]], 2))
        d['holes'].append(via('L', -12, 3.5))
        self.assertEqual(self.review(d)['geometry'], 'local_separation')
        d['holes'].append(via('R', 12, 3.5))
        case = self.review(d)
        self.assertEqual(case['geometry'], 'cross_layer_path')
        self.assertEqual(set(case['bridges']), {'L', 'R'})
        self.assertIn('barrel_unverified', case['gaps'])
        d['holes'][-1]['plated'] = False
        self.assertEqual(self.review(d)['geometry'], 'local_separation')

    def test_empty_primitive_needs_two_actual_leads(self):
        d = stub()
        case = self.review(d)
        self.assertEqual(case['geometry'], 'cross_layer_path')
        self.assertEqual(case['ring_layers'], [1, 2])
        self.assertEqual(case['neighbors'], ['left', 'right'])
        self.assertEqual({(c['subject'], c['layer']) for c in case['contacts']},
                         {('left', 1), ('right', 2)})
        for change in [dict(net='B'), dict(domain='power'), dict(layer=1),
                       dict(points=[[5, 0], [20, 0]]), dict(points=[[5.1, 0], [20, 0]])]:
            with self.subTest(change=change):
                changed = deepcopy(d)
                changed['traces'][-1].update(change)
                self.assertEqual(self.review(changed)['geometry'], 'unresolved')
        d['traces'] = d['traces'][:1]
        self.assertIn('missing_adjacent_trace', self.review(d)['gaps'])

    def test_only_surviving_copper_can_extend_beyond_ring(self):
        d = stub()
        # A slot leaves the original right trace long, but the fragment
        # touching the ring ends inside it.
        d['slots'] = [[2.7, -1.5, 4.5, 1.5]]
        result = copper.evaluate(d)
        report = assist(d, result)
        case = next(c for c in report['cases'] if c['subject'] == 'stub')
        self.assertEqual(case['neighbors'], ['left'])
        self.assertEqual(case['geometry'], 'unresolved')

    def test_missing_stack_or_invalid_barrel(self):
        d = stub()
        del d['layers']
        self.assertIn('missing_layers', assist(d, copper.evaluate(d))['gaps'])
        self.assertEqual(self.review(d)['geometry'], 'unresolved')
        for change in [dict(plated=False), dict(diameter=3), dict(net='B'), dict(domain='other')]:
            with self.subTest(change=change):
                d = stub()
                d['holes'][0].update(change)
                self.assertEqual(self.review(d)['geometry'], 'unresolved')
        d = stub()
        d['holes'].append(dict(id='H2', kind='npth', center=[0, 1.8], drill=1))
        self.assertEqual(self.review(d)['geometry'], 'unresolved')

    def test_no_single_drill_or_stale_result(self):
        multi = board()
        multi['holes'].append(via('extra', -12))
        self.assertIn('single_drill_not_identified', self.review(multi)['gaps'])
        d = dict(board(), holes=[], slots=[[-2, -6, 2, 6]])
        self.assertIn('single_drill_not_identified', self.review(d)['gaps'])
        bad = dict(d, budget=1)
        self.assertEqual(assist(bad, copper.evaluate(bad))['status'], 'BLOCKED')
        result = evaluate(dict(d, mode='copper'))
        d['domains']['A'] = 'other'
        self.assertEqual(assist(d, result)['status'], 'BLOCKED')
        self.assertEqual(assist(d, copper.evaluate(stub()))['status'], 'BLOCKED')

    def test_route_06_native_snapshot(self):
        folder = Path(__file__).resolve().parents[1] / 'projects/INV48-CN/R10/route-06'
        project_file, = folder.rglob('*.eprj3')
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp).resolve()
            copy = shutil.copytree(project_file.parent, project / 'engineering' / project_file.parent.name)
            source = (copy / project_file.name).relative_to(project).as_posix()
            ir = hardware_ir.read(project, source)
            params = dict(source=source, snapshot=ir['snapshot'])
            result = evaluate(dict(params, mode='copper'), project=project)
            report = assist(params, result, project=project)
            self.assertEqual(result['status'], 'FAIL')
            self.assertEqual(report['status'], 'UNVERIFIED', report)
            self.assertFalse(report['authorized'])
            self.assertIn('missing_fill', report['gaps'])
            self.assertIn('t_report_truncated', report['gaps'])
            cases = {c['subject']: c for c in report['cases']}
            self.assertEqual(len(cases), 5)
            for n, v in [(15, 3), (111, 22), (256, 40), (263, 40)]:
                c = cases[f'trace:{n}']
                self.assertEqual((c['geometry'], c['hole']), ('cross_layer_path', f'via:{v}'))
                self.assertEqual({x['layer'] for x in c['contacts']}, {1, 2})
                self.assertIn('missing_domain', c['gaps'])
                self.assertIn('barrel_unverified', c['gaps'])
            cut = cases['trace:643']
            self.assertEqual((cut['geometry'], cut['local_groups']), ('same_layer_path', 1))
            self.assertEqual(hardware_ir.inventory(copy), ir['files'])
            pcb = copy / ir['pcb']
            pcb.write_bytes(pcb.read_bytes() + b'\n')
            stale = assist(params, result, project=project)
            self.assertEqual((stale['status'], stale['cases']), ('BLOCKED', []))


if __name__ == '__main__':
    unittest.main()
