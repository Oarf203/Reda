"""Typed transcript references. No text matching, authorization or tool execution."""
import json

PARENTS = ('answered_turn','approved_turn','resumed_from')


def identifier(value):
    return isinstance(value, str) and 0 < len(value) <= 128 and value.isprintable()


def prior_count(db, turn, schema):
    """New continuations store their inherited boundary before the runner mutates it."""
    outcome, steps = turn.get('outcome',{}), turn.get('steps',[])
    if 'prior_steps' in outcome:
        count = outcome['prior_steps']
        return count if type(count) is int and 0 <= count <= len(steps) else len(steps)
    previous = next((outcome[k] for k in PARENTS if k in outcome),None)
    if previous is None:
        return 0
    if type(previous) is not int or not 0 < previous < turn['id'] or 'turn_tools' not in schema:
        return len(steps)
    row = db.execute("""SELECT s.data FROM turns t LEFT JOIN turn_tools s ON s.turn_id=t.id
                        WHERE t.stage=? AND t.id=?""", (turn['stage'], previous)).fetchone()
    if not row:
        return len(steps)
    try:
        prior = json.loads(row[0] or '[]')
    except (ValueError, TypeError, RecursionError):
        return len(steps)
    if not isinstance(prior,list):
        return len(steps)
    # Old question frames can replace the paused step with its answer. Do not
    # count a matching earlier receipt again even if an earlier step changed.
    return max((i for i,(a,b) in enumerate(zip(prior,steps),1) if a == b), default=0)


def fresh(steps, count):
    for n, step in enumerate(steps,1):
        if n <= count or step.get('reused'):
            continue
        result = step.get('result')
        if not isinstance(result,dict) or result.get('reused') or result.get('replayed'):
            continue
        yield n, step, result


def issued(steps, count):
    """Only typed tool receipts can identify a dispatch's originating turn."""
    for n, step, result in fresh(steps, count):
        name, status = step.get('tool'), step.get('status')
        if name in ('delegate','followup_task') and identifier(result.get('dispatch_id')):
            yield n, result['dispatch_id'], result.get('stage_key'), False
        elif name=='delegate_background' and status=='queued' and identifier(result.get('id')):
            yield n, result['id'], result.get('target'), True
        elif name in ('delegate_parallel','schedule_stages') and status in ('queued','partial'):
            items = result.get('items')
            for item in items if isinstance(items,list) else ():
                if (isinstance(item,dict) and item.get('status')=='queued' and not item.get('reused')
                        and not item.get('replayed') and identifier(item.get('id'))):
                    yield n, item['id'], item.get('target'), True


def index(db, turn_id, outcome, steps):
    """Store hints in the same transaction as the source. Every hit is rechecked on read."""
    db.execute("""CREATE TABLE IF NOT EXISTS turn_refs(
        kind TEXT, ref TEXT, turn_id INTEGER, PRIMARY KEY(kind,ref,turn_id)) WITHOUT ROWID""")
    refs = {('indexed','')}
    refs.update(('sent', key) for _,key,_,_ in issued(steps,outcome.get('prior_steps',0)))
    if identifier(outcome.get('dispatch_id')):
        refs.add(('received',outcome['dispatch_id']))
    refs.update(('continuation',str(outcome[k])) for k in PARENTS if type(outcome.get(k)) is int)
    db.executemany('INSERT OR IGNORE INTO turn_refs VALUES(?,?,?)',
                   ((kind,key,turn_id) for kind,key in refs))
