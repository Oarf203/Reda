"""AD: real queue, receipts and approvals; disposable data, no network or workers."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from reda.core import security
from reda.core.locks import Busy
from reda.engine.dashboard import dashboard
from reda.model import conversations, jobs, providers, thread_store
from reda.pipeline import stages


class ApprovalJobs(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.project = root/'projects'/'trial'
        self.enterContext(patch.dict(os.environ, REDA_CONFIG_HOME=str(root/'config'),
                                     REDA_PROJECTS=str(self.project.parent), REDA_REFERENCE_ROOTS=''))
        self.enterContext(patch('socket.socket.connect',side_effect=AssertionError('offline only')))
        self.launch = self.enterContext(patch.object(jobs.subprocess,'Popen'))
        self.enterContext(patch.object(providers,'settings',return_value=dict(active='demo',profiles={'demo':{}})))
        stages.init(self.project)
        self.directory = stages.catalog.directory(self.project)
        self.resource = 'first'
        self.ask = self.enterContext(patch.object(providers,'ask',side_effect=self.gated))

    def gated(self,name,question,context,history,*args):
        if question=='查参考':
            security.authorize(self.project,'P1','cloud',self.resource,[question,history])
        return dict(provider=name,model='offline',answer='分析回执')

    def rows(self):
        return dashboard('jobs','trial')

    def batch(self):
        return jobs.schedule_stages(self.project,{'P2':'查参考','P3':'架构','P4':'汇合'},self.directory,'ad')

    def pause(self):
        job = jobs.enqueue(self.project,'P1','查参考')
        jobs.run(self.project,job['id'])
        return job['id']

    def decision(self,choice='once'):
        row, = dashboard('security_view','trial')['approvals']
        self.assertTrue(row['resumable'])
        dashboard('security_decide','trial','P1',json.dumps(dict(id=row['id'],choice=choice)))
        return row['id']

    def resume(self,approval):
        return dashboard('continue_run','trial','P1',approval)

    def test_join_waits_for_explicit_resume_and_delivers_once(self):
        ref,arch = self.batch()['jobs']
        jobs.run(self.project,ref['id'])
        jobs.run(self.project,arch['id'])
        jobs.recover(self.project)
        self.assertEqual([r['status'] for r in self.batch()['items']],['approval_required','done','waiting'])
        row, = [r for r in self.rows() if r['target']=='P1']
        self.assertIsNone(row['delivered'])
        self.assertEqual(row['state'],'approval_required')
        self.assertEqual(jobs.enqueue(self.project,'P1','查参考')['id'],ref['id'])
        with self.assertRaises(Busy):
            jobs.enqueue(self.project,'P1','重复派工')
        approval = self.decision()
        self.assertEqual(self.batch()['items'][0]['status'],'ready_to_resume')
        with self.assertRaises(ValueError):
            jobs.manage(self.project,'retry_job',ref['id'])
        self.assertEqual(self.launch.call_count,2)
        retry = self.resume(approval)
        with self.assertRaises(ValueError):
            self.resume(approval)
        self.assertEqual(jobs.result_page(self.project,ref['id'])['state'],'queued')
        jobs.run(self.project,retry['id'])
        page = jobs.result_page(self.project,ref['id'])
        self.assertEqual((page['id'],page['state']),(retry['id'],'done'))
        self.assertIn('分析回执',page['excerpt'])
        self.assertEqual((page['scope'],page['authorized'],page['verification']),('analysis',False,'UNVERIFIED'))
        ref_row, = [r for r in self.rows() if r['target']=='P1']
        self.assertEqual(ref_row['retry_of'],ref['id'])
        child, = [r for r in self.rows() if r['state']=='queued']
        jobs.run(self.project,child['id'])
        self.assertEqual(self.batch()['state'],'done')
        self.assertEqual(self.launch.call_count,4)
        self.assertEqual(stages.read_stage(self.project,'P1')['status'],'pending')
        receipts = conversations.handle(self.project,'project','thread',{})['receipts']
        self.assertEqual([r['id'] for r in receipts if r['target']=='P1'],[retry['id']])

    def test_parallel_replay_resolves_multiple_pauses(self):
        def batch():
            return jobs.parallel(self.project,{'P2':'查参考','P3':'架构'},self.directory,'pair')
        first = batch()['jobs'][0]['id']
        jobs.run(self.project,first)
        second = self.resume(self.decision())['id']
        self.assertEqual(batch()['jobs'][0]['id'],second)
        # First call consumes its one-time permit. The next model call needs a new one.
        def twice(*args):
            if self.resource=='first':
                self.gated(*args)
                self.resource='second'
                return dict(provider='demo',model='offline',answer='{"tool":"shared_status","args":{}}')
            return self.gated(*args)
        self.ask.side_effect=twice
        jobs.run(self.project,second)
        self.assertEqual(jobs.result_page(self.project,first)['state'],'approval_required')
        third = self.resume(self.decision())['id']
        jobs.run(self.project,third)
        self.assertEqual(batch()['jobs'][0]['state'],'done')
        self.assertEqual(jobs.result_page(self.project,first)['id'],third)
        self.assertEqual(self.launch.call_count,4)

    def test_full_queue_does_not_consume_frame(self):
        first = self.pause()
        other = [jobs.enqueue(self.project,key,'其他') for key in ('P2','P3','P4','P5')]
        approval = self.decision()
        with self.assertRaises(Busy):
            self.resume(approval)
        jobs.manage(self.project,'cancel_job',other[0]['id'])
        retry = self.resume(approval)
        self.assertEqual(jobs.result_page(self.project,first)['id'],retry['id'])

    def test_rejection_prevents_replay_and_join(self):
        ref,arch = self.batch()['jobs']
        jobs.run(self.project,ref['id'])
        approval = self.decision('rejected')
        jobs.run(self.project,arch['id'])
        self.assertEqual([r['status'] for r in self.batch()['items']],['rejected','done','waiting'])
        with self.assertRaises(ValueError):
            self.resume(approval)
        self.assertEqual(self.launch.call_count,2)

    def test_expiry_or_revocation_is_terminal(self):
        first = self.pause()
        approval = self.decision()
        with security.database() as db:
            db.execute('UPDATE approvals SET expires=0 WHERE id=?',(approval,))
        self.assertEqual(jobs.result_page(self.project,first)['state'],'expired')
        with self.assertRaises(ValueError):
            self.resume(approval)
        second = self.pause()
        approval = self.decision()
        dashboard('security_decide','trial','P1',json.dumps(dict(id=approval,choice='revoked')))
        self.assertEqual(jobs.result_page(self.project,second)['state'],'expired')
        self.assertEqual(self.launch.call_count,2)

    def test_cancel_pending_approved_and_global_stop(self):
        first = self.pause()
        self.assertTrue(jobs.manage(self.project,'cancel_job',first)['cancelled'])
        self.assertFalse(dashboard('security_view','trial')['approvals'])
        second = self.pause()
        approval = self.decision()
        self.assertTrue(jobs.manage(self.project,'cancel_job',second)['cancelled'])
        with self.assertRaises(ValueError):
            self.resume(approval)
        self.pause()
        dashboard('security_stop','trial')
        dashboard('security_resume','trial')
        self.assertEqual([r['state'] for r in self.rows()],['cancelled']*3)

    def test_long_grant_does_not_keep_expired_checkpoint_alive(self):
        first = self.pause()
        approval = self.decision('project')
        with security.database() as db:
            db.execute('UPDATE continuations SET expires=0 WHERE id=?',(approval,))
        self.assertEqual(jobs.result_page(self.project,first)['state'],'expired')
        with self.assertRaises(ValueError):
            self.resume(approval)
        self.assertEqual(self.launch.call_count,1)

    def test_expired_claim_never_restarts_from_scratch(self):
        first = self.pause()
        retry = self.resume(self.decision())
        with security.database() as db:
            db.execute('UPDATE retry_frames SET expires=0 WHERE original=?',(first,))
        jobs.run(self.project,retry['id'])
        self.assertEqual(jobs.result_page(self.project,first)['state'],'expired')
        self.assertEqual(self.ask.call_count,1)

    def test_legacy_pause_is_repaired_without_rewriting_history(self):
        first = self.pause()
        with closing(thread_store.connection(self.project)) as db,db:
            db.execute("UPDATE jobs SET state='failed'")
            db.execute('UPDATE dispatches SET delivered=1')
            db.execute('DROP TABLE job_pauses')
        self.assertEqual(self.rows()[0]['state'],'approval_required')
        retry = self.resume(self.decision())
        jobs.run(self.project,retry['id'])
        with closing(thread_store.connection(self.project)) as db,db:
            db.execute("UPDATE jobs SET state='failed' WHERE id=?",(first,))
        self.assertEqual([r['state'] for r in self.rows()],['done'])
        self.assertEqual(jobs.result_page(self.project,first)['state'],'done')
        original = conversations.handle(self.project,'project','thread',{})['receipts'][0]
        self.assertEqual(json.loads(original['result'])['reason'],'approval_required')

    def test_concurrent_enqueue_deduplicates_and_missing_evidence_is_not_a_pause(self):
        with ThreadPoolExecutor(2) as pool:
            attempts=list(pool.map(lambda _:jobs.enqueue(self.project,'P1','同一分析'),range(2)))
        self.assertEqual(attempts[0]['id'],attempts[1]['id'])
        self.assertEqual(self.launch.call_count,1)
        self.ask.side_effect=None
        self.ask.return_value=dict(provider='demo',model='offline',answer='证据不足',
                                   status='unverified',reason='missing_evidence')
        jobs.run(self.project,attempts[0]['id'])
        self.assertEqual(self.rows()[0]['state'],'failed')
