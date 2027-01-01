"""Conversation schema and terminal job receipts shared by workers and foreground turns."""
from contextlib import closing, contextmanager
import json
import sqlite3
import time

from reda.core.database import connect
from . import segments


def connection(project):
    db = connect(project / '.pipeline' / 'conversations.sqlite3', timeout=5)
    try:
        initialize(db)
    except BaseException:
        db.close()
        raise
    return db


@contextmanager
def writer(project, install=None):
    """Install optional tables before taking the writer lock, then own commit and close."""
    with closing(connection(project)) as db, db:
        if install:
            install(db)
        db.execute('BEGIN IMMEDIATE')
        yield db


def initialize(db):
    db.executescript('''CREATE TABLE IF NOT EXISTS turns (
        id INTEGER PRIMARY KEY, stage TEXT NOT NULL, question TEXT NOT NULL,
        answer TEXT NOT NULL, provider TEXT NOT NULL, model TEXT NOT NULL, created TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS turns_stage ON turns(stage,id);
        CREATE TABLE IF NOT EXISTS notes(stage TEXT PRIMARY KEY, body TEXT NOT NULL, version INTEGER NOT NULL);''')
    db.execute('CREATE TABLE IF NOT EXISTS agents(scope TEXT PRIMARY KEY, profile TEXT NOT NULL, role TEXT NOT NULL)')
    for table in ('turn_usage', 'turn_tools', 'turn_outcomes'):
        db.execute(f'CREATE TABLE IF NOT EXISTS {table}(turn_id INTEGER PRIMARY KEY, data TEXT NOT NULL)')
    db.row_factory = sqlite3.Row
    from . import team_budget
    db.execute("""CREATE TABLE IF NOT EXISTS agent_messages(
        id TEXT PRIMARY KEY, sender TEXT NOT NULL, target TEXT NOT NULL,
        body TEXT NOT NULL, created TEXT NOT NULL, received INTEGER, job TEXT)""")
    db.execute('CREATE INDEX IF NOT EXISTS inbox_target ON agent_messages(target,received)')
    team_budget.install(db)
    segments.install(db)
    install(db)


def install(db):
    db.execute('''CREATE TABLE IF NOT EXISTS jobs(
        id TEXT PRIMARY KEY, state TEXT NOT NULL, updated REAL NOT NULL,
        retry_of TEXT, provider TEXT NOT NULL)''')
    db.execute('''CREATE TABLE IF NOT EXISTS job_plans(
        id TEXT PRIMARY KEY, folder TEXT, plan_task TEXT, plan_sha256 TEXT)''')
    db.execute('CREATE INDEX IF NOT EXISTS jobs_retry ON jobs(retry_of)')
    # Only a correlation key. Permission and replay frames stay outside the project.
    db.execute('CREATE TABLE IF NOT EXISTS job_pauses(id TEXT PRIMARY KEY, approval TEXT)')


WAITING = ('approval_required', 'ready_to_resume')
ACTIVE = ('queued', 'running', *WAITING)
RETRYABLE = ('failed', 'cancelled', 'interrupted')
_PREDECESSORS = {
    'running': ('queued',),
    'done': ('running',),
    'failed': ('queued', 'running'),
    'interrupted': ('queued', 'running'),
    'cancelled': ACTIVE,
    'approval_required': ('running', 'ready_to_resume'),
    'ready_to_resume': ('approval_required',),
    'resumed': ('ready_to_resume',),
    'rejected': WAITING,
    'expired': ('running', *WAITING),
}


def transition(db, task_id, status, *, receipt=False):
    previous = _PREDECESSORS[status]
    if receipt and status == 'approval_required':
        previous = ('running',)
    params = ','.join('?' for _ in previous)
    sql = f'UPDATE jobs SET state=?,updated=? WHERE id=? AND state IN ({params})'
    if receipt:
        sql += ' AND EXISTS (SELECT 1 FROM dispatches d WHERE d.id=jobs.id AND d.delivered IS NULL)'
    return bool(db.execute(sql, (status, time.time(), task_id, *previous)).rowcount)


def finish(db, task_id, status, result, *, approval_id=None):
    if not transition(db, task_id, status, receipt=True):
        return False
    waiting = status == 'approval_required'
    destination = None if waiting else segments.current(db, 'project')['number']
    db.execute('UPDATE dispatches SET delivered=?,result=? WHERE id=?',
               (destination, json.dumps(result, ensure_ascii=False), task_id))
    if waiting:
        db.execute('INSERT OR REPLACE INTO job_pauses VALUES(?,?)',(task_id,approval_id))
    return True
