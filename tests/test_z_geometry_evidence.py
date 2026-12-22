"""Z08。用内存合成下三角表和独立铺铜缓存验证证据边界。"""
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from reda.pcb import audit, copper, dfm, fill_cache, geometry, rules, service, spacing


INDICES = dict(source='synthetic-columns', indices=dict(trace=0, pad=1, via=2, fill=3))
BASE = [[4], [5, 8], [7, 9, 11], [6, 8, 9, 9]]
RULE_ID = json.dumps(['RULE', 'SAFE', 'synthetic-table'])
CLOSED = dict(fill=True, path=[[1, 1, 8, 1, 8, 9, 1, 9, 1, 1]])
OPEN = dict(fill=True, path=[[1, 1, 8, 1, 1, 3]])
BROKEN = dict(fill=False, strokeWidth=1, path=[[0, 1, 7, 2], [2, 3, 'ARC']])


def safe(*rows):
    return dict(ruleState='DEFAULT', ruleContext=dict(isForAll='ALL', safeSpacing=list(rows)))


def row(matrix=BASE, **kw):
    return dict(content=matrix, isOpen=True, **kw)


def query(*rows, **kwargs):
    params = dict(rules=[dict(id=RULE_ID, body=safe(*rows))], layer=1, spacing_profile=INDICES,
                  a=dict(kind='pad', net='P'), b=dict(kind='via', net='Q'))
    params.update(kwargs)
    out = spacing.evaluate(params)
    json.dumps(out, allow_nan=False)
    return out


class Native:
    name = 'synthetic.epcb2'

    def __init__(self, *records):
        rows = [('DOCHEAD', 's', dict(docType='PCB')),
                ('POLY', 'outline', dict(layerId=11, path=[0, 0, 250, 0, 250, 250, 0, 250, 0, 0])),
                *records]
        self.content = ''.join(json.dumps(dict(type=tag, id=key)) + '||' + json.dumps(v) + '|\n'
                               for tag, key, v in rows)
        self.ir = dict(nets=['P', 'Q'], components={}, pads=[], files={self.name: 'abc'}, pcb=self.name,
                       snapshot='synthetic')

    def open(self, **kwargs):
        return io.StringIO(self.content)

    def __truediv__(self, key):
        return self

    def board(self, **opts):
        with patch.object(service.hardware_ir, 'inventory', return_value=self.ir['files']):
            return service.read_board(self, self.ir, opts)

    def review(self, **opts):
        params = dict(source='engineering/demo.eprj3', snapshot='synthetic',
                      domains={'P': 'one', 'Q': 'two'}, **opts)
        with patch.object(service.hardware_ir, 'inventory', return_value=self.ir['files']), \
             patch.object(service.hardware_ir, 'read', return_value=self.ir), \
             patch.object(Path, 'open', side_effect=self.open):
            result = copper.evaluate(params, project=Path.cwd())
        self_test = json.dumps(result, allow_nan=False)
        if result['status'] == 'BLOCKED':
            raise AssertionError(self_test)
        return result


def cache(group, items, **extra):
    return ('POURED', json.dumps(['POURED', group]), dict(pourFill=items, **extra))


def pour(group, net='P', layer=1):
    return ('POUR', group, dict(netName=net, layerId=layer, path=[0, 0, 95, 0, 95, 95, 0, 95, 0, 0]))


