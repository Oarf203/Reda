"""Z04/05。只在内存中构造不对称焊盘、丝印、孔和简易原生板。"""
import io
import json
import math
from pathlib import Path
import unittest
from unittest.mock import patch

from shapely import Point, Polygon
from reda.pcb import assembly, coordinates, copper, dfm, geometry, ibom, mechanical, service


PROFILE = dict(source='synthetic-v2', bottom_flip='y', polygon_frame='footprint')
LEGACY = dict(source='synthetic-v1', bottom_flip='x', polygon_frame='pad')
MM = .0254


class MemoryBoard:
    name = 'synthetic.epcb2'

    def __init__(self, rows):
        self.content = ''.join(json.dumps(dict(type=kind, id=key)) + '||' + json.dumps(body) + '|\n'
                               for kind, key, body in rows)

    def open(self, **kwargs):
        return io.StringIO(self.content)

    def __truediv__(self, name):
        return self


def board_data(layer=2, angle=90):
    loc = dict(x=160, y=130, layerId=layer, angle=angle)
    multi = ('LAYER', '["LAYER",12]', dict(layerType='MULTI', use=True))
    rows = [
        ('DOCHEAD', 'lib', dict(docType='FOOTPRINT', uuid='lib')),
        multi,
        ('PAD', 'odd', dict(num='1', layerId=1, centerX=17, centerY=6,
                            defaultPad=dict(padType='POLYGON', path=[14, 3, 24, 3, 14, 11, 14, 3]))),
        ('PAD', 'rect', dict(num='2', layerId=1, centerX=-23, centerY=9,
                             defaultPad=dict(padType='RECT', width=9, height=5))),
        ('PAD', 'copy', dict(num='1', layerId=2, centerX=31, centerY=-5,
                             defaultPad=dict(padType='RECT', width=3, height=7))),
        ('PAD', 'slot', dict(num='3', layerId=12, centerX=-35, centerY=-27, plated=True,
                             padAngle=90, hole=dict(holeType='SLOT', width=10, height=4),
                             defaultPad=dict(padType='OVAL', width=25, height=20))),
        ('POLY', 'line', dict(layerId=3, width=2, path=[-24, 9, -22, 9])),
        ('FILL', 'round', dict(layerId=12, path=['CIRCLE', 41, 12, 6], fillStyle='SOLID',
                               refs=[], networkList=[], netName='', isBridgingCopper=False)),
        ('DOCHEAD', 'pcb', dict(docType='PCB', uuid='pcb')), multi,
        ('POLY', 'outline', dict(layerId=11, path=[0, 0, 350, 0, 350, 280, 0, 280, 0, 0])),
        ('COMPONENT', 'u', loc),
        ('ATTR', 'ref', dict(parentId='u', key='Designator', value='U7')),
    ]
    pads = [dict(ref='U7', pin=pin, pad=key, net=net)
            for key, pin, net in [('odd', '1', 'A'), ('rect', '2', 'B'), ('copy', '1', 'A'), ('slot', '3', 'C')]]
    ir = dict(components={'U7': dict(object='u', footprint='lib', placement=loc)}, pads=pads,
              nets=['A', 'B', 'C'], files={'synthetic.epcb2': 'version'}, pcb='synthetic.epcb2', snapshot='s')
    return MemoryBoard(rows), ir


