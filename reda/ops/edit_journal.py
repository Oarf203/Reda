"""Durable candidate write intents. Mutations run under the project writer lock."""
from contextlib import contextmanager
from contextvars import ContextVar
import json
from pathlib import Path
import sqlite3
from reda.core.database import session as db_session
from uuid import uuid4

from reda.core.locks import writer
from reda.core.jsonio import unique_object
from reda.core import security

_parent = ContextVar('parent_edit', default=None)


@contextmanager
def journal(root, *, create=False):
    path = root / '.pipeline/edit-journal.sqlite3'
    if path.resolve() != path:
        raise ValueError('副本操作记录路径无效')
    if not create and not path.exists():
        yield None
        return
    try:
        with db_session(path) as db:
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
        return [dict(time=ts,stage=stage,kind='edit',detail=dict(json.loads(body,object_pairs_hook=unique_object),status='reconcile_pending'))
                for ts,stage,body in rows if scope in ('project',stage)]


class PendingEdit(ValueError):
    def __init__(self, operation_id, message):
        self.operation_id = operation_id
        super().__init__(message)


def ensure_clear(root, manifest):
    for event in pending(root):
        prior = event['detail']
        if Path(prior['manifest']) == Path(manifest):
            raise PendingEdit(prior['operation_id'], '该工程有待核对的副本操作，禁止重发：'+prior['operation_id'])


def begin(root, stage: str, detail: dict):
    with journal(root,create=True) as db:
        db.execute('BEGIN IMMEDIATE')
        for ident, manifest in db.execute("SELECT id,manifest FROM edits WHERE status='pending'"):
            if Path(manifest) == Path(detail['manifest']):
                raise PendingEdit(ident, '该工程有待核对的副本操作，禁止重发：'+ident)
        db.execute("INSERT INTO edits(id,manifest,stage,status,body) VALUES(?,?,?,'pending',?)",
                   (detail['operation_id'],detail['manifest'],stage,json.dumps(detail)))


def finish(root, detail: dict, status: str):
    with journal(root) as db:
        if db is None or db.execute("""UPDATE edits SET status=?,body=?
                WHERE id=? AND manifest=? AND status='pending'""",
                (status,json.dumps(detail),detail['operation_id'],detail['manifest'])).rowcount != 1:
            raise ValueError('副本操作记录丢失，须人工核对：'+detail['operation_id'])


def applied(root, operation: str) -> tuple[str, dict]:
    with journal(root) as db:
        row = db and db.execute("SELECT stage,manifest,body FROM edits WHERE id=? AND status='applied'",
                                (operation,)).fetchone()
    if not row:
        raise ValueError('未找到已完成的 H5 操作，不能用预览或待核对记录复验')
    actor,manifest,body = row
    detail = json.loads(body,object_pairs_hook=unique_object)
    if detail['operation_id']!=operation or detail['manifest']!=manifest:
        raise ValueError('操作日志与工程不一致')
    ensure_clear(root,manifest)
    return actor,detail


class EditIntent:
    def __init__(self, root, manifest, stage, ref, x, y):
        self.root = root
        self.stage = stage
        self.id = uuid4().hex
        self.manifest = manifest.relative_to(root).as_posix()
        self.active = False
        self.uncertain = True
        self.detail = dict(operation_id=self.id, manifest=self.manifest, ref=ref, target=dict(x=x,y=y))
        ensure_clear(root,self.manifest)

    def begin(self, candidate, backup, before, sid):
        self.detail.update(candidate=str(candidate), recovery=str(backup), before=before, session_id=sid)
        begin(self.root,self.stage,self.detail)
        self.active = True

    def finish(self, status):
        finish(self.root,self.detail,status)
        self.active = False


@contextmanager
def bind(root, detail):
    token = _parent.set((root,detail['operation_id']))
    try:
        yield
    finally:
        _parent.reset(token)


@contextmanager
def publishing(root, source, snapshot, operations, recovery):
    """Called under the writer lock. A nested H-05 call owns its final reconciliation."""
    parent = _parent.get()
    active = security.ACTIVE.get()
    actor = active[1] if active else 'project'
    if parent:
        for event in pending(root):
            row = event['detail']
            if (parent==(root,row['operation_id']) and actor==event['stage'] and
                    source==row['manifest'] and snapshot==row['before'] and operations==row['skills']):
                yield row
                return
        raise ValueError('技能写入记录已变化，需人工核对')
    detail = dict(operation_id=uuid4().hex,manifest=source,before=snapshot,
                  skills=operations,recovery=recovery)
    begin(root,actor,detail)
    try:
        yield detail
        finish(root,detail,'completed')
    except Exception as exc:
        if not detail.get('candidate'):
            finish(root,detail,'rejected')
            raise
        raise PendingEdit(detail['operation_id'],'副本结果需人工核对，禁止重发：'+detail['operation_id']) from exc


def acknowledge(root, stage, operation_id):
    with writer(root), journal(root) as db:
        if db is None or db.execute("""UPDATE edits SET status='acknowledged'
                WHERE id=? AND stage=? AND status='pending'""", (operation_id,stage)).rowcount != 1:
            raise ValueError('找不到该工序的待核对操作')
    return dict(operation_id=operation_id, status='acknowledged')
