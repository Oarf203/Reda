"""完全自建的双面小板。所有输入都在临时目录生成，禁止引用项目或外来样板。"""
import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from reda.checks import engineering
from reda.hardware_ir import _bom
from reda.understanding.fabrication import audit
from reda.understanding.fab_io import read_file
from reda.understanding.fab_tables import table
from tests.understanding.z_fab_fixture import BOM, PNP, DRILL, HEAD, board, probe, write_fabrication


class Fabrication(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.files = write_fabrication(self.root, gerber='board.zip', pnp='place.csv')
        self.paths = [self.root / name for name in self.files.values()]
        self.zip, self.bom, self.pnp = self.paths
        self.parts = [dict(ref='Z7', x=2.54, y=5.08, layer='bottom', rotation=270, mpn='M-2',
                           footprint='Z-2', value='22R'),
                      dict(ref='Z8', x=5.08, y=2.54, layer='top', rotation=0, footprint='Z-2', value='22R')]
        self.pins = [dict(ref='Z8', pin=1, net='BUS', x=5.08, y=2.54, layer='both'),
                     dict(ref='Z7', pin='A', net='BUS', x=2.286, y=5.08, layer='bottom'),
                     dict(ref='Z7', pin='A', net='BUS', x=2.794, y=5.08, layer='bottom')]

    def write_board(self, members):
        with zipfile.ZipFile(self.zip, 'w', zipfile.ZIP_DEFLATED) as stream:
            for key, value in members.items():
                stream.writestr(key, value)

    def report(self):
        result = audit(self.paths, self.parts, self.pins)
        json.dumps(result, ensure_ascii=False, allow_nan=False).encode()
        return result

    def old(self):
        return {r['kind']: r for r in engineering.fabrication(self.root, self.files)}

    def assert_detected(self, kind, *details):
        result = self.report()
        self.assertEqual(result['status'], 'fail', result['issues'])
        row = self.old()[kind]
        self.assertFalse(row['ok'], row)
        for detail in [self.files[kind], *details]:
            self.assertIn(detail, '\n'.join(result['issues']))
            self.assertIn(detail, '\n'.join(row['issues']))

    def test_consistent_board_multi_pad_probe_and_old_api(self):
        result = self.report()
        self.assertEqual(result['issues'], [])
        self.assertEqual(result['status'], 'pass')
        self.assertEqual(result['probe']['anchors'], 3)
        self.assertEqual(result['probe']['duplicates'], 1)
        self.assertEqual(result['probe']['ignored_pads'], 1)
        self.assertEqual(result['checks']['pins']['matched'], 3)
        self.assertEqual(result['checks']['cam']['holes_matched'], 1)
        self.assertEqual(result['checks']['cam']['flash_matches'], 4)
        self.assertEqual(result['placements'][0]['x'], 2.54)
        self.assertEqual(result['placements'][0]['rotation'], 270)
        self.assertEqual(result['parts'][1]['supplier_part'], 'SHOP-12')
        self.assertEqual(result['files'][1]['delimiter'], '\t')
        self.assertEqual(_bom(self.bom)['Z8']['package'], 'Z-2')
        self.assertEqual(_bom(self.bom)['Z8']['line'], 2)
        old = self.old()
        self.assertEqual(list(old), list(self.files))
        for kind, file in old.items():
            self.assertTrue(file['ok'], file)
            data = (self.root / self.files[kind]).read_bytes()
            self.assertEqual((file['bytes'], file['sha256']), (len(data), hashlib.sha256(data).hexdigest()))

    def test_board_intent_required_to_resolve_unused_pin(self):
        self.pins[0]['net'] = ''
        intent = {'Z8.1':'','Z7.A':'BUS'}
        def inspect(alias, *, declared=intent):
            data = probe()
            for row in data['pins']['rows'][2:4]:
                row[6] = alias
            self.write_board({**board(),'FlyingProbeTesting.json':json.dumps(data)})
            return audit(self.paths,self.parts,self.pins,intent=declared)
        result = inspect('NET_7')
        self.assertEqual(result['status'],'pass',result['issues'])
        self.assertEqual(result['checks']['pins'],dict(matched=3,nets=2,expected=3,explicit_nc=1,
                                                      connected_pads=2,distinct_nets=1))
        self.assertEqual(inspect('NET_7',declared=None)['status'],'unverified')
        for bad in ({}, {'Z8.1':''},dict(intent,extra=''),dict(intent,**{'Z8.1':'NET_7'}),
                    {'Z8.1':'','Z7.A':'WRONG'}, {'Z8.1':None,'Z7.A':'BUS'}):
            self.assertEqual(inspect('NET_7',declared=bad)['status'],'fail')
        for bad in ('BUS','', 'N/C','NET_0','NET_1A','PIN'):
            self.assertEqual(inspect(bad)['status'],'fail')
        for p in self.pins:
            p['net'] = ''
        data = probe()
        for i, row in enumerate(data['pins']['rows'][:4]):
            row[6] = ['NET_8','NET_7','NET_7','NET_7'][i]
        self.write_board({**board(),'FlyingProbeTesting.json':json.dumps(data)})
        result = audit(self.paths,self.parts,self.pins,intent={'Z8.1':'','Z7.A':''})
        self.assertEqual(result['status'],'fail')
        self.assertTrue(any('Z8.1' in issue for issue in result['issues']))

    def test_bound_package_checks_exact_board_and_intent(self):
        from reda.pipeline import board_evidence, stages
        from reda.model import receipts
        from reda.ops.workspace import EngineeringSnapshot, SnapshotChanged
        root = self.root
        stages.init(root)
        (root/'fab').mkdir()
        (root/'checks').mkdir()
        pcb = root/'test.epcb2'
        pcb.write_bytes(b'board')
        source = root/'engineering-intent.json'
        source.write_text('{"Z8.1":"BUS","Z7.A":"BUS"}',encoding='utf8')
        sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
        refs = dict(board_file=pcb.name,pcb_sha256=sha(pcb))
        files = write_fabrication(root/'fab')
        cfg = dict(intent_sha256=sha(source),**refs,**{k:'fab/'+v for k,v in files.items()})
        spec = root/'checks/fabrication.json'
        spec.write_text(json.dumps(cfg),encoding='utf8')
        files = {cfg[k]:sha(root/cfg[k]) for k in files}
        manifest = dict(format='reda-fab-v1',verification_sha256=sha(spec),files=files,**refs)
        parent = dict(status='passed',evidence=refs)
        def check(data=manifest):
            return board_evidence.verify(root,'P10',json.dumps(data),parent)
        with patch('reda.understanding.native.read',return_value=dict(parts=self.parts,pins=self.pins)):
            summary,artifacts = check()
            self.assertEqual(summary['pin_check']['matched'],3)
            self.assertEqual(artifacts['checks/fabrication.json'],sha(spec))
            self.assertEqual(artifacts['engineering-intent.json'],sha(source))
            snapshot = EngineeringSnapshot(root)
            checked = engineering.check(root,'P10',snapshot=snapshot)
            self.assertEqual(checked['status'],'pass')
            self.assertEqual(snapshot.sources,artifacts)
            snapshot.validate()
            checked['details'][0]['layers']['top']['file']='verbose'*2000
            sent = receipts._compact(checked,'verify_fabrication')
            self.assertTrue(sent['truncated'])
            self.assertFalse(sent['authorized'])
            self.assertEqual(sent['details'][-1]['checks']['pins'],summary['pin_check'])
            self.assertEqual(sent['details'][0]['probe']['anchors'],3)
            self.assertEqual(sent['drill_files'],1)
            self.assertEqual(sent['drills'][0]['holes'],1)
            self.assertEqual(sent['details'][1]['sha256'],sha(root/cfg['bom']))
            self.assertLessEqual(len(json.dumps(sent,ensure_ascii=False)),2200)
            for path in snapshot.sources:
                data = (root/path).read_bytes()
                changed = EngineeringSnapshot(root)
                checked = engineering.check(root,'P10',snapshot=changed)
                (root/path).write_bytes(data+b' ')
                with self.assertRaises(SnapshotChanged):
                    changed.validate()
                (root/path).write_bytes(data)
            with self.assertRaises(ValueError):
                check(dict(manifest,files={k:v for k,v in files.items() if k!=cfg['pnp']}))
            with self.assertRaises(ValueError):
                check(dict(manifest,verification_sha256='0'*64))
            original = spec.read_bytes()
            spec.write_text(json.dumps(dict(cfg,board_file='other.epcb2')),encoding='utf8')
            with self.assertRaises(ValueError):
                check(dict(manifest,verification_sha256=sha(spec)))
            spec.write_bytes(original)
            self.pins[0]['net'] = 'MISMATCH'
            failed = engineering.check(root,'P10')
            self.assertEqual(failed['status'],'fail')
            failed['details'][0]['layers']['top']['file']='verbose'*2000
            sent = receipts._compact(failed,'verify_fabrication')
            self.assertEqual(sent['status'],'fail')
            self.assertIn('Z8.1',sent['first_issue'])
            with self.assertRaises(ValueError):
                check()
            self.pins[0]['net'] = 'BUS'
            source.write_bytes(b'{}')
            self.assertEqual(engineering.check(root,'P10')['status'],'unverified')
            with self.assertRaises(ValueError):
                check()
            spec.write_text(json.dumps(dict(cfg,board_file='../test.epcb2')),encoding='utf8')
            self.assertEqual(engineering.check(root,'P10')['status'],'unverified')

    def test_displaced_ref_x_with_unchanged_mid(self):
        self.pnp.write_text(PNP.replace('2.540mm', '3.540mm', 1), encoding='utf-16')
        self.assert_detected('pnp', 'Z7', 'Ref X', '1 mm')

    def test_removed_bottom(self):
        data = board()
        del data['copper.gbl']
        self.write_board(data)
        self.assert_detected('gerber', '底铜', 'GBL')

    def test_macro_dark_region_and_independent_pads(self):
        data = probe()
        data['components']['rows'] += [[3, 'PAD71', 'T', 8, 9, 0], [4, 'PAD71', 'B', 8, 9, 0]]
        data['pins']['rows'].append([6, 'PAD71_1', 8, 9, 'B', 'SMD', 'BUS', 'C', 0])
        members = board()
        members['FlyingProbeTesting.json'] = json.dumps(data)
        members['copper.gbl'] = (HEAD +
            '%AMPolygonMacro6*4,1,3,0,0,0.2,0,0,0.2,0,0,0*%\n'
            '%ADD21PolygonMacro6*%\n'
            '%LPC*%\nG01X7000Y9000D03*\n%LPD*%\n'
            'G36*G01X0Y0D02*X30Y0D01*X0Y30D01*X0Y0D01*G37*\n'
            'G54D21*\nG01X279400Y508000D03*\nG54D10*X228600Y508000D03*X508000Y254000D03*M02*')
        self.write_board(members)
        for paths in (self.paths, list(reversed(self.paths))):
            result = audit(paths, self.parts, self.pins)
            self.assertEqual(result['issues'], [])
            self.assertEqual(result['probe']['ignored_components'], 2)
            self.assertEqual(result['probe']['components'], 2)
            self.assertEqual(result['probe']['ignored_pads'], 2)
            layer = result['layers']['bottom']
            self.assertEqual((layer['macros'], layer['dark_regions'], layer['flashes'], layer['clear_flashes']),
                             (1, 1, 3, 1))
        self.assertTrue(all(row['ok'] for row in self.old().values()))
        self.parts[0]['ref'] = 'PAD71'
        self.assertIn('飞针器件重复 PAD71', str(self.report()['issues']))

    def test_unsupported_layer_not_reported_absent(self):
        self.write_board({**board(), 'copper.gbl': HEAD + '%LR45*%X0Y0D03*M02*'})
        report = self.report()
        self.assertEqual(report['status'], 'unverified', report['issues'])
        self.assertIn('copper.gbl', str(report['issues']))
        self.assertIn('LR', str(report['issues']))
        self.assertNotIn('缺少有效底铜', str(report['issues']))
        self.assertEqual(self.old()['gerber']['status'], 'unverified')
        self.assertFalse(self.old()['gerber']['ok'])
        self.assertEqual(report['checks']['pins']['matched'], 3)

    def test_header_only(self):
        self.bom.write_text('Designator,Footprint\n', encoding='utf-8')
        self.assert_detected('bom', '仅表头')
        with self.assertRaises(ValueError):
            _bom(self.bom)

    def test_wrong_fields(self):
        for before, after, field in (('Z-2', 'BAD', 'footprint'), ('-90', '9', 'Rotation'),
                                     ('B\t', 'T\t', 'layer'), ('22R', '23R', 'value'),
                                     ('Z7', 'Z9', '缺位号')):
            with self.subTest(field=field):
                self.pnp.write_text(PNP.replace(before, after, 1), encoding='utf-8-sig')
                self.assert_detected('pnp', field)
        self.pnp.write_text(PNP, encoding='utf-8')
        self.parts[0]['mpn'] = 'other'
        self.assertIn('mpn', str(self.report()['issues']))

    def test_p10_status_and_path(self):
        (self.root / 'checks').mkdir()
        config = self.root / 'checks' / 'fabrication.json'
        config.write_text(json.dumps(self.files))
        with patch.object(engineering, 'input_versions', return_value={}):
            self.assertEqual(engineering.check(self.root, 'P10')['status'], 'pass')
            self.bom.write_bytes(b'')
            self.assertEqual(engineering.check(self.root, 'P10')['status'], 'fail')
            self.bom.unlink()
            self.assertEqual(engineering.check(self.root, 'P10')['status'], 'unverified')
            config.write_text(json.dumps(dict(self.files, pnp='../unchecked.csv')))
            self.assertEqual(engineering.check(self.root, 'P10')['status'], 'unverified')

    def test_delivery_attachment_and_digest(self):
        from reda.delivery import _fab

        files = write_fabrication(self.root)
        evidence = {'snapshot': 'test-revision'}
        for kind, name in files.items():
            evidence[kind] = dict(file=name, sha256=hashlib.sha256((self.root / name).read_bytes()).hexdigest())
        (self.root / 'receipt.json').write_text(json.dumps(evidence))
        result = _fab(self.root, 'receipt.json', 'test-revision')
        self.assertEqual(result['status'], 'PENDING_REVIEW', result)
        (self.root / files['pnp']).write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, '摘要'):
            _fab(self.root, 'receipt.json', 'test-revision')

    def test_operations_fixture_repeatable_and_strict(self):
        files = write_fabrication(self.root, gerber='board.zip', bom='bom.tsv', pnp='pnp.xlsx')
        before = list(engineering.fabrication(self.root, files))
        self.assertTrue(all(f['ok'] for f in before), before)
        write_fabrication(self.root, **files)
        self.assertEqual(before, list(engineering.fabrication(self.root, files)))
        (self.root / 'bom.tsv').write_bytes(b'')
        self.assertFalse(all(f['ok'] for f in engineering.fabrication(self.root, files)))

    def test_unreadable_placeholders_stay_blocked(self):
        self.write_board({'only.gtl': 'not a drawing'})
        self.bom.write_bytes(b'no data')
        self.pnp.write_bytes(b'no data')
        self.assertTrue(all(not f['ok'] for f in self.old().values()))

    def test_no_native_is_not_a_pass(self):
        result = audit(self.paths, [], [])
        self.assertEqual(result['status'], 'unverified')
        self.assertTrue(result['issues'])
        self.assertEqual(len(audit([self.bom], [], [])['parts']), 2)
        self.assertNotEqual(audit([], [], [])['status'], 'pass')

    def test_no_probe_is_not_a_pass(self):
        members = board()
        del members['FlyingProbeTesting.json']
        self.write_board(members)
        self.assertIn('飞针', str(self.report()['issues']))
        self.assertFalse(self.old()['gerber']['ok'])

    def test_loose_files_layer_and_angle_aliases(self):
        self.paths = [self.bom, self.pnp]
        for name, data in board().items():
            path = self.root / name
            path.write_text(data, encoding='utf-8')
            self.paths.append(path)
        self.parts[0].update(layer='B.Cu', x=100, y=200, unit='mil', rotation=-450)
        self.parts[1]['layer'] = 'TopLayer'
        self.assertEqual(self.report()['issues'], [])

    def test_cam_bad_data_and_mislabel(self):
        for key, value, message in [
                ('holes.drl', 'M48\nM30', '钻孔'),
                ('holes.drl', DRILL.replace('5.080', '5.880'), '孔位'),
                ('holes.drl', DRILL.replace('T01\n', 'T09\n'), '刀具'),
                ('copper.gtl', HEAD + 'M02*', '无有效图形'),
                ('copper.gtl', HEAD + 'G04 X0Y0D03*M02*', '无有效图形'),
                ('copper.gbl', 'G04 Layer: TopLayer*\n' + board()['copper.gbl'], '冲突'),
                ('board.gko', HEAD + 'X0Y0D02*X0Y900000D01*M02*', '闭合'),
                ('copper.gbl', HEAD + 'X0Y0D03*', 'M02')]:
            with self.subTest(key=key, message=message):
                self.write_board({**board(), key: value})
                self.assert_detected('gerber', message)

    def test_probe_conflict_undefined_units_and_malformed(self):
        for raw in ['{"lengthUnit":0,"lengthUnit":1}', '{"x":NaN}', '[]',
                    json.dumps(dict(probe(), lengthUnit='?')), '{"pins":"x"}']:
            self.write_board({**board(), 'FlyingProbeTesting.json': raw})
            self.assert_detected('gerber', 'FlyingProbeTesting.json')
        data = probe()
        data['pins']['rows'][3][6] = 'ALT'
        self.write_board({**board(), 'FlyingProbeTesting.json': json.dumps(data)})
        self.assert_detected('gerber', 'Z8.1', '冲突')

    def test_probe_net_location_side_and_missing(self):
        for changes, message in [({'net': 'ALT'}, '网络'), ({'x': 6}, '坐标'),
                                 ({'layer': 'top'}, '层面'), ({'net': ''}, '未核实')]:
            with self.subTest(changes=changes):
                self.pins[0] = dict(self.pins[0], **changes)
                result = self.report()
                self.assertNotEqual(result['status'], 'pass')
                self.assertIn(message, str(result['issues']))
                self.pins[0].update(net='BUS', x=5.08, layer='both')
        self.pins.pop()
        self.assertIn('缺原生', str(self.report()['issues']))

    def test_bad_native_inputs_do_not_escape(self):
        for value in [None, True, float('nan'), float('inf'), {}, 10**4000]:
            self.parts[0]['x'] = value
            self.assertNotEqual(self.report()['status'], 'pass')
        self.assertTrue(audit([None], None, None)['issues'])
        self.assertTrue(audit(self.paths * 20, [], [])['issues'])
        self.assertTrue(audit([self.bom, self.bom], self.parts, self.pins)['issues'])

    def test_zip_and_file_bounds(self):
        for member in ('../outside.gbl', '/root.gbl', 'COPPER.GTL'):
            self.write_board({**board(), member: 'text'})
            self.assert_detected('gerber', 'ZIP')
        # Windows 的 ZIP 写入器会把反斜杠规范为斜杠，因此对合成归档原位等长替换。
        self.write_board({**board(), 'folder/file.txt': 'text'})
        self.zip.write_bytes(self.zip.read_bytes().replace(b'folder/file.txt', b'folder\\file.txt'))
        self.assert_detected('gerber', 'ZIP')
        self.write_board({**board(), 'expand.txt': 'a' * 200000})
        self.assert_detected('gerber', '压缩比')
        self.zip.write_bytes(b'PK')
        self.assert_detected('gerber', 'ZIP')
        with self.assertRaises(ValueError):
            read_file(self.pnp, limit=4)

    def test_xlsx_shared_strings_and_sparse_cells(self):
        self.files['pnp'] = 'place.xlsx'
        header = ['Layer', 'Mid X', 'Ref Y', 'Designator', 'Footprint', 'Rotation', 'Mid Y', 'Ref X', 'Value']
        shared = '<sst>' + ''.join(f'<si><t>{s}</t></si>' for s in header) + '</sst>'
        top = ''.join(f'<c r="{letter}1" t="s"><v>{i}</v></c>' for i, letter in enumerate('ABCDEFGHI'))
        sheet = f'<worksheet><sheetData><row r="1">{top}</row>'
        for i, line in enumerate(PNP.splitlines()[1:], 2):
            sheet += f'<row r="{i}">'
            for letter, v in zip('ABCDEFGHI', line.split('\t')):
                if letter not in 'BG':
                    sheet += f'<c t="inlineStr" r="{letter}{i}"><is><t>{v}</t></is></c>'
            sheet += '</row>'
        sheet += '</sheetData></worksheet>'
        for value, ok in ((sheet, True), (sheet.replace('<is>', '<f>1</f><is>'), False),
                          ('<!DOCTYPE a>' + sheet, False)):
            with zipfile.ZipFile(self.root / 'place.xlsx', 'w') as stream:
                stream.writestr('xl/sharedStrings.xml', shared)
                stream.writestr('xl/worksheets/sheet1.xml', value)
            self.assertEqual(self.old()['pnp']['ok'], ok)


