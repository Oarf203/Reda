import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from reda.model import jobs, conversations
from reda.pipeline import stages


class BackgroundTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'board'
        stages.init(self.root)
        self.enterContext(patch.dict(os.environ, REDA_CONFIG_HOME=tmp.name))
        self.enterContext(patch('reda.model.providers.settings',return_value={'active':'test','profiles':{'test':{}}}))
        self.enterContext(patch('reda.model.jobs.subprocess.Popen'))

    def test_cancel_retry_and_read_only(self):
        task = jobs.enqueue(self.root,'P8','read')
        with self.assertRaises(ValueError): jobs.enqueue(self.root,'P8','duplicate')
        self.assertTrue(jobs.manage(self.root,'cancel_job',task['id'])['cancelled'])
        jobs.run(self.root,task['id'])
        retry = jobs.manage(self.root,'retry_job',task['id'])
        def infer(name,question,context,*rest):
            self.assertNotIn('check_drc',context['capabilities']['tools'])
            text = 'finished' if 'receipts' in context else '{"tool":"check_drc","args":{}}'
            return dict(provider=name,model='demo',answer=text)
        with patch('reda.model.providers.ask',side_effect=infer):
            jobs.run(self.root,retry['id'])
        self.assertEqual(stages.read_stage(self.root,'P8')['status'],'pending')
        rows=jobs.manage(self.root,'jobs')
        self.assertEqual([r['state'] for r in rows],['done','cancelled'])
        self.assertIn('后台分析只允许读取',rows[0]['result'])
        self.assertEqual(rows[0]['retry_of'],task['id'])
        self.assertFalse(jobs.manage(self.root,'cancel_job',retry['id'])['cancelled'])
        self.assertEqual(len(conversations.handle(self.root,'project','thread',{})['receipts']),2)

    def test_plan_job_rechecks_on_execution_and_retry(self):
        from reda import requirements, acceptance, planning
        from reda.core.jsonio import store
        req = requirements.parse('Type-C，闪烁，输入5V，成本10元，板尺寸30x20mm')
        criteria = acceptance.build(req)
        plan = planning.build(req,criteria,project=self.root)
        self.assertIn('research',plan['ready'])
        folder = self.root/'proposal'
        folder.mkdir()
        for name,item in [('requirements',req),('acceptance',criteria),('execution_plan',plan)]:
            store(folder/(name+'.json'),item)
        with self.assertRaisesRegex(ValueError,'未就绪'):
            jobs.enqueue_plan(self.root,'proposal','stage.P4')
        job = jobs.enqueue_plan(self.root,'proposal','research')
        self.assertEqual(job['target'],'P1')
        self.assertEqual(jobs.manage(self.root,'jobs')[0]['plan_task'],'research')
        store(folder/'execution_plan.json',dict(plan,ready=[]))
        with patch('reda.model.providers.ask') as ask:
            jobs.run(self.root,job['id'])
            ask.assert_not_called()
        self.assertEqual(jobs.manage(self.root,'jobs')[0]['state'],'failed')
        with self.assertRaisesRegex(ValueError,'重新规划'):
            jobs.manage(self.root,'retry_job',job['id'])
        self.assertEqual(len(jobs.manage(self.root,'jobs')),1)

    def test_late_completion_after_cancel(self):
        task=jobs.enqueue(self.root,'P8','read')
        def infer(*args):
            jobs.manage(self.root,'cancel_job',task['id'])
            return dict(provider='test',model='demo',answer='late')
        with patch('reda.model.providers.ask',side_effect=infer):
            jobs.run(self.root,task['id'])
        self.assertEqual(jobs.manage(self.root,'jobs')[0]['state'],'cancelled')
        self.assertFalse(conversations.handle(self.root,'P8','thread',{})['turns'])
