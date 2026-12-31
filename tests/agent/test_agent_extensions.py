import json
import unittest
from unittest.mock import patch
from tests.agent import test_agent_runtime

from reda.core import security
from reda.model import jobs,library,providers,stage_tools


class ExtensionTests(unittest.TestCase):
    setUp,run_calls,call = (getattr(test_agent_runtime.RuntimeTests,k) for k in ('setUp','run_calls','call'))

    def test_network_approval_and_data(self):
        with patch('urllib.request.OpenerDirector.open') as op:
            self.assertEqual(self.call('research_search',query='inverter')['code'],'approval_required')
            op.assert_not_called()
            approval = security.manage(self.project,'project','security_view',{})['approvals'][0]
            self.assertIn('inverter',approval['resource'])
            security.manage(self.project,'project','security_decide',dict(id=approval['id'],choice='once'))
            op.return_value.__enter__.return_value.read.return_value = json.dumps(dict(message=dict(items=[
                {'title':['inverter'],'DOI':'10.1000/abcd','URL':'https://doi.org/10.1000/abcd'},
                {'title':['bad'],'URL':'file:///foo'}]))).encode()
            result = self.call('research_search',query='inverter')
            self.assertEqual(len(result['results']),1)
            self.assertTrue(result['untrusted'])
            self.assertEqual(op.call_count,1)
            self.assertEqual(self.call('research_search',query='inverter')['code'],'approval_required')
            self.assertEqual(op.call_count,1)

    def test_skill_directory(self):
        folder = providers.settings_path().parent/'skills'
        folder.mkdir()
        item = dict(name='磁环绕制',body='记录磁环匝数')
        (folder/'coil.json').write_text(json.dumps(item))
        (folder/'bad.json').write_text(json.dumps(dict(item,script='run')))
        (self.project/'extra.json').write_text(json.dumps(dict(name='磁环坏例',body='bad')))
        self.assertEqual([r['name'] for r in self.call('skill_discover',query='磁环')['matches']],['磁环绕制'])
        self.assertNotIn('磁环',library.instructions(self.project,'project'))
        self.assertIn('route_pcb',str(self.call('skill_discover',query='布线')))

    def test_brave_web_search(self):
        import os
        with patch.dict(os.environ,REDA_BRAVE_API_KEY='fixture'),patch('urllib.request.OpenerDirector.open') as op:
            args = dict(query='MOSFET',source='brave')
            self.assertEqual(self.call('research_search',**args)['code'],'approval_required')
            row, = security.manage(self.project,'project','security_view',{})['approvals']
            security.manage(self.project,'project','security_decide',dict(id=row['id'],choice='once'))
            op.return_value.__enter__.return_value.read.return_value = json.dumps(dict(web=dict(results=[
                dict(title='Application note',url='https://example.org/doc',description='MOSFET losses')]))).encode()
            data = self.call('research_search',**args)
            self.assertIn('/web/search?',op.call_args.args[0].full_url)
            self.assertEqual(data['results'][0]['excerpt'],'MOSFET losses')
            self.assertNotIn('fixture',str(data))

    def test_parallel(self):
        from reda.pipeline import stages
        directory = stages.catalog.directory(self.project)
        ns = list(directory)[:2]
        with patch('reda.model.providers.settings',return_value=dict(active='x',profiles={'x':{}})),\
             patch('reda.model.jobs.subprocess.Popen'):
            result = self.call('delegate_parallel',tasks=json.dumps({n:'check' for n in ns}))
            self.assertEqual(len(result['jobs']),2)
            key = result['jobs'][0]['id']
            self.assertEqual(self.call('job_result',id=key)['state'],'queued')
            jobs.manage(self.project,'cancel_job',key)
            self.assertEqual(self.call('job_result',id=key)['state'],'cancelled')

    def test_isolated_input(self):
        stage = 'P0'
        key = stage_tools.catalog(stage,self.project)['inputs'][0]
        path = self.project/key
        path.parent.mkdir(exist_ok=True,parents=True)
        path.write_bytes(b'baseline')
        with jobs.workspace(self.project,stage):
            path.write_bytes(b'new')
            self.assertEqual(stage_tools.execute(self.project,stage,'read_input',dict(file=key))['excerpt'],'baseline')
        self.assertEqual(stage_tools.execute(self.project,stage,'read_input',dict(file=key))['excerpt'],'new')
