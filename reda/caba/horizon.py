"""AA-25..28. Optional, offline, single-unit experiment planning for Z and PCB.

Only the first step is actionable for review. Later steps assume fresh support
for their prerequisites. No step changes evidence or grants authorization.
"""
from decimal import Decimal, localcontext
from functools import lru_cache
from graphlib import TopologicalSorter
from math import isfinite

from . import conflicts, decision, planner


def _amount(value):
    if (type(value) not in (int, float) or value < 0
            or (type(value) is float and not isfinite(value))):
        raise ValueError('成本、权重和预算须为有限非负数字')
    return Decimal(str(value))


def _index(rows):
    if not isinstance(rows, list) or any(not isinstance(r, dict) or 'id' not in r for r in rows):
        raise ValueError('需要带 id 的对象列表')
    return decision.indexed(rows)


def _refs(keys, cells, *, required=False):
    if (not isinstance(keys, list) or (required and not keys)
            or any(not isinstance(k, str) or k not in cells for k in keys)):
        raise ValueError('需要有效的判据编号列表')
    return sorted(set(keys))


def _graph(claims):
    cells = _index(claims)
    graph = {}
    for k, row in sorted(cells.items()):
        if (type(row.get('hard', True)) is not bool
                or row.get('status', 'unknown') not in ('unknown', 'supported', 'refuted')):
            raise ValueError('判据 hard 或 status 无效')
        _amount(row.get('mass', 1))
        graph[k] = _refs(row.get('requires', []), cells)
    # Include self so a change to either the target or any ancestor invalidates it.
    ancestors = {}
    for k in TopologicalSorter(graph).static_order():
        ancestors[k] = {k}.union(*(ancestors[p] for p in graph[k]))
    return cells, graph, ancestors


def invalidate(claims, changed):
    """Return changed IDs and all their dependents, leaving claims untouched."""
    cells, _, ancestors = _graph(claims)
    seeds = set(_refs(changed, cells))
    return sorted(k for k, scope in ancestors.items() if seeds & scope)


def _replay(history, snapshot, tests, targets, ancestors):
    """Replay host records in order. A change forgets only affected trials."""
    signs, changed = {}, set()
    for row in history:
        if not isinstance(row, dict):
            raise ValueError('历史记录须为对象')
        if row.get('snapshot') != snapshot:
            continue
        if 'invalidated' in row:
            seeds = set(_refs(row['invalidated'], ancestors))
            changed.update(seeds)
            for key in list(signs):
                if any(ancestors[k] & seeds for k in targets[key]):
                    del signs[key]
            continue
        key = row.get('experiment_id', row.get('proposal_id', row.get('id')))
        if not snapshot or not isinstance(key, str) or key not in tests:
            continue
        # Never broaden a V receipt to a different method or host context.
        if any(row.get(f) != tests[key].get(f) for f in ('key', 'context_digest')):
            continue
        if 'claim_ids' in row:
            ids = row['claim_ids']
            if (not isinstance(ids, list) or not all(isinstance(k, str) for k in ids)
                    or set(ids) != set(targets[key])):
                continue
        outcome = row.get('outcome')
        if outcome in ('failed', 'refuted', 'supported'):
            signs.setdefault(key, set()).add('supported' if outcome == 'supported' else 'failed')
    return changed, sorted(k for k, outcomes in signs.items() if outcomes == {'failed'})


def _frontier(cells, graph, changed):
    # Adapt the compact contract to V's dependency walk, without manufacturing
    # evidence, provenance or physical counterexamples for a status-only input.
    cards = {}
    for k in graph:
        row = cells[k]
        claim = dict(requires=graph[k], target=None, criterion=None, condition=None)
        cards[k] = dict(claim=claim, hard=row.get('hard', True), verdict=row.get('status', 'unknown'))
    review = dict(cards=cards, changed=[], removed=[], evidence_log=[], snapshot='')
    return conflicts.analyze(review, changed)


def _number(value):
    if value == int(value):
        return int(value)
    result = float(value)
    if not isfinite(result):
        raise ValueError('累计数值超过浮点数范围')
    return result


