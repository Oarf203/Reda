"""Pure receipt replay. The host owns method keys, context digests and spending."""
from collections import Counter, defaultdict

from . import decision


def costs(values):
    if not isinstance(values, dict) or set(values).difference(decision.RESOURCES):
        raise ValueError('未知成本维度')
    return {key: decision.resource(key, value) for key, value in values.items()}


def summarize(history, snapshot):
    """Group trials by stable method, keeping exact failures local to a context.

    Replayed rows for the same trial cannot increase its weight. Contradictory
    results count as inconclusive. Historical costs are descriptive only.
    """
    trials = {}
    for row in history:
        key = row.get('key')
        identity = (key, row.get('snapshot'), row.get('context_digest'), row.get('proposal_id'))
        if not all(isinstance(v, str) and v.strip() for v in identity):
            continue
        outcome = row.get('outcome')
        if outcome not in ('supported', 'refuted', 'unknown'):
            continue
        # An inconclusive retry cannot retract a confirmed counterexample.
        signs, cost = trials.setdefault(identity, (set(), Counter()))
        if outcome != 'unknown':
            signs.add(outcome)
        cost |= Counter(costs(row['cost']))

    methods = defaultdict(Counter)
    totals = defaultdict(Counter)
    rejected = set()
    for (key, version, context, proposal_id), (signs, cost) in trials.items():
        outcome = next(iter(signs)) if len(signs) == 1 else 'unknown'
        methods[key][outcome] += 1
        totals[key].update(cost)
        if outcome == 'refuted' and version == snapshot:
            rejected.add((key, proposal_id, context))
    stats = {}
    for key, counts in methods.items():
        n = sum(counts.values())
        stats[key] = dict(samples=n, supported=counts['supported'], refuted=counts['refuted'],
                          unknown=counts['unknown'],
                          mean_cost={k: v / n for k, v in totals[key].items()})
    return stats, rejected
