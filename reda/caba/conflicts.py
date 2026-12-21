"""Dependency frontiers and scoped, current counterexamples from a T review."""
from graphlib import TopologicalSorter


def witnesses(review, active):
    """One inclusion-minimal support/refute pair per active T conflict."""
    by_claim = {}
    for entry in review['evidence_log']:
        key = entry['claim']
        if key in active and entry['reason']=='current':
            signs = by_claim.setdefault(key,{})
            sign = entry['evidence']['direction']
            signs[sign] = min(entry['id'],signs.get(sign,entry['id']))
    return [dict(claim=k,support=s['support'],refute=s['refute'])
            for k,s in sorted(by_claim.items()) if len(s)==2]


def counterexamples(review, repair):
    """Keep evidence references, including the exact assumptions behind a failure."""
    refs = {key: [] for key in repair}
    for entry in review['evidence_log']:
        key = entry['claim']
        if (key in refs and entry['reason'] == 'current'
                and entry['evidence']['direction'] == 'refute'):
            refs[key].append(entry['id'])
    result = []
    for key in repair:
        claim = review['cards'][key]['claim']
        result.append(dict(claim_id=key, snapshot=review['snapshot'], evidence=refs[key],
                           target=claim['target'], criterion=claim['criterion'],
                           condition=claim['condition'], assumptions=claim.get('assumptions'),
                           unit=claim.get('unit'), version=claim.get('version')))
    return result


def analyze(review, invalidated=()):
    """Rebuild the frontier after optional host invalidation since evaluate().

    'changed' already includes transitive revision changes. It is informational:
    a changed card may already have received fresh support in this review.
    """
    cards = review['cards']
    graph = {key: tuple(dict.fromkeys(card['claim'].get('requires', [])))
             for key, card in cards.items()}
    stale = set(invalidated)
    if not stale <= cards.keys():
        raise ValueError('失效范围引用未知判据')
    roots, blocked, impacts = {}, {}, {}
    verify, repair = [], []
    for key in TopologicalSorter(graph).static_order():
        if stale.intersection(graph[key]):
            stale.add(key)
        parents = [p for p in graph[key] if roots[p]]
        verdict = 'unknown' if key in stale else cards[key]['verdict']
        if parents:
            blocked[key] = parents
            roots[key] = set().union(*(roots[p] for p in parents))
        elif verdict == 'supported':
            roots[key] = set()
        else:
            roots[key] = {key}
            (repair if verdict == 'refuted' else verify).append(key)
        for root in roots[key]:
            impacts.setdefault(root, []).append(key)

    hard = {key for key in cards if cards[key]['hard'] and roots[key]}
    priority = {key: len(hard.intersection(scope)) for key, scope in impacts.items()}

    def ordered(keys):
        return sorted(keys, key=lambda k: (-priority[k], k))

    failures = sorted(hard.intersection(repair))
    return dict(verify=ordered(verify), repair=ordered(repair), root_causes=ordered(impacts),
                blocked_by=blocked, blockers=sorted(hard), impacts=impacts,
                hard_failures=failures, hard_failure_count=len(failures),
                affected=sorted(stale.union(review['changed'])), invalidated=sorted(stale),
                removed=sorted(review['removed']), counterexamples=counterexamples(review, repair),
                conflict_pairs=witnesses(review, set(verify)-stale))
