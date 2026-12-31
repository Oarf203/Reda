import unittest
import json
from unittest.mock import patch
import tempfile
from pathlib import Path
from reda.ops import schematic_generation as gen
from reda.checks import schematic
from reda.pipeline import stages
from reda.model import stage_tools

class SchematicGeneration(unittest.TestCase):
    def setUp(self):
        self.parts = [['R1','R','TBD',200,150,'1 2'],['C1','C','TBD',200,50,'1 2']]
        self.wiring = 'R1 A B\nC1 A B'

    def test_unwired_or_ambiguous_is_rejected(self):
        for text in ['R1 A B','R1 A B\nC1 A','R1 A B\nC1 B X',
                     self.wiring+'\nC1 A B', 'R1 A B\nC1 A B|']:
            with self.subTest(text=text),self.assertRaises(ValueError):
                gen.parse(self.parts, text)

    def test_generates_actual_page_without_reading_intent(self):
        with tempfile.TemporaryDirectory() as folder:
            project=gen.draw(Path(folder),self.parts,self.wiring)
            page,=project.parent.rglob('*.esch2')
            result=schematic.check(page)
            self.assertEqual(result['status'],'pass')
            self.assertEqual(result['counts']['designators'],2)
            self.assertEqual(result['counts']['nets'],2)
            self.assertFalse((Path(folder)/'schematic.net').exists())

    def test_stage_owns_generation(self):
        self.assertIn('generate_schematic',stage_tools.catalog('P4',unfiltered=True)['tools'])
        self.assertNotIn('generate_schematic',stage_tools.catalog('P3',unfiltered=True)['tools'])

    def test_large_drc_does_not_hide_pin_disagreement(self):
        from reda.model.receipts import _compact
        info={'native_drc':[{'type':'fatalError','rule':'MISSFOOTPRINT'}]*100}
        issue={'pin':'U4.6','expected':'HVRET','actual':'SWA'}
        reply=_compact(gen.receipt(info,{'status':'fail','differences':[issue]}))
        self.assertEqual(reply['differences'],[issue])
        self.assertEqual(reply['drc_counts'],{'MISSFOOTPRINT':100})

    def test_generated_netlist_expires_on_source_edit(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder).resolve()
            stages.init(p,stages.IDS[:3])
            from hashlib import sha256
            (p/'power.md').write_bytes(b'test')
            (p/'reviews').mkdir()
            (p/'reviews/P3.json').write_text(json.dumps(dict(reviewer='test',approved=True,
                artifact_sha256=sha256(b'test').hexdigest())))
            self.assertEqual(stages.run(p,'P3')['status'],'passed')
            (p/'schematic-parts.json').write_text(json.dumps(self.parts))
            (p/'intent.json').write_text(json.dumps({'R1.1':'A','R1.2':'B','C1.1':'A','C1.2':'B'}))
            data={'components':{ref:{'props':{'Designator':ref},
                  'pinInfoMap':{'1':{'net':'A'},'2':{'net':'B'}}} for ref in ('R1','C1')}}
            fake={'enet':json.dumps(data),'drc':[]}
            with patch.object(gen.driver,'validate'),patch.object(gen,'export_native',return_value=fake):
                record=gen.generate(p,self.wiring)
                self.assertEqual(stages.run(p,'P4')['status'],'passed')
                with self.assertRaises(ValueError):
                    gen.generate(p,self.wiring)
            (p/record['page']).write_text('changed')
            self.assertNotEqual(stages.read_stage(p,'P4')['status'],'passed')
            self.assertNotEqual(stages.run(p,'P4')['status'],'passed')
            (p/'schematic-source.json').rename(p/'saved.json')
            self.assertNotEqual(stages.run(p,'P4')['status'],'passed')
