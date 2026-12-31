"""I-01–I-05. Isolated board tests, including the real R3 as read-only input."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from reda.hardware_ir import read, service
from reda.ops import workspace
from reda.pipeline import stages
from reda.checks import schematic
from tests.pcb.test_pcb import fixture

ROOT=Path(__file__).resolve().parents[2]
R3=ROOT/'projects/BREATH-555-R3/BREATH-555-R3/BREATH-555-R3.eprj3'


class Design(unittest.TestCase):
    def test_joint_stress_revision(self):
        ir=self.sample()
        spec=json.loads((ROOT/'examples/inverter48/demo.json').read_text(encoding='utf8'))
        spec.update(source=self.source,snapshot=ir['snapshot'],cycles=4)
        config=self.project/'inverter.json'
        config.write_text(json.dumps(spec),encoding='utf8')
        study=dict(file=config.name)
        result=self.call(ir,'engineering_check',inverter=study)
        checks=result['checks']
        self.assertEqual(list(result['inputs']),[config.name])
        from reda.model.receipts import summarize
        summary=summarize('hardware_engineering_check',result)
        self.assertEqual(summary['layers']['bench'],'UNVERIFIED')
        self.assertEqual(summary['revision'],checks['stress']['revision'])
        self.assertEqual(len(checks['stress']['points']),6)
        self.assertEqual(checks['stress']['revision'],checks['bench']['revision'])
        self.assertEqual(checks['bench']['status'],'UNVERIFIED')
        config.write_text(json.dumps(dict(spec,snapshot='old')),encoding='utf8')
        with self.assertRaisesRegex(ValueError,'快照'):
            self.call(ir,'engineering_check',inverter=study)

    def test_joint(self):
        ir=self.real()
        report=self.call(ir,'engineering_check')
        self.assertEqual(report['status'],'UNVERIFIED')
        self.assertEqual(report['checks']['pins']['pins'],104)
        self.assertEqual(report['checks']['drc']['status'],'UNVERIFIED')
        self.assertFalse(report['authorized'])
        opts=dict(simulation=dict(r_ohm=1000,c_f=1e-6,voltage=5,time_s=.001,min_v=4))
        failed=self.call(ir,'engineering_check',**opts)
        self.assertEqual(failed['checks']['simulation']['status'],'FAIL')
        self.assertEqual(failed['status'],'FAIL')
        system = dict(required=['驱动','负载'],modules={'驱动':['U3'],'负载':['D3']},
                      links={'DRIVE':dict(kind='signal',driver='U3.7',loads={'D3.1':[0,3.3]},
                                          voltage=[0,5],basis='合成越限测试，非器件实测')})
        conflict=self.call(ir,'engineering_check',system=system)
        self.assertEqual(conflict['status'],'FAIL')
        self.assertEqual(conflict['checks']['system']['links']['DRIVE']['driver']['actual_net'],'DRIVE')
        self.assertIn('D3.1',conflict['checks']['system']['failures'][0])
        page=(self.project/self.source).parent/ir['pages'][0]['file']
        page.write_bytes(page.read_bytes()+b'\n')
        with self.assertRaises(ValueError):self.call(ir,'engineering_check')

    @unittest.skipUnless(os.environ.get('REDA_CANVAS_SMOKE')=='1','requires LCEDA')
    def test_native_joint(self):
        ir=self.real()
        change=self.call(ir,'apply',steps=[dict(op='replace_component',ref='R3',donor='R7')])
        changed=read(self.project,change['source'])
        self.assertNotEqual(ir['evidence']['pcb'],changed['evidence']['pcb'])
        self.assertEqual(changed['components']['R3']['mpn'],ir['components']['R7']['mpn'])
        self.assertEqual(changed['nets'],ir['nets'])
        params=dict(groups=[['U3','R1'],['U1','U2']])
        plan=self.call(changed,'schematic_plan',**params)
        saved=self.call(changed,'schematic_apply',plan_id=plan['id'],**params)
        after=read(self.project,saved['source'])
        result=self.call(after,'engineering_native')
        checks=result['checks']
        print('native joint',[(k,v['status']) for k,v in checks.items()])
        print('erc',str(checks['erc'])[:420],'netlist',str(checks['netlist'])[:350])
        self.assertEqual(checks['drc']['status'],'PASS',str(checks['drc'])[:1300])
        self.assertEqual(checks['netlist']['status'],'PASS')
        self.assertIn(checks['erc']['status'],('PASS','UNVERIFIED'))
        restored=service.execute(self.project,'restore',dict(recovery=saved['recovery']))
        self.assertEqual(restored['snapshot'],changed['snapshot'])
        restored=service.execute(self.project,'restore',dict(recovery=change['recovery']))
        self.assertEqual(restored['snapshot'],ir['snapshot'])
        self.assertEqual(read(self.project,self.source)['snapshot'],ir['snapshot'])

    def test_reroute(self):
        line=dict(startX=40,startY=100,endX=350,endY=100,netName='SIG',layerId=1,width=6)
        opts=dict(reroute=['SIG'],keepouts=[[160,75,220,130]],iterations=1)
        ir=self.sample([('LINE',line)])
        plan=self.call(ir,options=opts)
        self.assertTrue(plan['selected'])
        saved=self.call(ir,'pcb_apply',plan_id=plan['id'],options=opts)
        self.assertNotIn('extra0',read(self.project,saved['source'])['geometry'][ir['pcb']])
        self.assertEqual(read(self.project,self.source)['snapshot'],ir['snapshot'])
        locked=self.sample([('LINE',dict(line,locked=True))])
        with self.assertRaisesRegex(ValueError,'锁定'):self.call(locked,options=opts)

    def test_pair_detour(self):
        self.parts=[('J1',40,80,'USB_DP'),('J2',350,80,'USB_DP'),
                    ('J3',40,100,'USB_DM'),('J4',350,100,'USB_DM')]
        opts=dict(pairs=[['USB_DP','USB_DM']],gap=14,pair_detour=True,keepouts=[[175,70,210,115]])
        ir=self.sample()
        p=self.call(ir,options=opts)
        self.assertTrue(p['selected'],p['versions'])
        self.assertGreater(len(p['steps'][0]['points']),2)
        self.assertEqual(p['result']['groups'][0]['skew_mil'],0)
        self.call(ir,'pcb_apply',plan_id=p['id'],options=opts)

    def test_zone_and_escape(self):
        opts=dict(zones={'R1':[240,30,340,80]},movable=['R1'],fanout={'J1':[30,0]})
        ir=self.sample()
        p=self.call(ir,options=opts)
        self.assertLessEqual(p['steps'][0]['y'],75)
        self.assertEqual(p['steps'][1]['points'],[[40,100],[70,100]])
        self.call(ir,'pcb_apply',plan_id=p['id'],options=opts)

    def test_regenerate(self):
        ir=self.real()
        params=dict(groups=[['U3','R1'],['U1','U2']])
        plan=self.call(ir,'schematic_plan',**params)
        self.assertEqual(plan['status'],'PASS',plan.get('issues'))
        with self.assertRaises(ValueError):
            self.call(ir,'schematic_apply',plan_id=plan['id'],groups=[])
        candidate=self.call(ir,'schematic_apply',plan_id=plan['id'],**params)
        after=read(self.project,candidate['source'])
        self.assertEqual(after['nets'],ir['nets'])
        self.assertNotEqual(after['snapshot'],ir['snapshot'])
        self.assertEqual(after['baseline']['failures'],[])
        from reda.hardware_ir.sheets import check
        folder=(self.project/after['source']).parent
        self.assertEqual(check(folder,after)['status'],'PASS')
        page=folder/after['pages'][0]['file']
        raw=page.read_text(encoding='utf8')
        page.write_text(raw.replace('"key":"NET","value":"GND"','"key":"NET","value":"BAT"'),encoding='utf8')
        self.assertEqual(check(folder,read(self.project,candidate['source']))['status'],'FAIL')
        self.assertEqual(read(self.project,self.source)['snapshot'],ir['snapshot'])

    def test_board_rules(self):
        ir=self.real()
        report=self.call(ir)
        self.assertEqual(report['baseline']['failures'],[])
        self.assertEqual(report['geometry']['rules']['trace_gap'],4.0157)
        self.assertTrue(all(p['area_mil2']>0 for p in report['geometry']['pours']))
        self.assertEqual(len(self.call(ir,options={'clearance':6})['baseline']['failures']),5)
        self.assertFalse(report['selected'])

    def test_curved_outline_and_mirror(self):
        from reda.pcb.geometry import polygon,pad_shape
        shape=polygon([0,0,'L',100,0,'ARC',180,100,100,'L',0,100,0,0])
        self.assertGreater(shape.area,13000)
        pad=dict(centerX=7,centerY=2,defaultPad=dict(padType='POLYGON',path=[0,0,4,0,4,4,0,4,0,0]))
        self.assertAlmostEqual(pad_shape(pad,dict(x=40,y=20,angle=0,layerId=2)).centroid.x,31)

    def test_keepout(self):
        ir=self.sample([('PROHIBITEDREGION',dict(path=[150,70,210,70,210,135,150,135,150,70]))])
        plan=self.call(ir)
        self.assertTrue(plan['selected'])
        self.assertGreater(plan['result']['length_mil'],310)

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home=Path(tmp.name).resolve()
        self.enterContext(patch.dict(os.environ,REDA_CONFIG_HOME=str(home/'cfg'),REDA_PROJECTS=str(home)))
        self.project=home/'demo'
        stages.init(self.project)
        self.parts=[('J1',40,100,'SIG'),('R1',350,100,'SIG')]

    def sample(self,extra=()):
        self.source='engineering/test/test.eprj3'
        path=self.project/self.source
        self.pcb=path.parent/'pcb/main.epcb2'
        self.pcb.parent.mkdir(parents=True,exist_ok=True)
        path.write_text('{"format":"folder"}')
        self.pcb.write_text(fixture(self.parts,extra),encoding='utf8')
        return read(self.project,self.source)

    def real(self):
        workspace.adopt(self.project,R3)
        self.source='engineering/BREATH-555-R3/BREATH-555-R3.eprj3'
        return read(self.project,self.source)

    def call(self,ir,action='pcb_plan',**kw):
        return service.execute(self.project,action,dict(source=ir['source'],snapshot=ir['snapshot'],**kw))

    def test_units(self):
        ir=self.real()
        link=next(v for v in ir['links'] if v['ref']=='U3')
        self.assertEqual(link['status'],'matched')
        self.assertEqual(len(link['units']),2)
        self.assertEqual(ir['baseline']['failures'],[])
        self.assertEqual(ir['intent']['pins']['U3.8'],'BAT')
        self.assertEqual(ir['evidence']['pcb'],ir['files'][ir['pcb']])
        raw=(R3.parent/'sch/Schematic1/P5.esch2').read_bytes()
        self.assertEqual(schematic.audit(raw)['status'],'pass')
        self.assertEqual(schematic.audit(raw.replace(b'TLV9002IDR.2',b'TLV9002IDR.1'))['status'],'fail')
