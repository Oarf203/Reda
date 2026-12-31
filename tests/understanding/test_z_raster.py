"""Z25–28。仅用代码绘制合成图，内存往返编码，不落盘，不启动 OCR/模型进程。"""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

try:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
except ImportError:
    Image = None

from reda.understanding import raster, raster_input


PATH = Path('synth.png')


def encode(image, fmt='PNG'):
    data = BytesIO()
    image.save(data, fmt)
    return data.getvalue()


class RasterBoundary(unittest.TestCase):
    def unknown(self, result):
        self.assertEqual(result['status'], 'unknown')
        self.assertIs(result['verified'], False)
        self.assertTrue(result['issues'])
        self.assertFalse(any(result[k] for k in raster.COLLECTIONS))
        json.dumps(result, allow_nan=False)

    def test_modes_and_switches_do_not_accept_commands(self):
        with patch.object(raster_input, '_local_bytes') as reader:
            for options in (dict(ocr='tesseract'), dict(ocr=1), dict(mode={}), dict(mode='url')):
                self.unknown(raster.read(PATH, **options))
            for enabled in (None, False, 1, 'yes', {}):
                self.unknown(raster.adapt_sina(PATH, {}, enabled=enabled))
            reader.assert_not_called()

    def test_path_rejections(self):
        with patch.object(Path, 'open', side_effect=AssertionError) as opened:
            for path in ('not-a-path', Path('//server/share/x.png'), Path('../not.png'),
                         Path('https://server/x.png'), Path('a.exe'), Path('NUL.png'),
                         Path('a.txt:x.png'), Path('bad\0name.png')):
                self.unknown(raster.read(path))
            opened.assert_not_called()

    def test_missing_dependency_fails_closed(self):
        with patch.dict('sys.modules', {'PIL': None}):
            self.unknown(raster.read(PATH))

    def test_link_and_file_budget(self):
        info = SimpleNamespace(st_size=raster_input.MAX_BYTES+1, st_mode=0o100644)
        with patch.object(raster_input, 'linked', return_value=True):
            with self.assertRaisesRegex(ValueError, '链接'):
                raster_input._local_bytes(PATH)
        with patch.object(raster_input, 'linked', return_value=False), patch.object(Path, 'stat', return_value=info):
            with self.assertRaisesRegex(ValueError, '16 MiB'):
                raster_input._local_bytes(PATH)


