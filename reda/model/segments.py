"""Immutable turn boundaries and transactional handoff for each logical thread."""
import json
from uuid import uuid4

from reda.pipeline import shared
from .action_claims import history_text


def install(db):
    db.executescript('''CREATE TABLE IF NOT EXISTS segments(
        stage TEXT, number INTEGER, start_id INTEGER, handoff TEXT,
        covered INTEGER DEFAULT 0, checkpoint TEXT DEFAULT '', PRIMARY KEY(stage,number));
        CREATE TABLE IF NOT EXISTS dispatches(id TEXT PRIMARY KEY, parent TEXT, origin INTEGER,
        target TEXT, task TEXT, result TEXT, delivered INTEGER);
        CREATE TABLE IF NOT EXISTS resumed_receipts(
        dispatch_id TEXT PRIMARY KEY, delivered INTEGER NOT NULL, turn_id INTEGER NOT NULL);''')


def current(db, stage):
    row = db.execute('SELECT * FROM segments WHERE stage=? ORDER BY number DESC LIMIT 1',(stage,)).fetchone()
    return dict(row) if row else dict(stage=stage,number=1,start_id=0,handoff='',covered=0,checkpoint='')


def ensure(db, stage):
    db.execute("INSERT OR IGNORE INTO segments(stage,number,start_id,handoff) VALUES(?,1,0,'')",(stage,))


def excerpt(rows):
    return '\n'.join(f"#{r['id']} {r['question'][:120]} → {history_text(r['answer'])[:200]}" for r in rows[-5:])


def replay(turns,covered):
    """Keep the conversation immutable but send one pair per resumed question."""
    pairs = []
    for turn in turns:
        if turn['id']<=covered:
            continue
        if pairs and turn.get('outcome',{}).get('resumed_from')==pairs[-1]['id']:
            turn = dict(turn,question=pairs.pop()['question'])
        pairs.append(turn)
    return pairs


def compact(db, stage, rows, seg):
    older = [r for r in rows[:-2] if r['id'] > seg['covered']]
    if not older:
        return seg
    ensure(db, stage)
    summary = (history_text(seg['checkpoint'])+'\n'+excerpt(older)).strip()[-2200:]
    db.execute('UPDATE segments SET covered=?,checkpoint=? WHERE stage=? AND number=?',
               (older[-1]['id'],summary,stage,seg['number']))
    return current(db,stage)


def receipts(db,stage,number):
    items = [dict(row) for row in db.execute('''SELECT id,origin,target,task,result FROM dispatches
        WHERE parent=? AND delivered=? AND (origin<>delivered OR id IN (SELECT id FROM jobs))
        ORDER BY rowid''',(stage,number))]
    # A foreground delegate that stopped for approval has already returned a
    # denial to its parent. Deliver the final child turn separately, never
    # rewrite an archived reply or start another model request to summarize it.
    for row in db.execute('''SELECT d.id,d.origin,d.target,d.task,t.answer,s.data
            FROM resumed_receipts r JOIN dispatches d ON d.id=r.dispatch_id
            JOIN turns t ON t.id=r.turn_id AND t.stage=d.target
            LEFT JOIN turn_tools s ON s.turn_id=t.id
            WHERE d.parent=? AND r.delivered=? ORDER BY r.turn_id''',(stage,number)):
        result = dict(answer=row['answer'],steps=json.loads(row['data'] or '[]'))
        items.append(dict(id=row['id'],origin=row['origin'],target=row['target'],task=row['task'],
                          result=json.dumps(result,ensure_ascii=False),resumed=True))
    return items


def deliver_resumed(db,identifier,target,task,turn_id):
    row = db.execute('''SELECT parent FROM dispatches WHERE id=? AND target=? AND task=?
                        AND parent='project' AND delivered IS NOT NULL''',(identifier,target,task)).fetchone()
    if row:
        number = current(db,row[0])['number']
        db.execute('INSERT OR IGNORE INTO resumed_receipts VALUES(?,?,?)',(identifier,number,turn_id))


