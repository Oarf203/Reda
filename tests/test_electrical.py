import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from reda.checks import electrical, topology
from reda.model import stage_tools
from reda.ops import workspace


def netlist(*parts):
    components = {}
    for ref, model, value, nets in parts:
        props = {'Designator':ref, 'Manufacturer Part':model, 'Value':value}
        pins = {str(n):dict(net=net) for n, net in enumerate(nets,1)}
        components[ref] = dict(props=props, pinInfoMap=pins)
    return dict(components=components)


def branch(graph, kind):
    matches = [b for b in graph.branches if b['kind'] == kind]
    if len(matches) != 1:
        raise AssertionError(matches)
    return matches[0]


def timer(model='TLC555QDRG4'):
    return netlist(('U1',model,'',['GND','T','','BAT','CTRL','T','DIS','BAT']),
                   ('R1','','10kΩ',['BAT','DIS']), ('R2','','100K',['DIS','M']),
                   ('R3','','200k',['M','T']), ('C1','','',['T','GND']))


PROFILE = dict(source='fixture', rails_v={'BAT':[3,4.2]}, values={'C1':'10µF'})


class Electrical(unittest.TestCase):
    def test_units(self):
        for text, value in [('4k7',4700),('10 kΩ',10000),('1M',1e6),('1m',0.001),('2R2',2.2)]:
            self.assertAlmostEqual(electrical.passive(text,'resistor'),value)
        for text in ['10uF','10 µF','10μF','10000nF']:
            self.assertAlmostEqual(electrical.passive(text,'capacitor'),1e-5)
        for text in ['104','1 0uF','-1uF','0uF','10kΩ','CL21A106KLFNNNE','1e20']:
            self.assertIsNone(electrical.passive(text,'capacitor'))

    def test_timing_and_loading(self):
        data = timer()
        self.assertIn('pending',branch(topology.from_netlist(data),'timer_rc'))
        row = branch(topology.from_netlist(data,PROFILE),'timer_rc')
        self.assertEqual(row['supplemented'],['C1'])
        self.assertAlmostEqual(row['nominal']['period_s'],6.1*math.log(2))
        data['components'].update(netlist(('J1','','',['M']))['components'])
        self.assertNotIn('nominal',branch(topology.from_netlist(data,PROFILE),'timer_rc'))

    def test_divider_with_tap_and_rails(self):
        data = netlist(('R1','','2k',['POWER','TAP']), ('R2','','1k',['TAP','GND']),
                       ('J1','','',['TAP']))
        graph = topology.from_netlist(data,dict(source='example',rails_v={'POWER':[3,6]}))
        result = branch(graph,'divider')['nominal']
        self.assertEqual(result['output_v'],[1,2])
        self.assertAlmostEqual(result['max_power_w'],0.012)
        self.assertEqual(result['current_a'],[0.001,0.002])
        self.assertNotIn('divider',[b['kind'] for b in topology.from_netlist(data).branches])

    def test_rc_and_bias(self):
        data = netlist(('R1','','1k',['IN','A']), ('C1','','1uF',['A','GND']),
                       ('R2','','2k',['B','GND']), ('C2','','10nF',['B','INPUT']),
                       ('J1','','',['SDA','KEY']), ('R3','','4k7',['SDA','VDD']),
                       ('R4','','1K',['GND','KEY']))
        graph = topology.from_netlist(data)
        self.assertAlmostEqual(branch(graph,'rc_lowpass')['nominal']['cutoff_hz'],1000/math.tau)
        self.assertAlmostEqual(branch(graph,'rc_highpass')['nominal']['tau_s'],2e-5)
        self.assertEqual(branch(graph,'pull_down')['refs'],['R4'])
        self.assertEqual(branch(graph,'pull_up')['refs'],['R3'])

    def test_exact_grade_and_missing_supply(self):
        for model, expected in [('TLC555QDRG4','fail'),('TLC555IDR','pass'),('TLC555CD','pass'),
                                ('TLC555','unverified'),('TLC555CPWR','unverified')]:
            with self.subTest(model=model):
                graph = topology.from_netlist(timer(model), PROFILE)
                self.assertEqual(graph.describe('U1')['constraint_status'],expected)
        self.assertEqual(topology.from_netlist(timer()).checks[0]['status'],'unverified')
        data = timer()
        data['components']['U1']['pinInfoMap']['8']['net']='GND'
        self.assertEqual(topology.from_netlist(data).checks[0]['status'],'fail')

    def test_external_datasheet_differential_supply(self):
        spec = dict(source='fixture §1', positive='1',negative='2',supply_v=[2,5])
        config = dict(source='example',datasheets={'AB12':spec},rails_v={'P':[1,2],'N':[-3,-1]})
        data = netlist(('U4','AB12','',['P','N']))
        row = topology.from_netlist(data,config).checks[0]
        self.assertEqual(row['actual_v'],[2,5])
        self.assertEqual(row['status'],'pass')
        config['rails_v']['N']=[-4,-1]
        self.assertEqual(topology.from_netlist(data,config).checks[0]['status'],'fail')

    def test_bad_inputs(self):
        for changes in [dict(rails_v={'BAT':[4,3]}),dict(rails_v={'BAT':[False,5]}),
                        dict(values={'R1':'22k'}),dict(values={'C9':'10nF'}),dict(source=''),
                        dict(datasheets={'TLC555QDRG4':{}}),dict(rails_v={'OTHER':[1,2]})]:
            with self.assertRaises(ValueError):
                topology.from_netlist(timer(),dict(PROFILE,**changes))

    def test_board_profile_and_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'.pipeline').mkdir()
            (root/'.pipeline/P0.json').write_text('{}')
            rows = [('DOCHEAD','',dict(docType='PCB')),
                    ('COMPONENT','u',dict(x=0,y=0,angle=0,layerId=1,attrs={'Manufacturer Part':'TLV9002IDR'})),
                    ('ATTR','a',dict(parentId='u',key='Designator',value='U3'))]
            for pin,net in [('4','GND'),('8','BAT')]:
                rows.append(('PAD_NET',json.dumps(['PAD_NET','u',pin,pin]),dict(padNet=net)))
            (root/'b.epcb2').write_text('\n'.join(json.dumps(dict(type=t,id=k))+'||'+json.dumps(v)+'|'
                                                  for t,k,v in rows))
            snap = workspace.EngineeringSnapshot(root)
            self.assertEqual(snap.query('U3')['boards'][0]['topology']['constraint_status'],'unverified')
            file = root/'b.topology.json'
            file.write_text(json.dumps(dict(source='test',rails_v={'BAT':[3,6]})))
            with self.assertRaises(workspace.SnapshotChanged):
                snap.validate()
            snap = workspace.EngineeringSnapshot(root)
            receipt = stage_tools.board_receipt(snap.query('U3'))['boards'][0]
            self.assertEqual(receipt['constraint_status'],'fail')
            self.assertEqual(receipt['constraints'][0]['recommended_v'],[1.8,5.5])
            file.write_text(json.dumps(dict(source='test',rails_v={'BAT':[3,4]})))
            with self.assertRaises(workspace.SnapshotChanged):
                snap.validate()

    def test_strict_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            file, profile = Path(tmp)/'net.json', Path(tmp)/'spec.json'
            profile.write_text(json.dumps(PROFILE))
            for model, code in [('TLC555CD',0),('TLC555QDRG4',1),('TLC555',2)]:
                file.write_text(json.dumps(timer(model)))
                result = subprocess.run([sys.executable,'-B','-m','reda.engine','check','topology',
                                         '--netlist',str(file),'--profile',str(profile),'--strict'],
                                        env=dict(os.environ,REDA_CONFIG_HOME=tmp),capture_output=True)
                self.assertEqual(result.returncode,code,result.stderr)
                self.assertEqual(json.loads(result.stdout)['status'],['pass','fail','unverified'][code])
