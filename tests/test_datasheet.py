import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from reda.checks import datasheet as ds, topology


def evidence():
    records = []
    for number,kind,rows in [
            (1,'pin',[['PIN','NO.','TYPE','DESCRIPTION'],['VDD','8','I','power'],['GND','1','-','ground']]),
            (2,'absolute',[['Parameter','MIN','MAX','UNIT'],['Supply voltage','-0.3','18','V']]),
            (3,'recommended',[['Parameter','MODEL','MIN','MAX','UNIT'],
                              ['Supply voltage','ABC123Q','5 15',None,'V'],
                              [None,'ABC123C','2 15',None,None]])]:
        for i,r in ds._table_rows(rows,kind):
            records.append(dict(r,id=f'p1t{number}r{i}',title='Example',method='pdf'))
    return dict(records=records,file='part.pdf',sha256='a'*64)


def review():
    return dict(confirmed=True,model='ABC123QDR',sha256='a'*64,reviewer='test',
                positive='p1t1r1',negative='p1t1r2',range='p1t3r1',file='part.pdf')


class DatasheetTests(unittest.TestCase):
    def test_import_copies_only_explicit_manuals(self):
        from reda.ops.workspace import _copy_documents
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root/'pcb'
            folder.mkdir()
            manifest = root/'test.eprj3'
            manifest.write_text('{"format":"folder"}')
            (folder/'demo.epcb2').write_text('{"type":"DOCHEAD"}||{"docType":"PCB"}|')
            (folder/'part.pdf').write_bytes(b'%PDF-test')
            (folder/'private.pdf').write_bytes(b'ignored')
            row = dict(review(),sha256=hashlib.sha256(b'%PDF-test').hexdigest())
            config = folder/'demo.topology.json'
            config.write_text(json.dumps(dict(manuals=[row])))
            _copy_documents(manifest,root/'imported')
            self.assertTrue((root/'imported/pcb/part.pdf').is_file())
            self.assertFalse((root/'imported/pcb/private.pdf').exists())
            (folder/'part.pdf').write_bytes(b'%PDF-revised')
            with self.assertRaisesRegex(ValueError,'手册已变更'):
                _copy_documents(manifest,root/'changed')

    def test_grouped_units_and_limits(self):
        records = evidence()['records']
        self.assertEqual(records[-1]['values'],dict(min=2,max=15,unit='V'))
        self.assertIn('Supply voltage',records[-1]['name'])
        self.assertEqual(records[-2]['values']['min'],5)
        for unit, factor in [('mA',.001),('µA',.000001),('μA',.000001)]:
            row = list(ds._table_rows([['输出','最小','最大','单位'],['电流','0','3',unit]],'electrical'))[0][1]
            self.assertAlmostEqual(row['values']['max'],factor*3)

    def test_ambiguous_table_not_promoted(self):
        rows = [['Name','MIN','TYP','MAX','UNIT'],['Supply voltage','1 3',None,None,'V']]
        row = list(ds._table_rows(rows,'recommended'))[0][1]
        self.assertEqual(row['grade'],'C')
        self.assertFalse(row['values'])

    def test_approval_rejects_unsafe_selections(self):
        for extra in [dict(confirmed=False),dict(sha256='x'),dict(range='p1t2r1'),
                      dict(range='p1t3r2'),dict(positive='p1t1r2'),dict(reviewer=''),
                      dict(positive='p1t1r2',negative='p1t1r1')]:
            with self.subTest(extra=extra),self.assertRaises(ValueError):
                ds.approve(evidence(),dict(review(),**extra))
        report = evidence()
        report['records'][0]['method']='ocr'
        with self.assertRaises(ValueError):
            ds.approve(report,review())

    def test_review_to_topology(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder/'part.pdf').touch()
            data = dict(manuals=[review()],rails_v=dict(BAT=[3,4.2]),source='lab')
            profile = folder/'config.json'
            profile.write_text(json.dumps(data))
            pins = {'1':dict(net='GND'),'8':dict(net='BAT')}
            net = folder/'net.json'
            net.write_text(json.dumps(dict(components=dict(u=dict(pinInfoMap=pins,
                props={'Designator':'U1','Manufacturer Part':'ABC123QDR'})))))
            with patch.object(ds,'extract',return_value=evidence()):
                row = topology.check(net,profile=profile,strict=True)
                self.assertEqual(row['status'],'fail')
                self.assertIn('p1t3r1',row['constraints'][0]['source'])
            data['manuals'][0]['file']='../part.pdf'
            with self.assertRaises(ValueError):
                ds.resolve_profile(data,folder)

    @unittest.skipUnless(importlib.util.find_spec('pdfplumber'),'optional PDF reader')
    def test_real_pdf(self):
        # A tiny text PDF with a ruled table, independent of vendor manuals.
        stream = (b'BT /F1 12 Tf 25 350 Td (Recommended Operating Conditions) Tj ET\n'
                  b'BT /F1 10 Tf 25 305 Td (Parameter) Tj 130 0 Td (MIN) Tj 60 0 Td (MAX) Tj 60 0 Td (UNIT) Tj ET\n'
                  b'BT /F1 10 Tf 25 275 Td (Supply voltage) Tj 130 0 Td (1.8) Tj 60 0 Td (5.5) Tj 60 0 Td (V) Tj ET\n')
        for x in (20,150,210,270,330):
            stream += f'{x} 260 m {x} 320 l S\n'.encode()
        for y in (260,290,320):
            stream += f'20 {y} m 330 {y} l S\n'.encode()
        objects = [b'<< /Type /Catalog /Pages 2 0 R >>',b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
                   b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 400] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
                   b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
                   f'<< /Length {len(stream)} >>\nstream\n'.encode()+stream+b'endstream']
        pdf = b'%PDF-1.4\n'
        offsets = []
        for i,obj in enumerate(objects,1):
            offsets.append(len(pdf))
            pdf += f'{i} 0 obj\n'.encode()+obj+b'\nendobj\n'
        xref = len(pdf)
        pdf += b'xref\n0 6\n0000000000 65535 f \n'
        pdf += b''.join(f'{o:010d} 00000 n \n'.encode() for o in offsets)
        pdf += f'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF'.encode()
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'demo.pdf'
            path.write_bytes(pdf)
            result = ds.check(path,'Supply voltage')
            self.assertEqual(result['sha256'],hashlib.sha256(pdf).hexdigest())
            self.assertEqual(result['records'][0]['values']['max'],5.5)
            self.assertEqual(result['records'][0]['grade'],'B')
            self.assertEqual(result['records'][0]['kind'],'recommended')
            with self.assertRaises(ValueError):
                ds.extract(path,pages=[2])
