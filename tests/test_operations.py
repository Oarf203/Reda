from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from reda.core import security
from reda.core.jsonio import store
from reda.core.locks import Busy, writer
from reda.engine import operations
from reda.engine.dashboard import dashboard
from reda.model import library, providers
from reda.pipeline import shared, stages
from reda.model import stage_tools


class OperationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, REDA_PROJECTS=str(self.tmp), REDA_CONFIG_HOME=str(self.tmp/'cfg')))
        self.project = self.tmp/'A'
        stages.init(self.project)
        self.checks = self.project/'checks'
        self.checks.mkdir()

    def cli(self, name, *args):
        result = subprocess.run([sys.executable,'-B','-m','reda.engine',name,'--project',str(self.project),*args],
                                cwd=stages.CARDS.parent, capture_output=True, text=True)
        return result.returncode, json.loads(result.stdout)

    def fixtures(self):
        store(self.checks/'voltage.json', dict(supply_v=[3,4],parts=[dict(ref='U1',operating_v=[2,5])]))
        store(self.checks/'power.json', dict(rails=[dict(name='VCC',volts=3,capacity_ma=100,loads_ma=[50])]))
        store(self.checks/'footprint.json',dict(parts=[dict(ref='U1',expected='A',actual='A',pins=['1'],pads=['1'])]))
        store(self.checks/'placement.json',dict(pairs=[dict(ref='C1',pin_mm=[0,0],capacitor_mm=[1,0],limit_mm=2)]))
        store(self.checks/'fabrication.json',dict(gerber='board.zip',bom='bom.tsv',pnp='pnp.xlsx'))
        with ZipFile(self.project/'board.zip','w') as z:
            z.writestr('board.gtl','layer')
        for file in ('bom.tsv','pnp.xlsx'):
            (self.project/file).write_bytes(b'row')

    def test_restart_and_invalidation(self):
        self.assertEqual(self.cli('resume-checks')[0],2)
        self.fixtures()
        store(self.checks/'power.json',dict(rails=[dict(name='V',volts=3,capacity_ma=1,loads_ma=[2])]))
        self.assertEqual(dashboard('resume_checks','A')['blocked'],'power')
        self.fixtures()
        code, report = self.cli('resume-checks')
        self.assertEqual((code,report['reused']),(0,['voltage']))
        (self.project/'bom.tsv').write_bytes(b'')
        code, report = self.cli('resume-checks')
        self.assertEqual((code, report['blocked'],len(report['reused'])),(1,'fabrication',4))
        (self.checks/'power.json').write_bytes((self.checks/'power.json').read_bytes()+b' ')
        self.assertEqual(dashboard('resume_checks','A')['reused'],['voltage'])
        self.assertEqual(stages.read_stage(self.project,'P3')['status'],'pending')
        self.assertEqual(dashboard('timeline','A','P10')['events'][0]['detail']['status'],'fail')

    def replace_part(self, limits):
        def part(values):
            return json.dumps(dict(ref='U1', operating_v=values))
        shared.operate(self.project,'P0','publish_record',dict(key='U1',value=part([2,5]),evidence='initial'))
        shared.operate(self.project,'P2','cite_record',dict(key='U1',version=1,evidence='initial'))
        self.assertTrue(dashboard('resume_checks','A')['complete'])
        change = shared.operate(self.project,'P6','request_change',dict(
            key='U1',version=1,value=part(limits),reason='replacement',evidence='updated'))
        shared.operate(self.project,'project','decide_change',dict(id=change['id'],accept=True,reason='approved'))
        return change['id']

    def test_voltage_change_blocks_cli_tool_and_cached_pass(self):
        self.fixtures()
        cid = self.replace_part([4.5,6])
        report = stage_tools.execute(self.project,'P2','verify_voltage',{})
        self.assertEqual(report['status'],'unverified')
        self.assertIn('U1',report['error'])
        code, chain = self.cli('resume-checks')
        self.assertEqual((code,chain['blocked'],chain['reused']),(2,'voltage',[]))
        shared.operate(self.project,'P2','cite_record',dict(key='U1',version=2,evidence='new'))
        self.assertEqual(stage_tools.execute(self.project,'P2','verify_voltage',{})['status'],'unverified')
        shared.operate(self.project,'P2','review_output',dict(id=cid,key='U1',evidence='reviewed'))
        self.assertEqual(stage_tools.execute(self.project,'P2','verify_voltage',{})['status'],'unverified')
        store(self.checks/'voltage.json',dict(supply_v=[3,4],parts=[dict(ref='U1',operating_v=[4.5,6])]))
        self.assertEqual(self.cli('resume-checks')[0],1)
        store(self.checks/'voltage.json',dict(supply_v=[5,5.2],parts=[dict(ref='U1',operating_v=[4.5,6])]))
        self.assertEqual(self.cli('resume-checks')[0],0)

    def test_reviewed_change_invalidates_cache_even_with_same_limits(self):
        self.fixtures()
        cid = self.replace_part([2,5])
        shared.operate(self.project,'P2','cite_record',dict(key='U1',version=2,evidence='new'))
        shared.operate(self.project,'P2','review_output',dict(id=cid,key='U1',evidence='reviewed'))
        result = dashboard('resume_checks','A')
        self.assertTrue(result['complete'])
        self.assertNotIn('voltage',result['reused'])
        self.assertIn('voltage',dashboard('resume_checks','A')['reused'])

    def test_voltage_change_during_check_cannot_pass(self):
        self.fixtures()
        with patch.object(shared,'inputs',side_effect=[({'U1':1},[]),({'U1':2},[])]):
            result = stage_tools.execute(self.project,'P2','verify_voltage',{})
        self.assertEqual(result['status'],'unverified')

    def test_stopped_and_disabled_checks_are_not_reused(self):
        self.fixtures()
        self.assertTrue(dashboard('resume_checks','A')['complete'])
        with writer(self.project), self.assertRaises(Busy):
            dashboard('resume_checks','A')
        library.manage(self.project,'P2',dict(action='set',skills=[],disabled=['verify_voltage']))
        with self.assertRaisesRegex(ValueError,'verify_voltage'):
            dashboard('resume_checks','A')
        security.manage(self.project,'project','security_stop',{})
        with self.assertRaises(ValueError):
            dashboard('resume_checks','A')
        self.assertEqual(dashboard('doctor','A')['运行状态'],'已停止')

    def test_interrupted_run_keeps_completed_prefix(self):
        self.fixtures()
        real = operations.stage_tools.execute
        def interrupt(project,stage,name,args):
            if stage=='P5':
                raise InterruptedError()
            return real(project,stage,name,args)
        with patch.object(operations.stage_tools,'execute',side_effect=interrupt), self.assertRaises(InterruptedError):
            dashboard('resume_checks','A')
        self.assertEqual(dashboard('resume_checks','A')['reused'],['voltage','power'])

    def test_offline_examples_missing_and_present(self):
        code, report = self.cli('evaluate')
        self.assertEqual((code, report['ok'], [c['actual'] for c in report['cases']]), (0,True,['pass','pass','fail']))
        with patch.object(stages,'CARDS',self.tmp/'steps'):
            self.assertFalse(dashboard('evaluate','A')['ok'])
            self.assertIn('缺少',dashboard('doctor','A')['离线样例'])
        self.assertEqual(len(dashboard('timeline','A')['events']),2)

    def test_doctor_omits_secrets_and_handles_invalid_profile(self):
        providers.activate('demo',dict(model='abc',base_url='http://localhost',key_env='TEST_REDA_VALUE'))
        with patch.dict(os.environ,TEST_REDA_VALUE='never-send-me'):
            state = dashboard('doctor','A')
            self.assertEqual(state['模型凭据'],'已设置')
            self.assertNotIn('never-send-me',str(state))
        providers.settings_path().write_text('{')
        self.assertIn('配置无效',dashboard('doctor','A')['默认模型'])

    def test_cost_per_call_including_fallback_and_unknown(self):
        rates = dict(input_price=1,output_price=3)
        config = dict(active='one', profiles={'one':rates,'two':rates})
        first = dict(provider='two',model='b',fallback_from='one',usage=dict(prompt=100,completion=10,cached=40),
                     answer=json.dumps(dict(tool='board_query',args={})))
        second = dict(provider='two',model='b',usage=dict(prompt=5),answer='done')
        with patch.object(providers,'settings',return_value=config), patch.object(providers,'ask',side_effect=[first,second]):
            dashboard('ask','A','P6',json.dumps(dict(question='private question')))
        timeline = dashboard('timeline','A')
        self.assertNotIn('private question',str(timeline))
        self.assertEqual([e['kind'] for e in timeline['events']],['model','tool','model'])
        group, = timeline['totals']
        self.assertEqual((group['provider'],group['requests'],group['unknown'],group['priced']),('two',2,1,1))
        self.assertEqual((group['prompt'], group['completion'], group['cached'],group['reported']),(105,10,40,100))
        self.assertAlmostEqual(group['cost'],0.00013)
        self.assertFalse(dashboard('timeline','A','P3')['events'])
        stages.init(self.tmp/'B')
        self.assertFalse(dashboard('timeline','B')['events'])

    def test_probe_and_totals_beyond_visible_events(self):
        probe = dict(provider='demo',model='m',latency_ms=2,usage=dict(prompt=20,completion=5))
        with patch.object(providers,'probe',return_value=probe):
            dashboard('model_probe','A','project','demo')
        with closing(sqlite3.connect(self.project/'.pipeline/operations.db')) as db, db:
            db.executemany('INSERT INTO events(stage,kind,body) VALUES(?,?,?)',[('P6','tool','{}')]*81)
        report = self.cli('timeline')[1]
        self.assertEqual(len(report['events']),80)
        self.assertEqual(report['totals'][0]['prompt'],20)

    def test_telemetry_failure_does_not_hide_request_error(self):
        config = dict(active='one',profiles={'one':{}})
        (self.project/'.pipeline/operations.db').mkdir()
        with patch.object(providers,'settings',return_value=config), patch.object(providers,'ask',side_effect=ValueError('HTTP 404')):
            with self.assertRaisesRegex(ValueError,'HTTP 404'),patch('sys.stderr'):
                dashboard('ask','A','P6',json.dumps(dict(question='q')))
