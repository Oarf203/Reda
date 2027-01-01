"""Bounded, read-only transcript views. The model's full conversation uses snapshot()."""
from contextlib import contextmanager
import json
import sqlite3

from reda.core.arguments import reject_if, require
from reda.core import security
from reda.core.database import session
from reda.core.digest import policy_digest
from reda.core.jsonio import unique_object
from reda.core.paths import linked
from reda.pipeline import catalog
from . import action_claims, review_status, turn_evidence

PAGE_SIZE = 20
MAX_ID = 2**53 - 1  # JS safe integer, also safely inside SQLite's signed INTEGER.


def positive(value):
    return type(value) is int and 0 < value <= MAX_ID


def history_id(project):
    """Scope cursors to a project/database instance, independent of new appends."""
    path = project / '.pipeline' / 'conversations.sqlite3'
    def identity(p):
        info = p.stat()
        return info.st_dev, info.st_ino, getattr(info, 'st_birthtime_ns', None)
    reject_if(linked(path.parent) or linked(path) or path.resolve() != path, '会话库路径无效')
    return policy_digest([security.key(project), identity(project), identity(path), security.control()[0]])


@contextmanager
def reader(project, stage, payload):
    reject_if(stage not in ('project', *catalog.ids(project)) or not isinstance(payload, dict), '无效的会话或工序')
    path = project / '.pipeline' / 'conversations.sqlite3'
    if not path.is_file():
        reject_if('history_id' in payload, '会话已变化，请重新打开')
        yield None, None
        return
    identity = history_id(project)
    reject_if(payload.get('history_id', identity) != identity, '会话已变化，请重新打开')
    with session(path, readonly=True) as db:
        db.row_factory = sqlite3.Row
        db.execute('BEGIN')
        yield db, identity
    # Release SQLite's transcript read lock before checking the policy epoch.
    reject_if(history_id(project) != identity, '会话已变化，请重新打开')


def tables(db):
    return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")} if db else set()


def readable_stages(project, owner):
    # No additional approval prompts, reads or grants for hidden/restricted stages.
    path = security.key(project)
    with security.database() as db:
        return {stage for stage in ('project', *catalog.ids(project))
                if stage == owner or security.verdict(db, path, stage, 'read') == 'allow'}


def protect(turns, allowed):
    """A parent receipt can embed a copy of a now restricted child answer."""
    def visible(value):
        return isinstance(value,str) and value in allowed

    for turn in turns:
        for step in turn.get('steps',[]):
            name, data = step.get('tool'),step.get('result')
            if not isinstance(data,dict):
                continue
            hidden = False
            if name in ('delegate','followup_task') and ('dispatch_id' in data or 'stage_key' in data):
                hidden = not visible(data.get('stage_key'))
            elif name in ('delegate_background','job_result'):
                hidden = not visible(data.get('target'))
            elif name in ('delegate_parallel','schedule_stages'):
                hidden = any(not isinstance(item,dict) or not visible(item.get('target'))
                             for key in ('items','jobs') if isinstance(data.get(key),list) for item in data[key])
            if hidden:
                step['result'] = dict(hidden=True, note='关联工序暂不可用')


def annotate(view, rows):
    marker = review_status.progress_marker(rows) if rows is not None else None
    for turn in view['turns']:
        if flag := action_claims.history_flag(turn):
            turn['history_flag'] = flag
        elif review_status.progress_changed(turn, rows, marker):
            turn['history_flag'] = 'progress_changed'
    return view


def display(view, project, stage):
    from reda.pipeline.progress import reviewed_states
    return annotate(view, reviewed_states(project) if stage == 'project' else None)


def decode(raw, kind):
    try:
        data = json.loads(raw,object_pairs_hook=unique_object)
    except (TypeError, ValueError, RecursionError):
        return None
    return data if isinstance(data, kind) else None


def _rows(db, schema, stage, first, last):
    """Only join metadata tables actually present in this view of the thread."""
    columns, joins = ['t.*'], []
    for field in ('usage', 'tools', 'outcomes'):
        if 'turn_' + field in schema:
            columns.append(f'{field}.data AS {field}_json')
            joins.append(f'LEFT JOIN turn_{field} {field} ON {field}.turn_id=t.id')
    if {'team_turns', 'team_usage'} <= schema:
        columns.extend(['g.tokens AS team_tokens', 'g.gap AS team_gap'])
        joins.append('LEFT JOIN team_turns tt ON tt.turn=t.id LEFT JOIN team_usage g ON g.id=tt.team')
    query = f"SELECT {','.join(columns)} FROM turns t {' '.join(joins)} WHERE t.stage=? AND t.id>=?"
    args = (stage,first)
    if last is not None:
        query += ' AND t.id<=?'
        args += (last,)
    return (dict(row) for row in db.execute(query + ' ORDER BY t.id', args))


