"""Q-08/11/12. Isolated LCEDA fixtures and saved-report tests; never launch EDA."""
from importlib.util import find_spec
import unittest

from tests.eda import test_hardware_ir
from tests.pcb import test_pcb
from reda.core.digest import fingerprint,sha
from reda.core.jsonio import store
from reda.hardware_ir import read


class Parameters(unittest.TestCase):
    setUp,call = test_hardware_ir.Hardware.setUp,test_hardware_ir.Hardware.call

    def register(self,license='owned',formula='bottom*ratio'):
        ports = {'VCC':dict(direction='in',type='power',ma=1,voltage=[3,5])}
        spec = dict(bounds=dict(bottom=[1,10],ratio=[1,4]),
                    values=dict(R1=dict(formula=formula,unit='k'),R2=dict(formula='bottom',unit='k')))
        report = dict(snapshot=self.ir['snapshot'],refs=sorted(self.parts),ports=ports,parameters=spec,
                      status='PASS',test='synthetic parameter fixture',result='fixture only')
        (self.project/'checks').mkdir(exist_ok=True)
        self.record=self.project/'checks/divider.json'
        store(self.record,report)
        proof=dict(status='PASS',snapshot=self.ir['snapshot'],evidence='checks/divider.json',
                   sha256=sha(self.record.read_bytes()))
        return self.call('save_module',**self.base,refs=list(self.parts),name='divider',
                         ports=ports,license=license,rules=dict(parameters=spec),records=[proof])['id']

    def test_two_copies_and_preserved_original(self):
        key=self.register()
        copies=[]
        for bottom,ratio in [(3,2),(4,3)]:
            values=dict(bottom=bottom,ratio=ratio)
            plan=self.call('module_plan',key=key,values=values)
            self.assertFalse(plan['authorized'])
            result=self.call('module_apply',key=key,values=values,plan_id=plan['plan_id'])
            copies.append(result['source'])
            self.assertEqual(result['verification'],'UNVERIFIED')
            after=read(self.project,result['source'])
            self.assertEqual(after['components']['R1']['value'],str(bottom*ratio)+'k')
            self.assertEqual(after['bom']['R2']['value'],str(bottom)+'k')
            self.assertEqual(after['nets'],self.ir['nets'])
            self.assertEqual(after['components']['R2']['footprint'],self.ir['components']['R2']['footprint'])
        self.assertNotEqual(*copies)
        self.assertEqual(read(self.project,self.source)['snapshot'],self.ir['snapshot'])

    def test_denied_reuse_and_changed_evidence(self):
        values=dict(bottom=3,ratio=2)
        with self.assertRaisesRegex(ValueError,'许可'):
            self.call('module_plan',key=self.register('unknown'),values=values)
        key=self.register()
        for bad in (dict(bottom=0,ratio=2),dict(bottom=True,ratio=2),dict(bottom=1),dict(bottom=5,ratio=8)):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                self.call('module_plan',key=key,values=bad)
        plan=self.call('module_plan',key=key,values=values)
        with self.assertRaisesRegex(ValueError,'预览'):
            self.call('module_apply',key=key,values=dict(bottom=4,ratio=2),plan_id=plan['plan_id'])
        store(self.record,{})
        with self.assertRaisesRegex(ValueError,'记录'):
            self.call('module_apply',key=key,values=values,plan_id=plan['plan_id'])
        self.assertFalse((self.project/'candidates').exists())

    def test_formula_rejected(self):
        for formula in ('bottom=1\nbottom','1/0','-1','open("file")'):
            with self.subTest(formula=formula),self.assertRaises(ValueError):
                self.call('module_plan',key=self.register(formula=formula),values=dict(bottom=2,ratio=2))


