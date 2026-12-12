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

    def test_late_completion_after_cancel(self):
        task=jobs.enqueue(self.root,'P8','read')
        def infer(*args):
            jobs.manage(self.root,'cancel_job',task['id'])
            return dict(provider='test',model='demo',answer='late')
        with patch('reda.model.providers.ask',side_effect=infer):
            jobs.run(self.root,task['id'])
        self.assertEqual(jobs.manage(self.root,'jobs')[0]['state'],'cancelled')
        self.assertFalse(conversations.handle(self.root,'P8','thread',{})['turns'])
