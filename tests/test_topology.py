import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from reda.checks import topology
from reda.model import stage_tools
from reda.ops import evidence, workspace


def part(ref, nets, model='', names=()):
    pins = {str(i): dict(net=net, name=names[i-1] if names else '')
            for i, net in enumerate(nets, 1)}
    return dict(props={'Designator':ref, 'Manufacturer Part':model}, pinInfoMap=pins)


def example():
    return dict(components={
        'timer': part('U2', ['GND','T','OUT','BAT','','T','DIS','BAT'], 'TLC555Q'),
        'charge': part('R1', ['BAT','DIS']),
        'time': part('R2', ['DIS','T']),
        'cap': part('C1', ['T','GND']),
        'switch': part('R6', ['OUT','NODE']),
        'blue': part('D1', ['NODE','GND'], 'KT-0805B'),
        'amp': part('U3', ['B','B','T','GND','DIM','FB','DRV','BAT'], 'TLV9002'),
        'drive': part('R11', ['B','MID']),
        'dim': part('R12', ['MID','DIM']),
        'feedback': part('R16', ['DRV','FB']),
        'return': part('R3', ['FB','GND']),
        'red': part('D3', ['DRV','FB'], 'KT-0805R', ['A','K']),
    })


def kinds(document, query=''):
    graph = topology.from_netlist(document)
    return {b['kind'] for b in graph.describe(query)['branches']}


def pcb(ref, nets):
    def row(kind, key, body):
        return json.dumps(dict(type=kind,id=key)) + '||' + json.dumps(body) + '|'
    lines = [row('DOCHEAD','',dict(docType='PCB')),
             row('COMPONENT','c',dict(x=0,y=0,angle=0,layerId=1)),
             row('ATTR','a',dict(key='Designator',value=ref,parentId='c'))]
    for i,net in enumerate(nets, 1):
        key = json.dumps(['PAD_NET','c',str(i),'p'+str(i)])
        lines.append(row('PAD_NET',key,dict(padNet=net)))
    return '\n'.join(lines)


