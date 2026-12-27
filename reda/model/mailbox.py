"""Project-local notes. Messages are untrusted context, never executable requests or grants."""
from contextlib import closing
from datetime import datetime, timezone
import json
from uuid import uuid4

from reda.core import security
from reda.core.digest import policy_digest
from reda.core.arguments import InvalidArguments
from reda.core.preferences import preferences
from reda.pipeline import stages


def revision(row):
    return policy_digest([row['id'],row['state'],row['updated']])[:16]


def send(project,actor,args,directory,job=None,expected=None):
    from .thread_store import connection
    from .coordination import active_job
    active = security.ACTIVE.get()
    if not active or security.key(active[0])!=security.key(project) or active[1]!=actor:
        raise security.AccessDenied('代理身份不匹配')
    number,body = args['stage'],args['message'].strip()
    if not body or len(body)>400 or len(json.dumps(body,ensure_ascii=False))>530 or (number!='P0' and number not in directory):
        raise InvalidArguments('请核对工序显示编号并提供 1–400 字的消息')
    target = 'project' if number=='P0' else directory[number][0]
    if target==actor or directory!=stages.catalog.directory(project):
        raise InvalidArguments('目标不能为自己，工序顺序须保持一致')
    if target!='project' and stages.read_stage(project,target)['status']=='skipped':
        raise InvalidArguments('目标工序已跳过')
    for agent in (actor,target):
        if 'send_message' in preferences(project,agent)['disabled']:
            raise security.AccessDenied('代理消息已停用')
    request = dict(sender=actor,target=target,body=body,job=job,expected=expected)
    with security.guard(project,actor,'dispatch','send_message',request):
        security.authorize(project,target,'dispatch','send_message',request)
        with closing(connection(project)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            security.checkpoint()
            if job:
                item=active_job(db,target)
                if (not item or item['id']!=job or (expected and revision(item)!=expected)
                        or item['state'] not in ('queued','running')):
                    raise InvalidArguments('原任务已结束或更新，请核对回执')
            prior = db.execute("""SELECT id FROM agent_messages WHERE sender=? AND target=? AND
                    body=? AND received IS NULL AND job IS ?""",(actor,target,body,job)).fetchone()
            if prior:
                return dict(id=prior[0],state='sent',reused=True,stage=number,job=job)
            if db.execute("""SELECT count(*) FROM agent_messages WHERE target=? AND received IS NULL
                          AND (job IS NULL OR job IN (SELECT id FROM jobs WHERE state IN ('queued','running')))""",
                          (target,)).fetchone()[0]>=32:
                raise InvalidArguments('该工序待收消息过多，请先处理已有消息')
            identifier = uuid4().hex
            db.execute('INSERT INTO agent_messages VALUES(?,?,?,?,?,NULL,?)',
                       (identifier,actor,target,body,datetime.now(timezone.utc).isoformat(),job))
    return dict(id=identifier,state='sent',stage=number,job=job,executed=False)


def letters(db,stage):
    return [dict(row) for row in db.execute("""SELECT m.id,sender,body,created,received,job,
        (received IS NULL AND job IS NOT NULL AND coalesce(j.state,'') NOT IN ('queued','running')) AS missed
        FROM agent_messages m LEFT JOIN jobs j ON j.id=m.job WHERE target=?
        ORDER BY received IS NULL DESC,missed,m.rowid DESC LIMIT 32""",(stage,))]


def load(db,stage,job,directory):
    labels = {key:n for n,(key,_) in directory.items()}
    labels['project']='P0'
    rows = db.execute("""SELECT id,sender,body,job FROM agent_messages WHERE target=? AND received IS NULL
        AND (job IS NULL OR job=?) ORDER BY rowid LIMIT 2""",(stage,job))
    return [dict(id=r['id'],sender=labels[r['sender']],message=r['body']) for r in rows
            if r['sender'] in labels and isinstance(r['body'],str) and len(r['body'])<=400]


def delivered(db,stage,ids,turn):
    db.executemany('UPDATE agent_messages SET received=? WHERE id=? AND target=? AND received IS NULL',
                   ((turn,key,stage) for key in ids))


def jobs(db,stage):
    return [dict(id=r['id'],target=r['target'],state=r['state'],revision=revision(r))
            for r in db.execute("""SELECT d.id,d.target,j.state,j.updated FROM jobs j JOIN dispatches d USING(id)
        WHERE (d.parent=? OR d.target=?) AND j.state IN ('running','queued','approval_required','ready_to_resume')
        ORDER BY j.updated DESC LIMIT 16""",(stage,stage))]


def notices(db,stage,segment):
    # Delivery order, not submission order. Never deserialize every previous tool transcript.
    rows = db.execute("""SELECT d.id,d.target,j.state,j.updated AS at,
          json_extract(d.result,'$.reason') AS reason,
          substr(json_extract(d.result,'$.answer'),1,300) AS answer
        FROM dispatches d LEFT JOIN jobs j USING(id)
        WHERE d.parent=? AND d.delivered=? AND (j.id IS NOT NULL OR d.origin<>d.delivered)
        UNION ALL SELECT d.id,d.target,'resumed',unixepoch(t.created),
          json_extract(o.data,'$.reason'),substr(t.answer,1,300)
        FROM resumed_receipts r JOIN dispatches d ON d.id=r.dispatch_id
        JOIN turns t ON t.id=r.turn_id AND t.stage=d.target
        LEFT JOIN turn_outcomes o ON o.turn_id=t.id
        WHERE d.parent=? AND r.delivered=? ORDER BY at DESC LIMIT 4""",(stage,segment,stage,segment))
    return [dict(id=r['id'],target=r['target'],state=r['state'],reason=r['reason'],
                 result=(r['answer'] or '').split('\n\n执行回执\n')[0]) for r in rows]
