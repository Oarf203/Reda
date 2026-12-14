"""Immutable turn boundaries and transactional handoff for each logical thread."""
import json
from uuid import uuid4

from reda.pipeline import shared


def install(db):
    db.executescript('''CREATE TABLE IF NOT EXISTS segments(
        stage TEXT, number INTEGER, start_id INTEGER, handoff TEXT,
        covered INTEGER DEFAULT 0, checkpoint TEXT DEFAULT '', PRIMARY KEY(stage,number));
        CREATE TABLE IF NOT EXISTS dispatches(id TEXT PRIMARY KEY, parent TEXT, origin INTEGER,
        target TEXT, task TEXT, result TEXT, delivered INTEGER);''')


def current(db, stage):
    row = db.execute('SELECT * FROM segments WHERE stage=? ORDER BY number DESC LIMIT 1',(stage,)).fetchone()
    return dict(row) if row else dict(stage=stage,number=1,start_id=0,handoff='',covered=0,checkpoint='')


def ensure(db, stage):
    db.execute("INSERT OR IGNORE INTO segments(stage,number,start_id,handoff) VALUES(?,1,0,'')",(stage,))


def excerpt(rows):
    return '\n'.join(f"#{r['id']} {r['question'][:120]} → {r['answer'][:200]}" for r in rows[-5:])


def compact(db, stage, rows, seg):
    older = [r for r in rows[:-2] if r['id'] > seg['covered']]
    if not older:
        return seg
    ensure(db, stage)
    summary = (seg['checkpoint']+'\n'+excerpt(older)).strip()[-2200:]
    db.execute('UPDATE segments SET covered=?,checkpoint=? WHERE stage=? AND number=?',
               (older[-1]['id'],summary,stage,seg['number']))
    return current(db,stage)


def operation(db, project, stage, action, args):
    db.execute('BEGIN IMMEDIATE')
    ensure(db,stage)
    seg = current(db,stage)
    if action=='archive':
        number=args.get('number')
        if type(number) is not int or not 1<=number<seg['number']:raise ValueError('未知归档段')
        boundaries=db.execute('SELECT start_id FROM segments WHERE stage=? AND number IN (?,?) ORDER BY number',(stage,number,number+1)).fetchall()
        rows=db.execute('''SELECT t.*,s.data AS steps_json FROM turns t LEFT JOIN turn_tools s
                         ON t.id=s.turn_id WHERE t.stage=? AND t.id>? AND t.id<=? ORDER BY t.id''',
                        (stage,boundaries[0][0],boundaries[1][0]))
        turns = [dict(r) for r in rows]
        for turn in turns:
            data = turn.pop('steps_json')
            if data: turn['steps'] = json.loads(data)
        return {'number':number,'turns':turns}
    rows=[dict(r) for r in db.execute('SELECT * FROM turns WHERE stage=? AND id>? ORDER BY id',(stage,seg['start_id']))]
    last=rows[-1]['id'] if rows else seg['start_id']
    if args.get('number')!=seg['number'] or args.get('last')!=last:raise ValueError('对话已更新，请刷新并核对交接')
    if action=='compress':return compact(db,stage,rows,seg)
    next_step=args.get('next','').strip()
    if not next_step or len(next_step)>1500:raise ValueError('请填写下一步，最多 1500 字')
    records=shared.operate(project,stage)['records']
    active_tasks=[dict(r) for r in db.execute('SELECT id,target,task FROM dispatches WHERE parent=? AND delivered IS NULL',(stage,))]
    recent = [r for r in rows if r['id'] > seg['covered']]
    handoff=dict(source=seg['number'],through=last,next=next_step,summary='\n'.join(filter(None,(seg['checkpoint'],excerpt(recent)))),
                 versions={r['key']:r['version'] for r in records},tasks=active_tasks)
    db.execute('INSERT INTO segments(stage,number,start_id,handoff) VALUES(?,?,?,?)',(stage,seg['number']+1,last,json.dumps(handoff,ensure_ascii=False)))
    return current(db,stage)


def dispatch(db, parent, origin, target, task, wake):
    task_id=uuid4().hex
    db.execute('INSERT INTO dispatches VALUES(?,?,?,?,?,NULL,NULL)',(task_id,parent,origin,target,task));db.commit()
    try:
        reply=wake(target,task)
    except Exception as exc:
        reply={'provider':'系统','status':'unverified','reason':'dispatch_failed','answer':'派单失败：'+str(exc)}
    db.execute('BEGIN IMMEDIATE')
    destination=current(db,parent)['number']
    db.execute('UPDATE dispatches SET result=?,delivered=? WHERE id=? AND delivered IS NULL',
               (json.dumps(reply,ensure_ascii=False),destination,task_id));db.commit()
    return reply
