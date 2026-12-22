"""V advisory scheduler. Rank alternatives for one step, without executing them."""
from decimal import Decimal
from math import isfinite

from . import boundaries, conflicts, decision, memory


def conflict_sets(frontier):
    """Group hard blockers with the same outstanding roots in a V plan.

    Each set describes prerequisites that must *all* be addressed. Unknown
    roots are not counterexamples. Evidence pairs remain in conflict_pairs.
    """
    roots = {key: [] for key in frontier['blockers']}
    for root, scope in sorted(frontier['impacts'].items()):
        for key in scope:
            if key in roots:
                roots[key].append(root)
    groups = {}
    for key, causes in roots.items():
        groups.setdefault(tuple(causes), []).append(key)
    repairs = set(frontier['repair'])
    return [dict(roots=list(group), blockers=sorted(keys),
                 verify=[k for k in group if k not in repairs],
                 repair=[k for k in group if k in repairs])
            for group, keys in sorted(groups.items())]


def _budget(budget, state):
    stop = decision.stop(state, budget)
    for row in (state, budget):
        if 'attempts' in row and type(row['attempts']) is not int:
            raise ValueError('次数必须为整数')
    limits = memory.costs(budget.get('limits', {}))
    scales = memory.costs(budget.get('scales', {}))
    spent = memory.costs(state.get('spent', {}))
    # Compute-only previews have a single natural unit. Never add raw minutes,
    # money, tokens or latency to it without an explicit normalization scale.
    if not limits and not scales:
        scales = {'compute': 1}
    remaining = {k: Decimal(str(v)) - Decimal(str(spent.get(k, 0))) for k, v in limits.items()}
    return stop, remaining, {**limits, **{k: v for k, v in scales.items() if v}}


def _price(proposal, remaining, scales):
    try:
        cost = memory.costs(proposal.get('cost'))
    except ValueError:
        return dict(reason='invalid_cost')
    if not cost.get('compute'):
        return dict(reason='missing_cost')
    over = [k for k, v in remaining.items() if Decimal(str(cost.get(k, 0))) > v]
    if over:
        return dict(reason='budget_exhausted', dimensions=over, cost=cost)
    missing = [k for k, v in cost.items() if v and not scales.get(k)]
    if missing:
        return dict(reason='missing_budget' if remaining else 'missing_scale',
                    dimensions=missing, cost=cost)
    normalized = sum(v / scales[k] for k, v in cost.items() if v)
    if not isfinite(normalized):
        return dict(reason='invalid_cost')
    return dict(cost=cost, normalized=normalized)


def _candidate(proposal, result, cards, remaining, scales, stats, rejected, context):
    ids = proposal.get('claim_ids')
    if (not isinstance(ids, list) or not ids
            or any(not isinstance(k, str) or k not in cards for k in ids)):
        return dict(reason='invalid_targets')
    targets = sorted(set(ids).intersection(result['root_causes']))
    if not targets:
        blocked = sorted(set(ids).intersection(result['blocked_by']))
        return dict(reason='blocked' if blocked else 'already_supported', blocked=blocked)

    key = proposal.get('key')
    digest = context if context is not None else proposal.get('context_digest')
    if (key, proposal['id'], digest) in rejected:
        return dict(reason='counterexample', targets=targets,
                    snapshot=result['snapshot'], context_digest=digest)
    if proposal.get('needs_input'):
        return dict(reason='missing_input', targets=targets, input_kind=proposal.get('input_kind'))
    details = _price(proposal, remaining, scales)
    if 'reason' in details:
        return details

    # Intent describes the experiment. It does not determine the claim verdict.
    # A read-only layout preview can inform an unknown, and a parts search can
    # establish repair prerequisites without clearing a known failure.
    impacts = result['impacts']
    scope = set().union(*(impacts[k] for k in targets))
    # A shared dependent is affected, but cannot be unblocked by resolving
    # only one of its outstanding roots. Keep failures separate from unknowns.
    unlockable = scope.copy()
    for root in impacts.keys() - set(targets):
        unlockable.difference_update(impacts[root])
    hard = sorted(scope.intersection(result['blockers']))
    repairs = unlockable.intersection(result['repair'])
    repair_mass = sum(cards[k]['mass'] for k in sorted(repairs))
    gain = sum(cards[k]['mass'] for k in sorted(unlockable - repairs))
    gated = (proposal.get('access') != 'read' or details['cost'].get('money', 0) > 0
             or details['cost'].get('external_calls', 0) > 0
             or proposal.get('irreversible', False) is not False)
    details.update(reason='approval_required' if gated else 'eligible',
                   targets=targets, affected=sorted(scope), unlockable=sorted(unlockable),
                   repair_mass=repair_mass, hard=bool(hard),
                   hard_blockers=hard, gain=[0, gain], risk=proposal['risk'],
                   intent=proposal['intent'], value=None, basis=stats.get(key))
    return details


