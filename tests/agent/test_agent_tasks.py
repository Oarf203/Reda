import json
from tests.agent import test_agent_runtime
import unittest


class TaskTests(unittest.TestCase):
    setUp,run_calls,call = (getattr(test_agent_runtime.RuntimeTests,k) for k in ('setUp','run_calls','call'))

    def test_continuation(self):
        plan = [dict(id='a',tool='python_calc',args=dict(code='48/0.88')),
                dict(id='b',after=['a'],tool='python_calc',args=dict(code='6+2'))]
        first = self.run_calls(('task_plan',dict(steps=json.dumps(plan))),profile=dict(max_tools=2))
        data = first['steps'][0]['result']
        self.assertEqual(data['state'],'paused')
        self.assertEqual(data['done'],['a'])
        row = self.call('task_resume',id=data['id'])
        self.assertEqual(row['done'],['a','b'])
        self.assertEqual(row['state'],'completed')
        self.assertEqual(self.call('task_resume',id=data['id'])['attempts'],2)

    def test_block_stale(self):
        path = self.project/'foo.txt'
        path.write_bytes(b'v1')
        plan = [dict(id='a',tool='file_read',args=dict(path='foo.txt')),
                dict(id='b',tool='python_calc',args=dict(code='1'))]
        data = self.run_calls(('task_plan',dict(steps=json.dumps(plan))),profile=dict(max_tools=2))['steps'][0]['result']
        path.write_bytes(b'v2')
        self.assertIn('error',self.call('task_resume',id=data['id']))

    def test_invalid_steps(self):
        for tool,after in [('task_plan',[]),('delegate',[]),('python_calc',['y']),('draft_edit',[])]:
            plan = [dict(id='x',tool=tool,args=dict(code='1'),after=after)]
            self.assertIn('error',self.call('task_plan',steps=json.dumps(plan)))

    def test_interrupted_before_id_delivery(self):
        from unittest.mock import patch
        from reda.model import agent_workspace
        plan = [dict(id='a',tool='python_calc',args=dict(code='3*4'))]
        with patch.object(agent_workspace,'calculate',side_effect=RuntimeError('crash')):
            with self.assertRaises(RuntimeError):
                self.call('task_plan',steps=json.dumps(plan))
        row, = self.call('task_status')['plans']
        self.assertEqual(row['state'],'running')
        self.assertEqual(self.call('task_resume',id=row['id'])['last']['value'],12)

    def test_replan_failed_check(self):
        draft = self.call('draft_edit',path='x.json',expected='new',text='[1,]')
        plan = [dict(id='test',tool='draft_check',args=dict(path='x.json',command='json'))]
        blocked = self.call('task_plan',steps=json.dumps(plan))
        self.assertEqual(blocked['state'],'blocked')
        self.call('draft_repair',path='x.json',expected=draft['sha256'],command='json')
        done = self.call('task_plan',steps=json.dumps(plan),id=blocked['id'])
        self.assertEqual(done['state'],'completed',done)

    def test_stale_hardware_checkpoint(self):
        from tests.workflow import test_skills
        sample = test_skills.Skills()
        self.addCleanup(sample.doCleanups)
        sample.setUp()
        sample.prepare()
        self.project = sample.project
        plan = [dict(id='a',tool='hardware_inspect_hardware',args=dict(params=json.dumps(dict(source=sample.source)))),
                dict(id='b',tool='python_calc',args=dict(code='2'))]
        row = self.run_calls(('task_plan',dict(steps=json.dumps(plan))),profile=dict(max_tools=2))['steps'][0]['result']
        sample.pcb.write_bytes(sample.pcb.read_bytes()+b'\n')
        self.assertIn('error',self.call('task_resume',id=row['id']))

    def test_repair_and_rollback(self):
        path = 'demo.json'
        text = '{"a":",}",}'
        old = self.call('draft_edit',path=path,text=text,expected='new')
        result = self.call('draft_repair',path=path,expected=old['sha256'],command='json')
        self.assertEqual(result['status'],'PASS')
        self.assertEqual(self.call('draft_read',path=path)['excerpt'],'{"a":",}"}')
        broken = self.call('draft_edit',path=path,text='[',expected=result['sha256'])
        failure = self.call('draft_repair',path=path,expected=broken['sha256'],command='json',candidate='{')
        self.assertEqual(failure['status'],'FAIL')
        self.assertEqual(self.call('draft_read',path=path)['excerpt'],'[')

    def test_evidence(self):
        text = 'abc'*1900+'unique42'
        (self.project/'foo.txt').write_text(text)
        self.call('file_read',path='foo.txt',offset=5000)
        hit = self.call('evidence_search',query='unique42')['hits'][0]
        self.assertIn('unique42',self.call('evidence_read',id=hit['id'])['excerpt'])
        self.assertEqual(hit['tool'],'file_read')
