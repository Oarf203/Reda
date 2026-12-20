"""Synthetic T-15 witnesses. No GUI, FreeCAD, network or project files required."""
import hashlib
import json
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import patch

from reda.integrations import freecad
from reda.pcb import assembly


def fixture():
    p = assembly.example()
    p['parts'] = p['parts'][:1]
    p['obstacles'] = []
    return p


def bind(row, data):
    row.update(mpn='DEMO-1A', footprint='FP-A', step_version='r1')
    row['model'] = dict(format='STEP', unit='mm', mpn='DEMO-1A', footprint='FP-A',
                        version='r1', sha256=hashlib.sha256(data).hexdigest(), origin=[0, 0, 0])


def codes(result):
    return [item['code'] for item in result['issues']]


class Assembly(unittest.TestCase):
    def setUp(self):
        self.data = fixture()
        self.j = self.data['parts'][0]

    def check(self):
        result = assembly.evaluate(self.data)
        self.assertIs(result['authorized'], False)
        json.dumps(result, allow_nan=False)
        return result

    def test_example_and_missing_models(self):
        self.data = assembly.example()
        original = json.dumps(self.data)
        result = self.check()
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertEqual(result['coverage']['real'], 0)
        self.assertEqual(result['coverage']['placeholders'], ['J1', 'U1'])
        self.assertEqual(codes(result).count('MODEL_MISSING'), 2)
        self.assertEqual(result['cost']['excluded'], 2)
        self.assertEqual(result['cost']['sweeps'], 2)
        self.assertEqual(json.dumps(self.data), original)
        self.assertEqual(result, self.check())

    def test_nominal_clear_does_not_authorize(self):
        self.j['model'] = {'placeholder': True, 'verified': True}
        self.data.update(authorized=True, status='PASS', coverage={'real': 1})
        result = self.check()
        self.assertEqual(codes(result), ['MODEL_MISSING'])
        self.assertEqual(result['status'], 'UNVERIFIED')
        self.assertEqual(result['coverage']['ratio'], 0)

    def test_bottom_turn_then_rotate(self):
        self.j.update(side='bottom', mirror=False, rotation_deg=90)
        self.j.pop('port')
        self.j['connector'] = False
        self.j['pins']['expected_xy'] = [10, 11]
        self.data['height_limits']['bottom'] = 5
        self.assertIn('BOTTOM_MIRROR', codes(self.check()))
        self.j['mirror'] = True
        self.j['envelope'] = [-2, -1, 0, 1, 1, 4]
        result = self.check()
        self.assertEqual(codes(result), ['MODEL_MISSING'])
        self.assertEqual(result['envelopes'][0]['box'], [9, 9, -4, 11, 12, 0])
        self.j['pins']['expected_xy'] = [10, 9]
        self.assertIn('PIN1_MISMATCH', codes(self.check()))

    def test_overheight_and_tolerance(self):
        self.data['height_limits']['top'] = 3
        self.assertIn('OVERHEIGHT', codes(self.check()))
        self.data['height_limits']['top'] = 4.05
        self.assertIn('HEIGHT_TOLERANCE', codes(self.check()))
        self.data['height_limits']['top'] = 4.1
        self.assertEqual(codes(self.check()), ['MODEL_MISSING'])

    def test_offset_opening_and_tolerance(self):
        opening = self.j['port']['opening']
        opening[0] = 12.1
        self.assertIn('PORT_MISALIGNED', codes(self.check()))
        opening[0] = 11.9
        self.assertIn('PORT_TOLERANCE', codes(self.check()))

    def test_midstroke_and_diagonal(self):
        obstacle = dict(ref='harness', box=[17, 9, 2, 18, 11, 4], tolerance=.1)
        self.data['obstacles'] = [obstacle]
        self.assertIn('INSERTION_BLOCKED', codes(self.check()))
        obstacle['box'][1:2] = [11.2]
        obstacle['box'][4] = 12
        self.assertIn('INSERTION_TOLERANCE', codes(self.check()))
        self.j['port']['travel'] = [12, 12, 0]
        obstacle['box'] = [22, 10, 2, 23, 11, 4]
        self.assertEqual(codes(self.check()), ['MODEL_MISSING'])
        obstacle['box'] = [22, 19, 2, 23, 20, 4]
        self.assertIn('INSERTION_BLOCKED', codes(self.check()))

    def test_tolerance_only_pair_and_contact(self):
        self.data = assembly.example()
        risk = next(i for i in self.check()['issues'] if i['code'] == 'TOLERANCE_INTERFERENCE')
        self.assertAlmostEqual(risk['gap_mm'], .15)
        self.assertAlmostEqual(risk['worst_mm'], -.05)
        self.assertEqual((risk['ref'], risk['other']), ('J1', 'U1'))
        self.data['parts'][1]['origin'][0] = 7.5
        self.assertIn('ENVELOPE_COLLISION', codes(self.check()))
        self.data['parts'][1]['origin'][0] = 6.8
        self.assertNotIn('TOLERANCE_INTERFERENCE', codes(self.check()))

    def test_drawing_board_cutout_hole_pitch(self):
        self.data['outline'] = [[0, 0], [30, 0], [30, 20], [11, 20], [11, 11],
                                [10, 11], [10, 20], [0, 20], [0, 0]]
        self.data['mounts'] = [[4, 4, 2]]
        self.data['board_drawing'].update(thickness=2, mounts=[[5, 4, 2]])
        self.j['pins']['expected_pitch'] = 2.54
        self.assertTrue({'BOARD_EDGE', 'THICKNESS_MISMATCH', 'HOLE_MISMATCH',
                         'MOUNTS_NOT_DRILL_PROOF', 'PITCH_MISMATCH'} <= set(codes(self.check())))

    def test_board_intrusion_and_mount_edge(self):
        self.j['envelope'][2] = -2
        self.j['envelope'][5] = -.2
        self.data['mounts'] = [[.25, 2, 1]]
        self.data['board_drawing']['mounts'] = [[.25, 2, 1]]
        result = self.check()
        self.assertTrue({'BOARD_INTRUSION', 'WRONG_BOARD_SIDE', 'MOUNT_EDGE'} <= set(codes(result)))

    def test_missing_dimensions_legacy(self):
        self.data['parts'] = [dict(ref='X', origin=[5, 5], box=[4, 4, 6, 6], height=None)]
        result = self.check()
        self.assertEqual(result['status'], 'UNVERIFIED')
        self.assertTrue({'HEIGHT_MISSING', 'PAD_BOX_ONLY', 'POSE_MISSING',
                         'TOLERANCE_MISSING'} <= set(codes(result)))

    def test_binding_snapshot_and_no_file_io(self):
        bind(self.j, b'demo')
        with patch('builtins.open', side_effect=AssertionError), \
                patch.object(Path, 'open', side_effect=AssertionError):
            first = self.check()
            self.assertIn('STEP_UNVERIFIED', codes(first))
            self.assertEqual(first['coverage']['real'], 0)
            self.j['model']['version'] = 'r2'
            changed = self.check()
            self.assertIn('MODEL_BINDING_MISMATCH', codes(changed))
            self.assertNotEqual(first['input_sha256'], changed['input_sha256'])
            self.j['model'].update(version='r1', path='../arbitrary.step')
            self.assertIn('MODEL_BINDING_MISMATCH', codes(self.check()))
            del self.j['model']['path']
            for key in ('mpn', 'footprint', 'unit', 'sha256'):
                old = self.j['model'][key]
                self.j['model'][key] += 'x'
                self.assertIn('MODEL_BINDING_MISMATCH', codes(self.check()))
                self.j['model'][key] = old
            self.data['expected_snapshot'] = 'old'
            self.assertIn('STALE_SNAPSHOT', codes(self.check()))

    def test_budget_and_invalid(self):
        self.data = assembly.example()
        self.data['pair_budget'] = 1
        result = self.check()
        self.assertIn('PAIR_BUDGET', codes(result))
        self.assertEqual(result['cost']['pairs'], 1)
        for field, value in [('pair_budget', True), ('unit', 'mil'), ('parts', []),
                             ('parts', [self.j]*2), ('parts', [self.j]*97),
                             ('thickness', float('nan')), ('thickness', float('inf')),
                             ('thickness', False), ('extra', Path('not-json'))]:
            with self.subTest(field=field):
                result = assembly.evaluate({**self.data, field: value})
                self.assertEqual(result['status'], 'INVALID')
                self.assertIs(result['authorized'], False)

    def test_binding_cannot_override_board(self):
        raw = dict(self.data, parts=[dict(ref='J1', fixed=True, box=[9, 9, 11, 11],
                                          origin=[10, 10], height=4)])
        with self.assertRaises(ValueError):
            freecad.assembly_payload(raw, {}, 'wrong')
        with self.assertRaises(ValueError):
            freecad.assembly_payload(raw, {'J1': {'fixed': False}}, raw['snapshot'])
        with self.assertRaises(ValueError):
            freecad.assembly_payload(raw, {'J1': {'origin': [1, 2]}}, raw['snapshot'])
        data = freecad.assembly_payload(raw, {'J1': {'side': 'bottom'}}, raw['snapshot'])
        self.assertEqual(data['parts'][0]['side'], 'bottom')
        self.assertTrue(data['parts'][0]['fixed'])
        self.assertNotIn('side', raw['parts'][0])


