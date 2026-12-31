"""Offline L-02–L-04 fixtures. No supplier data or hardware measurements."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from reda.core.digest import sha
from reda.core.jsonio import store, load_json
from reda.hardware_ir.service import execute
from reda.pipeline import stages


class Synthesis(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ,REDA_CONFIG_HOME=str(root/'home'),REDA_PROJECTS=str(root)))
        self.p = root/'demo'
        stages.init(self.p)
        (self.p/'checks').mkdir(exist_ok=True)
        self.weak = self.register('supplyA',5)
        self.good = self.register('supplyB',100)
        self.load = self.register('sensor',20,False)
        self.slots = dict(P=[self.weak,self.good],S=[self.load])

    def call(self,op,**args):
        return execute(self.p,op,args)

    def register(self,name,ma,output=True,license='owned'):
        net = 'OUT' if output else 'VIN'
        file = 'engineering/'+name+'/board.enet.json'
        (self.p/file).parent.mkdir(parents=True)
        part = dict(props={'Designator':'J1','Manufacturer Part':name,'FootprintName':'HDR2'},
                    pinInfoMap={'1':dict(net=net,name='V'),'2':dict(net='GND',name='GND')})
        store(self.p/file,dict(components={'1':part}))
        ir = self.call('inspect_hardware',source=file)
        ports = {key:dict(direction='out' if output else 'in',type=t,ma=ma,voltage=v)
                 for key,t,v in [(net,'power',[3.3,3.3]),('GND','ground',[0,0])]}
        report = dict(status='PASS',snapshot=ir['snapshot'],refs=['J1'],ports=ports,
                      test='synthetic interface',result='offline fixture only')
        evidence = 'checks/'+name+'.json'
        store(self.p/evidence,report)
        rec = dict(status='PASS',snapshot=ir['snapshot'],evidence=evidence,sha256=sha((self.p/evidence).read_bytes()))
        return self.call('save_module',source=file,snapshot=ir['snapshot'],name=name,refs=['J1'],
                         ports=ports,license=license,records=[rec])['id']

    def test_match(self):
        options = self.call('match_modules',slots=dict(P='supply',S='sensor'))
        self.assertEqual(len(options['attempts']),2)
        self.assertEqual(options['attempts'][0]['status'],'PASS')
        self.assertEqual(options['attempts'][1]['status'],'FAIL')
        self.assertEqual(len(options['attempts'][0]['connections']),2)
        self.assertEqual(self.call('match_modules',slots=dict(P='empty',S='sensor'))['status'],'BLOCKED')

    def test_local_repair_before_unrelated_swap(self):
        second = self.register('sensorB',20,False)
        slots = dict(P=[self.weak,self.good],S=[self.load,second])
        plan = self.call('synthesis_plan',slots=slots,budget=2)
        self.assertEqual(plan['status'],'PASS')
        self.assertEqual(plan['attempts'][1]['repair']['changed'],['P'])
        self.assertEqual(plan['candidate']['choice']['instances']['S'],self.load)

    def test_read_only_stage(self):
        from reda.model import stage_tools
        result = stage_tools.execute(self.p,'P1','module_preview',{'query':'supply,sensor'})
        self.assertEqual(result['status'],'PASS')
        self.assertFalse(result['authorized'])
        self.assertNotIn('synthesis_publish',stage_tools.catalog('P1',self.p)['tools'])
        self.assertFalse(list((self.p/'candidates').glob('design-*')))

    def test_stale_and_license(self):
        denied = self.register('sensor2',1,False,'unknown')
        def run(key):
            return self.call('match_modules',slots=dict(P=[self.good],S=[key]))['status']
        self.assertEqual(run(denied),'BLOCKED')
        store(self.p/'checks/sensor.json',{})
        self.assertEqual(run(self.load),'UNVERIFIED')
        (self.p/'engineering/supplyB/board.enet.json').write_text('{}')
        self.assertEqual(run(self.load),'BLOCKED')

    def offers(self):
        (self.p/'parts').mkdir(exist_ok=True)
        table = {name:dict(package='HDR2',source='fixture',date='2026-01-01',fen=25,stock=1,
                           pins={'1':'V','2':'GND'}) for name in ('supplyA','supplyB','sensor')}
        store(self.p/'parts/catalog.json',table)
        return table

    def test_offers(self):
        m = self.call('get_module',key=self.load)
        def check():
            return self.call('inspect_parts',source=m['source'],snapshot=m['snapshot'])
        self.assertEqual(check()['status'],'UNVERIFIED')
        table = self.offers()
        self.assertEqual(check()['total_fen'],25)
        table['sensor'].update(alternatives=['supplyA','supplyB'],stock=0)
        table['supplyA']['package']='OTHER'
        table['supplyB']['pins']={'1':'GND','2':'V'}
        store(self.p/'parts/catalog.json',table)
        audit = check()
        self.assertEqual(audit['status'],'FAIL')
        self.assertEqual([c['status'] for c in audit['lines']['J1']['alternatives']],['FAIL','FAIL'])

    def test_cumulative_offer(self):
        from reda.hardware_ir import parts
        table = self.offers()
        p = self.call('get_module',key=self.load)['components']['J1']
        audit = parts.audit({'J1':p,'J2':p},{},table)
        self.assertEqual(audit['total_fen'],50)
        self.assertEqual(audit['status'],'FAIL')

    def test_iteration_publish_and_replay(self):
        self.offers()
        args = dict(slots=self.slots,max_fen=50)
        plan = self.call('synthesis_plan',**args)
        self.assertEqual([a['status'] for a in plan['attempts']],['FAIL','PASS'])
        best = plan['candidate']
        self.assertEqual(best['verification']['pins'],4)
        self.assertEqual(best['choice']['instances']['P'],self.good)
        self.assertEqual(best['refs'],{'P.J1':'J1','S.J1':'J2'})
        def publish():
            return self.call('synthesis_publish',plan_id=plan['plan_id'],**args)
        receipt = publish()
        self.assertEqual(publish(),receipt)
        board = self.call('inspect_hardware',source=receipt['source'])
        self.assertEqual(board['snapshot'],receipt['snapshot'])
        self.assertEqual(board['nets'],{'P.OUT':['J1.1','J2.1'],'P.GND':['J1.2','J2.2']})
        self.assertEqual(receipt['baseline']['status'],'UNVERIFIED')
        store(self.p/receipt['source'],{})
        with self.assertRaisesRegex(ValueError,'变化'):
            publish()

    def test_budget_and_stale(self):
        def plan(**args):
            return self.call('synthesis_plan',slots=self.slots,**args)
        self.assertIsNone(plan(budget=1)['candidate'])
        self.assertIsNone(plan(max_fen=50)['candidate'])
        before = plan()
        self.offers()
        self.assertIsNone(plan(max_fen=49)['candidate'])
        with self.assertRaisesRegex(ValueError,'变化'):
            self.call('synthesis_publish',plan_id=before['plan_id'],slots=self.slots)
        self.assertFalse(list((self.p/'candidates').glob('design-*')))

    def test_bad_generated_wire(self):
        from reda.hardware_ir import netlist
        original = netlist.generate
        def broken(*args):
            doc,profile,refs = original(*args)
            doc['components']['J2']['pinInfoMap']['1']['net']='P.GND'
            return doc,profile,refs
        with patch.object(netlist,'generate',broken):
            result = self.call('synthesis_plan',slots=self.slots)
        self.assertIsNone(result['candidate'])
        self.assertIn('引脚网络',result['attempts'][-1]['failures'][0])

    def test_manual_polarity_and_combined_supply(self):
        # Anode/supply pin 8 sorts after ground pin 1 in the persisted module JSON.
        file = 'engineering/monitor/check.enet.json'
        (self.p/file).parent.mkdir()
        store(self.p/file,dict(components={'u':dict(props={'Designator':'U1','Manufacturer Part':'TESTIC'},
              pinInfoMap={'8':dict(net='VIN'),'1':dict(net='GND')})}))
        profile = dict(rails_v={'VIN':[3.3,3.3]},source='fixture',datasheets={'TESTIC':
                       dict(supply_v=[3,3.6],positive='8',negative='1',source='fixture limits')})
        store(self.p/'engineering/monitor/check.topology.json',profile)
        ir = self.call('inspect_hardware',source=file)
        ports = self.call('get_module',key=self.load)['ports']
        ports['VIN']['voltage']=[3,5]
        report = dict(status='PASS',snapshot=ir['snapshot'],refs=['U1'],ports=ports,
                      test='interface',result='synthetic')
        evidence = 'checks/monitor.json'
        store(self.p/evidence,report)
        rec = dict(status='PASS',snapshot=ir['snapshot'],evidence=evidence,sha256=sha((self.p/evidence).read_bytes()))
        key = self.call('save_module',source=file,snapshot=ir['snapshot'],name='monitor',refs=['U1'],
                        ports=ports,license='owned',records=[rec])['id']
        plan = self.call('synthesis_plan',slots=dict(P=[self.good],S=[key]))
        self.assertEqual(plan['status'],'PASS',plan['attempts'])
        self.assertEqual(plan['candidate']['verification']['constraints'][0]['actual_v'],[3.3,3.3])

    def test_breath_connector_to_monitor(self):
        # Real connectivity sample. The interface limits below are synthetic.
        original = Path(__file__).resolve().parents[2]/'projects/BREATH-555-R3/checks/offline/pins.enet.json'
        file = 'engineering/breath/pins.enet.json'
        (self.p/file).parent.mkdir()
        (self.p/file).write_bytes(original.read_bytes())
        ir = self.call('inspect_hardware',source=file)
        ports = {n:dict(direction='out',type=t,voltage=v,ma=80) for n,t,v in
                 [('BAT','power',[3.3,3.3]),('GND','ground',[0,0])]}
        refs = ['C3','J2']
        evidence = 'checks/breath-test.json'
        store(self.p/evidence,dict(status='PASS',snapshot=ir['snapshot'],refs=refs,ports=ports,
                                   test='fixture pin continuity',result='synthetic limits only'))
        rec = dict(status='PASS',snapshot=ir['snapshot'],evidence=evidence,sha256=sha((self.p/evidence).read_bytes()))
        key = self.call('save_module',source=file,snapshot=ir['snapshot'],name='breath input',refs=refs,
                        ports=ports,license='owned',records=[rec])['id']
        slots = dict(B=[key],M=[self.load])
        plan = self.call('synthesis_plan',slots=slots)
        self.assertEqual(plan['status'],'PASS',plan['attempts'])
        receipt = self.call('synthesis_publish',plan_id=plan['plan_id'],slots=slots)
        board = self.call('inspect_hardware',source=receipt['source'])
        self.assertEqual(board['nets']['B.BAT'],['C1.1','J1.1','J2.1'])
        self.assertEqual(board['nets']['B.GND'],['C1.2','J1.2','J2.2'])
        self.assertEqual((self.p/file).read_bytes(),original.read_bytes())