class MatrixTests(unittest.TestCase):
    def test_explicit_pair_indices_and_selector_specific_to_net_and_layer(self):
        override = [*BASE[:2], [7, 13, 11], BASE[3]]
        rows = (row(), row(override, selectorId='extra'))
        selectors = [dict(id='extra', body=dict(nets=['Q'], layers=[2]))]
        for layer, net, limit in [(1, 'Q', 9), (2, 'Q', 13), (2, 'Z', 9)]:
            report = query(*rows, layer=layer, selectors=selectors, b=dict(kind='via', net=net))
            self.assertEqual(report['status'], 'RESOLVED')
            self.assertEqual(report['evidence']['cell'], [2, 1])
            self.assertEqual(report['evidence']['limit_mil'], limit)
            self.assertAlmostEqual(report['limit_mm'], limit*.0254)
            self.assertEqual(report['evidence']['mapping'], INDICES['source'])
            self.assertFalse(report['authorized'])
        self.assertEqual(query(row(), a=dict(kind='fill', net='P'))['evidence']['limit_mil'], 9)
        self.assertEqual(query(row(), a=dict(kind='trace', net='P'))['evidence']['limit_mil'], 7)
        self.assertEqual(query(row(), a=dict(kind='via', net='Q'), b=dict(kind='pad', net='P'))
                         ['evidence']['limit_mil'], 9)

    def test_per_layer_base_and_most_restrictive_shared_layer(self):
        stricter = [*BASE[:2], [7, 9, 16], BASE[3]]
        data = Native(('RULE', RULE_ID, safe(row(layerId=1), row(stricter, layerId=2))),
                      ('VIA', 'a', dict(netName='P', centerX=60, centerY=80, viaDiameter=10, holeDiameter=4)),
                      ('VIA', 'b', dict(netName='Q', centerX=83, centerY=80, viaDiameter=10, holeDiameter=4)))
        board, r, _ = data.board(spacing_profile=INDICES)
        check = audit.audit(board, r)
        self.assertEqual(check['status'], 'FAIL')
        hit, = check['spacing']['findings']
        self.assertEqual((hit['layer'], hit['row'], hit['cell']), (2, 1, [2, 2]))
        self.assertAlmostEqual(hit['measured_mil'], 13)
        self.assertEqual(hit['limit_mil'], 16)
        self.assertIn('P 过孔过近', check['failures'])
        self.assertEqual(len(hit['failures']), 2)
        report = data.review(spacing_profile=INDICES)
        native = next(f for f in report['findings'] if f['code'] == 'clearance')
        self.assertEqual(native['rule_source']['cell'], [2, 2])
        self.assertEqual(native['layer'], 2)
        json.dumps(check, allow_nan=False)

    def test_explicit_threshold_and_unsupported_matrix_do_not_hide_warnings(self):
        def trace(net, y):
            return ('LINE', net, dict(netName=net, layerId=1, startX=60, endX=110, startY=y, endY=y, width=4))
        data = Native(('RULE', RULE_ID, safe(row())), trace('P', 70), trace('Q', 79))
        b, r, _ = data.board()
        fallback = audit.audit(b, r)
        self.assertIn('不支持的安全间距矩阵', fallback['unknown'])
        self.assertIn('P / Q 净距不足', fallback['failures'])
        self.assertFalse(fallback['spacing']['findings'][0]['resolved'])
        b, r, _ = data.board(spacing_profile=INDICES)
        self.assertFalse(audit.audit(b, r)['spacing']['findings'])
        b, r, _ = data.board(spacing_profile=INDICES, clearance=10)
        hit, = audit.audit(b, r)['spacing']['findings']
        self.assertEqual(hit['source'], 'options')
        self.assertEqual(hit['native']['limit_mil'], 4)
        self.assertEqual(hit['limit_mil'], 10)

    def test_preserve_uniform_legacy_and_track_width(self):
        table = [[3]]+[[5]*n for n in range(2, 8)]
        track = dict(ruleState='DEFAULT', ruleContext=dict(track=dict(content=[dict(stroMin=4, stroMax=12)])))
        data = Native(('RULE', RULE_ID, safe(row(table))), ('RULE', '["RULE","TRACK","t"]', track))
        board, r, _ = data.board()
        self.assertEqual((r['trace_gap'], r['clearance']), (3, 5))
        self.assertEqual(board.rules['min_width'], 4)
        self.assertTrue(rules.width_issue(board, r, 14))
        self.assertFalse(board.unknown)

    def test_native_all_representative_and_inactive_template(self):
        table = [[2]]+[[7]*n for n in range(2, 8)]+[[10]*7]
        template = dict(safe(row([[33]])), ruleState='NORMAL')
        data = Native(('RULE', RULE_ID, safe(row(table, layerId=1, columnNames=[]))),
                      ('RULE', '["RULE","SAFE","optional"]', template))
        board, r, _ = data.board()
        self.assertFalse(board.unknown)
        self.assertEqual((r['trace_gap'], r['clearance']), (2, 7))
        self.assertEqual(board.rules['spacing']['tables'][0]['layers'], [1, 2])
        self.assertEqual(board.rules['spacing']['tables'][0]['unmodeled_tail_rows'], 1)
        self.assertEqual(query(row(layerId=1, columnNames=['unmapped']))['status'], 'UNVERIFIED')

    def test_invalid_unknown_or_ambiguous_rules_cannot_pass(self):
        for rows in [(row(layerId=1),), (row(), row()), (row(), row(selectorId='missing')),
                     (row(), row(selector=dict(unsupported=['Q']))), (row(unknown_filter=1),),
                     (row([[False]]+BASE[1:]),), (row([[float('nan')]]+BASE[1:]),),
                     (row([[0]]+BASE[1:]),), (row(BASE[:-1]),), (row([[]]*33),),
                     (dict(isOpen=False, content=BASE),)]:
            with self.subTest(rows=rows):
                report = query(*rows)
                self.assertEqual(report['status'], 'UNVERIFIED')
                self.assertIsNone(report['limit_mm'])
                self.assertTrue(report['unknown'])
        with self.assertRaises(ValueError):
            query(row(), spacing_profile=dict(INDICES, indices=dict(trace=0, pad=0, via=1)))
        self.assertEqual(query(row(), selectors=[dict(id='unbound', body={})])['status'], 'UNVERIFIED')
        self.assertEqual(query(row(), rules=[])['status'], 'UNVERIFIED')


