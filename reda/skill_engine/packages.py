"""Activation and rollback. Re-export the original skill package API."""
import time

from .dependencies import chain
from .manifest import Pack, header, scalar
from .scanner import BUILTINS, SLUG, MAX_FILE, regular, walk, load_pack, scan, builtin
from .storage import db_path, database, user_only, install, unpack, catalog, full


def activate(digest):
    user_only()
    with database() as db:
        row = db.execute('SELECT name FROM packs WHERE digest=?',(digest,)).fetchone()
        if not row:
            raise ValueError('未导入该版本')
        return _switch(db,row['name'],digest)


def _switch(db,name,digest):
    if name in builtin():
        raise ValueError('内置硬件技能随程序发布')
    pool = catalog(db)
    before = pool[name].digest if name in pool else None
    if digest:
        row = db.execute('SELECT * FROM packs WHERE name=? AND digest=?',(name,digest)).fetchone()
        if not row:
            raise ValueError('未导入该版本')
        pool[name] = unpack(row,True)
    else:
        if name not in pool:
            raise ValueError('技能未激活')
        del pool[name]
    if len(pool)>128+len(builtin()):
        raise ValueError('最多同时激活 128 个外部技能')
    for key in pool:
        chain(pool,key)
    if before==digest:
        return dict(name=name,active=digest,changed=False)
    if digest:
        db.execute('INSERT OR REPLACE INTO active VALUES(?,?)',(name,digest))
    else:
        db.execute('DELETE FROM active WHERE name=?',(name,))
    db.execute('INSERT INTO history VALUES(?,?,?,?)',(name,digest,before,int(time.time())))
    return dict(name=name,active=digest,previous=before,changed=True)


def deactivate(name):
    user_only()
    with database() as db:
        return _switch(db,name,None)


def rollback(name):
    user_only()
    with database() as db:
        row = db.execute('SELECT previous FROM history WHERE name=? ORDER BY rowid DESC LIMIT 1',
                         (name,)).fetchone()
        if not row:
            raise ValueError('没有切换记录')
        return _switch(db,name,row['previous'])


def versions(name):
    user_only()
    if name in builtin():
        pack = builtin()[name]
        return dict(active=pack.digest,versions=[dict(pack.meta,digest=pack.digest)],history=[])
    if not db_path().exists():
        return dict(active=None,versions=[],history=[])
    with database(False) as db:
        rows = db.execute('SELECT name,digest,meta,source,at FROM packs WHERE name=? ORDER BY rowid DESC',(name,))
        history = db.execute('SELECT digest,previous,at FROM history WHERE name=? ORDER BY rowid DESC',(name,))
        active = db.execute('SELECT digest FROM active WHERE name=?',(name,)).fetchone()
        return dict(active=active[0] if active else None,
                    versions=[dict(unpack(r).meta,digest=r['digest'],root=r['source'],at=r['at']) for r in rows],
                    history=[dict(row) for row in history])
