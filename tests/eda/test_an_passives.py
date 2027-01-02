"""AN-02. Correct identity and correct connectivity do not establish a part value."""
import json
from pathlib import Path
import tempfile
import unittest

from reda.model.catalog_design import expand_rows
from reda.pipeline import shared,stages
from reda.schematic import audit,device_check,tools
from reda.schematic.semantics import compile_design
from tests.analysis.test_an_divider import dual


def devices():
    def item(code,mpn,description,count=2):
        return dict(code=code,mpn=mpn,package='0805',description=description,source='fixture',
                    pins={str(i):str(i) for i in range(1,count+1)},device='d',symbol='s',
                    footprint='f',library='l',box={'minX':-20})
    return {d['code']:d for d in (
        item('C17604','0805W8F2001T5E','电阻类型:厚膜电阻;阻值:2kΩ;精度:±1%;功率:125mW;'),
        item('C17513','0805W8F1001T5E','阻值:1kΩ;精度:±1%;'),
        item('C17520','0805W8F2201T5E','阻值:2.2kΩ;精度:±1%;'),
        item('C49678','CC0805KRX7R9BB104','容值:100nF;精度:±10%;额定电压:50V;'),
        item('C124378','B-2100S04P-A110','插针结构:1x4P;',4))}


def circuit(bad=False):
    large = 'C17520' if bad else 'C17604'
    rows = [f'R1 {large} VDD A','R2 C17513 A GND','R3 C17513 VDD B',f'R4 {large} B GND',
            'C1 C49678 A GND','C2 C49678 B GND','J1 C124378 VDD GND A B']
    return dict(query_ids=['q'],sheets={'ADC':rows})


def requirements():
    return {f'R{i}':dict(value='2000Ω' if i in (1,4) else '1K',tolerance_pct=1) for i in range(1,5)} | {
        f'C{i}':dict(value='0.1 μF',tolerance_pct=10) for i in (1,2)}