class CoordinateTests(unittest.TestCase):
    def assertPoint(self, p, expected):
        self.assertEqual(len(p), len(expected))
        for a, b in zip(p, expected):
            self.assertAlmostEqual(a, b, places=10)

    def test_two_sides_angles_pin_anchor_contour_and_mechanical_pose(self):
        # 独立给出四种旋转的参考结果，锚点并非三角铜区的质心。
        for side, offsets in [(1, [(17, 6), (-6, 17), (-17, -6), (6, -17)]),
                              (2, [(17, -6), (6, 17), (-17, 6), (-6, -17)])]:
            for angle, (x, y) in zip((0, 90, 180, 270), offsets):
                with self.subTest(side=side, angle=angle):
                    path, ir = board_data(side, angle)
                    original = json.dumps(ir)
                    board = geometry.extract(path, ir, coordinate_profile=PROFILE)
                    self.assertFalse(board.unknown)
                    pads = {p.pad_id: p for p in board.pads()}
                    pad = pads['odd']
                    self.assertEqual((pad.pin, pad.net, pad.layers), ('1', 'A', (side,)))
                    self.assertEqual((pads['rect'].pin, pads['rect'].net), ('2', 'B'))
                    self.assertEqual((pads['copy'].pin, pads['copy'].net, pads['copy'].layers), ('1', 'A', (3-side,)))
                    self.assertEqual(pads['slot'].layers, (1, 2))
                    self.assertPoint(pad.anchor, [160+x, 130+y])
                    self.assertNotEqual(pad.anchor, pad.center)
                    self.assertAlmostEqual(pad.shape.area, 40)
                    self.assertTrue(pad.shape.covers(Point(pad.anchor)))
                    report = ibom.build(board, ir, 's', 'v')
                    mm = report['physical']
                    self.assertEqual(mm['unit'], 'mm')
                    self.assertEqual(report['geometry']['unit'], 'mil')
                    self.assertEqual(mm['parts'][0]['native_angle_deg'], angle)
                    self.assertPoint(mm['pads'][0]['anchor'], [(160+x)*MM, (130+y)*MM])
                    self.assertPoint(mm['pads'][0]['centroid'], [v*MM for v in pad.center])
                    data = mechanical.payload(board, dict(heights_mm={}, fixed=[], mounts_mm=[],
                                                        thickness_mm=1.4, case_margin_mm=2), 'v')
                    part = data['parts'][0]
                    self.assertEqual(part['rotation_deg'], (angle+180*(side == 2)) % 360)
                    world = assembly._transform(part, 1.4, [0, 0, 0])
                    self.assertPoint(world([17*MM, 6*MM, 2]), [(160+x)*MM, (130+y)*MM, -2 if side == 2 else 3.4])
                    self.assertEqual(json.dumps(ir), original)
                    json.dumps(report, allow_nan=False)

    def test_mm_placement_and_oblique_rotation(self):
        p = dict(unit='mm', coordinate_profile=PROFILE, points=[[5, 2]], placement=dict(x=20, y=-4, angle=30, layerId=2))
        out = coordinates.transform(p)
        self.assertPoint(out['points'][0], [21+5*math.cos(math.pi/6), -1.5-math.sqrt(3)])
        self.assertEqual(out['pose'], dict(side='bottom', mirror=True, rotation_deg=210, origin=[20, -4]))
        self.assertFalse(out['authorized'])
        self.assertEqual(out['native_angle_deg'], 30)
        q = coordinates.transform(dict(p, unit='mil'))
        self.assertPoint(q['points'][0], [v*MM for v in out['points'][0]])
        json.dumps(out, allow_nan=False)

    def test_independent_flip_and_polygon_frame_with_offset(self):
        placement = dict(x=0, y=0, angle=0, layerId=2)
        pad = dict(centerX=11, centerY=4, padAngle=90, padOffsetX=2, padOffsetY=1,
                   defaultPad=dict(padType='POLY', path=[11, 4, 14, 4, 11, 5, 11, 4]))
        for flip in ('x', 'y'):
            spec = dict(PROFILE, bottom_flip=flip)
            shape = geometry.pad_shape(pad, placement, spec)
            expected = [(10, -6), (10, -9), (9, -6)]
            if flip == 'x':
                expected = [(-x, -y) for x, y in expected]
            self.assertTrue(shape.equals(Polygon(expected)))
            relative = dict(pad, defaultPad=dict(padType='POLY', path=[0, 0, 3, 0, 0, 1, 0, 0]))
            self.assertTrue(shape.equals(geometry.pad_shape(relative, placement, dict(spec, polygon_frame='pad'))))

    def test_legacy_is_preserved_but_source_ambiguity_visible(self):
        path, ir = board_data()
        old = geometry.extract(path, ir)
        known = geometry.extract(path, ir, coordinate_profile=LEGACY)
        self.assertPoint(old.pads()[0].anchor, [154, 113])
        self.assertTrue(old.pads()[0].shape.equals(known.pads()[0].shape))
        self.assertEqual(len(old.unknown), 2)
        self.assertFalse(known.unknown)
        self.assertTrue(coordinates.transform(dict(unit='mm', placement=ir['components']['U7']['placement']))['limits'])
        self.assertNotEqual(dfm.check(path, ir, old, {})['status'], 'PASS')

    def test_service_drills_silk_copper_and_move(self):
        path, ir = board_data()
        with patch.object(service.hardware_ir, 'inventory', return_value=ir['files']):
            board, _, _ = service.read_board(path, ir, dict(coordinate_profile=PROFILE))
            report = dfm.check(path, ir, board, {})
            self.assertEqual(report['checked']['holes'], 2)
            silk = next(f for f in report['findings'] if f['rule'] == 'silk_pad')
            self.assertPoint(silk['at'], [169, 107])
            self.assertEqual(report['at_unit'], 'mil')
            self.assertEqual(report['physical'], service.preview(board)['physical'])
            with patch.object(service, 'load', return_value=(ir, board, {}, {})) as load, \
                 patch.object(dfm, 'read_pcb', side_effect=lambda _, collect: geometry.read_pcb(path, collect=collect)):
                data = copper.native(dict(source='engineering/a.eprj3', snapshot='s',
                                          coordinate_profile=PROFILE), Path.cwd())
                self.assertEqual(load.call_args.args[-1]['coordinate_profile'], PROFILE)
                self.assertPoint(data['holes'][0]['center'], [172, 171])
                self.assertPoint(data['holes'][1]['_hole'].bounds, [128, 93, 138, 97])
                self.assertPoint(board.pads()[3].center, [133, 95])
                self.assertTrue(data['holes'][1]['_shape'].covers(data['holes'][1]['_hole']))
                self.assertTrue(data['holes'][1]['_shape'].equals(board.pads()[3].shape))
                self.assertTrue(data['pads'][0]['_shape'].equals(board.pads()[0].shape))
                self.assertEqual(data['pads'][0]['layer'], 2)
        clone = board.clone()
        clone.move('U7', 163, 121)
        self.assertPoint(clone.pads()[0].anchor, [169, 138])
        self.assertPoint(board.pads()[0].anchor, [166, 147])
        self.assertPoint(ibom.physical(clone)['parts'][0]['origin'], [163*MM, 121*MM])
        self.assertPoint(ibom.physical(board)['parts'][0]['origin'], [160*MM, 130*MM])

    def test_reject_invalid_profile_units_values_and_budget(self):
        p = dict(unit='mil', placement=dict(x=1, y=2, angle=0, layerId=1))
        for spec in ({}, dict(PROFILE, source=' '), dict(PROFILE, bottom_flip='z'),
                     dict(PROFILE, polygon_frame='auto'), dict(PROFILE, extra=None)):
            with self.assertRaises(ValueError):
                coordinates.transform(dict(p, coordinate_profile=spec))
        for update in (dict(unit='cm'), dict(points=[[True, 2]]), dict(points=[[math.inf, 0]]),
                       dict(points=[[0, 0]]*40001), dict(placement=dict(p['placement'], layerId=True))):
            with self.assertRaises(ValueError):
                coordinates.transform(dict(p, **update))


if __name__ == '__main__':
    unittest.main()
