"""Persistent skill snapshots, verification on read and change audit."""
from contextlib import contextmanager
import json
import sqlite3
from reda.core.database import session as db_session
import time

from reda.core import security
from reda.core.config import settings_path
from reda.core.digest import fingerprint
from .manifest import Pack
from .scanner import builtin


def db_path():
    return settings_path().with_name('skill-engine.sqlite3')


@contextmanager
def database(write=True):
    path = db_path()
    path.parent.mkdir(exist_ok=True,parents=True)
    with db_session(path,timeout=5) as db:
        db.row_factory = sqlite3.Row
        if not write:
            db.execute('PRAGMA query_only=ON')
            yield db
            return
        db.executescript('''
        CREATE TABLE IF NOT EXISTS packs(digest TEXT PRIMARY KEY,name TEXT,meta TEXT,body TEXT,source TEXT,at INT);
        CREATE TABLE IF NOT EXISTS active(name TEXT PRIMARY KEY,digest TEXT);
        CREATE TABLE IF NOT EXISTS history(name TEXT,digest TEXT,previous TEXT,at INT);
        CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY,project TEXT,actor TEXT,name TEXT,digest TEXT,
            action TEXT,status TEXT,at INT,feedback TEXT,note TEXT);
        CREATE INDEX IF NOT EXISTS skill_scope ON runs(project,actor,name,digest);
        CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT,at INT,action TEXT,
            name TEXT,digest TEXT,detail TEXT);
        ''')
        columns = {row[1] for row in db.execute('PRAGMA table_info(history)')}
        if 'via' not in columns:
            db.execute("ALTER TABLE history ADD COLUMN via TEXT DEFAULT 'activate'")
        db.execute('BEGIN IMMEDIATE')
        yield db


def audit(db, action, name='', digest='', detail=None):
    """Append a change record inside an existing write transaction."""
    db.execute('INSERT INTO audit(at,action,name,digest,detail) VALUES(?,?,?,?,?)',
               (int(time.time()),str(action),name or '',digest or '',
                json.dumps(detail or {},ensure_ascii=False,sort_keys=True)))


def audit_log(limit=100):
    if not db_path().exists():
        return []
    limit = max(1,min(int(limit),500))
    with database(False) as db:
        rows = db.execute('SELECT at,action,name,digest,detail FROM audit ORDER BY id DESC LIMIT ?',(limit,))
        result = []
        for row in rows:
            try:
                detail = json.loads(row['detail']) if row['detail'] else {}
            except ValueError:
                detail = {}
            result.append(dict(at=row['at'],action=row['action'],name=row['name'],
                               digest=row['digest'],detail=detail))
        return result


def user_only():
    if security.ACTIVE.get():
        raise security.AccessDenied('此操作仅供用户使用')


def install(packs,source='local'):
    user_only()
    with database() as db:
        for pack in packs:
            name = pack.meta['name']
            if name in builtin():
                raise ValueError('与内置技能重名 '+name)
            db.execute('INSERT OR IGNORE INTO packs VALUES(?,?,?,?,?,?)',
                       (pack.digest,name,json.dumps(pack.meta),json.dumps(pack.text),str(source),int(time.time())))
            audit(db,'install',name,pack.digest,{'source':str(source)})


def unpack(row,body=False):
    pack = Pack(json.loads(row['meta']),json.loads(row['body']) if body else {})
    if (pack.digest!=row['digest'] or pack.meta['name']!=row['name'] or
            body and fingerprint(pack.text)!=pack.meta['content']):
        raise ValueError('技能快照校验失败')
    return pack


def catalog(db=None):
    pool = dict(builtin())
    if db is None:
        if not db_path().exists():
            return pool
        with database(False) as conn:
            return catalog(conn)
    for row in db.execute('SELECT p.name,p.digest,p.meta FROM active a JOIN packs p ON a.digest=p.digest'):
        pack = unpack(row)
        pool[pack.meta['name']] = pack
    return pool


def full(pack):
    if pack.text:
        return pack
    with database(False) as db:
        row = db.execute('SELECT * FROM packs WHERE digest=?',(pack.digest,)).fetchone()
        if not row:
            raise ValueError('未找到该版本')
        return unpack(row,True)


def by_digest(digest):
    """Read any stored version, active or not, plus built-in packs."""
    if not isinstance(digest,str) or len(digest)!=64:
        raise ValueError('无效版本摘要')
    for pack in builtin().values():
        if pack.digest==digest:
            return full(pack)
    if not db_path().exists():
        raise ValueError('未找到该版本')
    with database(False) as db:
        row = db.execute('SELECT * FROM packs WHERE digest=?',(digest,)).fetchone()
        if not row:
            raise ValueError('未找到该版本')
        return unpack(row,True)
