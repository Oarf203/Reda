"""T-13 and T-14 offline geometry counterexamples."""
from copy import deepcopy
from importlib.util import find_spec
import json
from pathlib import Path
import re
import shutil
import tempfile
import unittest
from zipfile import ZipFile

from reda import hardware_ir
from tests.pcb.test_pcb import fixture

if find_spec('shapely'):
    from reda.pcb import copper, dfm
    from reda.pcb.geometry import extract


def clean():
    d = copper.example()
    d['fills'][0]['holes'] = []
    return d


def via(**kw):
    return dict(dict(id='V1', net='GND', kind='via', center=[26, 26], diameter=10,
                     drill=4, finished=3.8, tolerance=.2, min_finished=3.5), **kw)


@unittest.skipUnless(find_spec('shapely'), 'requires requirements-pcb.txt')
class Copper(unittest.TestCase):
    def check(self, d, *codes, status='FAIL', **kw):
        baseline = deepcopy(d)
        r = copper.evaluate(d, **kw)
        self.assertEqual(d, baseline)
        self.assertFalse(r['authorized'])
        json.dumps(r, allow_nan=False)
        self.assertEqual(r['status'], status, r)
        actual = {item['code'] for item in r['findings'] + r['unknown']}
        self.assertTrue(set(codes) <= actual, r)
        return r

    def test_split_return_and_recheck(self):
        old = copper.example()
        bad = self.check(old, 'split_reference')
        self.assertEqual(bad['findings'][0]['at'], [100, 60])
        self.assertEqual(bad['findings'][0]['layer'], 2)
        after = self.check(dict(clean(), before=old), status='PASS')
        self.assertEqual(after['before']['status'], 'FAIL')
        self.assertEqual(after['recheck'], 'full')
        self.check(dict(old, before=clean()), 'split_reference')

    def test_slot_and_orphan(self):
        d = clean()
        d['slots'] = [[95, 0, 105, 100]]
        self.check(d, 'split_reference', 'trace_cut', 'open')
        d = clean()
        d['fills'].append(dict(id='island', net='GND', layer=1, rect=[140, 15, 180, 30]))
        self.check(d, 'island')
        d['holes'].append(via(kind='stitch', center=[150, 23]))
        self.check(d, status='PASS')

    def test_narrow_neck(self):
        d = clean()
        d['fills'][0]['polygon'] = [[10, 10], [90, 10], [90, 59], [110, 59], [110, 10],
                                    [190, 10], [190, 90], [110, 90], [110, 61], [90, 61],
                                    [90, 90], [10, 90]]
        self.check(d, 'narrow_neck')
        d['rules']['min_neck'] = 1
        d['traces'][0]['width'] = 1
        self.check(d, status='PASS')

    def test_trace_inside_via_identifies_drill_without_assuming_continuity(self):
        d = clean()
        d['holes'].append(via(net='CLK', center=[100,60], drill=12, diameter=26))
        r = self.check(d, 'trace_cut')
        finding = next(f for f in r['findings'] if f['code']=='trace_cut')
        self.assertEqual((finding['other'],finding['hole_net'],finding['layer']),('V1','CLK',1))
        d['traces'][0].update(points=[[100,60],[101,60]])
        r = self.check(d, 'empty_copper')
        self.assertTrue(any(f.get('other')=='V1' and f.get('hole_kind')=='via' for f in r['findings']))

    def test_domain_mismatch_and_real_short(self):
        d = clean()
        d['pads'][0]['domain'] = 'isolated'
        self.check(d, 'same_name_domains', 'isolation_bridge')
        d['pads'][0]['layer'] = 1
        result = self.check(d, 'same_name_domains')
        self.assertNotIn('isolation_bridge', str(result))
        d['pads'][0].update(layer=2, net='other')
        self.check(d, 'isolation_bridge')
        d['pads'][0]['domain'] = 'logic'
        self.check(d, 'short')
        self.check(dict(clean(), isolation=[[10, 20, 12, 22]]), 'isolation_crossing')

    def test_area_without_polygons_and_missing_intent(self):
        d = clean()
        d['fills'] = [dict(id='cache', layer=2, net='GND', area_mil2=14400)]
        r = copper.evaluate(d)
        self.assertIn('missing_fill', str(r))
        self.assertNotEqual(r['status'], 'PASS')
        self.assertEqual(next(n for n in r['networks'] if n['net'] == 'GND')['pad_groups'], 2)
        self.check({}, 'missing_fill', status='UNVERIFIED')
        self.check(dict(clean(), references={}), 'reference_unknown', status='UNVERIFIED')
        self.check(dict(clean(), domains={}), 'missing_intent', status='UNVERIFIED')

    def test_no_npth_conduction_and_no_virtual_pad_bridge(self):
        d = clean()
        d['pads'][0]['layer'] = 1
        d['holes'].append(via(kind='npth', conductive=True))
        self.check(d, 'npth_conduction', 'open', 'hole_copper')
        d['holes'][-1] = via(kind='pth', rect=[21, 21, 31, 31])
        d['pads'].pop(0)
        d['connections'] = {'V1': dict(mode='direct', layer=2), 'J2.1': dict(mode='direct')}
        self.check(d, status='PASS')
        d['holes'][-1]['drill'] = 12
        self.check(d, 'ring_breakout')

    def test_finished_limits_and_missing_mount(self):
        d = clean()
        d['holes'][0].update(drill=9, finished=7.7, tolerance=.4)
        self.check(d, 'finished_undersize', 'mount_fit')
        del d['holes'][0]['finished']
        self.check(d, 'finished_unknown', 'mount_fit', status='UNVERIFIED')
        d['holes'] = []
        d['keepouts'] = [[-5, 20, 5, 30]]
        self.check(d, 'missing_drill')
        d['mounts'] = []
        d['holes'] = [via(kind='npth', net='', center=[-7, 25])]
        self.check(d, 'hole_edge')

    def test_via_in_pad_requires_both_parties(self):
        d = clean()
        d['holes'].append(via(kind='thermal_via'))
        d['capabilities'] = {'fab': dict(via_in_pad=True, source='synthetic fab')}
        r = self.check(d, 'via_in_pad', status='UNVERIFIED')
        self.assertEqual(r['unknown'][0]['party'], 'assembly')
        d['capabilities']['assembly'] = dict(via_in_pad=True, source='synthetic assembly')
        self.check(d, status='PASS')

    def test_filled_and_capped_via_require_evidence(self):
        d = clean()
        d['holes'].append(via(center=[60, 25], filled=True, capped=True))
        self.check(d, 'filled', 'capped', status='UNVERIFIED')
        d['capabilities'] = {k: dict(source='test', filled=True, capped=True) for k in ('fab', 'assembly')}
        self.check(d, status='PASS')

    def test_thermal_spokes_are_measured_inside_relief(self):
        d = clean()
        d['connections']['J1.1'] = dict(mode='thermal', gap=5, min_width=2, min_spokes=4)
        self.check(d, 'thermal_spokes')
        d['fills'][0]['holes'] = [[[15, 15], [37, 15], [37, 37], [15, 37]]]
        for i, rect in enumerate([[24, 12, 28, 22], [24, 30, 28, 40], [12, 24, 22, 28], [30, 24, 40, 28]]):
            d['fills'].append(dict(id=f'spoke{i}', net='GND', layer=2, rect=rect))
        self.check(d, status='PASS')
        d['fills'][-1]['rect'][3] = 25
        r = self.check(d, 'thermal_spokes')
        self.assertEqual(next(f for f in r['findings'] if f['code'] == 'thermal_spokes')['measured'], 3)

    def test_budget_and_bad_geometry_block(self):
        self.check(dict(clean(), budget=1), status='BLOCKED')
        d = clean()
        d['fills'][0]['polygon'] = [[10, 10], [150, 90], [10, 90], [150, 10]]
        self.check(d, status='BLOCKED')
        self.check(dict(clean(), snapshot='forged', source='../a.eprj3'), status='BLOCKED')

    def test_plated_slot_and_pad_spacing(self):
        d = clean()
        d['holes'].append(via(kind='plated_slot', ends=[[60, 25], [68, 25]],
                              rect=[55, 20, 73, 30]))
        d['connections']['V1'] = dict(mode='direct', layer=2)
        self.check(d, status='PASS')
        d['pads'][0]['rect'] = [41, 20, 54, 32]
        self.check(d, 'pad_gap')

    def test_single_point_device_does_not_permit_short(self):
        d = clean()
        d['traces'] = []
        d['references'] = {}
        d['pads'][1].update(id='J1.2', net='B', domain='isolated')
        d['connections']['J1.2'] = d['connections'].pop('J2.1')
        d['fills'] = [dict(id='a', net='GND', layer=2, rect=[10, 10, 80, 90]),
                      dict(id='b', net='B', domain='isolated', layer=2, rect=[90, 10, 190, 90])]
        d['ties'] = [dict(ref='J1', pads=['J1.1', 'J1.2'])]
        self.check(d, status='PASS')
        d['ties'] *= 2
        self.check(d, 'tie_duplicate')
        d['fills'][0]['rect'][2] = 95
        self.check(d, 'isolation_bridge')

    def test_reference_layer_change_requires_connected_stitch(self):
        d = clean()
        d['layers'] = [1, 3, 4, 2]
        d['references']['CLK'] = dict(net='GND', layers={'1': 2, '3': 4}, return_radius=25)
        d['holes'].append(via(net='CLK', center=[100, 45]))
        for layer in (2, 4):
            fill = deepcopy(d['fills'][0])
            fill['holes'] = [[[90, 35], [110, 35], [110, 55], [90, 55]]]
            fill.update(id=f'F{layer}', layer=layer)
            if layer == 2:
                d['fills'][0] = fill
            else:
                d['fills'].append(fill)
        self.check(d, 'return_via', 'island')
        d['holes'].append(via(id='st', kind='stitch', center=[120, 45]))
        self.check(d, status='PASS')
        d['holes'][-1]['domain'] = 'isolated'
        self.check(d, 'isolation_bridge', 'return_via')

    def test_r3_npth_matches_historical_drill_file(self):
        # Use the archived NC drill file as an independent coordinate/diameter oracle.
        r3 = Path(__file__).resolve().parents[2] / 'projects' / 'BREATH-555-R3'
        with ZipFile(r3 / 'fab' / 'R3-gerber.zip') as archive:
            drill = archive.read('Drill_NPTH_Through.DRL').decode('ascii').splitlines()
        self.assertIn(';TYPE=NON_PLATED', drill)
        self.assertIn('METRIC,LZ,0000.00000', drill)
        tools = {k: float(v) for k, v in re.findall(r'^(T\d+)C([\d.]+)$', '\n'.join(drill), re.M)}
        expected = []
        for line in drill:
            if line in tools:
                diameter = tools[line]
            elif line.startswith('X'):
                x, y = line[1:].split('Y')
                expected.append((float(x), float(y), diameter))
        self.assertEqual(len(expected), 2)

        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp).resolve()
            folder = project / 'engineering' / r3.name
            shutil.copytree(r3 / r3.name, folder)
            source = f'engineering/{r3.name}/{r3.name}.eprj3'
            ir = hardware_ir.read(project, source)
            params = dict(source=source, snapshot=ir['snapshot'])
            data = copper.native(params, project)
            holes = [h for h in data['holes'] if h['kind'] == 'npth']
            self.assertEqual({h['id'] for h in holes}, {'J1.npth:e75', 'J1.npth:e76'})
            actual = sorted((h['center'][0] * .0254, h['center'][1] * .0254, h['drill'] * .0254)
                            for h in holes)
            for row, reference in zip(actual, sorted(expected)):
                for value, nominal in zip(row, reference):
                    self.assertAlmostEqual(value, nominal, delta=.00001)
            result = copper.evaluate(params, project=project)
            self.assertEqual(result['counts']['holes'], 17)
            self.assertEqual(result['counts']['pads'], 107)
            self.assertFalse(result['authorized'])
            self.assertNotEqual(result['status'], 'PASS')
            unknown = {item['subject']: item for item in result['unknown']
                       if item['code'] == 'finished_unknown' and item['kind'] == 'npth'}
            self.assertEqual(set(unknown), {h['id'] for h in holes})
            for h in holes:
                self.assertEqual(unknown[h['id']]['at'], h['center'])
                self.assertEqual(unknown[h['id']]['drill'], h['drill'])
            pcb = folder / ir['pcb']
            report = dfm.check(pcb, ir, extract(pcb, ir), {'overrides': {'npth_hole': .81}})
            self.assertEqual(report['checked']['holes'], 17)
            self.assertEqual({f['subject'] for f in report['findings'] if f['rule'] == 'npth'},
                             {h['id'] for h in holes})
            self.assertEqual(hardware_ir.inventory(folder), ir['files'])

    def test_footprint_fill_semantics_and_bottom_transform(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp).resolve()
            folder = project / 'engineering' / 'demo'
            folder.mkdir(parents=True)
            source = 'engineering/demo/demo.eprj3'
            (project / source).write_text('{"format":"folder"}', encoding='utf8')
            pcb = folder / 'main.epcb2'
            lines = fixture([('J1', 100, 100, 'GND')]).splitlines()

            def record(tag, key, **fields):
                return json.dumps(dict(type=tag, id=key)) + '||' + json.dumps(fields) + '|'

            def fill(key, **changes):
                row = dict(layerId=12, netName='', fillStyle='SOLID', path=['CIRCLE', 20, 5, 4],
                           isBridgingCopper=False, networkList=[], refs=[])
                return record('FILL', key, **{**row, **changes})

            layer = record('LAYER', '["LAYER",12]', layerType='MULTI', use=True)
            for i, line in enumerate(lines):
                if json.loads(line.split('||')[0])['type'] == 'COMPONENT':
                    lines[i] = record('COMPONENT', 'J1', x=100, y=100, angle=90, layerId=2)

            def read(fills, fp_layer=layer, board_layer=layer, board_fill=''):
                contents = lines[:2] + [fp_layer, *fills, lines[2], board_layer, board_fill] + lines[3:]
                pcb.write_text('\n'.join(contents) + '\n', encoding='utf8')
                ir = hardware_ir.read(project, source)
                d = dict(source=source, snapshot=ir['snapshot'])
                return copper.native(d, project), copper.evaluate(d, project=project)

            data, result = read([fill('hole'), fill('silk', layerId=3), fill('copper', layerId=1),
                                 fill('drawing', layerId=13)], board_fill=fill('board'))
            self.assertEqual(len(data['holes']), 1)
            hole = data['holes'][0]
            self.assertEqual(hole['id'], 'J1.npth:hole')
            # Mirror X first, then rotate 90 degrees and translate.
            self.assertEqual(tuple(hole['center']), (95, 80))
            self.assertEqual(hole['drill'], 8)
            self.assertNotIn('finished', hole)
            self.assertEqual(result['counts']['holes'], 1)
            self.assertIn('finished_unknown', str(result['unknown']))

            wrong = record('LAYER', '["LAYER",12]', layerType='DOCUMENT', use=True)
            disabled = record('LAYER', '["LAYER",12]', layerType='MULTI', use=False)
            for changes in (dict(fp_layer=disabled), dict(board_layer=disabled),
                            dict(fp_layer=''), dict(board_layer=''), dict(fp_layer=wrong),
                            dict(board_layer=wrong), dict(fp_layer=layer + '\n' + layer)):
                with self.subTest(changes=changes):
                    data, result = read([fill('x')], **changes)
                    self.assertFalse(data['holes'])
                    self.assertIn('J1.npth:x', str(result['unknown']))

            bad = [fill('duplicate'), fill('duplicate'), fill('noEvidence', isBridgingCopper=None),
                   fill('shape', path=[0, 0, 'L', 8, 8]), fill('truncated', path=['CIRCLE', 1, 2]),
                   fill('negative', path=['CIRCLE', 1, 2, -4]), fill('bridge', isBridgingCopper=True),
                   fill('net', netName='GND'), fill('nets', networkList=['GND']), fill('hatch', fillStyle='HATCH'),
                   fill('plated', plated=True), fill('ref', refs=['pad']), fill('holeLayer', layerId=47)]
            data, result = read(bad)
            self.assertFalse(data['holes'])
            self.assertNotEqual(result['status'], 'PASS')
            for line in bad:
                key = json.loads(line.split('||')[0])['id']
                self.assertIn('J1.npth:' + key, str(result['unknown']))
            ir = hardware_ir.read(project, source)
            report = dfm.check(pcb, ir, extract(pcb, ir), {})
            self.assertEqual(report['checked']['holes'], 0)
            self.assertIn('J1.npth:shape', str(report['limits']))
            self.assertNotEqual(report['status'], 'PASS')

    def test_real_readback_removed_or_stale_geometry_never_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp).resolve()
            folder = project / 'engineering' / 'demo'
            folder.mkdir(parents=True)
            source = 'engineering/demo/demo.eprj3'
            (project / source).write_text('{"format":"folder"}', encoding='utf8')
            pcb = folder / 'main.epcb2'
            parts = [('J1', 40, 100, 'GND'), ('J2', 350, 100, 'GND')]
            pour = ('POUR', dict(key='z', netName='GND', layerId=1,
                                  path=[[10, 10, 390, 10, 390, 200, 10, 200, 10, 10]]))
            fill = ('POURED', dict(key=json.dumps(['POURED', 'z']),
                                   pourFill=[dict(fill=True, path=[[1, 1, 39, 1, 39, 20, 1, 20, 1, 1]])]))
            v = ('VIA', dict(centerX=40, centerY=100, viaType='NORMAL', netName='GND',
                             holeDiameter=4, viaDiameter=10))
            pcb.write_text(fixture(parts, [pour, fill, v]), encoding='utf8')
            before = pcb.read_bytes()
            d = dict(source=source, snapshot=hardware_ir.read(project, source)['snapshot'],
                     domains={'GND': 'logic'}, rules=clean()['rules'],
                     connections={'J1.1:a': dict(mode='direct'), 'J2.1:a': dict(mode='direct')})
            r = self.check(d, 'native_unverified', 'finished_unknown', 'via_in_pad',
                           status='UNVERIFIED', project=project)
            self.assertEqual(r['networks'][0]['pad_groups'], 1)
            self.assertEqual(r['counts']['planes'], 1)
            self.assertEqual(before, pcb.read_bytes())
            self.check(dict(d, fills=[]), status='BLOCKED', project=project)
            pcb.write_text(fixture(parts, [pour]), encoding='utf8')
            self.check(d, status='BLOCKED', project=project)
            d['snapshot'] = hardware_ir.read(project, source)['snapshot']
            result = copper.evaluate(d, project=project)
            self.assertIn('missing_fill', str(result))
            self.assertEqual(result['networks'][0]['pad_groups'], 2)


if __name__ == '__main__':
    unittest.main()
