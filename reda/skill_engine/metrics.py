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


def report(project,actor):
    p.user_only()
    scope = (security.key(project),actor)
    if not p.db_path().exists():
        return dict(runs=[],versions=[])
    with p.database(False) as db:
        rows = db.execute('''SELECT id,name,digest,action,status,at,feedback,note FROM runs
                             WHERE project=? AND actor=? ORDER BY rowid DESC LIMIT 100''',scope)
        groups = db.execute('''SELECT name,digest,COUNT(*) calls,SUM(status='PASS') completed,
                               COUNT(feedback) rated, SUM(feedback='useful') useful,
                               SUM(feedback='needs_work') needs_work, SUM(feedback='incorrect') incorrect,
                               MAX(at) last_at
                               FROM runs WHERE project=? AND actor=? GROUP BY name,digest''',scope)
        return dict(runs=[dict(row) for row in rows],versions=[dict(row) for row in groups])


def _where(project=None,actor=None):
    clauses,params = [],[]
    if project is not None:
        clauses.append('project=?');params.append(security.key(project))
    if actor is not None:
        clauses.append('actor=?');params.append(actor)
    return (' WHERE '+' AND '.join(clauses)) if clauses else '',params


def summary(project=None,actor=None):
    """Aggregate outcomes across projects and agents, with per-version flags."""
    p.user_only()
    if not p.db_path().exists():
        return dict(versions=[],totals=dict(calls=0,completed=0,rated=0,useful=0,needs_work=0,incorrect=0))
    where,params = _where(project,actor)
    with p.database(False) as db:
        rows = db.execute('''SELECT name,digest,COUNT(*) calls,SUM(status='PASS') completed,
                             COUNT(feedback) rated,SUM(feedback='useful') useful,
                             SUM(feedback='needs_work') needs_work,SUM(feedback='incorrect') incorrect,
                             MAX(at) last_at
                             FROM runs'''+where+''' GROUP BY name,digest
                             ORDER BY calls DESC,name''',params)
        versions = []
        for row in rows:
            item = dict(row)
            rated = item['rated'] or 0
            item['useful'] = item['useful'] or 0
            item['needs_work'] = item['needs_work'] or 0
            item['incorrect'] = item['incorrect'] or 0
            item['flagged'] = bool(item['incorrect'] and rated and item['incorrect']*3>=rated)
            versions.append(item)
    totals = {key: sum(item[key] for item in versions)
              for key in ('calls','completed','rated','useful','needs_work','incorrect')}
    return dict(versions=versions,totals=totals)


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
    for row in rows:
        writer.writerow({key:('' if row.get(key) is None else row.get(key)) for key in fields})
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
