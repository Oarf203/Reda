import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from reda.core.locks import Busy, writer
from reda.engine import versions
from reda.engine.dashboard import dashboard
from reda.model import conversations, jobs
from reda.ops import driver
from reda.pipeline import stages


HOLDER = '''
import sys
from pathlib import Path
from reda.core.locks import writer
from reda.core.jsonio import store
from reda.model import jobs, conversations
root = Path(sys.argv[1])
with writer(root), jobs.worker_lock(root, sys.argv[2]):
    db = conversations.connection(root)
    db.execute("UPDATE jobs SET state='running',updated=0 WHERE id=?", (sys.argv[2],))
    db.commit()
    store(root/'.pipeline/P0.json', dict(id='P0',status='checking',artifacts={'spec.md':'abc'}))
    print('ready', flush=True)
    sys.stdin.readline()
'''


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, REDA_PROJECTS=tmp, REDA_CONFIG_HOME=tmp))
        self.project = Path(tmp).resolve() / 'demo'
        stages.init(self.project)
        with patch('reda.model.jobs.subprocess.Popen'), patch('reda.model.providers.settings',return_value={'active':'test'}):
            self.job = jobs.enqueue(self.project,'P8','review')['id']

    def test_restart_and_crash(self):
        board = self.project/'engineering'/'board.eprj3'
        board.parent.mkdir()
        board.touch()
        other = self.project.parent/'other'
        stages.init(other)
        with subprocess.Popen([sys.executable,'-B','-c',HOLDER,str(self.project),self.job],
                              cwd=stages.CARDS.parent,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as child:
            try:
                self.assertEqual(child.stdout.readline().strip(),'ready')
                dashboard('list')
                self.assertEqual(jobs.manage(self.project,'jobs')[0]['state'],'running')
                self.assertEqual(stages.read_stage(self.project,'P0')['status'],'checking')
                with self.assertRaises(Busy): driver.move_copy(board,'C1',0,0)
                with self.assertRaises(Busy): stages.run(self.project,'P0')
                with self.assertRaises(Busy): versions.manage(self.project,'version_save',{})
                with writer(other): pass
            finally:
                child.kill()
                child.wait(timeout=10)
        with writer(board): pass
        dashboard('list')
        dashboard('list')
        check = stages.read_stage(self.project,'P0')
        self.assertEqual(check['evidence']['status'],'unverified')
        self.assertEqual(check['artifacts'],{'spec.md':'abc'})
        with closing(conversations.connection(self.project)) as db:
            self.assertEqual(db.execute('SELECT state FROM jobs').fetchone()[0],'interrupted')
            receipt, = conversations.snapshot(db,'project')['receipts']
            self.assertEqual(receipt['id'],self.job)

    def test_launch_grace_and_abandoned_queue(self):
        dashboard('list')
        self.assertEqual(jobs.manage(self.project,'jobs')[0]['state'],'queued')
        with closing(conversations.connection(self.project)) as db,db:
            db.execute('UPDATE jobs SET updated=0')
        dashboard('list')
        jobs.run(self.project,self.job)
        self.assertEqual(jobs.manage(self.project,'jobs')[0]['state'],'interrupted')