class FillTests(unittest.TestCase):
    def test_closed_ring_roundoff_is_not_an_open_contour(self):
        for offset, complete in [(1e-13, True), (.02, False)]:
            ring = CLOSED['path'][0].copy()
            ring[-1] += offset
            report = fill_cache.inspect_fill(dict(pourFill=[dict(fill=True, path=[ring])]))
            self.assertEqual(report['complete'], complete)

    def test_diagnose_each_bad_item_and_reject_partial_shapes(self):
        items = [OPEN, CLOSED, BROKEN, dict(fill=False, strokeWidth=-1, path=[[0, 0, 0, 2]]), CLOSED]
        report = fill_cache.inspect_fill(dict(pourFill=items))
        self.assertEqual((report['total'], report['valid'], report['failed']), (5, 2, 3))
        self.assertEqual([d['item'] for d in report['errors']], [0, 2, 3])
        self.assertEqual(report['errors'][1]['path'], 1)
        self.assertIsNone(report['area_mm2'])
        self.assertFalse(report['connectivity_proof'])
        with self.assertRaises(ValueError):
            geometry.read_fill(items)
        data = Native(pour('plane'), cache('plane', items))
        b, r, _ = data.board()
        self.assertFalse(b.fills)
        evidence, = b.fill_evidence
        self.assertEqual((evidence['line'], evidence['net'], evidence['layer']), (4, 'P', 1))
        self.assertEqual(evidence['errors'], report['errors'])
        self.assertIsNone(b.pours[0]['area_mil2'])
        self.assertEqual(audit.audit(b, r)['fill_evidence'], b.fill_evidence)
        result = dfm.check(data, data.ir, b, {})
        self.assertEqual(result['status'], 'UNVERIFIED')
        self.assertEqual(result['fill_evidence'], b.fill_evidence)
        native = data.review()
        self.assertEqual(native['counts']['planes'], 0)
        self.assertIn('incomplete_fill', [u['code'] for u in native['unknown']])
        self.assertEqual(native['fill_evidence'], b.fill_evidence)

    def test_same_net_partial_cache_cannot_bridge_or_replace_failed_group(self):
        data = Native(pour('ok'), cache('ok', [CLOSED]), pour('bad', layer=2),
                      cache('bad', [CLOSED, OPEN]), pour('other', 'Q'), cache('other', [CLOSED]))
        board, _, _ = data.board()
        self.assertEqual([x[0] for x in board.fills], ['Q'])
        self.assertEqual([e['used_for_screening'] for e in board.fill_evidence], [False, False, True])
        self.assertEqual(board.pours[0]['area_mil2'], 5600)
        self.assertFalse(board.copper)
        self.assertFalse(any(e['connectivity_proof'] for e in board.fill_evidence))
        self.assertAlmostEqual(board.fill_evidence[0]['area_mm2'], 5600*.0254**2)

    def test_duplicate_orphan_mismatched_or_missing_cache(self):
        cases = [(pour('p'),), (cache('p', [CLOSED]),),
                 (pour('p'), cache('p', [CLOSED]), cache('p', [CLOSED])),
                 (pour('p'), cache('p', [CLOSED]), pour('p')),
                 (pour('p'), cache('p', [CLOSED], netName='Q')),
                 (pour('p'), cache('p', [CLOSED], layerId=True)),
                 (pour('p'), ('POURED', 'broken', {})), (pour('p'), cache('p', []))]
        for records in cases:
            with self.subTest(records=records):
                b, _, _ = Native(*records).board()
                self.assertTrue(b.unknown)
                self.assertFalse(b.fills)
                self.assertTrue(b.fill_evidence)
                self.assertFalse(any(e['complete'] for e in b.fill_evidence))
                json.dumps(b.fill_evidence, allow_nan=False)

    def test_valid_hole_and_stroke_preserve_cache_unit_only(self):
        hole = [2, 2, 3, 2, 3, 3, 2, 3, 2, 2]
        items = [dict(CLOSED, path=CLOSED['path']+[hole]),
                 dict(fill=False, strokeWidth=.25, path=[[4, 4, 6, 4]])]
        self.assertAlmostEqual(geometry.read_fill(items).area, 5500)
        data = Native(pour('good'), cache('good', items))
        board, _, _ = data.board()
        self.assertEqual(len(board.fills), 1)
        self.assertFalse(board.copper)
        info, = board.fill_evidence
        self.assertTrue(info['complete'])
        self.assertEqual(info['status'], 'UNVERIFIED')
        self.assertFalse(info['connectivity_proof'])

    def test_bounded_bad_records(self):
        report = fill_cache.inspect_fill(dict(pourFill=[None]*4100))
        self.assertTrue(report['truncated'])
        self.assertEqual(len(report['errors']), 64)
        self.assertEqual(report['skipped'], 4)
        self.assertFalse(report['complete'])
        self.assertFalse(fill_cache.inspect_fill(dict(pourFill=[dict(fill='yes', path=[])]))['complete'])


if __name__ == '__main__':
    unittest.main()
