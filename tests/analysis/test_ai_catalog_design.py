"""AI-05. A model can reuse verified library fields, never infer net names or a missing pin."""
import json
from pathlib import Path
import tempfile
import unittest

from reda.core.jsonio import load_json
from reda.model import stage_tools, library
from reda.model.pages import Pages
from reda.pipeline import stages
from reda.schematic.semantics import compile_design


def batch(mpn='SOCKET-3',**extra):
    item = dict(code='C100',mpn=mpn,package='TH',pins={'2':'S','3':'R','4':'L'},
                source='LCSC',device='dev',symbol='s',footprint='fp',library='lib',
                box={'minX':0},description='untrusted extra')
    return dict(unique=1,requested=1,devices={'C100':item},results=[
        dict(status='ok',query='C100',codes=['C100'])],conflicts=[],partial=False,timed_out=False,**extra)


class CatalogDesign(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()/'demo'
        stages.init(self.root)
        self.pages = Pages()
        self.key = self.pages.cache('find_devices',batch())['query_id']
        self.data = dict(query_ids=[self.key],sheets={'A':['J1 C100 2=GND 3=R 4=L'],
                                                      'B':['J2 C100 4=L 2=GND 3=R']})
        self.path = self.root/'design.json'

    def invoke(self,**kwargs):
        return stage_tools.execute(self.root,'P4','prepare_design',
                                   dict(data=json.dumps(self.data),**kwargs),pages=self.pages)

    def test_expanded_payload_is_self_contained_and_uses_real_pins(self):
        result = self.invoke()
        saved = load_json(self.path)
        self.assertNotIn('description',saved['offers']['C100'])
        self.assertNotIn('query_ids',saved)
        ir = compile_design(saved,self.root)
        self.assertEqual(ir['nets']['L'],['J1.4','J2.4'])
        self.assertEqual(ir['components']['J2']['group'],'B')
        self.assertEqual(len(result['pages']),2)
        self.assertFalse((self.root/'engineering-intent.json').exists())
        for rows in self.data['sheets'].values():
            rows[0] = rows[0].replace('4=L','4=-')
        with self.assertRaisesRegex(ValueError,'previous'):
            self.invoke()
        self.assertEqual(load_json(self.path),saved)
        self.invoke(previous=result['revision'])
        self.assertEqual(load_json(self.path)['modules']['A']['parts']['J1']['nets']['4'],'')

    def test_missing_or_conflicting_catalog_and_invalid_nets_never_write(self):
        for line in ('J1 C101 GND L R','J1 C100 GND L R','J1 C100 2=GND 3=R 4=L 4=L',
                     'J1 C100 2=GND 3=R 4=', 'J1 C100 2=GND R L','J2 C100 2=GND 3=R 4=L',
                     'J1 C100 2=GND 3=R 4=BROKEN'):
            self.data['sheets']['A'] = [line]
            with self.subTest(line=line), self.assertRaises(ValueError):
                self.invoke()
        self.data['sheets']['A'] = ['J1 C100 2=GND 3=R 4=L']
        other = self.pages.cache('find_devices',batch('OTHER'))['query_id']
        for ids in ([self.key,other],['unknown'],[self.key,self.key],[],[1]):
            self.data['query_ids'] = ids
            with self.assertRaises(ValueError):
                self.invoke()
        self.assertFalse(self.path.exists())

    def test_history_is_turn_scoped_and_checks_plugin(self):
        original,self.pages = self.pages,Pages()
        with self.assertRaises(ValueError):
            self.invoke()
        self.pages = original
        library.manage(self.root,'P4',dict(action='set',skills=[],disabled=['query_detail']))
        with self.assertRaises(ValueError):
            self.invoke()
        self.assertFalse(self.path.exists())
