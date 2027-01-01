"""Offline acceptance cases for the part cards, physical footprints and order comparison."""
from copy import deepcopy
from itertools import product
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from reda.core.digest import sha
from reda.hardware_ir import read, selection


def alternate(data):
    card = deepcopy(data['cards']['U'])
    card['identity'].update(mpn='EX100CDR', suffix='CDR')
    card['manual']['identity'] = card['identity'].copy()
    card['geometry']['drawing']['identity'] = card['identity'].copy()
    card['manual']['limits']['supply_v']['mpn'] = 'EX100CDR'
    data['cards']['V'] = card
    offer = deepcopy(data['quotes'][1])
    offer.update(id='V1', part='V', identity=card['identity'].copy(), tiers=[[1, 40]])
    data['quotes'].append(offer)
    return offer


class Selection(unittest.TestCase):
    def setUp(self):
        self.data = selection.example()
        self.card = self.data['cards']['U']
        self.doc = self.card['manual']
        self.row = self.doc['limits']['supply_v']
        self.line = self.data['bom'][0]
        self.geo = self.card['geometry']
        self.pads = self.line['actual']['pads']
        self.a, self.b = self.data['quotes']
        self.scene = self.data['scenarios'][0]

    def evaluate(self, status='PASS'):
        original = deepcopy(self.data)
        result = selection.evaluate(self.data)
        self.assertEqual(self.data, original)
        self.assertIs(result['authorized'], False)
        self.assertEqual(result['status'], status, result['issues'])
        json.dumps(result, allow_nan=False)
        return result

    def scenario(self, status='PASS'):
        return self.evaluate(status)['scenarios'][0]

    def test_footprint_catalog_handles_unnamed_empty_and_repeated_pads(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = root/'sample.pcb'
        def write(*rows):
            path.write_text(''.join(json.dumps(head)+'||'+json.dumps(body)+'|\n' for head,body in rows),encoding='utf8')

        head = dict(type='DOCHEAD')
        pcb = head,dict(docType='PCB')
        pad = dict(type='PAD',id='1'),dict(num=1)
        named = head,dict(docType='FOOTPRINT',uuid='sample')
        write(pcb,(head,dict(docType='FOOTPRINT')),pad)
        self.assertEqual(selection._pad_library(path),{})
        with self.assertRaisesRegex(ValueError,'uuid'):
            selection._pad_library(path,require_uuid=True)
        write(named,pcb,pad)
        self.assertEqual(selection._pad_library(path,require_uuid=True),{'sample':{}})
        self.assertEqual(selection._pad_library(path),{})
        write(named,pad,pcb,pad,named,pad)
        for strict in (False,True):
            with self.assertRaisesRegex(ValueError,'重复封装焊盘'):
                selection._pad_library(path,require_uuid=strict)

    def test_manual_and_cost_example(self):
        result = self.evaluate()
        evidence = result['checks']['U1']['U']['manual']['evidence']['supply_v']
        self.assertTrue(evidence['url'].endswith('#page=3'))
        self.assertEqual(evidence['row'], 'p3t1r1')
        scene = result['scenarios'][0]
        low, fast = scene['orders']
        self.assertEqual([low['cash_fen'], fast['cash_fen']], [1100, 3000])
        self.assertEqual(fast['cash_fen']-low['cash_fen'], 1900)
        self.assertEqual(scene['frontier'], [0, 1])
        self.assertEqual(fast['surplus'], 80)
        self.assertIsNone(low['per_good_fen'])

    def test_manual_rejections(self):
        for obj, k, value in [
                (self.doc['identity'], 'mpn', 'EX100CDR'), (self.doc['identity'], 'suffix', 'DR'),
                (self.doc['identity'], 'manufacturer', 'Other'), (self.doc['identity'], 'package_code', 'Q4'),
                (self.doc, 'revision', '1'), (self.doc, 'valid_until', '2026-05-31'),
                (self.doc, 'pages', [6]), (self.doc, 'sha256', '0'*64),
                (self.doc, 'method', 'ocr'), (self.doc, 'confirmed', 1),
                (self.doc, 'url', 'file:///private'), (self.row, 'method', 'ocr'),
                (self.row, 'kind', 'absolute'), (self.row, 'title', 'Absolute Maximum Ratings'),
                (self.row, 'mpn', 'EX100Q'), (self.row, 'mpn', 'EX100QDRG4'),
                (self.row, 'grade', 'C'), (self.row, 'applies', False), (self.row, 'footnotes', ''),
                (self.row, 'row', 'p2t2r1'), (self.row, 'page', 0), (self.row, 'headers', ['TYP']),
                (self.row, 'unit', 'A'), (self.row, 'range', [5, 6]), (self.line, 'conditions', {})]:
            with self.subTest(k=k, value=value):
                old, obj[k] = obj[k], value
                self.assertFalse(self.scenario('UNVERIFIED')['orders'])
                obj[k] = old

    def test_unit_conversion_and_conditions(self):
        self.row.update(unit='mV', range=[3000, 5500])
        self.evaluate()
        self.line['conditions']['supply_v'][1] = 5.501
        self.assertEqual(self.evaluate('UNVERIFIED')['issues'][0]['code'], 'operating_range')

    def test_templates_require_all_conditions(self):
        for kind in ('power', 'capacitor', 'connector', 'resistor'):
            with self.subTest(kind=kind):
                self.line['kind'] = kind
                self.evaluate('UNVERIFIED')
                self.doc.update(soa_reviewed=True, direction='top')
                self.line.update(direction='top', conditions={})
                self.doc['limits'] = {}
                for n, (key, unit) in enumerate(selection.TEMPLATES[kind].items(), 1):
                    self.doc['limits'][key] = dict(self.row, unit=unit, row=f'p3t1r{n}')
                    self.line['conditions'][key] = [4, 5]
                self.evaluate()
                if kind == 'power':
                    self.doc['soa_reviewed'] = False
                    self.evaluate('UNVERIFIED')
                if kind == 'connector':
                    self.line.update(direction='bottom')
                    self.evaluate('UNVERIFIED')

    def test_geometry_rejections(self):
        for obj, k, value in [
                (self.pads[1], 'xy', [1.5, -1]), (self.pads[0], 'xy', [1, -1]),
                (self.pads[0], 'size', [1.2, 1]), (self.pads[0], 'role', 'positive'),
                (self.pads[0], 'pin', '2'), (self.pads[4], 'net', 'VCC'),
                (self.geo['land']['pads'][4], 'net', ''), (self.line['actual'], 'pads', self.pads[:4]),
                (self.line['actual'], 'mirror', True), (self.line['actual'], 'pin1', '2'),
                (self.line['actual'], 'unit', 'mil'), (self.line['actual'], 'unit', 'cm'),
                (self.geo, 'tolerance_mm', None), (self.geo['body'], 'tolerance', [0.1, 0.1, 0.21]),
                (self.geo['body'], 'tolerance', None), (self.geo['drawing'], 'method', 'shared'),
                (self.geo['leads']['pads'][1], 'xy', [5, 4])]:
            with self.subTest(k=k, value=value):
                old, obj[k] = obj[k], value
                self.assertFalse(self.scenario('UNVERIFIED')['orders'])
                obj[k] = old
        self.pads[0]['xy'][0] -= .04
        self.pads[1]['xy'][0] += .04
        self.assertIn('跨距', self.evaluate('UNVERIFIED')['issues'][0]['reason'])

    def test_rotation_translation_view_mil(self):
        self.line['actual'].update(rotation=90, origin=[100, 200], view='bottom', unit='mil')
        for pad in self.pads:
            x, y = pad['xy']
            pad.update(xy=[100-y/.0254, 200-x/.0254], size=[v/.0254 for v in pad['size'][::-1]])
        self.evaluate()
        self.line['actual']['view'] = 'top'
        self.evaluate('UNVERIFIED')

    def test_slot_post_drill_and_assembly(self):
        self.pads[0].update(hole=[.5, .7], role='post')
        self.geo['land']['pads'][0].update(hole=[.5, .7], role='post')
        self.geo['leads']['pads'][0].update(role='post')
        self.evaluate()
        for hole in ([.7, .5], [.5, .5], [0, 0], [.3, .7]):
            self.pads[0]['hole'] = hole
            self.evaluate('UNVERIFIED')
        self.pads[0]['hole'] = [.5, .7]
        self.card['assembly']['hand']['mask'] = 'conflict'
        self.assertIn('mask', self.evaluate('UNVERIFIED')['issues'][0]['reason'])

    def test_expired_future_unknown_and_stock(self):
        self.a['expires'] = '2026-05-31'
        self.b['stock'] = 19
        result = self.evaluate('UNVERIFIED')
        self.assertTrue({'expired', 'stock'} <= {issue['code'] for issue in result['issues']})
        self.assertFalse(result['scenarios'][0]['orders'])
        self.a['expires'] = '2026-06-01'
        self.a['quoted_on'] = '2026-06-02'
        self.evaluate('UNVERIFIED')
        self.b.update(stock=20, currency='USD')
        self.evaluate('UNVERIFIED')
        self.b.update(currency='CNY', tax_included=None)
        self.evaluate('UNVERIFIED')
        self.b.update(tax_included=True, identity=dict(self.b['identity'], manufacturer='Other'))
        self.evaluate('UNVERIFIED')

    def test_pack_tiers_and_exhaustive_oracle(self):
        self.b.update(pack=6, tiers=[[1, 55], [25, 40], [29, 30]], stock=30)
        self.line['spares'] = 1
        low = self.scenario()['orders'][0]
        self.assertEqual((low['cash_fen'], low['surplus']), (900, 9))
        for need, pack, stock in product(range(1, 49), [1, 4, 11], [15, 30, 50]):
            self.b.update(pack=pack, stock=stock, moq=5)
            result = selection._buy(self.b, need)
            oracle = [(n*next(p for a, p in reversed(self.b['tiers']) if n >= a), n)
                      for n in range(max(need, 5), stock+1) if n % pack == 0]
            self.assertEqual((result['subtotal_fen'], result['ordered']) if result else None,
                             min(oracle, default=None))

    def test_merge_demand_and_supplier_fees(self):
        self.data['bom'].append(dict(self.line, ref='U2', spares=3))
        self.b.update(tiers=[[1, 55], [40, 20]], tax_included=False)
        self.data['suppliers']['B'].update(shipping_fen=90, tax_bps=1000)
        self.scene.update(good_boards=9, fees_fen=dict(pcb=20, stencil=10, assembly=30, other=40))
        low = self.scenario()['orders'][0]
        self.assertEqual((len(low['items']), low['cash_fen']), (1, 860+86+90+100))
        self.assertEqual(low['per_good_fen'], 126)
        self.b.update(stock=42)
        self.assertEqual(len(self.scenario()['orders']), 1)

    def test_joint_shipping_and_substitutions(self):
        alt = alternate(self.data)
        self.line['candidates'].append('V')
        self.data['bom'].append(dict(self.line, ref='U2', candidates=['V'], current='EX100CDR'))
        self.data['suppliers']['B']['shipping_fen'] = 300
        self.data['suppliers']['A']['shipping_fen'] = 300
        self.a.update(moq=1, tiers=[[1, 50]])
        scenario = self.scenario()
        self.assertEqual([o['cash_fen'] for o in scenario['orders']], [1900, 2200, 2400])
        self.assertEqual(scenario['frontier'], [0, 1])
        self.assertEqual(scenario['orders'][0]['changes'], 1)
        self.assertEqual(scenario['orders'][1]['changes'], 0)
        self.assertEqual(scenario['orders'][1]['suppliers']['B']['shipping_fen'], 300)
        alt['stock'] = 35
        self.assertEqual(self.scenario()['orders'][0]['cash_fen'], 2200)

    def test_deadline_scenarios_repricing_budget(self):
        before = self.evaluate()['dependencies']
        self.b['tiers'][0][1] = 65
        updated = self.evaluate()
        self.assertEqual(updated['quote_change'], ['cost', 'ranking'])
        self.assertEqual(before['design'], updated['dependencies']['design'])
        self.assertNotEqual(before['pricing'], updated['dependencies']['pricing'])
        for process in ('small_batch', 'production'):
            self.data['scenarios'].append(dict(self.scene, process=process, boards=100, max_lead_days=1))
        results = self.evaluate()['scenarios']
        self.assertEqual([len(r['orders']) for r in results], [2, 1, 1])
        self.data['budget'] = 2
        partial = self.evaluate('BUDGET_EXHAUSTED')['scenarios'][0]
        self.assertFalse(partial['complete'])
        self.assertTrue(partial['orders'])
        self.assertFalse(partial['frontier'])

    def test_missing_prices_and_fees(self):
        self.data['quotes'] = []
        self.assertEqual(self.scenario('UNVERIFIED')['unquoted'], ['U1'])
        self.data['quotes'] = [self.a]
        del self.scene['fees_fen']['stencil']
        self.evaluate('UNVERIFIED')

    def test_untrusted_json(self):
        for obj in (None, [], {}, {'project': 'D:/'}, {'a': float('nan')}, {'a': 10**100},
                    {'x': [None]*1025}, {'a': '\ud800'}, dict(self.data, budget=True),
                    dict(self.data, snapshot='0'*64, source='../x.eprj3')):
            result = selection.evaluate(obj)
            self.assertFalse(result['authorized'])
            self.assertTrue(result['issues'])
            self.assertNotEqual(result['status'], 'PASS')
        for key in ('pack', 'moq', 'stock', 'lead_days'):
            self.a[key] = True
            self.assertEqual(len(self.scenario()['orders']), 1)
        self.b['tiers'] = [[1, 1], [1, 2]]
        self.evaluate('UNVERIFIED')


class ProjectSelection(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.folder = self.root/'engineering'
        self.folder.mkdir()
        self.data = selection.example()
        self.data['source'] = 'engineering/board.eprj3'
        self.card = self.data['cards']['U']
        line = self.data['bom'][0]
        line.update(per_board=1, rotation=0, origin_mil=[0, 0], pin1='1',
                    roles={p['pin']: p['role'] for p in line.pop('actual')['pads']})
        self.pcb = self.folder/'board.epcb2'
        self.make_pcb()
        def write(name, data):
            (self.folder/name).write_text(json.dumps(data), encoding='utf8')
        write('board.eprj3', dict(format='folder'))
        names = {'1': 'GND', '2': 'OUT', '3': 'IN', '4': 'VDD', '5': 'EP'}
        pins = {k: dict(name=name, net=net) for (k, name), net in zip(names.items(), self.nets)}
        write('board.enet.json', dict(components=dict(u=dict(pinInfoMap=pins,
              props={'Designator': 'U1', 'Manufacturer Part': 'EX100QDR', 'FootprintName': 'Q4E'}))))
        (self.root/'parts').mkdir()
        table = {'EX100QDR': dict(package='Q4E', pins=names, source='fixture', stock=50,
                                  date='2026-01-01', fen=10, manual='part.pdf', supply_v=[3, 6])}
        (self.root/'parts/catalog.json').write_text(json.dumps(table), encoding='utf8')
        pdf = self.folder/'part.pdf'
        pdf.write_bytes(b'%PDF-synthetic manual')
        digest = sha(pdf.read_bytes())
        self.card['sha256'] = self.card['manual']['sha256'] = self.card['geometry']['drawing']['sha256'] = digest
        self.card['manual']['file'] = 'part.pdf'
        review = dict(model='EX100QDR', reviewer='fixture', confirmed=True, sha256=digest, file='part.pdf',
                      positive='p1t1r1', negative='p1t1r2', range='p3t1r1')
        write('board.topology.json', dict(source='fixture', rails_v={'VCC': [5, 5]}, manuals=[review]))
        self.records = [
            dict(id='p1t1r1', kind='pin', name='VDD', pin='4', title='Pin Functions', page=1),
            dict(id='p1t1r2', kind='pin', name='GND', pin='1', title='Pin Functions', page=1),
            dict(id='p3t1r1', kind='recommended', name='Supply voltage EX100QDR', page=3,
                 title='Recommended Operating Conditions', headers=['PARAMETER', 'MIN', 'MAX', 'UNIT'],
                 values=dict(min=3, max=6, unit='V'))]
        for record in self.records:
            record.update(method='pdf', grade='B')
        report = dict(file='part.pdf', sha256=digest, records=self.records, page_count=8,
                      pages=[dict(page=i, method='pdf', characters=90) for i in [1, 3, 6]])
        self.enterContext(patch('reda.checks.datasheet.extract', return_value=report))
        self.refresh()

    def make_pcb(self, shift=0):
        records = []
        def add(kind, ident, **body):
            records.append(json.dumps(dict(type=kind, id=ident))+'||'+json.dumps(body)+'|')
        add('DOCHEAD', 'f', docType='FOOTPRINT', uuid='lib')
        for p in self.card['geometry']['land']['pads']:
            x, y = p['xy']
            w, h = p['size']
            add('PAD', 'p'+p['pin'], num=p['pin'], layerId=1, centerX=x/.0254+(shift if p['pin']=='1' else 0),
                centerY=y/.0254, defaultPad=dict(padType='RECT', width=w/.0254, height=h/.0254))
        add('DOCHEAD', 'b', docType='PCB', uuid='board')
        add('COMPONENT', 'c', x=10, y=20, angle=90, layerId=2)
        for k, v in [('Designator', 'U1'), ('Footprint', 'lib'), ('Manufacturer Part', 'EX100QDR'),
                     ('Supplier Footprint', 'Q4E'), ('Manufacturer', 'Example')]:
            add('ATTR', k, key=k, value=v, parentId='c')
        self.nets = ['GND', 'OUT', 'IN', 'VCC', 'GND']
        for i, net in enumerate(self.nets, 1):
            add('PAD_NET', json.dumps(['PAD_NET', 'c', str(i), 'p'+str(i)]), padNet=net)
        self.pcb.write_text('\n'.join(records), encoding='utf8')

    def refresh(self):
        self.data['snapshot'] = read(self.root, self.data['source'])['snapshot']

    def test_bound_manual_snapshot_and_physical_pad(self):
        before = self.pcb.read_bytes()
        result = selection.evaluate(self.data, project=self.root)
        self.assertEqual(result['status'], 'PASS', result['issues'])
        self.assertEqual(result['checks']['U1']['U']['project']['file'], 'part.pdf')
        self.assertEqual(result['checks']['U1']['U']['geometry']['source'], 'epcb2')
        self.assertEqual(self.pcb.read_bytes(), before)
        self.make_pcb(10)
        result = selection.evaluate(self.data, project=self.root)
        self.assertEqual(result['issues'][0]['code'], 'snapshot')
        self.refresh()
        result = selection.evaluate(self.data, project=self.root)
        self.assertEqual(result['status'], 'UNVERIFIED')
        self.assertEqual(result['issues'][0]['code'], 'geometry')

    def test_prefix_or_longer_suffix_in_actual_pdf_row_is_not_exact(self):
        for model in ('EX100Q', 'EX100QDRG4', 'EX100QDR-2'):
            with self.subTest(model=model):
                self.records[-1]['name'] = 'Supply voltage '+model
                result = selection.evaluate(self.data, project=self.root)
                self.assertNotEqual(result['status'], 'PASS')
                self.assertTrue(result['issues'])

    def test_do_not_substitute_declared_for_project(self):
        self.assertNotEqual(selection.evaluate(self.data)['status'], 'PASS')
        self.card['manual']['limits']['supply_v']['range'] = [2, 7]
        result = selection.evaluate(self.data, project=self.root)
        self.assertNotEqual(result['status'], 'PASS')
        self.assertTrue(result['issues'])
        self.data['bom'][0]['per_board'] = 2
        self.assertEqual(selection.evaluate(self.data, project=self.root)['issues'][0]['code'], 'bom_coverage')
