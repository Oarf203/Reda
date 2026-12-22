"""纯合成输入。所有临时文件均在系统临时目录，未引用样板、网络或 EDA 客户端。"""
import io
import json
import os
from pathlib import Path
import stat
import struct
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import zlib

from reda.understanding.native import read
from reda.understanding import native_io


def stream(*records):
    lines = []
    for tag, key, body in records:
        header = dict(type=tag, id=key)
        if tag == 'DOCHEAD':
            header.pop('id')
        lines.append(json.dumps(header)+'||'+('' if body is None else json.dumps(body))+'|')
    return ('\n'.join(lines)+'\n').encode()


def doc(kind, uid):
    return 'DOCHEAD', '', dict(docType=kind, uuid=uid)


def attr(parent, name, value):
    return 'ATTR', parent+name, dict(parentId=parent, key=name, value=value)


def line(**opts):
    return dict(startX=100, startY=-20, endX=0, endY=150, **opts)


def board(side=2):
    return stream(doc('FOOTPRINT', 'fp'), ('META', 'm', dict(title='SYN-PKG')),
                  ('PAD', 'pad', dict(centerX=20, centerY=30, layerId=1, num='A',
                                      padOffsetX=123, padOffsetY=99)),
                  ('LINE', 'ignore', line(layerId=1, netName='LIB')),
                  doc('DEVICE', 'dev'), ('META', 'm', dict(attributes={
                      'Manufacturer Part': 'TEST-8', 'Value': 'library', 'Footprint': 'fp'})),
                  doc('PCB', 'layout'), ('META', 'm', dict(board='alpha')),
                  attr('c', 'Designator', 'Q8'), attr('c', 'Device', 'dev'),
                  ('COMPONENT', 'c', dict(x=100, y=-20, angle=90, layerId=side, attrs={'Value': '4n7'})),
                  ('PAD_NET', json.dumps(['PAD_NET', 'c', 'A', 'pad']), dict(padNet='信号')),
                  ('LINE', 'l', line(layerId=1, netName='信号', width=5)),
                  ('LINE', 'outline', line(layerId=11)))


def page(uid='P'):
    return stream(doc('SCH_PAGE', uid), ('META', 'm', dict(schematic='s')),
                  ('COMPONENT', 'part', dict(attrs={'Designator': 'R1', 'Value': '7K'})),
                  attr('g', 'NET', '标签'), ('WIRE', 'g', {}),
                  ('LINE', 's', line(lineGroup='g')),
                  ('LINE', 'zero', dict(startX=3, startY=2, endX=3, endY=2, lineGroup='g')))


def archive(entries, compression=zipfile.ZIP_STORED):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', compression=compression) as z:
        for name, data in entries:
            z.writestr(name, data)
    return buf.getvalue()


def arrays(*records):
    return '\n'.join(json.dumps(r) for r in records).encode()


class NativeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def save(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data.encode() if isinstance(data, str) else data)
        return path

    def load(self, name, data):
        path = self.save(name, data)
        before = {p.relative_to(self.root): (p.stat().st_mtime_ns, p.read_bytes())
                  for p in self.root.rglob('*') if p.is_file()}
        result = read(path)
        self.assertEqual(before, {p.relative_to(self.root): (p.stat().st_mtime_ns, p.read_bytes())
                                  for p in self.root.rglob('*') if p.is_file()})
        self.assertEqual(result, json.loads(json.dumps(result, ensure_ascii=False, allow_nan=False)))
        return result

    def blocked(self, result):
        self.assertEqual(result['status'], 'unknown', result)
        self.assertTrue(result['issues'])
        for name in ('parts', 'pins', 'tracks', 'segments', 'junctions', 'labels'):
            self.assertEqual(result[name], [], name)

    def test_epro2_full_stream_bottom_anchor_and_zero(self):
        raw = stream(doc('BOARD', 'alpha'), doc('SCH', 's'), ('META', 'm', dict(board='alpha')))
        packed = archive([('project2.json', '{}'), ('data/demo.epru', b'\xef\xbb\xbf'+raw+page()+board()),
                          ('other.bin', b'attachment')], zipfile.ZIP_DEFLATED)
        with patch.object(zipfile.ZipFile, 'extractall', side_effect=AssertionError), \
             patch.object(zipfile.ZipFile, 'extract', side_effect=AssertionError):
            data = self.load('input.EPRO2', packed)
        self.assertEqual(data['dependencies'], ['input.EPRO2'])
        self.assertEqual(data['unit'], 'mm')
        self.assertEqual(data['parts'], [dict(ref='Q8', footprint='SYN-PKG', footprint_id='fp',
                          mpn='TEST-8', value='4n7', x=2.54, y=-0.508, rotation=90, layer='bottom')])
        self.assertEqual(data['pins'], [dict(ref='Q8', pin='A', pad='pad', net='信号',
                                               x=3.302, y=0, layer='bottom')])
        self.assertEqual(data['tracks'], [dict(a=[2.54, -0.508], b=[0, 3.81], page='layout',
                        net='信号', layer='top', width=0.127, group='l')])
        self.assertEqual(data['segments'], [dict(page='P', group='g', net='标签', a=a, b=b)
                         for a, b in [([100, -20], [0, 150]), ([3, 2], [3, 2])]])
        self.assertIn('零长度', ''.join(data['issues']))

    def test_top_and_physical_repeated_pin(self):
        other = stream(('PAD_NET', json.dumps(['PAD_NET', 'c', 'A', 'extra']), dict(padNet='信号')))
        result = self.load('board.epcb2', board(1)+other)
        self.assertEqual(result['pins'][0]['x'], 1.778)
        self.assertEqual(result['pins'][0]['layer'], 'top')
        self.assertEqual(len(result['pins']), 2)
        self.assertNotIn('x', result['pins'][1])
        self.assertTrue(result['issues'])
        self.blocked(self.load('board.epcb2', board(1)+stream(
            ('PAD_NET', json.dumps(['PAD_NET', 'c', 'A', 'extra']), dict(padNet='other')))))

    def test_epro_old_array_library_page_and_board(self):
        meta = dict(devices={'d': {'attributes': {'Manufacturer Part': 'M-1'}}},
                    boards={'b': dict(schematic='sch1', pcb='a')}, pcbs={'a': 'PCB'},
                    schematics={'sch1': dict(sheets=[dict(id=5)])})
        fp = arrays(['DOCTYPE', 'FOOTPRINT', '1'], ['HEAD', dict(uuid='pk', title='Z-Test')],
                    ['PAD', 'key', 0, '', 1, '1', 10, 5])
        pcb = arrays(['DOCTYPE', 'PCB', '1'], ['COMPONENT', 'obj', 0, 1, 30, 15, 180, {'Value': 'V'}],
                     ['ATTR', 'a', 0, 'obj', 1, 0, 0, 'Designator', 'D1'],
                     ['ATTR', 'b', 0, 'obj', 1, 0, 0, 'Footprint', 'pk'],
                     ['ATTR', 'c', 0, 'obj', 1, 0, 0, 'Device', 'd'],
                     ['PAD_NET', 'obj', '', '', 'dummy'], ['PAD_NET', 'obj', '1', 'RET', 'key', 0],
                     ['LINE', 't', 7, 'RET', 2, 0, 1, 2, 3, 5])
        sch = arrays(['DOCTYPE', 'SCH', '1'], ['ATTR', 'net', 'w', 'NET', 'RET'],
                     ['WIRE', 'w', [[1, 1, 2, 1], [2, 1, 2, 1]], '', 0])
        data = self.load('source.epro', archive([('project.json', json.dumps(meta)),
                         ('PCB/a.epcb', fp.replace(b'"pk"', b'"other"')+b'\n'+pcb),
                         ('FOOTPRINT/pk.efoo', fp), ('SHEET/sch1/5.esch', sch)]))
        self.assertEqual(data['parts'][0]['mpn'], 'M-1')
        self.assertEqual(data['parts'][0]['footprint'], 'Z-Test')
        self.assertEqual(data['pins'], [dict(ref='D1', pin='1', net='RET', pad='key',
                                              x=0.508, y=0.254, layer='top')])
        self.assertEqual([r['net'] for r in data['segments']], ['RET', 'RET'])
        self.assertEqual(data['tracks'][0]['group'], '7')
        self.assertEqual(data['tracks'][0]['b'], [0.0508, 0.0762])

    def test_folder_dependencies_and_scoped_history(self):
        self.save('pcb/one.epcb2', board()+stream(('LINE', 'l', None),
                  ('LINE', 'l', line(layerId=2, netName='new'))))
        self.save('sch/one/p.esch2', page())
        self.save('sch/one/q.esch2', page('Q'))
        self.save('sch/one/one.ecfg', stream(doc('SCH', 's'), ('META', 'm', dict(board='alpha'))))
        self.save('other/ignored.epcb2', 'unrelated')
        profile = dict(pcbs={'layout': dict(board='alpha')}, boards={'alpha': {}},
                       sheets={'P': dict(schematic_uuid='s'), 'Q': dict(schematic_uuid='s')})
        text = json.dumps(dict(format='folder', profile=profile))
        result = self.load('demo.eprj3', text)
        self.assertEqual(result['dependencies'], ['demo.eprj3', 'pcb/one.epcb2',
                         'sch/one/one.ecfg', 'sch/one/p.esch2', 'sch/one/q.esch2'])
        self.assertEqual(result['tracks'][0]['net'], 'new')
        self.assertEqual(result['pages'], ['P', 'Q'])
        self.assertEqual(len(result['segments']), 4)
        self.save('sch/one/q.esch2', page())
        self.blocked(read(self.root/'demo.eprj3'))

    def test_no_cross_version_or_library_contamination(self):
        for raw in [board()+board(), board()+stream(doc('BOARD', 'other')),
                    board()+stream(doc('SCH', 's'), ('META', 'm', dict(board='other')))+page(),
                    board()+stream(doc('FOOTPRINT', 'fp'), ('META', 'm', dict(title='OTHER'))),
                    board()+stream(('COMPONENT', 'c', dict(layerId=1, x=0, y=0))),
                    board()+stream(('COMPONENT', 'c2', dict(layerId=1, x=0, y=0)),
                                   attr('c2', 'Designator', 'q8'))]:
            with self.subTest(size=len(raw)):
                self.blocked(self.load('bad.epro2', archive([('board.epru', raw)])))

    def test_folder_ambiguity(self):
        self.save('pcb/x.epcb2', board())
        for meta in [dict(format='folder', boards=['a', 'b']),
                     dict(format='folder', profile={'pcbs': {'other': {}}}),
                     dict(format='folder', profile={'sheets': {'missing': {}}}), {}]:
            self.blocked(self.load('m.eprj3', json.dumps(meta)))
        self.save('pcb/old.epcb2', board())
        self.blocked(self.load('m.eprj3', '{"format":"folder"}'))
        self.save('second.eprj3', '{}')
        self.assertIn('清单', ''.join(read(self.root/'m.eprj3')['issues']))

    def test_page_alone_and_tombstone(self):
        result = self.load('l.esch2', page()+stream(('LINE', 's', None)))
        self.assertEqual(result['parts'][0]['ref'], 'R1')
        self.assertNotIn('x', result['parts'][0])
        self.assertEqual(len(result['segments']), 1)
        self.assertEqual(result['segments'][0]['a'], [3, 2])
        self.assertEqual(result['parts_source'], 'schematic')

    def test_standalone_sheet_uses_only_matching_symbol_unit(self):
        symbol = stream(doc('SYMBOL', 's'), ('PIN', 'k', dict(partId='unit1', x=3, y=4)),
                        attr('k', 'Pin Number', '2'), attr('k', 'Pin Name', 'OUT'),
                        ('PIN', 'other', dict(partId='unit2', x=9, y=7)),
                        attr('other', 'Pin Number', '7'))
        body = dict(partId='unit1', x=5, y=10, rotation=90, isMirror=False)
        sheet = stream(doc('SCH_PAGE', 'sheet'), ('COMPONENT', 'c', body),
                       attr('c', 'Symbol', 's'), attr('c', 'Designator', 'A3'))
        result = self.load('one.esch2', symbol+sheet)
        self.assertEqual(result['pins'], [dict(ref='A3', pin='2', name='OUT',
                         net='', point=[1, 13], page='sheet')])
        self.assertEqual(result['status'], 'partial')
        mirrored = self.load('one.esch2', symbol+sheet.replace(b'false', b'true'))
        self.assertNotIn('point', mirrored['pins'][0])

    def test_unsafe_archives_and_mixed_designs(self):
        link = zipfile.ZipInfo('link')
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        # Windows 上 ZipInfo 会主动规范化反斜杠，须直接构造未规范化的目录项。
        raw = archive([('main.epru', board()), ('a/b', '')])
        self.blocked(self.load('bad.epro2', raw.replace(b'a/b', b'a\\b')))
        for name in ('../x', '/other', 'D:/a', 'a//b', 'dir/./a',
                     'MAIN.EPRU', 'rev.epru', 'mix.epcb', 'mix.epcb2', link):
            with self.subTest(name=name):
                self.blocked(self.load('bad.epro2', archive([('main.epru', board()), (name, '')])))
        self.blocked(self.load('bad.epro2', b'not-a-zip'))
        payload = archive([('main.epru', board()), ('x', b'0'*200000)], zipfile.ZIP_DEFLATED)
        with patch.object(zipfile.ZipFile, 'open', side_effect=AssertionError):
            self.blocked(self.load('bad.epro2', payload))

    def test_zip_crc_encryption_and_directory_bounds(self):
        data = archive([('one.epru', board())])
        self.blocked(self.load('a.epro2', data.replace(b'layout', b'LayoUT')))
        for pos, fmt, value in [(data.index(b'PK\x01\x02')+8, '<H', 1),
                                (len(data)-12, '<H', 65000),
                                (data.index(b'PK\x01\x02')+24, '<I', 80000000)]:
            raw = bytearray(data)
            struct.pack_into(fmt, raw, pos, value)
            self.blocked(self.load('a.epro2', raw))
        with patch.object(native_io, 'ENTRY_LIMIT', 1):
            self.blocked(self.load('a.epro2', archive([('one.epru', board()), ('small', 'x')])))

    def test_declared_prefix_cannot_hide_another_board(self):
        payload = board()
        for compression in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED):
            raw = bytearray(archive([('one.epru', payload+payload)], compression))
            central = raw.index(b'PK\x01\x02')
            for base in (14, central + 16):
                struct.pack_into('<I', raw, base, zlib.crc32(payload))
                struct.pack_into('<I', raw, base+8, len(payload))
            self.blocked(self.load('a.epro2', raw))

    def test_split_archive_requires_same_root(self):
        valid = [('rev/pcb/board.epcb2', board()), ('rev/sch/s/one.esch2', page())]
        self.assertEqual(len(self.load('a.epro2', archive(valid))['pins']), 1)
        self.blocked(self.load('a.epro2', archive([valid[0], ('other/sch/s/one.esch2', page())])))
        self.blocked(self.load('a.epro2', archive([('rev/a.epru', board()), ('rev/b.epru', page())])))

    def test_cumulative_limits_and_changing_inventory(self):
        path = self.save('demo.eprj3', '{"format":"folder"}')
        self.save('pcb/one.epcb2', board())
        self.save('sch/s/p.esch2', page())
        with patch.object(native_io, 'TOTAL_LIMIT', len(board())+30):
            self.blocked(read(path))
        before = native_io._inventory(path.parent)
        with patch.object(native_io, '_inventory', side_effect=[before, {}]):
            self.blocked(read(path))
        with patch.object(native_io, 'TOTAL_LIMIT', len(board())+30):
            self.blocked(self.load('large.epro2', archive([('a.epru', board()), ('x', b'1'*50)])))

    def test_inner_layer_order_and_through_pad(self):
        content = board().replace(b'"layerId": 1, "num"', b'"layerId": 12, "num"')
        content += stream(('LAYER', 'inner', dict(layerType='INNER', layerId=23, use=True)),
                          ('LAYER_PHYS', 'a', dict(layerId=1, zIndex=1)),
                          ('LAYER_PHYS', 'b', dict(layerId=23, zIndex=3)),
                          ('LAYER_PHYS', 'c', dict(layerId=2, zIndex=6)),
                          ('LINE', 'trace', line(layerId=23, netName='shield')))
        result = self.load('order.epcb2', content)
        self.assertEqual(result['tracks'][-1]['layer'], 'inner1')
        self.assertEqual(result['pins'][0]['layer'], 'both')

    def test_limits_and_bad_records(self):
        for bad in (b'\xff', b'invalid', b'{"type":"DOCHEAD","type":"PCB"}||{}|',
                    board().replace(b'"x": 100', b'"x": NaN'),
                    board().replace(b'"x": 100', b'"x": true'),
                    board().replace(b'"x": 100', b'"x": 1e500'),
                    board().replace(b'"Q8"', b'"\\ud800"'),
                    board()+stream(('PAD_NET', '{}', dict(padNet='bad')))):
            self.blocked(self.load('a.epcb2', bad))
        with patch.object(native_io, 'FILE_LIMIT', 10):
            self.blocked(self.load('a.epcb2', board()))
        self.blocked(read(self.root/'missing.eprj3'))
        self.blocked(read(self.root/'..'/'file.epcb2'))
        self.blocked(read(None))

    def test_no_links(self):
        original = self.save('real.epcb2', board())
        path = self.root/'alias.epcb2'
        try:
            os.symlink(original, path)
        except OSError:
            # Windows 未启用开发者模式时，以合成的重解析点元数据覆盖同一检查。
            with patch.object(Path, 'lstat', return_value=type('Info', (), dict(
                    st_mode=stat.S_IFREG, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT))()):
                self.blocked(read(original))
        else:
            self.blocked(read(path))
