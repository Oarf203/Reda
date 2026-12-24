from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

from reda.core import security
from reda.core.locks import Busy
from reda.engine.dashboard import dashboard
from reda.model import jobs, providers, thread_store
from reda.pipeline import stages


class JobLifecycle(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.project = root/'projects'/'trial'
        self.enterContext(patch.dict(os.environ, REDA_CONFIG_HOME=str(root/'config'),
                                     REDA_PROJECTS=str(self.project.parent), REDA_REFERENCE_ROOTS=''))
        self.enterContext(patch('socket.socket.connect', side_effect=AssertionError('offline')))
        self.launch = self.enterContext(patch.object(jobs, '_launch'))
        self.enterContext(patch.object(providers, 'settings', return_value={'active':'demo','profiles':{'demo':{}}}))
        self.ask = self.enterContext(patch.object(providers, 'ask', side_effect=self.gated))
        stages.init(self.project)

    def gated(self, provider, question, context, history, *args):
        security.authorize(self.project, question, 'cloud', 'request', [question, history])
        return dict(provider=provider, model='offline', answer='ok')

    def pause(self, stage):
        task = jobs.enqueue(self.project, stage, stage)['id']
        jobs.run(self.project, task)
        self.assertEqual(jobs.result_page(self.project, task)['state'], 'approval_required')
        approval, = [row for row in dashboard('security_view','trial')['approvals'] if row['agent']==stage]
        return task, approval['id']

    def approve(self, stage, approval):
        dashboard('security_decide','trial',stage,json.dumps(dict(id=approval,choice='once')))

    def test_scoped_recovery_follows_retries_and_skips_unrelated_pauses(self):
        root = jobs.enqueue(self.project,'P1','P1')['id']
        jobs.manage(self.project,'cancel_job',root)
        retry = jobs.manage(self.project,'retry_job',root)['id']
        jobs.run(self.project,retry)
        other, _ = self.pause('P2')
        with security.database() as db:
            db.execute('UPDATE approvals SET expires=0')
        with closing(thread_store.connection(self.project)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            jobs.reconcile(db,self.project,members=set())
            self.assertEqual(db.execute("SELECT count(*) FROM jobs WHERE state='approval_required'").fetchone()[0],2)
            jobs.reconcile(db,self.project,members={root})
            states = dict(db.execute('SELECT id,state FROM jobs'))
            self.assertEqual(states,{root:'cancelled',retry:'expired',other:'approval_required'})
        self.assertEqual(jobs.result_page(self.project,root)['state'],'cancelled')
        jobs.recover(self.project)
        self.assertEqual(jobs.result_page(self.project,other)['state'],'expired')

    def test_late_worker_cannot_publish_over_pause_or_resume_without_approval(self):
        task, approval = self.pause('P1')
        with closing(thread_store.connection(self.project)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            self.assertFalse(thread_store.finish(db,task,'done',{'answer':'late'}))
            self.assertFalse(thread_store.transition(db,task,'running'))
            self.assertFalse(thread_store.transition(db,task,'resumed'))
            self.assertIsNone(db.execute('SELECT delivered FROM dispatches WHERE id=?',(task,)).fetchone()[0])
        self.approve('P1',approval)
        with self.assertRaises(ValueError):
            jobs.manage(self.project,'retry_job',task)
        retry = dashboard('continue_run','trial','P1',approval)
        with closing(thread_store.connection(self.project)) as db, db:
            db.execute("UPDATE job_pauses SET approval='other' WHERE id=?",(task,))
        jobs.run(self.project,retry['id'])
        self.assertEqual(jobs.result_page(self.project,task)['state'],'expired')
        self.assertEqual(self.ask.call_count,1)

    def test_parallel_queue_capacity_and_duplicate_worker_claims(self):
        start = Barrier(12, timeout=30)
        def submit(index):
            start.wait()
            try:
                return jobs.enqueue(self.project, f'P{index}', 'read')['id']
            except Busy:
                return None
        infer = Barrier(4,timeout=30)
        def analyze(*args):
            infer.wait()
            return dict(provider='demo', model='offline', answer='ok')
        self.ask.side_effect = analyze
        with ThreadPoolExecutor(12) as pool:
            claimed = [task for task in pool.map(submit,range(12)) if task]
            self.assertEqual(len(claimed),4)
            self.assertEqual(self.launch.call_count,4)
            list(pool.map(lambda identifier: jobs.run(self.project,identifier), claimed*3))
        self.assertEqual(self.ask.call_count,4)
        rows = jobs.manage(self.project,'jobs')
        self.assertEqual({row['id'] for row in rows if row['state']=='done' and row['delivered']},set(claimed))

    def test_crash_after_claim_never_replays_or_delivers_twice(self):
        task, approval = self.pause('P1')
        self.approve('P1',approval)
        retry = dashboard('continue_run','trial','P1',approval)['id']
        worker = '''
import os, sys
from pathlib import Path
from reda.model import providers, jobs
providers.settings = lambda: {'active':'demo','profiles':{'demo':{}}}
providers.ask = lambda *args: os._exit(17)
jobs.run(Path(sys.argv[1]),sys.argv[2])
'''
        child = subprocess.run([sys.executable,'-B','-c',worker,str(self.project),retry],
                               cwd=stages.CARDS.parent, timeout=30)
        self.assertEqual(child.returncode,17)
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(jobs.recover,[self.project]*4))
        jobs.run(self.project,retry)
        with self.assertRaises(ValueError):
            dashboard('continue_run','trial','P1',approval)
        self.assertEqual(jobs.result_page(self.project,task)['state'],'interrupted')
        self.assertEqual(self.ask.call_count,1)
        self.assertEqual(self.launch.call_count,2)
        with closing(thread_store.connection(self.project)) as db:
            self.assertEqual([tuple(row) for row in db.execute('SELECT id,delivered FROM dispatches ORDER BY rowid')],
                             [(task,0),(retry,1)])
