"""结构检查只用自建内存记录，文件入口用只读模拟对象。"""
import hashlib
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from reda.checks import schematic


def record(kind, ident, **body):
    head = json.dumps(dict(type=kind, id=ident))
    return (head + '||' + json.dumps(body) + '|').encode()


def sheet(net='SIG', x=2, end=5):
    return b'\n'.join([
        record('DOCHEAD', 'start', docType='SCH_PAGE', uuid='page1'),
        record('COMPONENT', 'part', partId='ic.1'),
        record('ATTR', 'ref', parentId='part', key='Designator', value='U1'),
        record('WIRE', 'wire'),
        record('LINE', 'line', lineGroup='wire', startX=0, startY=0, endX=end, endY=0),
        record('ATTR', 'tag', parentId='wire', key='NET', value=net, x=x, y=0),
    ])


class Tolerance(unittest.TestCase):
    def test_default_and_explicit_strict_unchanged(self):
        raw = sheet()
        expected = dict(check='schematic', scope='page_structure_only',
                        sha256=hashlib.sha256(raw).hexdigest(), page='page1',
                        counts=dict(designators=1, wires=1, segments=1, labels=1, nets=1),
                        status='pass', issues=[])
        self.assertEqual(schematic.audit(raw), expected)
        self.assertEqual(schematic.audit(raw, mode='strict'), expected)
        self.assertEqual(schematic.audit(raw, strict=True), expected)
        self.assertEqual(schematic.audit(raw, strict=False), dict(expected, mode='tolerant'))
        self.assertEqual(schematic.audit(sheet(net=''))['status'], 'unverified')
        self.assertEqual(schematic.audit(sheet(x=8))['issues'][0]['code'], 'LABEL_OFF_WIRE')
        self.assertEqual([i['code'] for i in schematic.audit(sheet(end=0))['issues']],
                         ['ZERO_LENGTH', 'LABEL_OFF_WIRE'])
        self.assertEqual(schematic.audit(sheet()+b'\n'+sheet())['status'], 'unverified')

    def test_keep_empty_attributes_and_continue_to_other_errors(self):
        raw = b'\n'.join([sheet(net='', end=0),
                           record('ATTR', 'blank', parentId='wire', key='NET', value='  '),
                           record('ATTR', 'good', parentId='wire', key='NET', value='S', x=4, y=0),
                           record('LINE', 'bad', lineGroup='wire', startX=False, startY=0, endX=2, endY=0)])
        report = schematic.audit(raw, mode='tolerant')
        self.assertEqual(report['status'], 'fail')
        self.assertEqual(report['counts']['segments'], 1)
        self.assertEqual(report['counts']['labels'], 1)
        self.assertEqual({(i['code'], i['object'], i['line']) for i in report['issues']},
                         {('EMPTY_NET', 'tag', 6), ('EMPTY_NET', 'blank', 7),
                          ('ZERO_LENGTH', 'line', 5), ('LABEL_OFF_WIRE', 'good', 8),
                          ('INVALID_POINT', 'bad', 9)})
        json.dumps(report, allow_nan=False)
        records = schematic.read_page(raw, None)[1]
        self.assertEqual(schematic.inspect(records, strict=False)['issues'], report['issues'])

    def test_unknown_never_passes_bad_records_do_not_replace_valid_ones(self):
        for invalid in [b'invalid', b'\xff', b'{"type":"ATTR","type":"LINE"}||{}|',
                        record('WIRE', 'wire'), record('ATTR', 't', key='NET', parentId='wire', value=None),
                        record('ATTR', 't', key='NET', parentId='wire', value='A', x=float('nan'), y=1),
                        record('ATTR', 't', key='NET', parentId=[], value='B'),
                        record('ATTR', 't', key='NET', parentId='wire', value='\ud800')]:
            result = schematic.audit(sheet()+b'\n'+invalid, mode='tolerant')
            self.assertEqual(result['status'], 'unverified', result)
            self.assertEqual(result['issues'][0]['line'], 7)
            self.assertEqual(result['counts']['nets'], 1)
            json.dumps(result, allow_nan=False)
        result = schematic.audit(sheet(net=''), strict=False)
        self.assertEqual(result['status'], 'unverified')
        self.assertEqual(result['counts']['labels'], 0)
        for mode in ('oops', [], False):
            self.assertEqual(schematic.audit(sheet(), mode=mode)['status'], 'unverified')

    def test_limits_and_diagnostics(self):
        result = schematic.audit(sheet()+b'\n'+b'invalid\n'*800, mode='tolerant')
        self.assertEqual(result['status'], 'unverified')
        self.assertLess(len(result['issues']), 300)
        self.assertEqual(result['issues'][-1]['code'], 'TRUNCATED')
        for raw in (b'\n'*26000, b'x'*(8*1024*1024+1)):
            self.assertEqual(schematic.audit(raw, strict=False)['status'], 'unverified')
        lines = [record('LINE', f'l{i}', lineGroup='wire', startX=0, startY=0, endX=1, endY=0)
                 for i in range(600)]
        tags = [record('ATTR', f't{i}', parentId='wire', key='NET', value='SIG', x=5, y=0)
                for i in range(600)]
        with patch.object(schematic, 'on_segment', side_effect=AssertionError):
            result = schematic.audit(b'\n'.join([sheet()] + lines + tags), mode='tolerant')
        self.assertEqual(result['status'], 'unverified')
        self.assertIn('超限', result['error'])

    def test_invalid_visibility_and_extreme_coordinates_are_isolated(self):
        tags = [record('ATTR', f'net{i}', parentId='wire', key='NET', value='SIG',
                       valueVisible=visible, x=x, y=0)
                for i, (visible, x) in enumerate([('false', 0), (True, 1e250), (True, 1e-250)])]
        raw = b'\n'.join([sheet()] + tags)
        result = schematic.audit(raw, strict=False)
        self.assertEqual(result['status'], 'unverified')
        self.assertEqual(result['counts']['labels'], 1)
        self.assertEqual([d['code'] for d in result['issues']],
                         ['INVALID_NET', 'INVALID_POINT', 'INVALID_POINT'])

    def test_file_recheck_no_disk_access(self):
        raw = sheet()
        with patch.object(Path, 'open', side_effect=[io.BytesIO(raw), io.BytesIO(raw+b'\n')]):
            with self.assertRaisesRegex(ValueError, '变化'):
                schematic.check('synthetic.esch2', strict=False)
        with patch.object(Path, 'read_bytes', return_value=raw):
            self.assertEqual(schematic.check('synthetic.esch2'), schematic.audit(raw))


if __name__ == '__main__':
    unittest.main()
