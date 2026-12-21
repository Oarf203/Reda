"""Deterministic, bounded previews from trusted, in-process pure functions."""
from copy import deepcopy
from queue import Empty, Queue
from threading import Thread
from time import monotonic

from . import contracts, proposer, registry


def _merge(existing, item):
    """Count identical work once without losing cost, risk or check requirements."""
    existing['claim_ids'] = sorted(set(existing['claim_ids']) | set(item['claim_ids']))
    for dimension, value in item['cost'].items():
        existing['cost'][dimension] = max(existing['cost'].get(dimension, 0), value)
    risks = ('low', 'medium', 'high')
    existing['risk'] = max(existing['risk'], item['risk'], key=risks.index)
    for field in ('assumptions', 'constraints_ref', 'expected_effects', 'suggested_checks'):
        existing[field] = list(dict.fromkeys(existing[field] + item[field]))[:32]


def _dispatch(req, groups, generate):
    """A round has one deadline, including queue time. Never join a stuck worker."""
    limits = req['limits']
    jobs, finished = Queue(), Queue()
    for kind in groups:
        jobs.put(kind)
    deadline = monotonic() + limits['timeout_ms'] / 1000

    def worker():
        while monotonic() < deadline:
            try:
                kind = jobs.get_nowait()
            except Empty:
                return
            try:
                # Neither other workers nor the validator share these mutable objects.
                goals = deepcopy(groups[kind])
                local = deepcopy(req)
                local['goals'] = goals
                local['llm'] = [g for g in goals if g.get('via_llm')]
                if monotonic() >= deadline:
                    return
                rows = generate(kind, local, goals)
                error = None if type(rows) is list else 'invalid_plugin_result'
            except Exception:
                # Exception text can include paths, input data or model context.
                rows, error = None, 'plugin_error'
            if monotonic() < deadline:
                finished.put((kind, rows, error))

    for _ in range(min(limits['parallel'], len(groups))):
        Thread(target=worker, daemon=True, name='reda-generation').start()
    results = {}
    while len(results) < len(groups):
        try:
            kind, rows, error = finished.get(timeout=max(0, deadline - monotonic()))
        except Empty:
            break
        results[kind] = (rows, error)
    return results


def generate(req, *, plugin_generate=None, exclude_ids=()):
    """Return JSON previews only. Injection is for trusted callers, never request data."""
    req = contracts.request(req)
    rejected = []
    groups = proposer.select(req, rejected)
    limits = req['limits']
    # Raw model output and rejected goals must never reach a plugin.
    req['goals'] = []
    req['llm'] = []
    results = _dispatch(req, groups, registry.builtin if plugin_generate is None else plugin_generate)
    stats = dict(limits=limits, baseline='keep_baseline', kinds=len(groups),
                 generated=0, failed=0, timed_out=0,
                 duplicates=sum(r['reason'] == 'duplicate_goal' for r in rejected))
    batches = []
    # Always consume in goal order, regardless of thread completion order.
    for kind, goals in groups.items():
        rows, error = results.get(kind, (None, 'timeout'))
        if error:
            stats['timed_out' if error == 'timeout' else 'failed'] += 1
            rejected.append(dict(kind=kind, reason=error))
            continue
        if not rows:
            rejected.append(dict(kind=kind, reason='no_candidates'))
            continue
        stats['generated'] += len(rows)
        batch = {}
        # k caps distinct previews. A later row can still cover a retained action.
        for index, row in enumerate(rows[:256]):
            try:
                item = contracts.proposal(row, kind, req, goals)
            except ValueError as exc:
                rejected.append(dict(kind=kind, index=index, reason=str(exc)))
                continue
            if item['id'] in exclude_ids:
                rejected.append(dict(kind=kind, reason='already_checked', id=item['id']))
                continue
            if item['id'] in batch:
                _merge(batch[item['id']], item)
                stats['duplicates'] += 1
                rejected.append(dict(kind=kind, index=index, reason='duplicate'))
            elif len(batch) >= limits['k']:
                rejected.append(dict(kind=kind, index=index, reason='plugin_limit'))
            else:
                batch[item['id']] = item
        if len(rows) > 256:
            rejected.append(dict(kind=kind, reason='plugin_limit', count=len(rows)-256))
        batches.append(list(batch.values()))

    # One per mechanism before filling the remaining slots. CABA owns ranking.
    proposals = []
    for index in range(limits['k']):
        for batch in batches:
            if index >= len(batch):
                continue
            item = batch[index]
            if len(proposals) < limits['top']:
                proposals.append(item)
            else:
                rejected.append(dict(kind=item['actions'][0]['type'], reason='top_limit',
                                     id=item['id']))
    stats.update(accepted=len(proposals), rejected=len(rejected))
    return dict(proposals=proposals, rejected=rejected, stats=stats)