class Topology(unittest.TestCase):
    def test_driver_evidence(self):
        doc = example()
        self.assertEqual(kinds(doc,'d1'), {'series_led','switched_led'})
        self.assertEqual(kinds(doc,'D3'), {'led_feedback','ramp_led'})
        self.assertIn('follower', kinds(doc,'U3.1'))
        branch = topology.from_netlist(doc).describe('mid')['branches'][0]
        self.assertEqual(branch['kind'], 'ramp_led')
        self.assertCountEqual(branch['evidence']['MID'], ['R11.2','R12.1'])
        self.assertIn('U2.6', branch['evidence']['T'])
        self.assertIn('R3.2', branch['evidence']['GND'])
        pins = doc['components']['amp']['pinInfoMap']
        doc['components']['amp']['pinInfoMap'] = dict(reversed(pins.items()))
        self.assertEqual(topology.from_netlist(doc).describe('mid')['branches'][0], branch)

    def test_required_connections(self):
        for key, pin, value in [('timer','4','GND'),('timer','6','OPEN'),('timer','1',''),
                                ('timer','8',''),('amp','4',''),('amp','8','GND'),
                                ('amp','2','OPEN'),('feedback','1',''),('return','2',''),
                                ('cap','2',''),('charge','2',''),('drive','2','GND'),
                                ('dim','1','GND'),('time','2','')]:
            with self.subTest(key=key, pin=pin):
                doc = example()
                doc['components'][key]['pinInfoMap'][pin]['net'] = value
                self.assertNotIn('ramp_led', kinds(doc))
                if key == 'timer':
                    self.assertNotIn('switched_led', kinds(doc))

    def test_polarity_and_unknown_diode(self):
        doc = example()
        doc['components']['red'] = part('D3',['DRV','FB'],'KT-0805R',['K','A'])
        self.assertEqual(kinds(doc,'D3'), {'led_feedback'})
        doc['components']['blue'] = part('D1',['GND','NODE'],'KT-0805B')
        self.assertEqual(kinds(doc,'D1'), {'series_led'})
        doc['components']['blue'] = part('D1',['NODE','GND'],'1N4148',['A','K'])
        self.assertFalse(kinds(doc,'D1'))
        doc['components']['blue']['props']['FootprintName'] = 'LED0805'
        self.assertIn('switched_led', kinds(doc,'D1'))

    def test_rails_and_charger(self):
        doc = dict(components={'usb': part('C1',['USB','GND']), 'bat':part('C2',['BAT','GND']),
                               'data':part('C3',['USB_DP','GND']),
                               'charger':part('U1',['','PROG','GND','USB','BAT'],'TP4056'),
                               'prog':part('R4',['PROG','GND'])})
        self.assertEqual(kinds(doc), {'supply_cap','charge_program'})
        self.assertFalse(kinds(doc,'C3'))
        self.assertEqual(topology.from_netlist(doc).describe('u1.2 -> GND')['path'],
                         ['PROG','R4.1 ↔ R4.2','GND'])

    def test_no_routes_through_rails_or_empty_pins(self):
        graph = topology.from_netlist(dict(components={
            'a':part('R1',['X','GND']), 'b':part('R2',['Y','GND']),
            'c':part('R3',['X','BAT']), 'd':part('R4',['Y','BAT']),
            'e':part('R5',['  ','']), 'f':part('C1',['X','Y'])}))
        self.assertEqual(graph.describe('R1.1 -> X')['path'], ['X'])
        self.assertEqual(graph.describe('R5.1')['connections'][0]['peer_count'], 0)
        for query in ('X -> Y','R5.1 -> R5.2','R1.9 -> GND'):
            self.assertEqual(graph.describe(query)['status'], 'unverified')

    def test_physical_pads(self):
        pad = dict(ref='J1',pin='1',net='GND')
        board = dict(parts=[dict(ref='J1')], pads=[pad,pad])
        self.assertEqual(topology.board_topology(board,'J1')['logical_pins'], 1)
        board['pads'].append(dict(pad,net='BAT'))
        self.assertEqual(topology.board_topology(board,'J1')['status'], 'unverified')

    def test_removed_pad(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder)/'x.epcb2'
            content = pcb('R1',['A','OLD'])
            header = content.splitlines()[-1].split('||')[0]
            file.write_text(content+'\n'+header+'|||', encoding='utf8')
            self.assertEqual(evidence.parse(file)['nets'], ['A'])

    def test_board_scope_and_receipt(self):
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder)
            (project/'.pipeline').mkdir()
            (project/'.pipeline/P0.json').write_text('{}')
            (project/'a.epcb2').write_text(pcb('R1',['A','B']))
            (project/'b.epcb2').write_text(pcb('R1',['B','C']))
            snapshot = workspace.EngineeringSnapshot(project)
            for board in snapshot.query('A -> C')['boards']:
                self.assertEqual(board['topology']['status'], 'unverified')
            result = stage_tools.board_receipt(snapshot.query('A -> B','a.epcb2'))
            self.assertEqual(result['boards'][0]['topology'][0]['path'], ['A','R1.1 ↔ R1.2','B'])
            self.assertLessEqual(len(json.dumps(result,ensure_ascii=False)), 2100)

    def test_cli(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder)/'test.json'
            file.write_text(json.dumps(example()), encoding='utf8')
            for query, code in [('B -> DIM',0),('D3',0),('absent',2),('U2.5 -> GND',2)]:
                result = subprocess.run([sys.executable,'-B','-m','reda.engine','check','topology',
                                         '--netlist',str(file),'--query',query],capture_output=True)
                self.assertEqual(result.returncode,code,result.stderr)
                self.assertEqual(json.loads(result.stdout)['status'],'pass' if code==0 else 'unverified')

    def test_invalid_inputs(self):
        for entries in ({'a':part('R1',['A',None])}, {'a':part('R1',[])},
                        {'a':part('R1',['A']), 'b':part('R1',['B'])}):
            with self.assertRaises(ValueError):
                topology.from_netlist(dict(components=entries))