def _team_usage(turn):
    total, gap = turn.pop('team_tokens', None), turn.pop('team_gap', None)
    if total is not None and 'usage' in turn:
        turn['usage']['team_tokens'] = None if gap else total


def transcript(db, stage, after, through=None):
    """Read full turns from an initialized store. Archived usage is per turn."""
    schema = {'turn_tools','turn_outcomes','turn_usage'}
    fields = [('tools','steps'), ('usage','usage'), ('outcomes','outcome')]
    if through is None:
        schema.update(('team_turns', 'team_usage'))
        fields[:2] = reversed(fields[:2])
    turns = list(_rows(db, schema, stage, after+1, through))
    for turn in turns:
        for field,key in fields:
            if raw := turn.pop(field+'_json'):
                turn[key] = json.loads(raw)
        _team_usage(turn)
    return turns


def load(db, schema, stage, first, last):
    """Materialize at most the requested range, tolerating pre-outcomes databases."""
    result = []
    for turn in _rows(db, schema, stage, first, last):
        for field, key, kind in (('tools','steps',list), ('outcomes','outcome',dict), ('usage','usage',dict)):
            raw = turn.pop(field+'_json', None)
            if raw is None:
                continue
            value = decode(raw, kind)
            if value is None or (key == 'steps' and any(not isinstance(s,dict) for s in value)):
                turn['incomplete'] = True
                if key=='outcome':
                    turn['inherited'] = None
            else:
                turn[key] = value
        _team_usage(turn)
        if turn.get('steps'):
            if 'inherited' not in turn:
                turn['inherited'] = turn_evidence.prior_count(db,turn,schema)
            if turn['inherited'] is None:
                turn['incomplete'] = True
            if items := turn_evidence.deliveries(turn):
                turn['deliveries'] = items
            if turn['inherited']==0:
                turn.pop('inherited')
        result.append(turn)
    return result


def segment_for(db, schema, stage, turn_id):
    if 'segments' not in schema:
        return 1
    return db.execute('SELECT coalesce(max(number),1) FROM segments WHERE stage=? AND start_id<?',
                      (stage, turn_id)).fetchone()[0]


def bounds(db, schema, stage, number):
    segment = dict(stage=stage, number=1, start_id=0, handoff='', covered=0, checkpoint='')
    upper = MAX_ID
    if 'segments' in schema:
        row = db.execute('SELECT * FROM segments WHERE stage=? AND number=?', (stage, number)).fetchone()
        if row:
            segment.update(dict(row))
        after = db.execute('SELECT start_id FROM segments WHERE stage=? AND number>? ORDER BY number LIMIT 1',
                           (stage, number)).fetchone()
        if after:
            upper = after[0]
    reject_if(not positive(number) or number != segment['number'], '未知会话段')
    return segment, upper


def window(db, schema, stage, number, args, identity):
    require(positive(number), '未知会话段')
    segment, upper = bounds(db, schema, stage, number)
    start = segment['start_id']
    if 'before' in args or 'through' in args:
        before, through = args.get('before'), args.get('through')
        reject_if(not positive(before) or not positive(through) or not start < before <= through <= upper
                  or 'turns' not in schema or not identity or identity != args.get('history_id')
                  or not all(db.execute('SELECT 1 FROM turns WHERE stage=? AND id=?', (stage, i)).fetchone()
                             for i in {before, through}), '对话分页位置已失效，请重新打开')
        upper = before - 1
    else:
        through = None
    ids = [r[0] for r in db.execute("""SELECT id FROM turns
            WHERE stage=? AND id>? AND id<=? ORDER BY id DESC LIMIT ?""",
            (stage, start, upper, PAGE_SIZE+1))] if 'turns' in schema else []
    more = len(ids) > PAGE_SIZE
    ids = ids[:PAGE_SIZE]
    if args.get('directory') is True:
        tools = ('EXISTS(SELECT 1 FROM turn_tools s WHERE s.turn_id=t.id)'
                 if 'turn_tools' in schema else '0')
        rows = db.execute(f"""SELECT t.id,t.created,substr(t.question,1,64) AS question,
                    length(t.question)>64 AS clipped,{tools} AS has_steps FROM turns t
                    WHERE t.stage=? AND t.id BETWEEN ? AND ? ORDER BY t.id DESC""",
                    (stage,ids[-1],ids[0])) if ids else ()
        return dict(stage=stage, number=number, history_id=identity, items=[dict(r) for r in rows],
                    through=through or (ids[0] if ids else start), before=ids[-1] if more else None)
    turns = load(db, schema, stage, ids[-1], ids[0]) if ids else []
    return dict(number=number, segment=segment, turns=turns, history_id=identity,
                through=through or (ids[0] if ids else start), before=ids[-1] if more else None)


