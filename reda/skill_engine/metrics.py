"""Project-scoped user outcomes, independent of technical tool completion."""
from reda.core import security
from . import packages as p


def feedback(project,actor,run,outcome,note):
    p.user_only()
    if outcome not in ('useful','needs_work','incorrect') or not 1<=len(note.strip())<=1000:
        raise ValueError('需要有效的人工评价和 1–1000 字说明')
    with p.database() as db:
        result = db.execute('''UPDATE runs SET feedback=?,note=?
                               WHERE id=? AND project=? AND actor=?''',
                            (outcome,note.strip(),run,security.key(project),actor))
        if result.rowcount!=1:
            raise ValueError('未找到本项目与代理的调用记录')


_VERSIONS = """SELECT name,digest,COUNT(*) calls,SUM(status='PASS') completed,
               COUNT(feedback) rated,SUM(feedback='useful') useful,
               SUM(feedback='needs_work') needs_work,SUM(feedback='incorrect') incorrect,
               MAX(at) last_at FROM runs"""
_COUNTS = ('calls','completed','rated','useful','needs_work','incorrect')


def _versions(db, where, params, *, ranked=False):
    order = ' ORDER BY calls DESC,name' if ranked else ''
    return [dict(row) for row in db.execute(_VERSIONS+where+' GROUP BY name,digest'+order,params)]


def report(project,actor):
    p.user_only()
    scope = (security.key(project),actor)
    if not p.db_path().exists():
        return dict(runs=[],versions=[])
    with p.database(False) as db:
        where = ' WHERE project=? AND actor=?'
        rows = db.execute('SELECT id,name,digest,action,status,at,feedback,note FROM runs'+where+
                          ' ORDER BY rowid DESC LIMIT 100',scope)
        return dict(runs=[dict(row) for row in rows],versions=_versions(db,where,scope))


def _where(project=None,actor=None):
    scope = {}
    if project is not None:
        scope['project'] = security.key(project)
    if actor is not None:
        scope['actor'] = actor
    where = ' AND '.join(key+'=?' for key in scope)
    return (' WHERE '+where if where else ''),list(scope.values())


def summary(project=None,actor=None):
    """Aggregate outcomes across projects and agents, with per-version flags."""
    p.user_only()
    versions = []
    if p.db_path().exists():
        with p.database(False) as db:
            versions = _versions(db, *_where(project,actor), ranked=True)
    for item in versions:
        for field in ('useful','needs_work','incorrect'):
            item[field] = item[field] or 0
        item['flagged'] = bool(item['rated'] and item['incorrect']*3 >= item['rated'])
    return dict(versions=versions,totals={k:sum(item[k] for item in versions) for k in _COUNTS})


def quality(project,actor):
    """Per-skill outcome counts used to lightly reorder recommendations."""
    if not p.db_path().exists():
        return {}
    where,params = _where(project,actor)
    with p.database(False) as db:
        rows = db.execute('''SELECT name,COUNT(feedback) rated,SUM(feedback='useful') useful,
                             SUM(feedback='incorrect') incorrect FROM runs'''+where+
                           ''' GROUP BY name''',params)
        return {row['name']:dict(rated=row['rated'] or 0,useful=row['useful'] or 0,
                                 incorrect=row['incorrect'] or 0) for row in rows}


def export_rows(project=None,actor=None,limit=5000):
    p.user_only()
    if not p.db_path().exists():
        return []
    where,params = _where(project,actor)
    with p.database(False) as db:
        rows = db.execute('''SELECT id,project,actor,name,digest,action,status,at,feedback,note
                             FROM runs'''+where+''' ORDER BY rowid DESC LIMIT ?''',
                          [*params,max(1,min(int(limit),20000))])
        return [dict(row) for row in rows]


def csv_text(rows):
    import csv
    import io
    fields = ('id','project','actor','name','digest','action','status','at','feedback','note')
    out = io.StringIO()
    writer = csv.DictWriter(out,fieldnames=fields,extrasaction='ignore')
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def prune(days=90,keep=5000):
    """Delete runs older than days, then trim the oldest rows beyond keep."""
    p.user_only()
    if not p.db_path().exists():
        return dict(removed=0,kept=0)
    import time
    removed = 0
    cutoff = int(time.time())-max(1,int(days))*86400
    with p.database() as db:
        result = db.execute('DELETE FROM runs WHERE at<?',(cutoff,))
        removed += result.rowcount if result.rowcount>0 else 0
        total = db.execute('SELECT COUNT(*) FROM runs').fetchone()[0]
        if total>max(1,int(keep)):
            extra = total-max(1,int(keep))
            db.execute('DELETE FROM runs WHERE id IN (SELECT id FROM runs ORDER BY rowid ASC LIMIT ?)',(extra,))
            removed += extra
        kept = db.execute('SELECT COUNT(*) FROM runs').fetchone()[0]
        p.audit(db,'prune','','',{'removed':removed,'kept':kept,'days':days,'keep':keep})
    return dict(removed=removed,kept=kept)
