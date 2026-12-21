"""Read-only grouping hints for hardware_ir.layout.generate's fixed sheets."""
from collections import Counter, defaultdict
from itertools import combinations

from reda.checks.topology import GROUND, SUPPLY


# layout.generate has six columns and at most eight rows at minimum row height.
_COLUMNS = 6
_CAPACITY = 48


def _options(ir, options):
    opts = {} if options is None else options
    if type(opts) is not dict or opts.keys() - {'groups', 'near', 'max_group_size', 'page_capacity'}:
        raise ValueError('未知原理图分组选项')
    capacity = opts.get('page_capacity', _CAPACITY)
    size = opts.get('max_group_size', _COLUMNS)
    if any(type(n) is not int or not 1 <= n <= _CAPACITY for n in (capacity, size)):
        raise ValueError('页容量与自动组大小须为 1–48 的整数')
    parts = ir['components']
    groups = opts.get('groups', [])
    near = opts.get('near', [])
    for rows in (groups, near):
        if type(rows) is not list or any(
                type(row) is not list or not row or
                any(type(r) is not str or r not in parts for r in row) for row in rows):
            raise ValueError('分组和近邻约束需使用已知位号列表')
    fixed = [row[:] for row in groups]
    refs = [r for row in fixed for r in row]
    if len(set(refs)) != len(refs):
        raise ValueError('明确分组含重复位号')
    named = defaultdict(list)
    for r, part in parts.items():
        if part.get('group'):
            named[part['group']].append(r)
    for members in named.values():
        if set(members).isdisjoint(refs):
            fixed.append(members)
        elif not any(set(members) == set(row) for row in fixed):
            raise ValueError('不能拆分或合并已有明确分组')
    if any(len(pair) != 2 or pair[0] == pair[1] for pair in near):
        raise ValueError('每项近邻约束需要两个不同位号')
    return fixed, sorted({tuple(sorted(pair)) for pair in near}), capacity, size


def _connectivity(ir):
    # The plan uses intent.pins, whereas branches and nets come from the PCB.
    # Compare even unconnected pins before using either source for suggestions.
    pins = {f'{r}.{n}': net for r, part in ir['components'].items()
            for n, net in part['pins'].items()}
    nets = defaultdict(list)
    for pin, net in sorted(pins.items()):
        if net:
            nets[net].append(pin)
    if pins != ir['intent']['pins'] or nets != ir['nets']:
        raise ValueError('引脚意图与器件或网络不一致，停止自动分组')
    return nets


def _affinity(ir, nets, rails, near):
    weights = Counter()
    for name, pins in nets.items():
        refs = sorted({pin.rsplit('.', 1)[0] for pin in pins})
        # Shared rails and high fanout buses are poor evidence of locality.
        if name in rails or not 2 <= len(refs) <= 8:
            continue
        for pair in combinations(refs, 2):
            weights[pair] += 12 // (len(refs) - 1)
    for branch in ir['branches']:
        refs = sorted(set(branch['refs']))
        if 2 <= len(refs) <= 12:
            for pair in combinations(refs, 2):
                weights[pair] += 24 // (len(refs) - 1)
    for pair in near:
        weights[pair] += 64
    return weights


def _clusters(free, weights, locations, size):
    """Join strong pairs first, orienting the joined ends towards one another."""
    blocks = {r: [r] for r in free}
    for a, b in sorted(weights, key=lambda p: (-weights[p], p)):
        if a not in free or b not in free or len(locations[a]) != 1 or locations[a] != locations[b]:
            continue
        left, right = blocks[a], blocks[b]
        if left is right or len(left) + len(right) > size:
            continue
        if left.index(a) < len(left) // 2:
            left.reverse()
        if right.index(b) >= (len(right) + 1) // 2:
            right.reverse()
        joined = left + right
        for ref in joined:
            blocks[ref] = joined
    return [blocks[r] for r in sorted(free) if r == min(blocks[r])]


def _positions(groups, pages):
    # Multi-unit symbols consume separate slots even though groups lists a ref once.
    rank = {ref: i for i, ref in enumerate(r for row in groups for r in row)}
    positions = defaultdict(list)
    for page in pages:
        refs = sorted((part['ref'] for part in page['parts']), key=rank.__getitem__)
        for slot, ref in enumerate(refs):
            positions[ref].append((page['page'], *divmod(slot, _COLUMNS)))
    return positions


def _distance(positions, a, b):
    return min((abs(x-u) + abs(y-v) for p, x, y in positions[a]
                for q, u, v in positions[b] if p == q), default=None)


def _score(groups, pages, weights, near):
    positions = _positions(groups, pages)
    distances = {pair: _distance(positions, *pair) for pair in weights}
    distance = sum(weights[pair] * d for pair, d in distances.items() if d is not None)
    missed = [list(pair) for pair in near if distances[pair] != 1]
    return dict(weighted_distance=distance, unmet_near=missed), positions


def _split_blocks(branches, groups):
    index = {ref: i for i, group in enumerate(groups) for ref in group}
    return [dict(kind=b['kind'], refs=sorted(b['refs']))
            for b in branches if len({index[r] for r in b['refs']}) > 1]


