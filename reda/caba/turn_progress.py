"""AF-09/10. Replay turn-local observations for scheduling only.

No claim verdict, engineering verification or permission follows from progress.
"""
from reda.core.digest import fingerprint
from reda.core.security import classify
from . import decision


# Keep page ranges, offsets, fragments, content hashes and revisions. Handles
# and timing can change even when the host returns the exact same observation.
_VOLATILE = frozenset({
    'query_id', 'from_query_id', 'evidence_id', 'input_digest', 'call_id', 'tool_call_id',
    'cursor', 'next', 'cached', 'reused', 'reused_from', 'attempts', 'ms',
    'time', 'time_ms', 'at', 'ts', 'timestamp', 'timestamp_ms', 'created', 'updated',
    'created_at', 'updated_at', 'started_at', 'finished_at', 'elapsed', 'elapsed_ms',
    'elapsed_s', 'duration', 'duration_ms', 'duration_s', 'latency_ms',
})
_FAILED = frozenset({
    'error', 'failed', 'fail', 'stale', 'timeout', 'timed_out', 'cancelled',
    'denied', 'skipped', 'no_match', 'not_found',
})
_REDIRECT = 2
_STOP = 4


def _stable(value):
    if isinstance(value, dict):
        return {k: _stable(v) for k, v in value.items() if k not in _VOLATILE}
    if isinstance(value, (list, tuple)):
        return [_stable(v) for v in value]
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _scope(tool, step, data):
    targets = step.get('targets') or step.get('target')
    if not targets:
        targets = [step.get(k, data.get(k)) for k in ('file', 'key', 'path', 'ref', 'stage')]
    query = step.get('query', '')
    if tool == 'board_query' and isinstance(query, str):
        query = query.strip().casefold()  # Same identity as EngineeringSnapshot.query.
    return tool, fingerprint([targets, query])


def _failed(data):
    return 'error' in data or str(data.get('status', data.get('state'))).lower() in _FAILED


def _written(tool, status, data):
    # Permission classes also cover temporary device lookups. A no-op repair
    # and a lookup must still converge. A saved SVG remains an unverified draft.
    if tool in ('find_device', 'find_devices') or data.get('changed') is False:
        return False
    if tool == 'draw_draft' and status == 'unverified':
        return bool(data.get('file') and data.get('sha256'))
    return (status in ('completed', 'ok', 'done', 'pass', 'passed', 'saved', 'draft',
                       'success', 'written', 'proposed', 'closed', 'applied')
            and (classify(tool) in ('note', 'project', 'copy', 'restore', 'share')
                 or tool in ('review_output', 'resume_change')))


def _pending(data):
    # A compact receipt may list the same gaps under several headings. Use
    # the largest reported count per scope, without inferring claim coverage.
    counts = [0]
    if isinstance(data.get('changes'), list):
        counts.append(sum(isinstance(row, dict) and row.get('status') in ('proposed', 'review')
                          for row in data['changes']))
    for row in (data, data.get('counts')):
        if isinstance(row, dict):
            for key in ('unresolved', 'pending', 'pending_queries', 'missing', 'unknown',
                        'blockers', 'questions', 'gaps', 'issues', 'failures', 'open_change_count'):
                value = row.get(key)
                if isinstance(value, (list, dict)):
                    counts.append(len(value))
                elif type(value) is int and 0 <= value <= 2**31-1:
                    counts.append(value)
    return max(counts)


def _period(trail, stagnant):
    """Shortest repeated suffix whose entire second copy made no progress."""
    for size in range(1, min(stagnant, len(trail)//2) + 1):
        if trail[-size:] == trail[-2*size:-size]:
            return size
    return 0


def assess(steps) -> dict:
    """Replay chronological record_step rows, including one-based reuse links.

    new_evidence is 0/1 for the last receipt. evidence_count counts distinct
    observations this turn. unresolved sums the latest reported gaps per tool
    and target, with at least one for a failed scope. Only the trailing run
    without a new observation or successful write can trigger intervention.
    """
    seen, pending, trail = set(), {}, []
    stagnant = reused = errors = last_write = new = 0
    for step in steps:
        tool = step['tool']
        result = step.get('result')
        data = result if isinstance(result, dict) else {}
        status = str(step.get('status', data.get('status', data.get('state', 'completed')))).lower()
        new = 0
        if step.get('reused') is True:
            reused += 1
            source = step.get('reused_from')
            if type(source) is int and 1 <= source <= len(trail):
                trail.append(trail[source-1])
            else:
                trail.append((tool, None))
            stagnant += 1
            continue

        scope = _scope(tool, step, data)
        failed = status in _FAILED or _failed(data)
        if tool == 'find_devices' and isinstance(data.get('results'), list):
            # A batch can complete with only failures, or with the same hits
            # and changing errors. Only successful rows add observations.
            hits = [r for r in data['results'] if isinstance(r, dict) and not _failed(r)]
            failed = failed or not hits
            result = dict(results=hits, devices=data.get('devices'), conflicts=data.get('conflicts'))
        if failed:
            errors += 1
            pending[scope] = max(1, _pending(data), pending.get(scope, 0))
            trail.append((scope, None))
            stagnant += 1
            continue

        value = _stable(result)
        token = (scope, fingerprint(value))
        trail.append(token)
        pending[scope] = _pending(data)
        if value not in (None, '', [], {}) and token not in seen:
            seen.add(token)
            new = 1
        if _written(tool, status, data):
            last_write = len(trail)
            stagnant = 0
        else:
            stagnant = 0 if new else stagnant + 1

    cycle = _period(trail[last_write:], stagnant)
    state = dict(stagnant=stagnant)
    action, reason = 'continue', 'progress' if trail and not stagnant else 'observing'
    if decision.stop(state, dict(stagnant=_STOP)):
        action, reason = 'stop', 'no_gain'
    elif decision.stop(state, dict(stagnant=_REDIRECT)):
        action, reason = 'redirect', 'no_gain'
    if cycle and action != 'continue':
        reason = 'repeated_state'
    return dict(action=action, reason=reason, new_evidence=new, evidence_count=len(seen),
                unresolved=sum(pending.values()), stagnant=stagnant, cycle_length=cycle,
                reused=reused, errors=errors, authorized=False)
