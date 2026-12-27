"""Share the initiating turn's reported token limit across synchronous and queued work."""
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import uuid4

_CURRENT = ContextVar('team_budget',default=None)


def install(db):
    db.execute("""CREATE TABLE IF NOT EXISTS team_usage(
        id TEXT PRIMARY KEY, cap INTEGER, tokens INTEGER DEFAULT 0, gap INTEGER DEFAULT 0)""")
    db.execute('CREATE TABLE IF NOT EXISTS team_jobs(job TEXT PRIMARY KEY, team TEXT)')
    db.execute('CREATE TABLE IF NOT EXISTS team_turns(turn INTEGER PRIMARY KEY, team TEXT)')


def bind(db,identifier,prior=None):
    current = _CURRENT.get()
    if current:
        db.execute('INSERT OR IGNORE INTO team_jobs VALUES(?,?)',(identifier,current[1]))
    elif prior:
        db.execute('INSERT OR IGNORE INTO team_jobs SELECT ?,team FROM team_jobs WHERE job=?',
                   (identifier,prior))


@contextmanager
def scope(db,master,job,frame,profile):
    inherited = _CURRENT.get()
    team = frame.get('team_id')
    if job:
        row = db.execute('SELECT team FROM team_jobs WHERE job=?',(job,)).fetchone()
        team = row[0] if row else None
    elif not team and inherited:
        team = inherited[1]
    if master and not team:
        team = uuid4().hex
        with db:
            db.execute('INSERT INTO team_usage(id,cap) VALUES(?,?)',(team,int(profile.get('max_tokens_total') or 0)))
    token = _CURRENT.set((db,team) if team else None)
    try:
        yield team
    finally:
        _CURRENT.reset(token)


def previous_job(db,target,task):
    """Only deduplicate the same scope within this parent turn, not later user requests."""
    current = _CURRENT.get()
    if current:
        return db.execute("""SELECT d.id,j.state FROM team_jobs t JOIN jobs j ON t.job=j.id
             JOIN dispatches d ON j.id=d.id WHERE t.team=? AND d.target=? AND trim(d.task)=?
             AND j.state IN ('failed','done','interrupted','cancelled','rejected','expired')
             ORDER BY j.updated DESC LIMIT 1""",(current[1],target,task.strip())).fetchone()


def account(reply):
    live = _CURRENT.get()
    if live:
        db,team = live
        usage = reply.get('usage') or {}
        amount = usage.get('total')
        if amount is None and all(usage.get(k) is not None for k in ('prompt','completion')):
            amount = usage['prompt'] + usage['completion']
        known = type(amount) is int and amount>=0
        with db:
            db.execute('UPDATE team_usage SET tokens=tokens+?,gap=max(gap,?) WHERE id=?',
                       (amount if known else 0,int(not known or bool(reply.get('usage_gap'))),team))


def stop_reason():
    live = _CURRENT.get()
    if live:
        db,team = live
        row = db.execute('SELECT cap,tokens,gap FROM team_usage WHERE id=?',(team,)).fetchone()
        if not row:
            return '团队用量记录缺失，已停止。'
        cap,tokens,gap = row
        if cap and (gap or tokens>=cap):
            return '团队未上报完整用量，已停止。' if gap else '主代理和工序代理合计已达到 Token 预算。'


def attach(db,team,turn,result):
    db.execute('INSERT INTO team_turns VALUES(?,?)',(turn,team))
    if result.get('usage'):
        row = db.execute('SELECT tokens,gap FROM team_usage WHERE id=?',(team,)).fetchone()
        if row:
            result['usage']['team_tokens'] = None if row[1] else row[0]