def search(db,stage,query,before=None):
    if (not isinstance(query,str) or not 1<=len(query.strip())<=100 or
            before is not None and (type(before) is not int or not 1<=before<2**63)):
        raise ValueError('请输入 1–100 字的对话关键词')
    rows = db.execute('''SELECT t.*,s.data AS steps_json,o.data AS outcome_json,
        COALESCE((SELECT MAX(number) FROM segments WHERE stage=t.stage AND start_id<t.id),1) AS segment
        FROM turns t LEFT JOIN turn_tools s ON t.id=s.turn_id
        LEFT JOIN turn_outcomes o ON t.id=o.turn_id
        WHERE t.stage=? AND (? IS NULL OR t.id<?)
        AND (instr(lower(t.question),lower(?)) OR instr(lower(t.answer),lower(?)))
        ORDER BY t.id DESC LIMIT 21''',(stage,before,before,query.strip(),query.strip()))
    items = [dict(row) for row in rows]
    more = items[19]['id'] if len(items)>20 else None
    for item in items:
        steps = item.pop('steps_json')
        if steps:
            item['steps'] = json.loads(steps)
        outcome = item.pop('outcome_json')
        if outcome:
            item['outcome'] = json.loads(outcome)
    return dict(turns=items[:20],before=more)


def operation(db, project, stage, action, args):
    db.execute('BEGIN IMMEDIATE')
    ensure(db,stage)
    seg = current(db,stage)
    if action=='archive':
        if 'query' in args:
            return search(db,stage,args['query'],args.get('before'))
        number=args.get('number')
        if type(number) is not int or not 1<=number<seg['number']:raise ValueError('未知归档段')
        boundaries=db.execute('SELECT start_id FROM segments WHERE stage=? AND number IN (?,?) ORDER BY number',(stage,number,number+1)).fetchall()
        rows=db.execute('''SELECT t.*,s.data AS steps_json,u.data AS usage_json,o.data AS outcome_json FROM turns t
                         LEFT JOIN turn_tools s ON t.id=s.turn_id LEFT JOIN turn_usage u ON t.id=u.turn_id
                         LEFT JOIN turn_outcomes o ON t.id=o.turn_id
                         WHERE t.stage=? AND t.id>? AND t.id<=? ORDER BY t.id''',
                        (stage,boundaries[0][0],boundaries[1][0]))
        turns = [dict(r) for r in rows]
        for turn in turns:
            data = turn.pop('steps_json')
            if data: turn['steps'] = json.loads(data)
            usage = turn.pop('usage_json')
            if usage: turn['usage'] = json.loads(usage)
            outcome = turn.pop('outcome_json')
            if outcome: turn['outcome'] = json.loads(outcome)
        archived = db.execute('SELECT * FROM segments WHERE stage=? AND number=?',(stage,number)).fetchone()
        return dict(number=number,turns=turns,segment=dict(archived),receipts=receipts(db,stage,number))
    rows=[dict(r) for r in db.execute('SELECT * FROM turns WHERE stage=? AND id>? ORDER BY id',(stage,seg['start_id']))]
    last=rows[-1]['id'] if rows else seg['start_id']
    if args.get('number')!=seg['number'] or args.get('last')!=last:raise ValueError('对话已更新，请刷新并核对交接')
    if action=='compress':return compact(db,stage,rows,seg)
    next_step=args.get('next','').strip()
    if not next_step or len(next_step)>1500:raise ValueError('请填写下一步，最多 1500 字')
    records=shared.operate(project,stage)['records']
    active_tasks=[dict(r) for r in db.execute('SELECT id,target,task FROM dispatches WHERE parent=? AND delivered IS NULL',(stage,))]
    recent = [r for r in rows if r['id'] > seg['covered']]
    handoff=dict(source=seg['number'],through=last,next=next_step,summary='\n'.join(filter(None,(history_text(seg['checkpoint']),excerpt(recent)))),
                 versions={r['key']:r['version'] for r in records},tasks=active_tasks)
    db.execute('INSERT INTO segments(stage,number,start_id,handoff) VALUES(?,?,?,?)',(stage,seg['number']+1,last,json.dumps(handoff,ensure_ascii=False)))
    return current(db,stage)


def dispatch(db, parent, origin, target, task, wake):
    task_id=uuid4().hex
    db.execute('INSERT INTO dispatches VALUES(?,?,?,?,?,NULL,NULL)',(task_id,parent,origin,target,task));db.commit()
    from .coordination import capture
    from reda.core.locks import Busy
    with capture() as partial:
        try:
            reply=wake(target,task,task_id)
        except Exception as exc:
            reply=dict(provider='系统',status='unverified',reason='busy' if isinstance(exc,Busy) else 'dispatch_failed',
                       answer='派单失败：'+str(exc),steps=partial.get('steps',[]))
    reply['dispatch_id'] = task_id
    db.execute('BEGIN IMMEDIATE')
    destination=current(db,parent)['number']
    db.execute('UPDATE dispatches SET result=?,delivered=? WHERE id=? AND delivered IS NULL',
               (json.dumps(reply,ensure_ascii=False),destination,task_id));db.commit()
    return reply