class TableTests(unittest.TestCase):
    def test_encodings_delimiters_and_candidate_fields(self):
        for encoding in ('utf-8', 'utf-8-sig', 'utf-16', 'utf-16-le', 'utf-16-be', 'gb18030'):
            for delim in (',', ';', '\t', '|'):
                with self.subTest(encoding=encoding, delimiter=delim):
                    data = '位号|封装|供应商料号|备注|数量\n"R2,R9"|P1|B9|备选|2\n||D1|工具|1\n'
                    result = table(data.replace('|', delim).encode(encoding))
                    self.assertEqual(len(result['items']), 2)
                    self.assertEqual(result['items'][0]['mpn'], '')
                    self.assertEqual(result['items'][0]['supplier_part'], 'B9')
                    self.assertEqual(result['purchases'][0]['comment'], '工具')

    def test_no_silent_shift_or_duplicates(self):
        for text in ['ref,MPN\nX1,99,b\n', 'ref,MPN\nX1\n', 'ref,MPN\nX1,b\nx1,p\n',
                     'Ref,Designator,MPN\nX1,X1,b\n', 'Ref,MPN,mpn\nX1,p,b\n',
                     'Ref,Quantity,Value\nX1,2,b\n', 'Ref,Value\n"X1,,X2",1\n',
                     'Ref,Value\n?,1\n', 'Ref,MPN\n"X1,a\n',
                     'Ref,Mid X,Mid Y,Layer,Rotation\nX1,1mm,2mm,T,0\n',
                     'Ref,Ref X,Ref Y,Layer,Rotation\nX1,1,2,T,0\n',
                     'Ref,Ref X,Ref Y,Layer,Rotation\nX1,1mm,2mm,T,NaN\n',
                     'Ref,Ref X,Ref Y,Layer,Rotation\nX1,1mm,2mm,?,0\n']:
            with self.subTest(text=text), self.assertRaises(ValueError):
                table(text.encode())

    def test_column_units_and_header_conflict(self):
        text = 'Ref;Ref X (mil);Ref Y [mm];Layer;Rotation\nP1;100;-2.54;底层;450'
        item = table(text.encode())['items'][0]
        self.assertEqual((item['x'], item['y'], item['rotation']), (2.54, -2.54, 90))
        with self.assertRaises(ValueError):
            table(text.replace('100', '100mm').encode())
