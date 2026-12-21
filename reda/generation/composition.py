"""Bounded composition of already scoped alternatives. No execution or global history."""
from fractions import Fraction


_RESOURCES = {'compute', 'minutes', 'money', 'delay_s', 'tokens'}


def _cost(row, *, option=False):
    if (type(row) is not dict or row.keys() - _RESOURCES
            or any(type(v) not in (int, float) or not 0 <= v <= 1e12 for v in row.values())
            or (option and not row.get('compute'))):
        raise ValueError('invalid_cost')
    # Compare decimal JSON amounts exactly, including 0.1 + 0.2 at a 0.3 limit.
    return {key: Fraction(str(value)) for key, value in row.items()}


def _name(value):
    return type(value) is str and 0 < len(value) <= 128 and value.isprintable() and bool(value.strip())


def _options(groups):
    if type(groups) is not dict or len(groups) > 32:
        raise ValueError('invalid_groups')
    options, duplicates = {}, 0
    for name, rows in groups.items():
        if not _name(name) or type(rows) is not list or len(rows) > 256:
            raise ValueError('invalid_group')
        pool = options[name] = {}
        for row in rows:
            if (type(row) is not dict or row.keys() - {'id', 'cost', 'requires'}
                    or not _name(row.get('id'))):
                raise ValueError('invalid_option')
            key = row['id']
            item = (_cost(row.get('cost'), option=True), row.get('requires', {}))
            if key in pool:
                if pool[key] != item:
                    raise ValueError('ambiguous_option')
                duplicates += 1
            pool[key] = item
    return options, duplicates


def _check_choices(choices, options):
    if (type(choices) is not dict
            or any(k not in options or not _name(v) or v not in options[k]
                   for k, v in choices.items())):
        raise ValueError('invalid_constraint')


def compose(groups, *, forbidden=(), budget=None, limit=3, max_expansions=512):
    """Return a bounded JSON preview in group and option insertion order.

    groups maps each slot to [{id, cost, requires?}]. Use normalized proposal
    IDs within a single snapshot/context. A requires map pins other slot IDs.
    Each forbidden map rules out any selection containing all its slot/ID pairs.
    The caller supplies only confirmed exclusions applicable to this context.
    With a budget, omitted resource allowances are zero. Costs require positive
    compute. Every attempted prefix counts, even if rejected immediately.
    A cut-off says nothing about feasibility or optimality.
    """
    if (type(limit) is not int or not 0 <= limit <= 256
            or type(max_expansions) is not int or not 0 <= max_expansions <= 65536):
        raise ValueError('invalid_limits')
    options, duplicates = _options(groups)
    names = list(options)
    for pool in options.values():
        for _, requires in pool.values():
            _check_choices(requires, options)
    if not isinstance(forbidden, (list, tuple)) or len(forbidden) > 1024:
        raise ValueError('invalid_forbidden')
    bans = {}
    for rule in forbidden:
        _check_choices(rule, options)
        if not rule:
            raise ValueError('empty_forbidden')
        # Consult a rule only when its last slot is assigned.
        last = max(rule, key=names.index)
        bans.setdefault((last, rule[last]), set()).add(frozenset(rule.items()))

    ceilings = None if budget is None else _cost(budget)
    rows, chosen = [], {}
    pruned = dict(incompatible=0, forbidden=0, budget=0)
    expanded = 0

    def visit(depth, bindings, spent):
        nonlocal expanded
        slot = names[depth]
        for key, (cost, requires) in options[slot].items():
            if len(rows) >= limit:
                return 'limit'
            if expanded >= max_expansions:
                return 'expansion_limit'
            expanded += 1
            if (bindings.get(slot, key) != key or requires.get(slot, key) != key
                    or any(bindings.get(k, v) != v for k, v in requires.items())):
                pruned['incompatible'] += 1
                continue
            chosen[slot] = key
            if any(rule <= chosen.items() for rule in bans.get((slot, key), ())):
                pruned['forbidden'] += 1
            else:
                total = spent.copy()
                for resource, value in cost.items():
                    total[resource] = total.get(resource, 0) + value
                if ceilings is not None and any(v > ceilings.get(k, 0) for k, v in total.items()):
                    pruned['budget'] += 1
                elif depth + 1 == len(names):
                    amounts = {k: int(v) if v.denominator == 1 else float(v) for k, v in total.items()}
                    rows.append(dict(choices=chosen.copy(), cost=amounts))
                else:
                    stop = visit(depth + 1, {**bindings, **requires, slot: key}, total)
                    if stop:
                        return stop
            del chosen[slot]
        return None

    stop = visit(0, {}, {}) if names and all(options.values()) else None
    return dict(combinations=rows, expanded=expanded, duplicates=duplicates,
                pruned=pruned, stop=stop or 'exhausted')
