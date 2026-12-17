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
                               SUM(feedback='needs_work') needs_work, SUM(feedback='incorrect') incorrect
                               FROM runs WHERE project=? AND actor=? GROUP BY name,digest''',scope)
        return dict(runs=[dict(row) for row in rows],versions=[dict(row) for row in groups])
