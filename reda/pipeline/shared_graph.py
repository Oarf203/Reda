"""Citation paths and the review obligations created by accepted changes."""
from collections import defaultdict, deque
from functools import lru_cache
import json

from reda.core.graph import path_to, predecessors


def graph(heads, refs):
    # Parallel citations to the same owner need just one witness for a return path.
    links = defaultdict(dict)
    for ref in refs:
        links[ref['stage']].setdefault(heads[ref['key']]['owner'],ref['key'])
    return links


def _paths(links, owner, target=None):
    return predecessors([owner], lambda node: links.get(node, {}).items(), target=target)


def cycle(links, stage, key, owner, *, paths=None):
    """Show the proposed edge and one shortest path back to its citing stage."""
    previous = paths(owner) if paths else _paths(links, owner, stage)
    path = path_to(previous,stage)
    if path is not None:
        return f'{stage} —[{key}]→ {owner}' + ''.join(f' —[{record}]→ {node}' for node,record in path)


def affected(key, heads, refs):
    """Propagate through declared citations, visiting each output at most once."""
    owners, readers = defaultdict(list), defaultdict(list)
    for name,record in heads.items():
        owners[record['owner']].append(name)
    for ref in refs:
        readers[ref['key']].append(ref['stage'])
    result, queue, seen = [], deque([key]), {key}
    while queue:
        changed = queue.popleft()
        for stage in readers[changed]:
            result.append([stage,changed])
            for output in owners.pop(stage,()):
                if output not in seen:
                    seen.add(output)
                    queue.append(output)
    return result


def _revision(db):
    return db.execute('SELECT coalesce(max(id),0) FROM events').fetchone()[0]


def _impact(heads, changes, stage, key):
    # Only citations present at acceptance belong to that change. Do not enlist
    # later readers or silently add an already reviewed edge back to the queue.
    for c in changes:
        if c['status']!='review' or [stage,key] not in c['affected']:
            continue
        remaining = [dict(stage=s,key=k) for s,k in c['affected'] if (s,k)!=(stage,key)]
        reachable = {tuple(pair) for pair in affected(c['key'],heads,remaining)}
        removed = [pair for pair in c['affected'] if tuple(pair) not in reachable]
        yield dict(id=c['id'],key=c['key'],removed=removed,
                   pending=[pair for pair in c['pending'] if tuple(pair) in reachable])


def overview(db, heads, refs, changes):
    """Only the project operator sees the full reason and impact of a manual unlink."""
    links, cycles = graph(heads,refs), []

    # Many citations share owners. Reuse only within this view of the project.
    @lru_cache(maxsize=64)
    def paths(owner):
        return _paths(links, owner)

    for ref in refs:
        stage,key = ref['stage'],ref['key']
        path = cycle(links,stage,key,heads[key]['owner'],paths=paths)
        if path:
            cycles.append(dict(ref,path=path,impact=list(_impact(heads,changes,stage,key))))
    extra = {}
    if cycles:
        extra.update(reference_cycles=cycles,reference_revision=_revision(db))
    history = [json.loads(row[0])['result'] for row in db.execute(
        "SELECT body FROM events WHERE action='resolve_cycle' ORDER BY id")]
    if history:
        extra['resolved_cycles'] = history
    return extra


def resolve(db, heads, refs, changes, args, reason):
    """Recheck the selected historical edge inside the same transaction as the audit."""
    stage,key = args.get('stage'),args.get('key')
    ref = next((r for r in refs if (r['stage'],r['key'])==(stage,key)),None)
    if (not ref or type(args.get('version')) is not int or ref['version']!=args['version']
            or type(args.get('revision')) is not int or _revision(db)!=args['revision']):
        raise ValueError('引用或复核记录已变化，请刷新后重新确认')
    path = cycle(graph(heads,refs),stage,key,heads[key]['owner'])
    if not path:
        raise ValueError('只能解除历史循环中的引用')
    impact = list(_impact(heads,changes,stage,key))
    db.execute('DELETE FROM refs WHERE stage=? AND key=? AND version=?',(stage,key,ref['version']))
    original = {c['id']:c['affected'] for c in changes}
    for change in impact:
        active = [pair for pair in original[change['id']] if pair not in change['removed']]
        db.execute('UPDATE changes SET affected=? WHERE id=?',(json.dumps(active),change['id']))
    return dict(reference=ref,path=path,reason=reason,impact=impact)