@unittest.skipUnless(Image, '需要 Pillow')
class RasterCases(unittest.TestCase):
    def setUp(self):
        self.image = Image.new('RGB', (200, 120), 'white')
        self.draw = ImageDraw.Draw(self.image)

    def check(self, result):
        self.assertEqual(json.loads(json.dumps(result, allow_nan=False)), result)
        self.assertIs(result['verified'], False)
        self.assertTrue(result['review_required'])
        self.assertEqual(result['model_calls'], 0)
        for key in raster.COLLECTIONS:
            for row in result[key]:
                self.assertEqual(row['page'], '1')
        return result

    def read(self, fmt='PNG', **kwargs):
        raw = encode(self.image, fmt)
        with patch.object(raster_input, '_local_bytes', return_value=raw):
            result = raster.read(PATH.with_suffix('.'+fmt.lower()), **kwargs)
        return self.check(result)

    def test_corrupt_files_and_limits(self):
        png = encode(self.image)
        for raw in (b'', b'bad', png[:-12], png[:38]+b'\x00\x00\x00'+png[41:], png+b'invalid'):
            with patch.object(raster_input, '_local_bytes', return_value=raw):
                self.assertEqual(raster.read(PATH)['status'], 'unknown')
        self.image = Image.new('L', (raster_input.MAX_SIDE+1, 2))
        result = self.read(region=[1, 0, 5, 2])
        self.assertEqual(result['status'], 'unknown')
        self.assertIn('8192', result['issues'][0])
        self.image = Image.new('1', (3000, 3000))
        self.assertEqual(self.read()['status'], 'unknown')

    def test_region_validation_and_blank_input(self):
        for region in ([], {}, '0,0,10,10', [False, 0, 1, 1], [0, 0, float('inf'), 1],
                       [-1, 0, 100, 2], [0, 0, 201, 1], [1, 1, 1, 3], [0, 0, 5.0, 9]):
            result = self.read(region=region)
            self.assertEqual(result['status'], 'unknown')
            self.assertIn('区域', result['issues'][0])
        for mode in ('schematic', 'pcb'):
            result = self.read(mode=mode, ocr=True)
            self.assertEqual(result['status'], 'unknown')
            self.assertEqual(result['ocr']['status'], 'unknown')
            self.assertTrue(result['issues'])

    def test_jpeg_bmp_and_transparency(self):
        self.draw.line((20, 40, 113, 40), 'black', 3)
        for fmt in ('JPEG', 'BMP', 'PNG'):
            data = self.read(fmt)
            self.assertEqual(data['format'], fmt)
            self.assertEqual(data['segments'][0]['a'], [20, 40])
            self.assertEqual(data['segments'][0]['b'], [113, 40])
        self.image = Image.new('RGBA', (120, 90), (0, 0, 0, 0))
        ImageDraw.Draw(self.image).line((20, 25, 94, 25), (0, 0, 0, 255))
        self.assertEqual(self.read()['segments'][0]['a'], [20, 25])

    def test_no_dot_dot_and_tee(self):
        self.draw.line((6, 60, 190, 60), 'black')
        for x in (48, 90):
            self.draw.line((x, 14, x, 99), 'black')
        self.draw.ellipse((87, 57, 93, 63), fill='black')
        self.draw.line((135, 60, 135, 100), 'black')
        data = self.read()
        self.assertEqual(len(data['segments']), 4)
        self.assertEqual({r['kind'] for r in data['crossings']}, {'crossing', 'tee', 'dot'})
        self.assertEqual([r['point'] for r in data['junctions']], [[90, 60], [135, 60]])
        for row in data['crossings']:
            local = self.read(region=row['region'])
            self.assertEqual(local['status'], 'candidates', local['issues'])
            self.assertEqual(local['scale'], 2)
            self.assertEqual(len(local['segments']), 2)
            self.assertEqual([(c['point'], c['kind']) for c in local['crossings']],
                             [(row['point'], row['kind'])])
            self.assertEqual(local['image_sha256'], data['image_sha256'])

    def test_thick_tee_and_clipped_crossing(self):
        for width in (2, 3, 4):
            with self.subTest(width=width):
                self.draw.rectangle((0, 0, 199, 119), 'white')
                self.draw.line((20, 60, 180, 60), 'black', width)
                self.draw.line((110, 60, 110, 105), 'black', width)
                self.draw.line((50, 15, 50, 100), 'black', width)
                data = self.read()
                self.assertEqual([j['point'] for j in data['junctions']], [[110, 60]])
                self.assertEqual([r['kind'] for r in data['crossings']], ['crossing', 'tee'])
                self.assertIn([110, 60], [s['a'] for s in data['segments']])
        cut = self.read(region=[50, 20, 96, 95])
        self.assertFalse(cut['junctions'])
        self.assertTrue(cut['issues'])

    def test_quality_detects_blur_and_skew(self):
        for y in range(10, 116, 20):
            self.draw.line((12, y, 186, y), 'black', 2)
        clean = self.read()
        original = self.image
        self.image = original.rotate(4, fillcolor='white')
        rotated = self.read()
        self.assertEqual(rotated['quality']['skew_degrees'], 4)
        self.assertTrue(rotated['issues'])
        self.image = original.filter(ImageFilter.GaussianBlur(2))
        blurred = self.read()
        self.assertLess(blurred['quality']['edge_strength'], clean['quality']['edge_strength'])
        self.assertTrue(blurred['issues'])

    def test_uncertain_marker_never_joins(self):
        self.draw.line((20, 42, 170, 42), 'black')
        self.draw.line((80, 10, 80, 113), 'black')
        self.draw.rectangle((80, 42, 83, 45), fill='black')
        result = self.read()
        self.assertEqual(result['junctions'], [])
        self.assertEqual(result['crossings'][0]['kind'], 'unknown')
        self.assertTrue(result['issues'])

    def test_regions_preserve_coordinates_and_do_not_bridge_gaps(self):
        self.draw.line((4, 60, 90, 60), 'black')
        self.draw.line((95, 60, 180, 60), 'black')
        self.draw.line((18, 90, 175, 90), 'black')
        result = self.read(region=[54, 40, 132, 82])
        self.assertEqual([(row['a'], row['b']) for row in result['segments']],
                         [([54, 60], [90, 60]), ([95, 60], [131, 60])])
        self.assertEqual(len(result['gaps']), 1)
        self.assertEqual(result['gaps'][0]['a'], [90, 60])

    def body(self):
        self.draw.rectangle((76, 47, 122, 85), outline='black')
        self.draw.line((12, 66, 76, 66), 'black')
        self.draw.line((122, 66, 190, 66), 'black')

    def test_unidentified_body_not_a_wire(self):
        self.body()
        data = self.read()
        self.assertEqual(data['parts'][0]['ref'], '')
        self.assertEqual(len(data['segments']), 2)
        self.assertEqual([p['point'] for p in data['pins']], [[76, 66], [122, 66]])
        self.assertTrue(all(p['pin'] == '' for p in data['pins']))
        self.assertFalse(data['junctions'])
        self.assertEqual(data['ocr']['status'], 'disabled')
        self.assertTrue(data['issues'])

    def test_capacitor_and_rotation(self):
        self.draw.line((75, 37, 75, 73), 'black')
        self.draw.line((86, 37, 86, 73), 'black')
        self.draw.line((25, 55, 75, 55), 'black')
        self.draw.line((86, 55, 148, 55), 'black')
        for _ in range(2):
            data = self.read()
            self.assertEqual(data['symbols'][0]['kind'], 'parallel_plates')
            self.assertEqual(len(data['pins']), 2)
            self.assertEqual(len(data['segments']), 2)
            self.assertEqual(data['junctions'], [])
            self.image = self.image.transpose(Image.Transpose.TRANSPOSE)

    def test_local_ocr_and_pin_assignment(self):
        self.body()
        font = ImageFont.load_default()
        for pos, word in [((90, 29), 'R1'), ((84, 88), '10k'), ((7, 26), 'GND'),
                          ((65, 52), '1'), ((127, 52), '2')]:
            self.draw.text(pos, word, fill='black', font=font)
        self.assertFalse(self.read()['texts'])
        data = self.read(ocr=True)
        self.assertEqual(data['ocr']['status'], 'candidates')
        self.assertEqual(data['labels'][0]['text'], 'GND')
        self.assertEqual(data['labels'][0]['scope'], 'unknown')
        part = data['parts'][0]
        self.assertEqual((part['ref'], part['value']), ('R1', '10k'))
        self.assertEqual([(p['ref'], p['pin']) for p in data['pins']], [('R1', '1'), ('R1', '2')])
        zoom = self.read(ocr=True, region=[80, 20, 120, 43])
        self.assertEqual([t['text'] for t in zoom['texts']], ['R1'])
        self.assertGreaterEqual(zoom['texts'][0]['point'][0], 90)
        self.assertFalse(zoom['parts'])

    def test_duplicate_reference_not_assigned(self):
        self.body()
        for y in (29, 89):
            self.draw.text((85, y), 'R1', 'black', font=ImageFont.load_default())
        result = self.read(ocr=True)
        self.assertEqual(len(result['texts']), 2)
        self.assertFalse(result['parts'][0]['ref'])

    def test_pcb_only_proposes_locations(self):
        self.draw.rectangle((14, 12, 185, 105), fill=(20, 134, 40))
        self.draw.rectangle((70, 40, 110, 80), fill='black')
        self.draw.ellipse((30, 30, 46, 46), fill='silver')
        self.draw.ellipse((34, 34, 42, 42), fill='black')
        self.draw.rectangle((120, 43, 135, 56), fill='gold')
        result = self.read(mode='pcb')
        positions = {p['kind']: p['point'] for p in result['locations']}
        self.assertEqual(positions['hole'], [38, 38])
        self.assertEqual(positions['component'], [90, 60])
        self.assertIn('pad', positions)
        self.assertIn('board', positions)
        for key in ('parts', 'segments', 'pins', 'junctions', 'labels'):
            self.assertEqual(result[key], [])
        local = self.read(mode='pcb', region=[55, 24, 165, 97])
        self.assertIn([90, 60], [p['point'] for p in local['locations']])
        self.assertTrue(result['issues'])

    def test_many_strokes_fail_without_partial_graph(self):
        for i in range(0, 190, 2):
            self.draw.line((i, 0, i, 119), 'black')
        with patch('reda.understanding.raster_geometry.MAX_LINES', 16):
            data = self.read()
        self.assertEqual(data['status'], 'unknown')
        self.assertFalse(data['segments'])

    def package(self):
        self.body()
        # 摘要和导入必须用同一份文件字节，不能假定重新编码会生成相同文件。
        self.raw = encode(self.image)
        return dict(image_sha256=sha256(self.raw).hexdigest(),
                    region=[30, 20, 150, 100], coordinates='region',
                    components=[dict(ref='R2', value='1k', bbox=[46, 27, 93, 66],
                                     pins=[dict(pin='1', point=[46, 46])])],
                    segments=[dict(a=[0, 46], b=[46, 46])],
                    labels=[dict(text='VCC', point=[0, 46], scope='global')])

    def adapt(self, data):
        info = SimpleNamespace(st_size=len(self.raw), st_mode=0o100644,
                               st_ino=23, st_dev=5, st_mtime_ns=10)
        # 走与真实路径相同的打开、文件身份和读取预算校验，只模拟操作系统文件接口。
        stream = BytesIO(self.raw)
        stream.fileno = lambda: 117
        with (patch.object(raster_input, 'linked', return_value=False),
              patch.object(Path, 'stat', return_value=info),
              patch.object(Path, 'open', return_value=stream),
              patch.object(raster_input.os, 'fstat', return_value=info)):
            out = raster.adapt_sina(PATH, data, enabled=True, region=[30, 20, 150, 100])
        return self.check(out)

    def test_offline_sina_maps_coordinates_and_downgrades_claims(self):
        data = self.package()
        before = deepcopy(data)
        result = self.adapt(data)
        self.assertEqual(before, data)
        self.assertEqual(result['status'], 'candidates', result['issues'])
        self.assertEqual(result['image_sha256'], data['image_sha256'])
        self.assertEqual(len(result['pins']), 1, result['issues'])
        self.assertEqual(result['pins'][0]['point'], [76, 66])
        self.assertEqual(result['segments'][0]['a'], [30, 66])
        self.assertEqual(result['labels'][0]['scope'], 'unknown')
        self.assertEqual(result['parts'][0]['ref'], 'R2')
        self.assertEqual(result['evidence'], 'vlm_proposal_unverified')

    def test_sina_rejects_entire_invalid_package(self):
        data = self.package()
        for changes in (dict(image_sha256='0'*64), dict(region=None), dict(region=[30, 20, 148, 100]),
                        dict(command='noop'), dict(verified=True), dict(confidence=float('nan')),
                        dict(labels=[dict(text='\x00', point=[2, 3])]),
                        dict(segments=[dict(a=[1, 2], b=[1, 2])]),
                        dict(parts=[dict(ref='R2', x=1, y=2)]),
                        dict(pins=[dict(ref='R2', pin='1', point=[1, 2])]),
                        dict(pins=[dict(ref='R3', pin='2', point=[1, 2])]),
                        dict(junctions=[dict(point=[True, 1])]), dict(segments=[{}]*1601),
                        dict(junctions=[dict(point=[120, 44])])):
            with self.subTest(keys=list(changes)):
                out = self.adapt(dict(data, **changes))
                self.assertEqual(out['status'], 'unknown')
                self.assertTrue(out['issues'])
                self.assertFalse(any(out[key] for key in raster.COLLECTIONS))


if __name__ == '__main__':
    unittest.main()