# This fragment exercises the transport checks only. Part.read is a test double.
STEP = (b'ISO-10303-21;\nHEADER;ENDSEC;DATA;'
        b'#12=(LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI.,.METRE.));'
        b'ENDSEC;END-ISO-10303-21;')


class Vector(tuple):
    def __new__(cls, *xyz):
        return super().__new__(cls, xyz)

    def __sub__(self, other):
        return Vector(*(a-b for a, b in zip(self, other)))


class Exchange(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.data = fixture()
        self.j = self.data['parts'][0]
        self.store(STEP)
        self.reads = []
        self.placement = []
        self.volume = 0.
        self.distance = .3
        self.app = Obj(Vector=Vector, Rotation=self.rotation, Placement=self.place)
        self.part = Obj(read=self.read)
        self.enterContext(patch.dict(sys.modules, FreeCAD=self.app, Part=self.part))

    def store(self, data):
        bind(self.j, data)
        self.file = self.root / (self.j['model']['sha256'] + '.step')
        self.file.write_bytes(data)

    def place(self, translation, rotation):
        self.placement.append(translation)
        return Obj(multiply=lambda other: None)

    def rotation(self, axis, angle):
        return Obj(multVec=lambda v: v, multiply=lambda other: other)

    def read(self, path):
        self.reads.append(Path(path).read_bytes())
        bounds = Obj(XMin=8., YMin=8., ZMin=1.6, XMax=12., YMax=12., ZMax=5.6)
        return Obj(isNull=lambda: False, isValid=lambda: True, Solids=[1], Volume=20.,
                   Placement=None, BoundBox=bounds,
                   common=lambda other: Obj(Volume=self.volume, isValid=lambda: True),
                   distToShape=lambda other: (self.distance,))

    def inspect(self):
        report, shapes = freecad.inspect_steps(self.data, self.root)
        self.assertIs(report['authorized'], False)
        self.assertEqual(report['coverage']['real'], len(shapes))
        return report

    def test_model_loaded_and_placed(self):
        self.j['model']['origin'] = [1, 0, 0]
        self.j['pins']['expected_xy'] = [8, 10]
        self.j['envelope'][3] += 1
        self.assertIn('PORT_TOLERANCE', codes(self.inspect()))
        self.j['port']['plug'] = [3, -1, 1, 5, 1, 3]
        report = self.inspect()
        self.assertEqual(self.reads, [STEP, STEP])
        self.assertEqual(self.placement, [(9, 10, 1.6)] * 2)
        self.assertEqual(report['coverage']['real_refs'], ['J1'])
        self.assertEqual(report['cost']['step_bytes'], len(STEP))
        self.assertEqual(report['status'], 'SCREENED')

    def test_missing_failed_stale_and_tampered(self):
        with patch.dict(sys.modules, FreeCAD=None):
            self.assertIn('FREECAD_UNAVAILABLE', codes(self.inspect()))
        self.data['expected_snapshot'] = 'old'
        self.assertIn('STALE_SNAPSHOT', codes(self.inspect()))
        del self.data['expected_snapshot']
        self.file.write_bytes(b'changed')
        self.assertIn('STEP_HASH_MISMATCH', codes(self.inspect()))
        bind(self.j, b'absent')
        self.assertIn('STEP_NOT_FOUND', codes(self.inspect()))
        self.store(STEP.replace(b'.MILLI.', b'$'))
        self.assertIn('STEP_UNIT_UNVERIFIED', codes(self.inspect()))
        self.store(STEP.replace(b'DATA;', b'REFERENCE;DATA;'))
        self.assertIn('STEP_UNSUPPORTED', codes(self.inspect()))
        self.assertFalse(self.reads)
        self.store(STEP)
        self.part.read = lambda path: Obj(isNull=lambda: True)
        self.assertIn('STEP_INVALID_SOLID', codes(self.inspect()))
        self.part.read = lambda path: 1/0
        report = self.inspect()
        self.assertEqual(report['coverage']['real'], 0)
        self.assertIn('STEP_READ_FAILED', codes(report))

    def test_size_budget_and_placeholder_exclusion(self):
        kernel = freecad._FreeCAD(self.root, self.app, self.part)
        kernel.bytes_left = len(STEP)-1
        report = assembly._run(self.data, kernel)
        self.assertIn('STEP_SIZE_LIMIT', codes(report))
        self.j['placeholder'] = True
        report = self.inspect()
        self.assertEqual(report['coverage']['real'], 0)
        self.assertFalse(self.reads)

    def test_narrow_phase_and_budget(self):
        self.data['parts'].append(dict(self.j, ref='J2', connector=False, port=None))
        report = self.inspect()
        self.assertNotIn('ENVELOPE_COLLISION', codes(report))
        self.assertEqual(report['cost']['solid_checks'], 1)
        self.distance = .1
        self.assertIn('TOLERANCE_INTERFERENCE', codes(self.inspect()))
        self.volume = .8
        self.assertIn('SOLID_COLLISION', codes(self.inspect()))
        self.volume = float('nan')
        self.assertIn('SOLID_CHECK_FAILED', codes(self.inspect()))
        self.data['solid_budget'] = 0
        report = self.inspect()
        self.assertEqual(report['cost']['solid_checks'], 0)
        self.assertIn('SOLID_BUDGET', codes(report))
        self.assertIn('ENVELOPE_COLLISION', codes(report))

    def test_macro_step_translation_and_lock(self):
        self.app.ActiveDocument = None
        dialog = Obj(getOpenFileName=lambda *a: ('', ''))
        macro = Path(__file__).resolve().parents[1]/'scripts/RedaPCB.FCMacro'
        with patch.dict(sys.modules, FreeCADGui=Obj(), PySide=Obj(QtGui=Obj(QFileDialog=dialog))):
            changes = runpy.run_path(str(macro))['changes']
        self.j['fixed'] = False
        base = Obj(Placement=Obj(Base=Obj(Length=0), Rotation=Obj(Angle=0)),
                   RedaModel=json.dumps(self.data))
        rotation = Obj(Q=[0, 0, 0, 1])
        item = Obj(RedaRef='J1', RedaPose='[9, 10, 1.6, 0, 0, 0, 1]',
                   Placement=Obj(Base=Obj(x=10, y=10, z=1.6), Rotation=rotation))
        doc = Obj(RedaBoard=base, Objects=[item])
        self.assertEqual(changes(doc)['moves'], {'J1': [11, 10]})
        item.Placement.Base.z = 2
        with self.assertRaisesRegex(ValueError, 'XY'):
            changes(doc)
        item.Placement.Base.z = 1.6
        rotation.Q = [0, 0, 1, 0]
        with self.assertRaisesRegex(ValueError, 'XY'):
            changes(doc)
        rotation.Q = [0, 0, 0, -1]
        self.j['fixed'] = True
        base.RedaModel = json.dumps(self.data)
        with self.assertRaisesRegex(ValueError, 'Fixed'):
            changes(doc)


class NativeSmoke(unittest.TestCase):
    def test_freecad_box_roundtrip(self):
        # Optional kernel witness. Deliberately avoid importing any GUI module.
        try:
            import FreeCAD
            import Part
        except ImportError:
            self.skipTest('FreeCAD Part unavailable')
        with TemporaryDirectory() as root:
            source = Path(root)/'source.step'
            Part.makeBox(4, 4, 4, FreeCAD.Vector(-2, -2, 0)).exportStep(str(source))
            data = fixture()
            row = data['parts'][0]
            bind(row, source.read_bytes())
            source.rename(Path(root)/(row['model']['sha256'] + '.step'))
            data['parts'].append(dict(row, ref='J2', connector=False, port=None))
            report, shapes = freecad.inspect_steps(data, root)
            self.assertEqual(len(shapes), 2, report)
            self.assertIn('SOLID_COLLISION', codes(report))
            self.assertIs(report['authorized'], False)


if __name__ == '__main__':
    unittest.main()
