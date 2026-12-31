"""只读 KiCad 单板、单页合成用例。"""
import json
from pathlib import Path
import tempfile
import unittest

from reda.understanding.native import read


class KiCadTests(unittest.TestCase):
    def parse(self, raw, suffix='kicad_pcb'):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp).resolve()/('demo.'+suffix)
            path.write_text(raw, encoding='utf-8-sig')
            original = path.read_bytes()
            result = read(path)
            self.assertEqual(original, path.read_bytes())
            self.assertEqual(list(path.parent.iterdir()), [path])
            self.assertEqual(result, json.loads(json.dumps(result, allow_nan=False)))
            return result

    def test_pcb_both_sides_and_physical_layers(self):
        b = self.parse(r'''(kicad_pcb (version 20240101) (net 1 "N (1)") ; 假节点 (net 9 x)
        (footprint "Lab:M" (at 10 20 90) (layer "B.Cu")
          (property "Reference" "K2") (property "Value" "X \"two\"") (property "MPN" "SYN1")
          (pad "1" smd rect (at 1 2 180) (layers "B.Cu" "B.Paste") (net 1 "N (1)") (pinfunction "IN"))
          (pad "2" thru_hole circle (at 2 0) (layers "*.Cu" "*.Mask") (net "007")))
        (module Lib:M (at -2 -3) (layer F.Cu)
          (fp_text reference R2) (fp_text value "1k")
          (pad 1 smd oval (at 0 -1) (layers F.Cu) (net 1)))
        (segment (start 10 20) (end 11 20) (net 1) (layer In2.Cu) (width 0.2) (uuid a))
        (segment (start 11 20) (end 12 20) (net "007") (layer F.Cu))
        (arc (start 11 20)) (zone (net 1)))''')
        self.assertEqual(b['parts'][0], dict(ref='K2', value='X "two"', mpn='SYN1',
                        footprint='Lab:M', layer='bottom', x=10, y=-20, rotation=90))
        self.assertEqual(b['pins'], [
            dict(ref='K2', pin='1', x=12, y=-19, layer='bottom', net='N (1)', name='IN'),
            dict(ref='K2', pin='2', x=10, y=-18, layer='both', net='007'),
            dict(ref='R2', pin='1', x=-2, y=4, layer='top', net='N (1)')])
        self.assertEqual(b['tracks'][0], dict(page='PCB', a=[10, -20], b=[11, -20], net='N (1)',
                                             layer='inner2', group='a', width=0.2))
        self.assertEqual(b['tracks'][1]['net'], '007')
        self.assertEqual(b['segments'], [])
        self.assertEqual(b['status'], 'partial')

    def test_schematic_scopes_anchors_and_zero_length(self):
        d = self.parse('''(kicad_sch (uuid s1)
          (lib_symbols (symbol "Lab:sw" (property "Reference" "IGNORED")
             (symbol "sw_1_1" (pin passive line (at 2 1 0) (number "1")))))
          (symbol (lib_id "Lab:sw") (at 10 10 90) (unit 1)
            (property "Reference" "S4") (property "Value" "开关") (property "Footprint" "SW")
            (pin "1" (uuid a)) (pin "2" (uuid b)))
          (global_label "IN" (at 9 8 0)) (label "L" (at 0 0))
          (junction (at 1 0)) (wire (pts (xy 9 8) (xy 9 8) (xy 10 8)) (uuid W))
          (wire (pts (xy 0 0) (xy 1 0))) (sheet (property "Sheetfile" "missing.kicad_sch")))
        ''', 'kicad_sch')
        self.assertEqual(d['parts'], [dict(ref='S4', value='开关', footprint='SW', page='s1')])
        self.assertEqual(d['labels'][1], dict(text='IN', point=[9, 8], scope='global', page='s1'))
        self.assertEqual(d['junctions'][0]['point'], [1, 0])
        self.assertEqual(d['pins'], [dict(ref='S4', pin='1', point=[9, 8], net='IN', page='s1'),
                                     dict(ref='S4', pin='2', net='', page='s1')])
        self.assertEqual(d['segments'][0], dict(page='s1', net='IN', group='W', a=[9, 8], b=[9, 8]))
        self.assertEqual([s['net'] for s in d['segments']], ['IN', 'IN', 'L'])
        self.assertEqual(d['status'], 'partial')

    def test_missing_net_is_unknown(self):
        b = self.parse('''(kicad_pcb (footprint "C" (at 0 0) (layer F.Cu)
             (property "Reference" "C7") (pad "1" smd circle (at 0 0) (net 3))))''')
        self.assertEqual(b['pins'][0]['net'], '')
        self.assertNotIn('layer', b['pins'][0])
        self.assertTrue(b['issues'])

    def test_refuse_nested_ambiguous_or_malformed_designs(self):
        part = '(footprint F (at 0 1) (layer F.Cu) (property "Reference" "X2"))'
        for raw in ('(kicad_pcb '+part+') (kicad_pcb)', '(kicad_pcb '+part+' (kicad_sch))',
                    '(kicad_pcb '+part+part+')', '(kicad_pcb '+part,
                    '(kicad_pcb '+part+' (ignored "unclosed))',
                    '(kicad_pcb '+part+' (net 1 A) (net 1 B))',
                    '(kicad_pcb '+part.replace('0 1', 'NaN 1')+')',
                    '(kicad_pcb '+part+' (version 1) (version 2))',
                    '(kicad_pcb '+part+' (a '*70+')'*71,
                    '(kicad_pcb (net 1 G) '+part[:-1]+' (pad "1" smd oval (net 1 A))))'):
            with self.subTest(raw=raw):
                data = self.parse(raw)
                self.assertEqual(data['status'], 'unknown')
                self.assertTrue(data['issues'])
                self.assertFalse(data['parts'])

    def test_multi_instance_conflict(self):
        data = self.parse('''(kicad_sch (symbol (property "Reference" "K1")
            (instances (project "A" (path "/" (reference "K1")) (path "/b" (reference "K2"))))))
            ''', 'kicad_sch')
        self.assertFalse(data['parts'])
        self.assertEqual(data['status'], 'unknown')

    def test_conflicting_endpoint_labels(self):
        d = self.parse('''(kicad_sch (label "A" (at 1 0)) (label "B" (at 1 2))
             (wire (pts (xy 1 0) (xy 1 2))))''', 'kicad_sch')
        self.assertEqual(d['segments'][0]['net'], '')
        self.assertIn('网名冲突', ''.join(d['issues']))
