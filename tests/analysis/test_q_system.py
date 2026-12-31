"""Q-06/07/10. Exercise real IR readers, version pins and non-authorizing comparisons."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from tests.agent import test_agent_runtime
from tests.analysis import test_datasheet
from reda.core.digest import sha
from reda.core.jsonio import store, load_json
from reda.hardware_ir import read
from reda.hardware_ir.service import execute
from reda.model import agent_tasks

FIXTURE = Path(__file__).resolve().parents[2]/'examples/buck-boost-ports'


class System(unittest.TestCase):
    run_calls,call = (getattr(test_agent_runtime.RuntimeTests,k) for k in ('run_calls','call'))

    def setUp(self):
        test_agent_runtime.RuntimeTests.setUp(self)
        self.source = 'board.enet.json'
        self.board = load_json(FIXTURE/self.source)
        self.system = load_json(FIXTURE/'system.json')
        self.reviews = load_json(FIXTURE/'reviews.json')
        store(self.project/self.source,self.board)
        self.base = dict(source=self.source,snapshot=read(self.project,self.source)['snapshot'],system=self.system)

    def check(self,**kw):
        return execute(self.project,'system_check',dict(self.base,**kw))

    def candidate(self):
        other = 'revision.enet.json'
        store(self.project/other,self.board)
        return dict(candidate=other,candidate_snapshot=read(self.project,other)['snapshot'],reviews=self.reviews)

    def test_trace_and_receipt(self):
        result = self.call('hardware_system_check',params=json.dumps(self.base))
        self.assertEqual(result['status'],'PASS',result)
        self.assertFalse(result['authorized'])
        _,full = agent_tasks.previous(self.project,'project',result['evidence_id'],{'hardware_system_check'})
        link = full['links']['SENSE']
        self.assertEqual(link['driver']['mpn'],'FIXTURE_MON')
        self.assertEqual(link['driver']['actual_net'],'SENSE')
        self.assertEqual(link['loads'][0]['pin'],'U2.2')
        self.assertEqual(full['declaration'],self.system)
        self.assertEqual(result['power_domains'],['AUX_3V3'])
        self.assertEqual(full['baseline']['status'],'UNVERIFIED')
        self.assertEqual(self.check(snapshot='wrong')['status'],'BLOCKED')

    def test_mismatch_and_unknown_are_distinct(self):
        link = self.system['links']['SENSE']
        link['loads']['U2.2'] = None
        unverified = self.check()
        self.assertEqual(unverified['status'],'UNVERIFIED')
        self.assertIn('U2.2',unverified['unknown'][0])
        link['loads']['U2.2'] = [0,3.3]
        link['voltage'] = [-0.1,3.3]
        failed = self.check()
        self.assertEqual(failed['status'],'FAIL')
        self.assertNotEqual(unverified['revision'],failed['revision'])
        self.assertIn('U2.2',failed['failures'][0])
        link['voltage'] = [0,3.3]
        del link['basis']
        self.assertEqual(self.check()['status'],'UNVERIFIED')
        self.system['required'].append('保护')
        self.assertIn('缺少必需模块 保护',self.check()['failures'])

    def test_missing_part_and_wrong_net(self):
        del self.board['components']['U1']
        self.board['components']['U2']['pinInfoMap']['2']['net']='PWM'
        result = self.check(**self.candidate())
        self.assertEqual(result['status'],'FAIL')
        self.assertEqual(result['before']['status'],'PASS')
        failures = result['after']['failures']
        self.assertIn('辅助供电 缺少器件 U1',failures)
        self.assertIn('U2.2 应接 SENSE，实际为 PWM',failures)
        self.assertEqual(result['impact']['items']['采样']['changed_nets'],['SENSE'])

    def test_rail_conflict(self):
        store(self.project/'board.topology.json',dict(source='fixture',rails_v={'AUX_3V3':[3,5]}))
        self.assertEqual(self.check()['status'],'BLOCKED')
        result = self.check(snapshot=read(self.project,self.source)['snapshot'])
        self.assertEqual(result['status'],'FAIL')
        self.assertTrue(any('U2.1' in s for s in result['failures']))

    def test_selective_transitive_recheck(self):
        self.board['components']['Q1']['props']['Manufacturer Part']='FIXTURE_SWAP'
        args = self.candidate()
        result = self.check(**args)
        self.assertEqual(result['status'],'UNVERIFIED')
        self.assertEqual(result['after']['status'],'PASS')
        self.assertEqual(result['impact']['unchanged'],['采样'])
        rows = result['impact']['items']
        self.assertEqual(rows['驱动']['changed_refs'],['Q1'])
        self.assertEqual(rows['损耗']['upstream'],['驱动'])
        self.assertNotEqual(rows['损耗']['before'],rows['损耗']['after'])
        self.assertEqual(rows['驱动']['changed_nets'],['GATE_A'])
        self.assertEqual(rows['封装']['stage_key'],'P5')
        self.assertEqual(rows['采样']['before'],rows['采样']['after'])
        self.assertFalse(result['authorized'])
        self.assertEqual(self.check(**dict(args,candidate_snapshot='old'))['status'],'BLOCKED')

    def test_unchanged_net_name_does_not_hide_driver_swap(self):
        self.board['components']['U4']['props']['Manufacturer Part']='FIXTURE_ALT_MON'
        args = self.candidate()
        args['reviews'] = {'端口':dict(nets=['SENSE'])}
        changed = self.check(**args)
        self.assertEqual(changed['impact']['items']['端口']['changed_nets'],['SENSE'])

    def test_invalid_declarations(self):
        args = self.candidate()
        for row in (dict(after=['封装']),dict(refs=['Q99']),dict(nets=['NO_NET']),dict(after=['missing'])):
            with self.subTest(row=row),self.assertRaises(ValueError):
                self.check(**dict(args,reviews={'封装':row}))
        link = self.system['links']['SENSE']
        for changes in (dict(driver='U4.2'),dict(voltage=[True,3]),dict(voltage=[5,3]),dict(loads={})):
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                self.check(system=dict(self.system,links=dict(self.system['links'],SENSE=dict(link,**changes))))

    def test_plan_invalidated_when_candidate_changes(self):
        args = self.candidate()
        plan = [dict(id='a',tool='hardware_system_check',args=dict(params=json.dumps(dict(self.base,**args)))),
                dict(id='b',after=['a'],tool='python_calc',args=dict(code='1'))]
        data = self.run_calls(('task_plan',dict(steps=json.dumps(plan))),profile=dict(max_tools=2))['steps'][0]['result']
        self.assertEqual(data['done'],['a'],data)
        (self.project/args['candidate']).write_bytes(b'changed')
        self.assertIn('error',self.call('task_resume',id=data['id']))


class Selection(unittest.TestCase):
    run_calls,call = (getattr(test_agent_runtime.RuntimeTests,k) for k in ('run_calls','call'))

    def setUp(self):
        test_agent_runtime.RuntimeTests.setUp(self)
        self.source='engineering/parts/board.eprj3'
        folder=(self.project/self.source).parent
        folder.mkdir(parents=True)
        store(self.project/self.source,dict(format='folder'))
        pins={'1':dict(net='GND',name='GND'),'8':dict(net='VCC',name='VDD')}
        part=dict(props={'Designator':'U1','Manufacturer Part':'ORIGINAL','FootprintName':'SO8'},pinInfoMap=pins)
        store(folder/'board.enet.json',dict(components=dict(u=part)))
        self.manual=folder/'part.pdf'
        self.manual.write_bytes(b'%PDF-synthetic-table')
        proof=dict(test_datasheet.review(),sha256=sha(self.manual.read_bytes()))
        self.profile=folder/'board.topology.json'
        self.config=dict(rails_v={'VCC':[5,6]},source='synthetic test',manuals=[proof])
        store(self.profile,self.config)
        self.catalog=self.project/'parts/catalog.json'
        self.catalog.parent.mkdir(exist_ok=True)
        row=dict(package='SO8',pins={'1':'GND','8':'VDD'},source='fixture',date='2026-01-01',
                 stock=1,fen=100,supply_v=[5,15],manual='part.pdf')
        self.table={'ABC123QDR':row,'UNKNOWN':dict(row)}
        store(self.catalog,self.table)
        def extract(path,engine,pages):
            self.assertEqual(pages,{1})
            return dict(test_datasheet.evidence(),sha256=sha(path.read_bytes()))
        self.enterContext(patch('reda.checks.datasheet.extract',side_effect=extract))

    def params(self):
        return dict(source=self.source,snapshot=read(self.project,self.source)['snapshot'],
                    ref='U1',candidates=list(self.table))

    def test_reviewed_range_and_unknown_candidate(self):
        result=self.call('hardware_screen_parts',params=json.dumps(self.params()))
        self.assertEqual(result['eligible'],['ABC123QDR'],result)
        self.assertEqual(result['candidates']['UNKNOWN'],'UNVERIFIED')
        _,full=agent_tasks.previous(self.project,'project',result['evidence_id'],{'hardware_screen_parts'})
        row=full['candidates']['ABC123QDR']
        self.assertEqual(row['manual']['pages'],[1])
        self.assertEqual(row['manual']['rows']['range'],'p1t3r1')
        self.assertEqual(row['manual']['sha256'],sha(self.manual.read_bytes()))
        self.assertEqual(full['inputs']['parts/catalog.json'],sha(self.catalog.read_bytes()))
        self.assertEqual(row['supply']['actual_v'],[5,6])
        self.assertFalse(full['authorized'])

    def test_range_package_and_manual_change(self):
        self.config['rails_v']['VCC']=[4,6]
        store(self.profile,self.config)
        result=execute(self.project,'screen_parts',self.params())
        self.assertEqual(result['status'],'BLOCKED')
        self.assertEqual(result['candidates']['ABC123QDR']['supply']['status'],'fail')
        self.config['rails_v']['VCC']=[5,6]
        store(self.profile,self.config)
        self.table['ABC123QDR'].update(package='SO16',supply_v=[3,15])
        store(self.catalog,self.table)
        args=self.params()
        row=execute(self.project,'screen_parts',args)['candidates']['ABC123QDR']
        self.assertIn('封装不符',row['failures'])
        self.assertIn('报价表供电限值与已复核手册不符',row['failures'])
        self.manual.write_bytes(b'%PDF-new')
        with self.assertRaisesRegex(ValueError,'PDF 已变更'):
            execute(self.project,'screen_parts',args)

    def test_unreviewed_rule_is_not_a_manual(self):
        self.config.pop('manuals')
        self.config['datasheets']={'ABC123QDR':dict(positive='8',negative='1',supply_v=[5,15],source='part.pdf')}
        store(self.profile,self.config)
        result=execute(self.project,'screen_parts',self.params())
        self.assertEqual(result['eligible'],[])
        self.assertEqual(result['candidates']['ABC123QDR']['status'],'UNVERIFIED')