def receipts(db, schema, stage, number, allowed, cursor=None):
    """Page the two kinds of delivery separately, preserving their original order."""
    reject_if(cursor is not None and not (isinstance(cursor, list) and len(cursor)==2
              and type(cursor[0]) is int and cursor[0] in (0, 1) and positive(cursor[1])), '回执分页位置无效')
    if 'dispatches' not in schema:
        return dict(receipts=[], receipt_before=None)
    bucket, before = cursor or (1, MAX_ID)
    marks = ','.join('?' for _ in allowed)
    rows = []
    if bucket and {'resumed_receipts','turns'} <= schema:
        rows = list(db.execute(f"""SELECT 1,r.turn_id,d.id FROM resumed_receipts r
            JOIN dispatches d ON d.id=r.dispatch_id JOIN turns t ON t.id=r.turn_id AND t.stage=d.target
            WHERE d.parent=? AND r.delivered=? AND r.turn_id<? AND d.target IN ({marks})
            ORDER BY r.turn_id DESC LIMIT ?""", (stage, number, before, *allowed, PAGE_SIZE+1)))
    if len(rows) <= PAGE_SIZE:
        jobs = ' OR d.id IN (SELECT id FROM jobs)' if 'jobs' in schema else ''
        rows.extend(db.execute(f"""SELECT 0,d.rowid,d.id FROM dispatches d WHERE d.parent=? AND d.delivered=?
            AND d.rowid<? AND (d.origin<>d.delivered{jobs}) AND d.target IN ({marks})
            ORDER BY d.rowid DESC LIMIT ?""", (stage, number, MAX_ID if bucket else before, *allowed, PAGE_SIZE+1-len(rows))))
    earlier = list(rows[PAGE_SIZE-1][:2]) if len(rows)>PAGE_SIZE else None
    items = []
    for resumed, pos, key in reversed(rows[:PAGE_SIZE]):
        item = dict(db.execute('SELECT id,origin,target,task,result FROM dispatches WHERE id=?', (key,)).fetchone())
        if resumed:
            turn, = load(db, schema, item['target'], pos, pos)
            item.update(resumed=True, turn_id=pos, result=json.dumps(dict(answer=turn['answer'],
                        steps=turn.get('steps', [])), ensure_ascii=False))
        items.append(item)
    return dict(receipts=items, receipt_before=earlier)


def search(db, schema, stage, args, identity):
    query, before = args['query'], args.get('before', MAX_ID)
    require(isinstance(query, str) and 1 <= len(query.strip()) <= 100 and positive(before), '请输入 1–100 字的对话关键词')
    text = query.strip()
    ids = [r[0] for r in db.execute("""SELECT id FROM turns WHERE stage=? AND id<?
             AND (instr(lower(question),lower(?)) OR instr(lower(answer),lower(?)))
             ORDER BY id DESC LIMIT ?""", (stage, before, text, text, PAGE_SIZE+1))] if 'turns' in schema else []
    turns = []
    for i in ids[:PAGE_SIZE]:
        turn, = load(db, schema, stage, i, i)
        turns.append(dict(turn, segment=segment_for(db, schema, stage, i)))
    return dict(turns=turns, history_id=identity, before=ids[PAGE_SIZE-1] if len(ids)>PAGE_SIZE else None)


def page(project, stage, args):
    with reader(project, stage, args) as (db, identity):
        if args.get('directory') is True:
            reject_if(set(args)-{'number','history_id','through','before','directory'}, '无效的目录请求')
            return window(db, tables(db), stage, args.get('number'), args, identity)
        allowed = readable_stages(project,stage)
        schema = tables(db)
        if 'query' in args:
            view = search(db, schema, stage, args, identity)
        else:
            number = args.get('number')
            if 'receipt_before' in args:
                reject_if(not positive(number) or not identity or args.get('history_id') != identity, '回执分页位置无效')
                bounds(db, schema, stage, number)
                view = dict(number=number, history_id=identity, turns=[])
            else:
                view = window(db, schema, stage, number, args, identity)
            if 'before' not in args:
                view.update(receipts(db, schema, stage, number, allowed,
                                     args.get('receipt_before')))
        protect(view['turns'],allowed)
    return display(view, project, stage)