def _search(available, needs, masses, hard, priority, budget):
    """Keep one deterministic prefix for each coverage and remaining test pool.

    A beam bounds large instances. Never count an experiment twice, even if
    only some targets were ready when it was selected.
    """
    # Independent, disjoint tests that all fit have no trade-offs to search.
    # Check disjointness before adding masks, since shared bits would carry.
    if not any(needs.values()):
        seen = 0
        for _, targets, _ in available:
            if seen & targets:
                break
            seen |= targets
        else:
            total = sum(price for _, _, price in available)
            if total <= budget:
                return available, total, False

    unit = next(iter(masses.values())) if len(set(masses.values())) == 1 else None

    @lru_cache(maxsize=4096)
    def weight(mask):
        if unit is not None:
            return unit * mask.bit_count()
        total = Decimal(0)
        while mask:
            bit = mask & -mask
            total += masses[bit]
            mask ^= bit
        return total

    @lru_cache(maxsize=4096)
    def ready(done):
        return sum(bit for bit, parents in needs.items() if not parents & ~done) & ~done

    def score(state):
        done, _, cost, path = state
        return (-weight(done & hard), -(done & hard).bit_count(),
                -weight(done & priority), -weight(done), -done.bit_count(),
                cost, len(path), path)

    best = (0, 0, Decimal(0), ())
    current = [best]
    width = 1024 if len(available) <= 10 else max(4, 2048 // len(available))
    truncated = False
    while current:
        following = {}
        for done, used, cost, path in current:
            eligible = ready(done)
            for i, (_, targets, price) in enumerate(available):
                new = targets & eligible
                if not new or used & (1 << i) or cost + price > budget:
                    continue
                state = (done | new, used | (1 << i), cost + price, path + (i,))
                previous = following.get(state[:2])
                if previous is None or state[3] < previous[3]:
                    following[state[:2]] = state
        if not following:
            break
        truncated |= len(following) > width
        current = sorted(following.values(), key=score)[:width]
        best = min(best, current[0], key=score)

    steps, done = [], 0
    for i in best[3]:
        key, targets, price = available[i]
        new = targets & ready(done)
        steps.append((key, new, price))
        done |= new
    return steps, best[2], truncated


def schedule(claims, experiments, budget, *, history=(), snapshot='') -> dict:
    """Plan a conditional sequence under one remaining, nonnegative budget.

    Claims: id, requires=[], hard=True, status='unknown', mass=1.
    Experiments: id, claim_ids, cost. Use stable IDs within a snapshot.
    History (oldest first): {snapshot, experiment_id, outcome} or
    {snapshot, invalidated: [claim_id, ...]} for changes since the supplied
    verdicts were evaluated. Only an exact nonempty snapshot
    can exclude a failed/refuted experiment. Supported and refuted receipts
    together are inconclusive. History never charges the remaining budget.

    selected is the next ID or None. sequence lists IDs and steps details the
    conditional targets. gain is a coverage interval, never a probability.
    root_causes, repair, verify and blockers always describe the input state.
    Prefer hard coverage by mass then count, prerequisites of hard claims,
    total coverage, lower cost and shorter plans, in that order. If truncated
    is true, some candidate prefixes were pruned and optimality is unknown.
    """
    if not isinstance(snapshot, str) or (snapshot and not snapshot.strip()):
        raise ValueError('快照应为字符串')
    cells, graph, ancestors = _graph(claims)
    tests = _index(experiments)
    targets = {key: _refs(row.get('claim_ids'), cells, required=True) for key, row in tests.items()}
    prices = {key: _amount(row.get('cost')) for key, row in tests.items()}
    limit = _amount(budget)
    changed, failures = _replay(history, snapshot, tests, targets, ancestors)
    frontier = _frontier(cells, graph, changed)
    stale = set(frontier['invalidated'])
    status = {k: 'unknown' if k in stale else row.get('status', 'unknown') for k, row in cells.items()}
    bits = {k: 1 << i for i, k in enumerate(sorted(cells)) if status[k] != 'supported'}

    def mask(keys):
        return sum(bits.get(k, 0) for k in keys)

    def names(value):
        return [k for k, bit in bits.items() if value & bit]

    # Refuted claims are repair work. A proposed inspection cannot remove a
    # known failure and make its dependents ready in the same preview.
    repairs = {k for k in bits if status[k] == 'refuted'}
    needs = {bit: mask(ancestors[k] - {k}) for k, bit in bits.items()
             if not (ancestors[k] - {k}) & repairs}
    hard = mask(frontier['blockers'])
    priority = mask(set().union(*(ancestors[k] for k in frontier['blockers'])))
    masses = {bit: _amount(cells[k].get('mass', 1)) for k, bit in bits.items()}
    reachable = sum(needs)
    available = []
    for k, ids in targets.items():
        active = mask(ids) & reachable
        if active and k not in failures:
            available.append((k, active, prices[k]))
    available.sort(key=lambda row: (not (row[1] & priority), row[2], row[0]))
    # Preserve the smallest subnormal even when mixed with a large integer.
    with localcontext() as ctx:
        ctx.prec = max(x.adjusted() for x in (limit, *prices.values(), *masses.values(), Decimal(1))) + 330
        chosen, total, truncated = _search(available, needs, masses, hard, priority, limit)
        steps = []
        for key, new, price in chosen:
            ids = names(new)
            prerequisites = set().union(*(ancestors[k] - {k} for k in ids))
            gain = sum(masses[bits[k]] for k in ids if k not in repairs)
            repair_mass = sum(masses[bits[k]] for k in ids if k in repairs)
            steps.append(dict(id=key, claim_ids=ids, cost=_number(price),
                              requires=names(mask(prerequisites)), hard=bool(new & priority),
                              repair=sorted(repairs.intersection(ids)),
                              gain=[0, _number(gain)], repair_mass=_number(repair_mass)))
        remaining = _number(limit - total)

    stop = None
    if not steps:
        if not frontier['root_causes']:
            stop = 'satisfied'
        elif not tests:
            stop = 'no_candidates'
        elif any(cost > limit and ids & mask(frontier['root_causes']) for _, ids, cost in available):
            stop = 'budget_exhausted'
        else:
            stop = 'missing_evidence'
    sequence = [step['id'] for step in steps]
    return dict(snapshot=snapshot, authorized=False, selected=sequence[0] if sequence else None,
                sequence=sequence, steps=steps, total_cost=_number(total), remaining=remaining,
                stop=stop, truncated=truncated, failure_memory=failures,
                conflict_sets=planner.conflict_sets(frontier),
                **{k: frontier[k] for k in ('root_causes', 'verify', 'repair', 'blocked_by',
                                            'blockers', 'hard_failures', 'hard_failure_count',
                                            'impacts', 'invalidated')})