@unittest.skipUnless(find_spec('shapely'),'requires requirements-pcb.txt')
class Layout(unittest.TestCase):
    setUp,setup_board,call = (getattr(test_pcb.PCB,k) for k in ('setUp','setup_board','call'))

    def test_isolation_and_source(self):
        rule=dict(kind='isolation',area=[340,85,360,115],source='fixture IR-1')
        plan=self.call(options=dict(electrical=[rule]))
        self.assertFalse(plan['selected'])
        detail=plan['baseline']['electrical'][0]
        self.assertIn('R1',detail['hits'])
        self.assertIn('fixture IR-1',str(plan['baseline']['failures']))
        moved=self.call(options=dict(movable=['R1'],electrical=[rule]))
        self.assertTrue(moved['selected'])
        self.assertEqual(moved['result']['electrical'][0]['status'],'PASS')

    def test_loop_and_sense(self):
        loop=dict(kind='loop',refs=['J1','R1'],max_mil=250,source='fixture L1')
        sense=dict(kind='sense',net='SIG',max_mil=120,source='fixture S1')
        options=dict(electrical=[loop,sense])
        plan=self.call(options=options)
        self.assertFalse(plan['selected'])
        self.assertIn('fixture S1',str(plan['versions']))
        self.assertIn('fixture L1',str(plan['versions']))
        options['movable']=['R1']
        good=self.call(options=options)
        self.assertTrue(good['selected'])
        self.assertLessEqual(good['result']['electrical'][1]['length_mil'],120)
        saved=self.call('pcb_apply',plan_id=good['id'],options=options)
        self.assertEqual(saved['quality']['electrical'],good['result']['electrical'])

    def test_independent_engines_and_budget(self):
        options=dict(engines=['astar','channel'],iterations=1,budget=1000,
                     electrical=[dict(kind='isolation',area=[160,75,215,125],source='barrier')])
        plan=self.call(options=options)
        self.assertEqual(set(plan['engines']),{'astar','channel'})
        self.assertLessEqual(plan['spent'],1000)
        self.assertEqual(plan['engines']['channel']['budget'],500)
        self.assertTrue(plan['engines']['channel']['selected'],plan['versions'])
        self.assertTrue(plan['engines']['astar']['selected'],plan['versions'])
        self.assertNotEqual(plan['engines']['astar']['candidate'],plan['engines']['channel']['candidate'])
        self.assertEqual(plan['native_drc'],'UNVERIFIED')
        low=self.call(options=dict(options,budget=2))
        self.assertFalse(low['selected'])
        self.assertFalse(any(row['eligible'] for row in low['versions']))
        self.assertIn('预算',str(low['versions']))
        self.assertFalse((self.project/'candidates').exists())

    def test_channel_readback_and_native_report_binding(self):
        self.setup_board([('J1',40,100,'SIG'),('R1',350,170,'SIG')])
        peers=[]
        for engine in ('astar','channel'):
            options=dict(engines=[engine])
            plan=self.call(options=options)
            self.assertEqual(plan['selected_engine'],engine)
            receipt=self.call('pcb_apply',options=options,plan_id=plan['id'])
            self.assertEqual(receipt['quality']['open'],[])
            peers.append({k:receipt[k] for k in self.base})
        def report(peer,count):
            ir=read(self.project,peer['source'])
            raw=dict(state='failed' if count else 'passed',totalCount=count,failedItems=0,
                     violations=[dict(errorType='test')]*count,document=ir['pcb_id'],
                     snapshot=ir['snapshot'],pcb_sha256=ir['files'][ir['pcb']])
            path='pcb-reports/'+fingerprint(raw)+'.json'
            (self.project/'pcb-reports').mkdir(exist_ok=True)
            store(self.project/path,raw)
            return path
        self.base=peers[0]
        reports=dict(before=report(peers[0],1),after=report(peers[1],0))
        result=self.call('pcb_compare',other=peers[1],drc_reports=reports)
        self.assertEqual(result['preferred'],peers[1]['source'])
        self.assertEqual(result['status'],'UNVERIFIED')
        with self.assertRaisesRegex(ValueError,'版本'):
            self.call('pcb_compare',other=peers[1],drc_reports=dict(reports,before=reports['after']))

    def test_bad_rules(self):
        invalid=[dict(kind='loop',refs=['R1','bad'],max_mil=300,source='fixture'),
                 dict(kind='sense',net='SIG',max_mil=True,source='fixture'),
                 dict(kind='isolation',area=[0,0,40,40])]
        for options in [dict(electrical=[row]) for row in invalid]+[dict(engines=e) for e in
                        ([],['astar','astar'],['unknown'])]:
            with self.subTest(options=options),self.assertRaises(ValueError):
                self.call(options=options)