class Passives(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))/'example'
        stages.init(self.root)
        self.devices = devices()
        self.history = {'q':dict(conflicts=[],devices=self.devices)}

    def compile(self,data):
        return compile_design(data,self.root)

    def full(self,bad=False,reported=2000):
        d = expand_rows(circuit(bad),self.history)
        d['parts'] = d.pop('modules')['ADC']['parts']
        del d['instances']
        for ref in ('R1','R4'):
            d['parts'][ref]['limits'] = {'ohm':[1980,2020]}
        d['offers']['C17520' if bad else 'C17604']['ratings'] = dict(ohm=reported)
        return d

    def test_five_candidates(self):
        for data in (self.full(),expand_rows(dict(circuit(),requirements=requirements()),self.history)):
            ir = self.compile(dict(data,requirements=requirements()))
            self.assertEqual(device_check.catalogue(ir,self.devices)['status'],'PASS')
        with self.assertRaisesRegex(ValueError,'R1、R4.*2.2k'):
            self.compile(expand_rows(dict(circuit(True),requirements=requirements()),self.history))
        with self.assertRaisesRegex(ValueError,'R1.*ohm'):
            self.compile(self.full(True,2200))
        with self.assertRaisesRegex(ValueError,'R1、R4.*2.2k') as failure:
            device_check.catalogue(self.compile(self.full(True)),self.devices)
        self.assertEqual(failure.exception.detail['refs'],['R1','R4'])

    def test_direct_fields_and_library_description_must_agree(self):
        from reda.components import passives
        sample = self.devices['C49678']
        for value in ('100nF','0.1 μF'):
            self.assertEqual(passives.ratings('C1',dict(sample,Value=value))['nF'],100)
        for field,value in [('Value','100µF'),('Tolerance','±5%')]:
            with self.assertRaisesRegex(ValueError,'C1.*冲突'):
                passives.ratings('C1',dict(sample,**{field:value}))
        self.assertFalse(passives.check(dict(components={'J1':{}}))['applicable'])

    def test_unconstrained_or_missing_attributes_never_prove_value(self):
        ir = self.compile(expand_rows(circuit(True),self.history))
        self.assertEqual(device_check.catalogue(ir,self.devices)['status'],'UNVERIFIED')
        for desc in ('','型号:0805W8F2001T5E;','阻值:2kΩ;阻值:1kΩ;精度:±1%;','阻值:2kΩ;精度:+/-?;'):
            self.devices['C17604']['description'] = desc
            ir = self.compile(dict(self.full(),requirements=requirements()))
            result = device_check.catalogue(ir,self.devices)
            self.assertEqual(result['status'],'UNVERIFIED')
            self.assertIn('R4',str(result['unknown']))
        self.devices['C17604']['description'] = '阻值:2K;精度:±5%;'
        with self.assertRaisesRegex(device_check.Mismatch,r'R1.*5%'):
            device_check.catalogue(ir,self.devices)

    def test_requirements_follow_the_physical_designators(self):
        for invalid in ({'R42':dict(value='2k',tolerance_pct=1)},{'R1':dict(value='100 nF',tolerance_pct=1)},
                        {'R1':dict(value='2kΩ',tolerance_pct=True)},{'C1':dict(value='100nF',tolerance_pct=10,foo=3)}):
            with self.assertRaises(ValueError):
                self.compile(dict(self.full(),requirements=invalid))

    def test_supply_applicability_requires_known_passives_and_connectors(self):
        from reda.hardware_ir import read
        from tests.analysis.test_electrical import netlist
        def inspect(*extra,footprint='HDR-TH_4P'):
            data = netlist(('J1','connector','',['VDD','GND','A']),('R1','','1k',['VDD','A']),
                           ('C1','','100nF',['A','GND']),*extra)
            data['components']['J1']['props']['FootprintName'] = footprint
            path = self.root/'actual.json'
            path.write_text(json.dumps(data),encoding='utf8')
            return read(self.root,path.name)
        board = inspect(('TP1','','',['A']))
        self.assertEqual(board['chip_supply'],'not_applicable')
        self.assertNotIn('芯片供电',str(board['baseline']))
        self.assertIn('采购表',str(board['baseline']))
        for bad in (inspect(('X1','unknown','',['VDD','A'])),inspect(footprint='QFN-16'),
                    inspect(('R3','unknown','',['VDD','GND','A']))):
            self.assertEqual(bad['chip_supply'],'unverified')
            self.assertIn('芯片供电',str(bad['baseline']))
        ic = inspect(('U1','unknown','',['VDD','GND']))
        self.assertEqual(ic['chip_supply'],'unverified')
        self.assertIn('U1 没有匹配的手册规则',str(ic['baseline']))

    def test_report_binds_both_input_forms_and_networks(self):
        shared.operate(self.root,'P1','publish_record',dict(key='REFS',value='@divider '+json.dumps(dual()),evidence='spec'))
        with self.assertRaisesRegex(ValueError,'R1'):
            self.compile(expand_rows(circuit(True),self.history))
        d = self.full()
        d['parts']['R1']['nets']['2'] = 'B'
        with self.assertRaisesRegex(ValueError,'R1'):
            self.compile(d)
        d = self.full()
        result = tools.execute(self.root,'prepare_design',dict(data=json.dumps(d)))
        self.assertEqual(result['divider_revision'],stages.read_stage(self.root,'P1')['divider_revision'])
        saved = json.loads((self.root/'design.json').read_text(encoding='utf8'))
        (self.root/'refs/refs.md').write_text('新报告',encoding='utf8')
        with self.assertRaisesRegex(ValueError,'分压'):
            self.compile(saved)

    def test_enet_value_and_tolerance_even_when_self_report_and_identity_match(self):
        ir = self.compile(dict(self.full(),requirements=requirements()))
        table = {}
        intent = {}
        for ref,part in ir['components'].items():
            offer = part['chosen']
            props = {'Designator':ref,'Supplier Part':offer['code'],'Manufacturer Part':offer['mpn'],
                     'Supplier Footprint':offer['package'],'Footprint':'f','Device':'d','Symbol':'s',
                     'FootprintName':'fp','Unique ID':ref}
            if ref in requirements():
                entry = requirements()[ref]
                props.update(Value=entry['value'],Tolerance='±'+str(entry['tolerance_pct'])+'%')
            table[ref] = dict(props=props,pinInfoMap={n:dict(net=x) for n,x in part['pins'].items()})
            intent.update({ref+'.'+n:x for n,x in part['pins'].items()})
        def check():
            return audit.verify_net(ir,dict(components=table),intent,[],self.devices)
        self.assertEqual(len(check()),7)
        for ref,key,value in [('R1','Value','2.2kΩ'),('R4','Tolerance','±5%'),('C2','Value','100µF')]:
            props = table[ref]['props']
            prior,props[key] = props[key],value
            with self.assertRaisesRegex(ValueError,ref):
                check()
            props[key] = prior
