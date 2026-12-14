"""Durable candidate write intents. Mutations run under the project writer lock."""
from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from reda.core.locks import writer


@contextmanager
def journal(root, *, create=False):
    path = root / '.pipeline/edit-journal.sqlite3'
    if path.resolve() != path:
        raise ValueError('副本操作记录路径无效')
    if not create and not path.exists():
        yield None
        return
    try:
        with closing(sqlite3.connect(path)) as db, db:
            if create:
                db.execute('''CREATE TABLE IF NOT EXISTS edits(
                    id TEXT PRIMARY KEY, ts TEXT DEFAULT CURRENT_TIMESTAMP,
                    manifest TEXT, stage TEXT, status TEXT, body TEXT)''')
            yield db
    except sqlite3.Error as exc:
        raise ValueError('无法读写副本操作记录，请先检查项目存储') from exc


def pending(root, scope='project'):
    with journal(root) as db:
        if db is None:
            return []
        rows = db.execute("SELECT ts,stage,body FROM edits WHERE status='pending' ORDER BY rowid DESC")
        return [dict(time=ts,stage=stage,kind='edit',detail=dict(json.loads(body),status='reconcile_pending'))
                for ts,stage,body in rows if scope in ('project',stage)]


class PendingEdit(ValueError):
    def __init__(self, operation_id, message):
        self.operation_id = operation_id
        super().__init__(message)


class EditIntent:
    def __init__(self, root, manifest, stage, ref, x, y):
        self.root = root
        self.stage = stage
        self.id = uuid4().hex
        self.manifest = manifest.relative_to(root).as_posix()
        self.active = False
        self.uncertain = True
        self.detail = dict(operation_id=self.id, manifest=self.manifest, ref=ref, target=dict(x=x,y=y))
        for event in pending(root):
            prior = event['detail']
            if Path(prior['manifest']) == Path(self.manifest):
                raise PendingEdit(prior['operation_id'], '该工程有待核对的副本操作，禁止重发：' + prior['operation_id'])

    def begin(self, candidate, backup, before, sid):
        self.detail.update(candidate=str(candidate), recovery=str(backup), before=before, session_id=sid)
        with journal(self.root,create=True) as db:
            db.execute("INSERT INTO edits(id,manifest,stage,status,body) VALUES(?,?,?,'pending',?)",
                       (self.id,self.manifest,self.stage,json.dumps(self.detail)))
        self.active = True

    def finish(self, status):
        with journal(self.root) as db:
            if db is None or db.execute("UPDATE edits SET status=? WHERE id=? AND status='pending'",
                                        (status,self.id)).rowcount != 1:
                raise ValueError('副本操作记录丢失，须人工核对：'+self.id)
        self.active = False


def acknowledge(root, stage, operation_id):
    with writer(root), journal(root) as db:
        if db is None or db.execute("""UPDATE edits SET status='acknowledged'
                WHERE id=? AND stage=? AND status='pending'""", (operation_id,stage)).rowcount != 1:
            raise ValueError('找不到该工序的待核对操作')
    return dict(operation_id=operation_id, status='acknowledged')
