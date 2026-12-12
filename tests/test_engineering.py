import json
import tempfile
import unittest
from pathlib import Path
from reda.model.stage_tools import execute
from reda.pipeline import stages


class EngineeringTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        stages.init(self.root)
        (self.root/'checks').mkdir()

    def cases(self, stage, name, good, bad):
        tool = 'verify_' + name
        with self.assertRaises(ValueError): execute(self.root,'P0',tool,{})
        self.assertEqual(execute(self.root,stage,tool,{})['status'],'unverified')
        for data,expected in [(good,'pass'),(bad,'fail'),({},'unverified')]:
            (self.root/'checks'/f'{name}.json').write_text(json.dumps(data))
            result = execute(self.root,stage,tool,{})
            self.assertEqual(result['status'],expected,result)
        self.assertEqual(stages.read_stage(self.root,stage)['status'],'pending')

    def test_voltage(self):
        data = dict(supply_v=[3,4.2],parts=[dict(ref='U1',operating_v=[2,5])])
        self.cases('P2','voltage',data,dict(data,supply_v=[1,4.2]))

    def test_power(self):
        rail = dict(name='VCC',volts=3.3,capacity_ma=100,loads_ma=[60,20])
        self.cases('P3','power',dict(rails=[rail]),dict(rails=[dict(rail,loads_ma=[81])]))

    def test_footprint(self):
        item = dict(ref='R1',expected='0805',actual='0805',pins=['1','2'],pads=['1','2'])
        self.cases('P5','footprint',dict(parts=[item]),dict(parts=[dict(item,pads=['1','3'])]))

    def test_placement(self):
        pair = dict(ref='C1',pin_mm=[0,0],capacitor_mm=[3,4],limit_mm=5)
        self.cases('P6','placement',dict(pairs=[pair]),dict(pairs=[dict(pair,limit_mm=4)]))

    def test_fabrication(self):
        files = dict(gerber='breath555-gerber.zip',bom='breath555-bom.tsv',pnp='breath555-pnp.xlsx')
        for file in files.values():
            (self.root/file).write_bytes((stages.CARDS.parent/'docs/fab'/file).read_bytes())
        (self.root/'empty.tsv').touch()
        self.cases('P10','fabrication',files,dict(files,bom='empty.tsv'))
