import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import json

from reda.engine.dashboard import dashboard
from reda.model.stage_tools import execute
from reda.pipeline import stages


class SharedReworkTests(unittest.TestCase):
    def test_upstream_revision_and_lesson_reuse(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, REDA_PROJECTS=tmp, REDA_CONFIG_HOME=tmp):
            project = Path(tmp) / 'charger'
            stages.init(project)
            def act(stage, action, **args):
                return execute(project, stage, action, args)
            act('P0', 'publish_record', key='REQ', value='1 A', evidence='signed spec')
            act('P3', 'cite_record', key='REQ', version=1, evidence='budget')
            act('P3', 'publish_record', key='POWER', value='rated 2 A', evidence='power table')
            act('P4', 'cite_record', key='POWER', version=1, evidence='schematic')
            cid = act('P6', 'request_change', key='REQ', version=1, value='500 mA', reason='temperature', evidence='thermal estimate')['id']
            self.assertEqual(act('P0', 'lookup_record', key='REQ')['value'], '1 A')
            decision = dashboard('decide_change','charger','project',json.dumps(dict(id=cid,accept=True,reason='lower heat')))
            self.assertEqual(decision['affected'], [['P3','REQ'],['P4','POWER']])
            with self.assertRaises(ValueError):
                act('P4','review_output',id=cid,key='POWER',evidence='too early')
            self.assertEqual(act('P3','lookup_record',key='REQ',version=1)['value'],'1 A')
            act('P3','cite_record',key='REQ',version=2,evidence='new budget')
            act('P3','review_output',id=cid,key='REQ',evidence='2 A rated output still sufficient')
            act('P4','review_output',id=cid,key='POWER',evidence='schematic checked')
            self.assertEqual(act('P6','resume_change',id=cid,evidence='layout resumed')['status'],'closed')
            with self.assertRaisesRegex(ValueError,'待审批'):
                act('P6','save_lesson',id=cid,topic='charging',condition='small board',method='estimate temperature',exception='external heatsink',evidence='thermal estimate')
            request,=dashboard('security_view','charger')['approvals']
            dashboard('security_decide','charger','project',json.dumps(dict(id=request['id'],choice='once')))
            act('P6','save_lesson',id=cid,topic='charging',condition='small board',method='estimate temperature',exception='external heatsink',evidence='thermal estimate')
            second=Path(tmp)/'new';stages.init(second)
            self.assertEqual(execute(second,'P6','find_lessons',{'query':'charging'})[0]['project'],'charger')
            self.assertEqual(execute(second,'P4','find_lessons',{'query':'charging'}),[])