def _rank(pool, reasons):
    """Use empirical value only within a fully calibrated priority tier."""
    calibrated = all(reasons[k]['basis'] for k in pool)
    for key in pool:
        reasons[key]['ranking'] = 'historical_value' if calibrated else 'cost_first'
    if calibrated:
        for key in pool:
            entry = reasons[key]
            basis = entry['basis']
            successes = basis['supported']
            if entry['intent'] == 'verify':
                successes += basis['refuted']
            probability = successes / basis['samples']
            entry['probability'] = probability
            impact = entry['gain'][1] + entry['repair_mass']
            entry['value'] = probability * impact / (entry['normalized'] + 1e-9)

    def order(key):
        entry = reasons[key]
        return (-(entry['value'] or 0), entry['normalized'], -len(entry['hard_blockers']),
                -entry['repair_mass'], -entry['gain'][1],
                ('low', 'medium', 'high').index(entry['risk']), key)

    return sorted(pool, key=order)


def plan(review, proposals, budget=None, state=None, history=None):
    """Consume decision.evaluate() and host-validated proposals, returning JSON.

    Match receipts using the current review's host context_digest, falling back
    to state or an individual host-bound proposal when the digest is absent.
    state.spent is authoritative. Optional state.invalidated names claims whose
    evidence has been invalidated since review. No input is updated in place.
    """
    state = dict(state or {})
    context = review.get('context_digest', state.pop('context_digest', None))
    result = conflicts.analyze(review, state.pop('invalidated', []))
    stop, remaining, scales = _budget(budget or {}, state)
    if not stop and review['stop'] in ('cancelled', 'tool_failed', 'attempt_limit', 'timeout',
                                       'no_gain', 'repeated_state', 'budget_exhausted'):
        stop = review['stop']
    if result['removed']:
        stop = stop or 'criteria_removed'
    if not result['root_causes']:
        stop = stop or 'satisfied'
    cards = review['cards']
    result.update(snapshot=review['snapshot'], authorized=False, ranked=[], selected=None,
                  stop=stop, reasons={}, gated=[], boundaries=boundaries.analyze(cards),
                  remaining={k: float(v) for k, v in remaining.items()})
    if stop:
        return result

    stats, rejected = memory.summarize(history or [], review['snapshot'])
    reasons = result['reasons']
    tiers = {True: [], False: []}
    for key, proposal in decision.indexed(proposals).items():
        entry = _candidate(proposal, result, cards, remaining, scales, stats, rejected, context)
        reasons[key] = entry
        if entry['reason'] == 'eligible':
            tiers[entry['hard']].append(key)
        elif entry['reason'] == 'approval_required':
            result['gated'].append(key)
    for pool in tiers.values():
        result['ranked'].extend(_rank(pool, reasons))
    result['gated'].sort(key=lambda k: (not reasons[k]['hard'], reasons[k]['normalized'], k))

    if result['gated'] and (not result['ranked'] or
                            (not tiers[True] and reasons[result['gated'][0]]['hard'])):
        result['stop'] = 'approval_required'
    elif result['ranked']:
        result['selected'] = result['ranked'][0]
    elif not proposals:
        result['stop'] = 'no_candidates'
    elif any(entry['reason'] == 'budget_exhausted' for entry in reasons.values()):
        result['stop'] = 'budget_exhausted'
    else:
        result['stop'] = 'missing_evidence'
    return result
