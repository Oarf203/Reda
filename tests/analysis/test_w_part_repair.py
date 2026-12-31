"""W-09 exercises real PCB/ENET readback and PDF tables on a temporary board."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

from reda import caba
from reda.core.digest import sha
from reda.hardware_ir import read, selection
from reda.hardware_ir.part_repair import review


def manual_pdf(model, minimum):
    # Two ruled tables on one page, read by the normal PDF extractor without a double.
    lines = []

    def text(x, y, value):
        lines.append(f'BT /F1 10 Tf {x} {y} Td ({value}) Tj ET')

    def table(xs, top, rows):
        for x in xs:
            lines.append(f'{x} {top} m {x} {top-25*len(rows)} l S')
        for i in range(len(rows)+1):
            y = top - i*25
            lines.append(f'{xs[0]} {y} m {xs[-1]} {y} l S')
        for i, row in enumerate(rows):
            for x, cell in zip(xs, row):
                text(x+5, top-17-i*25, cell)

    text(20, 370, 'Pin Functions')
    table([20, 120, 200], 350, [('PIN NAME', 'NUMBER'), ('VDD', '4'), ('GND', '1')])
    text(20, 230, 'Recommended Operating Conditions')
    table([20, 220, 270, 320, 380], 210, [('Parameter', 'MIN', 'MAX', 'UNIT'),
          ('Supply voltage '+model, minimum, 6, 'V')])
    stream = ('\n'.join(lines)+'\n').encode()
    objects = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
               b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 400] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
               b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
               f'<< /Length {len(stream)} >>\nstream\n'.encode()+stream+b'endstream']
    pdf = b'%PDF-1.4\n'
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf += f'{i} 0 obj\n'.encode()+obj+b'\nendobj\n'
    xref = len(pdf)
    pdf += b'xref\n0 6\n0000000000 65535 f \n'
    pdf += b''.join(f'{offset:010d} 00000 n \n'.encode() for offset in offsets)
    return pdf+f'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF'.encode()


class Unbound(unittest.TestCase):
    def test_archived_r3_missing_same_revision_evidence(self):
        root = Path(__file__).resolve().parents[2]/'projects/BREATH-555-R3'
        source = 'BREATH-555-R3/BREATH-555-R3.eprj3'
        if not (root/source).is_file():
            self.skipTest('R3 archive not installed')
        ir = read(root, source)
        self.assertEqual(ir['components']['U2']['mpn'], 'TLC555QDRG4')
        data = selection.example()
        data.update(source=source, snapshot=ir['snapshot'])
        data['bom'][0].update(ref='U2', current='TLC555QDRG4', per_board=1)
        raw = selection.evaluate(data, project=root)
        self.assertEqual(raw['issues'][0]['code'], 'project')
        result = review(data, raw, project=root)
        self.assertTrue(result['missing'])
        self.assertFalse(result['refutations'] or result['suggestions'])

    def test_declared_and_forged_receipts(self):
        data = selection.example()
        data['bom'][0]['conditions']['supply_v'] = [1, 2]
        raw = selection.evaluate(data)
        for result in (raw, dict(raw, evidence_mode='project', status='FAIL',
                                refutations=[dict(ref='U1')]), None):
            r = review(data, result)
            self.assertTrue(r['missing'])
            self.assertFalse(r['refutations'] or r['suggestions'] or r['authorized'])


@unittest.skipUnless(importlib.util.find_spec('pdfplumber'), 'optional PDF reader')
class ProjectSupply(unittest.TestCase):
    def setUp(self):
        from tests.analysis import test_t_parts
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.folder = self.root/'engineering'
        self.folder.mkdir()
        (self.root/'parts').mkdir()
        self.data = selection.example()
        self.data['source'] = 'engineering/board.eprj3'
        self.card = self.data['cards']['U']
        self.line = self.data['bom'][0]
        self.line.update(per_board=1, rotation=0, origin_mil=[0, 0], pin1='1',
                         roles={p['pin']: p['role'] for p in self.line.pop('actual')['pads']},
                         conditions=dict(supply_v=[2.5, 4.2]))
        self.pcb = self.folder/'board.epcb2'
        test_t_parts.ProjectSelection.make_pcb(self)
        self.names = {'1': 'GND', '2': 'OUT', '3': 'IN', '4': 'VDD', '5': 'EP'}
        pins = {k: dict(name=name, net=net) for (k, name), net in zip(self.names.items(), self.nets)}
        self.enet = dict(components=dict(u=dict(pinInfoMap=pins,
                         props={'Designator': 'U1', 'Manufacturer Part': 'EX100QDR', 'FootprintName': 'Q4E'})))
        self.write('board.eprj3', dict(format='folder'))
        self.profile = dict(source='fixture', rails_v=dict(VCC=[2.5, 4.2]), manuals=[])
        self.catalog = {}
        self.add_card('U', 'EX100QDR', 3)

    def write(self, name, obj):
        (self.folder/name).write_text(json.dumps(obj), encoding='utf8')

    def add_card(self, key, model, minimum, pdf_model=None):
        card = deepcopy(self.card)
        card['identity'].update(mpn=model, suffix=model[5:])
        doc = card['manual']
        name = key+'.pdf'
        pdf = manual_pdf(pdf_model or model, minimum)
        (self.folder/name).write_bytes(pdf)
        digest = card['sha256'] = sha(pdf)
        card['geometry']['drawing'].update(identity=card['identity'].copy(), page=1, sha256=digest)
        doc.update(identity=card['identity'].copy(), file=name, pages=[1], page_count=1, sha256=digest)
        doc['limits']['supply_v'].update(mpn=model, page=1, row='p1t2r1', range=[minimum, 6])
        self.data['cards'][key] = card
        if key not in self.line['candidates']:
            self.line['candidates'].append(key)
        self.profile['manuals'].append(dict(model=model, reviewer='fixture', confirmed=True,
            sha256=digest, file=name, positive='p1t1r1', negative='p1t1r2', range='p1t2r1'))
        self.catalog[model] = dict(package='Q4E', pins=self.names.copy(), source='fixture',
            stock=2, date='2026-01-01', fen=10, manual=name, supply_v=[minimum, 6])

    def receipt(self):
        self.write('board.enet.json', self.enet)
        self.write('board.topology.json', self.profile)
        (self.root/'parts/catalog.json').write_text(json.dumps(self.catalog), encoding='utf8')
        self.data['snapshot'] = read(self.root, self.data['source'])['snapshot']
        return caba.evaluate(dict(self.data, mode='parts'), project=self.root)

    def test_real_supply_failure_and_safe_shortlist(self):
        self.add_card('V', 'EX100CDR', 2)
        raw = self.receipt()
        self.assertEqual(raw['issues'][0]['code'], 'project')
        before = deepcopy((self.data, raw))
        result = review(self.data, raw, project=self.root)
        self.assertEqual(len(result['refutations']), 1, result)
        failure, = result['refutations']
        self.assertEqual(failure['pins'], {'4': 'VCC', '1': 'GND'})
        self.assertEqual(failure['actual_v'], [2.5, 4.2])
        self.assertEqual(failure['recommended_v'], [3, 6])
        from reda.caba import receipts
        from reda.verification.candidate_contracts import build
        contract=build(dict(actions=[dict(type='inspect_part_fit',params={})],claim_ids=['supply']))
        checked=receipts.assess('inspect_part_fit',dict(raw,part_repair=result),contract)
        claim=dict(id='supply',target=failure['ref'],criterion=failure['criterion'],unit='V',
                   condition={k:failure[k] for k in ('identity','actual_v','as_of')})
        proof=receipts.evidence(claim,failure['snapshot'],None,checked,'receipt')
        self.assertIsNotNone(proof,checked)
        self.assertEqual(proof['direction'],'refute')
        self.assertIsNone(receipts.evidence(claim,'old',None,checked,'receipt'))
        self.assertEqual(failure['manual']['rows']['range'], 'p1t2r1')
        self.assertEqual(failure['snapshot'], self.data['snapshot'])
        self.assertFalse(result['authorized'])
        self.assertEqual([c['mpn'] for c in result['suggestions'][0]['candidates']], ['EX100CDR'])
        self.assertEqual(before, (self.data, raw))
        self.assertEqual(read(self.root, self.data['source'])['snapshot'], self.data['snapshot'])
        json.dumps(result, allow_nan=False)

    def test_no_invented_substitute_or_unsupported_pin_map(self):
        self.add_card('V', 'EX100CDR', 2)
        self.catalog['EX100CDR']['pins']['4'] = 'OUT'
        raw = self.receipt()
        result = review(self.data, raw, project=self.root)
        self.assertTrue(result['refutations'] and result['missing'])
        self.assertFalse(result['suggestions'])

    def test_reject_incompatible_land_and_process(self):
        self.add_card('V', 'EX100CDR', 2)
        self.add_card('W', 'EX100IDR', 2)
        self.data['cards']['V']['geometry']['land']['pads'][0]['xy'][0] += 1
        self.data['cards']['W']['assembly']['hand']['mask'] = 'conflict'
        result = review(self.data, self.receipt(), project=self.root)
        self.assertTrue(result['refutations'])
        self.assertFalse(result['suggestions'])

    def test_upper_bound_without_alternate_and_bare_receipt(self):
        self.profile['rails_v']['VCC'] = [5, 6.1]
        self.line['conditions']['supply_v'] = [5, 6.1]
        self.receipt()
        raw = selection.evaluate(self.data, project=self.root)
        result = review(self.data, raw, project=self.root)
        self.assertEqual(result['refutations'][0]['actual_v'], [5, 6.1])
        self.assertTrue(result['missing'])
        self.assertFalse(result['suggestions'])

    def test_wrong_row_expiry_and_identity(self):
        for field, value in [('valid_until', '2026-01-01'), ('reviewer', 'different')]:
            doc = self.data['cards']['U']['manual']
            old, doc[field] = doc[field], value
            self.assertFalse(review(self.data, self.receipt(), project=self.root)['refutations'])
            doc[field] = old
        self.profile['manuals'].clear()
        self.add_card('U', 'EX100QDR', 3, pdf_model='EX100Q')
        self.assertFalse(review(self.data, self.receipt(), project=self.root)['refutations'])

    def test_stale_and_forged_receipt(self):
        raw = self.receipt()
        for change in (dict(input_digest='0'*64), dict(checks={'U1': {}}), dict(mode='study')):
            self.assertFalse(review(self.data, dict(raw, **change), project=self.root)['refutations'])
        (self.folder/'U.pdf').write_bytes(b'%PDF-withdrawn')
        self.assertFalse(review(self.data, raw, project=self.root)['refutations'])

    def test_conflicting_enet_or_free_form_limits(self):
        self.enet['components']['u']['pinInfoMap']['4']['net'] = 'OUT'
        self.assertFalse(review(self.data, self.receipt(), project=self.root)['refutations'])
        self.enet['components']['u']['pinInfoMap']['4']['net'] = 'VCC'
        self.profile.update(manuals=[], datasheets={'EX100QDR': dict(
            positive='4', negative='1', supply_v=[3, 6], source='user says so')})
        self.assertFalse(review(self.data, self.receipt(), project=self.root)['refutations'])

    def test_inclusive_limits_and_declared_mismatch(self):
        self.profile['rails_v']['VCC'] = [3, 6]
        raw = self.receipt()
        self.assertFalse(review(self.data, raw, project=self.root)['refutations'])
