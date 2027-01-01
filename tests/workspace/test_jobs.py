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

    def test_provider_lookup_never_loads_threads_and_honors_saved_bindings(self):
        from reda.model import profiles, providers, thread_store
        config = dict(active='fallback',profiles={'project model':{'binding':'main'},
                                                'renamed':{'binding':'stage'},'fallback':{}})
        with thread_store.writer(self.root) as db:
            db.executemany("INSERT INTO agents VALUES(?,?, '')",
                           [('project','main'), ('P2','stage'), ('P3','missing'), ('P4','')])
            with patch.object(profiles,'binding_names',wraps=profiles.binding_names) as names:
                self.assertEqual(profiles.stage_routes(db,config,['P1','P2','P3','P4']),
                                 {'P1':'project model','P2':'renamed','P3':'','P4':'project model'})
                names.assert_called_once_with(config)
        with patch.object(providers,'settings',return_value=config), \
                patch.object(conversations,'snapshot',side_effect=AssertionError('unnecessary transcript')):
            for stage in ('P1','P2','P4'):
                jobs.enqueue(self.root,stage,stage)
            with self.assertRaisesRegex(ValueError,'选择工序模型'):
                jobs.enqueue(self.root,'P3','deleted')
        self.assertEqual({r['target']:r['provider'] for r in jobs.manage(self.root,'jobs')},
                         {'P1':'project model','P2':'renamed','P4':'project model'})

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

    def test_snapshot_signs_absent_and_empty_inputs_separately(self):
        from reda.model import batches, stage_tools
        stage = 'P0'
        key = stage_tools.catalog(stage,self.root)['inputs'][0]
        path = self.root/key
        path.parent.mkdir(exist_ok=True,parents=True)
        absent = batches.signature(self.root,stage)
        path.write_bytes(b'')
        empty = batches.signature(self.root,stage)
        self.assertNotEqual(absent,empty)
        with jobs.workspace(self.root,stage) as files:
            path.write_bytes(b'v2')
            self.assertEqual(files[key].read_bytes(),b'')
            self.assertEqual(batches.signature(self.root,stage,files),empty)
            self.assertNotEqual(batches.signature(self.root,stage),empty)
        self.assertFalse(files[key].exists())

    def test_job_writer_rolls_back_and_releases_on_failure(self):
        import sqlite3
        from reda.model import thread_store
        with self.assertRaisesRegex(ValueError,'abort'):
            with thread_store.writer(self.root) as db:
                self.assertTrue(db.in_transaction)
                db.execute("INSERT INTO job_pauses VALUES('trial','no')")
                raise ValueError('abort')
        with self.assertRaises(sqlite3.ProgrammingError):
            db.execute('SELECT 1')
        with thread_store.writer(self.root) as db:
            self.assertIsNone(db.execute('SELECT * FROM job_pauses').fetchone())