def _suggestions(nets, rails, positions, gaps):
    labels, wires, ports = [], [], []
    for net, pins in sorted(nets.items()):
        refs = [pin.rsplit('.', 1)[0] for pin in pins]
        pages = defaultdict(list)
        uncertain = []
        for ref, pin in zip(refs, pins):
            sheets = {pos[0] for pos in positions[ref]}
            if len(sheets) == 1:
                pages[next(iter(sheets))].append(pin)
            else:
                uncertain.append(pin)
        if uncertain:
            gaps.append(dict(code='unknown_pin_page', net=net, pins=uncertain))
        if len(pages) > 1:
            ports.append(dict(net=net, pages=[dict(page=p, pins=pages[p]) for p in sorted(pages)],
                              direction='unknown'))
        if (net not in rails and len(pins) == 2 and refs[0] != refs[1]
                and all(len(positions[r]) == 1 for r in refs) and _distance(positions, *refs) == 1):
            wires.append(dict(net=net, pins=pins, page=next(iter(pages))))
        else:
            reason = ('cross_page' if len(pages) > 1 else 'rail' if net in rails
                      else 'multi_terminal' if len(pins) > 2 else 'review')
            labels.append(dict(net=net, pins=pins, pages=sorted(pages), reason=reason))
        if len(pins) == 1:
            gaps.append(dict(code='single_terminal', net=net, pins=pins))
    return labels, wires, ports


def build(ir, options=None):
    """Return a JSON preview. Only groups is passed through to schematic_plan.

    groups fixes an ordered prefix of nonempty ref lists. near is a list of
    preferred ref pairs. max_group_size limits automatic groups (default 6).
    page_capacity counts symbols per original page (default 48, advisory).
    Geometry, label clearance and pin ownership still require schematic_plan.
    """
    fixed, near, capacity, size = _options(ir, options)
    nets = _connectivity(ir)
    pages = ir['pages']
    locations = defaultdict(set)
    diagnostics, gaps = [], []
    for page in pages:
        name = page['page']
        count = len(page['parts'])
        for part in page['parts']:
            locations[part['ref']].add(name)
        diagnostics.append(dict(page=name, symbols=count, capacity=capacity,
                                overflow=max(0, count-capacity)))
        if count > capacity:
            gaps.append(dict(code='page_capacity', page=name, excess=count-capacity))
        if page['audit']['status'] != 'pass':
            gaps.append(dict(code='page_audit', page=name, status=page['audit']['status']))
    if not ir['intent']['independent']:
        gaps.append(dict(code='no_independent_netlist'))
    for check in ir['constraints']:
        if check['status'] != 'pass':
            gaps.append(dict(code='constraint', ref=check['ref'], status=check['status'],
                             reason=check['reason']))
    matched = {link['ref'] for link in ir['links'] if link['status'] == 'matched'}
    refs = set(ir['components'])
    unmatched = (refs ^ locations.keys()) | (refs - matched)
    unmatched.update(link['ref'] for link in ir['links'] if link['status'] != 'matched')
    blocked = not pages or bool(unmatched)
    if blocked:
        gaps.append(dict(code='unmatched_symbols', refs=sorted(unmatched)))
    if any(d['symbols'] > _CAPACITY for d in diagnostics):
        blocked = True
        gaps.append(dict(code='grid_capacity', maximum=_CAPACITY))
    rails = set(ir['rails']) | {n for n in nets if GROUND.fullmatch(n) or SUPPLY.fullmatch(n)}
    weights = _affinity(ir, nets, rails, near)
    free = refs.difference(r for row in fixed for r in row)
    baseline = fixed + [[ref] for ref in sorted(free)]
    # Preserve the explicit prefix even when the stock engine appends other refs.
    automatic = _clusters(free, weights, locations, min(size, capacity))
    candidates = {'clustered': fixed + automatic}
    if near:
        # A pair can straddle a row boundary even within a single block.
        preferred = {r for pair in near for r in pair}
        candidates['near_first'] = fixed + sorted(automatic, key=preferred.isdisjoint)
    candidates['baseline'] = baseline
    costs, coords = {}, {}
    for key, groups in candidates.items():
        costs[key], coords[key] = _score(groups, [] if blocked else pages, weights, near)
    selected = min(costs, key=lambda k: (len(costs[k]['unmet_near']), costs[k]['weighted_distance']))
    groups = candidates[selected]
    labels, wires, ports = ([], [], []) if blocked else _suggestions(nets, rails, coords[selected], gaps)
    if not blocked:
        for pair in costs[selected]['unmet_near']:
            gaps.append(dict(code='near', refs=pair))
    for group in fixed:
        if len(set().union(*(locations[r] for r in group))) > 1:
            gaps.append(dict(code='group_spans_pages', refs=group))
    return dict(snapshot=ir['snapshot'], status='BLOCKED' if blocked else 'UNVERIFIED',
                authorized=False, groups=groups, cost=dict(selected=selected, **costs),
                readability=dict(pages=diagnostics, cross_page_nets=[p['net'] for p in ports],
                                 split_blocks=_split_blocks(ir['branches'], groups),
                                 labels=len(labels), local_wires=len(wires),
                                 unconnected=sorted(p for p, n in ir['intent']['pins'].items() if not n)),
                gaps=gaps, labels=labels, local_wires=wires, ports=ports)
