"""AA-15–19. Coarse component clusters followed by bounded joint placement (mil).

Only the retained sites of one window at a time are searched exhaustively.
Routing pressure is a placement heuristic. The caller still routes and audits.
"""
from collections import defaultdict
from dataclasses import dataclass
from itertools import product
import math

from shapely import STRtree, box

from reda.core import security
from reda.hardware_ir.edit import require
from . import electrical
from .geometry import point, rectangle
from .rules import FIXED_ROLES, net_width, reference_planes


# Window size, maximum Cartesian product per window, anchor radius in steps.
_MODES = {'light': (2, 100, 1), 'standard': (3, 1000, 2), 'full': (4, 10000, 3)}
_WEIGHTS = {'ground': .1, 'power': .4, 'clock': 3, 'fast': 2, 'memory': 2}


def _mean(points):
    return tuple(sum(axis) / len(axis) for axis in zip(*points))


def _span(points):
    x, y = zip(*points)
    return max(x) - min(x) + max(y) - min(y)


def _relations(aa, parts):
    groups, near = [], []
    for key, rows in (('groups', groups), ('near', near)):
        for row in aa.get(key, ()):
            require(isinstance(row, (list, tuple)) and
                    all(isinstance(k, str) and k in parts for k in row) and
                    len(set(row)) == len(row) and
                    (len(row) >= 2 if key == 'groups' else len(row) == 2),
                    '无效布局约束 ' + key)
            rows.append(tuple(row))
    return groups, near


def _clusters(selected, parts, pads, targets, groups, near, failed, r, variant, size):
    """Coarsen along declared relations first, then low fan-out signal nets."""
    links = defaultdict(dict)
    hubs = defaultdict(list)
    locations = {**parts, **targets}
    for row, weight in [(g, 4) for g in groups] + [(p, 8) for p in near]:
        anchors = [locations[k] for k in row if k not in selected or k in targets]
        center = _mean(anchors or [locations[k] for k in row])
        for k in row:
            if k in selected:
                hubs[k].append(center)
                for other in row:
                    if other != k:
                        links[k][other] = weight + links[k].get(other, 0)

    critical = set()
    for net, pins in pads.items():
        refs = sorted({p.ref for p in pins})
        if net in failed:
            critical.update(refs)
        if len(refs) > 12 or (r['classes'].get(net) == 'ground' and net not in failed):
            continue
        for k in refs:
            if k in selected:
                for other in refs:
                    if k != other:
                        links[k][other] = links[k].get(other, 0) + (3 if net in failed else 1)
    order = list(selected)
    if variant % 2:
        order.reverse()
    order.sort(key=lambda k: (k not in targets, k not in r['zones'], k not in critical,
                              not hubs[k], -sum(links[k].values())))
    pending = dict.fromkeys(order)
    while pending:
        window = [next(iter(pending))]
        del pending[window[0]]
        while pending and len(window) < size:
            ref = max(pending, key=lambda k: sum(links[v].get(k, 0) for v in window))
            window.append(ref)
            del pending[ref]
        # Move the coarse cluster towards external connections, retaining
        # explicit fixed members as guides even when they have no common net.
        outside = [locations[v] for k in window for v in links[k] if v not in window]
        center = _mean(outside or [locations[k] for k in window])
        yield window, {k: [*hubs[k], center] for k in window}


@dataclass(frozen=True)
class _Site:
    xy: tuple
    bounds: tuple
    pressure: float
    travel: float


def _gap(a, b):
    """Euclidean separation of two translated Board.bounds() envelopes."""
    return math.hypot(max(0, a[0]-b[2], b[0]-a[2]), max(0, a[1]-b[3], b[1]-a[3]))


def _positions(ref, board, r, variant, guides, pins, peers, bounds, radius, failed):
    x, y = board.parts[ref]
    left, bottom, right, top = bounds
    grid = r['grid']
    step = max(grid, max(right-left, top-bottom)/2 + r['clearance']) * (1 + .12*variant)
    yield x, y
    anchors = [(x, y), *guides]
    for other in peers:
        if other != ref:
            yield board.parts[other]
            anchors.append(board.parts[other])
            if other in r.get('_origins', {}):
                anchors.append(r['_origins'][other])
    # Align actual pad centers. The part origin need not be inside its pads.
    align = []
    for net, local, remote in pins:
        if not remote:
            continue
        u, v = _mean([p.center for p in local])
        align.extend((net not in failed, math.dist((u, v), p.center),
                      (p.center[0]+x-u, p.center[1]+y-v)) for p in remote)
    if align:
        align.sort()
        anchors.extend(a for _, _, a in align[:8])
        anchors.append(_mean([a for _, _, a in align[:32]]))
    if ref in r['zones']:
        a, b, c, d = r['zones'][ref]
        a, b, c, d = a+x-left, b+y-bottom, c+x-right, d+y-top
        yield (a+c)/2, (b+d)/2
        xs = range(math.ceil(a/grid), math.floor(c/grid)+1)
        ys = range(math.ceil(b/grid), math.floor(d/grid)+1)
        if len(xs)*len(ys) <= 256 and xs and ys:
            for i, j in product(xs, ys):
                yield i*grid, j*grid
        anchors.extend([((a+c)/2, (b+d)/2), (a, b), (c, d), (a, d), (c, b)])
    # A light search still needs a pitch large enough to clear a similar package.
    step = max(step, math.ceil((max(right-left, top-bottom)+r['clearance'])/grid)*grid/radius)
    for a, b in dict.fromkeys(anchors):
        for i, j in product(range(-radius, radius+1), repeat=2):
            yield round((a+i*step)/grid)*grid, round((b+j*step)/grid)*grid


def _pressure(distance, pitch, gap):
    # A stroke needs clearance on both sides. Penalize a second missing
    # channel more mildly. All comparisons are in board units.
    free = max(0, distance-gap)
    return max(0, pitch-free) + .15*max(0, 2*pitch-free)


def _sites(ref, board, r, candidates, bounds, obstacles, interior, planes, referenced,
           pitch, occupied):
    from .router import _referenced_pad

    x, y = board.parts[ref]
    gap = r['clearance']
    if ref in r['zones']:
        interior = interior.intersection(rectangle(r['zones'][ref]))
    boundary = board.outline.boundary
    for index, (a, b) in enumerate(dict.fromkeys(candidates)):
        if index % 128 == 0:
            security.checkpoint()
        if (a, b) in occupied or max(abs(a), abs(b)) > 1e7:
            continue
        dx, dy = a-x, b-y
        rect = (bounds[0]+dx, bounds[1]+dy, bounds[2]+dx, bounds[3]+dy)
        shape = box(*rect)
        if not interior.covers(shape):
            continue
        dist = math.inf
        if len(obstacles):
            dist = shape.distance(obstacles.geometries[obstacles.nearest(shape)])
        if dist < gap:
            continue
        if not all(_referenced_pad(p, planes, r, dx, dy) for p in referenced):
            continue
        dist = min(dist, shape.distance(boundary))
        yield _Site((a, b), rect, _pressure(dist, pitch, gap), math.hypot(dx, dy))


class _Demand:
    """Spread estimated trace area over a small grid of each net's bounding box.

    Cells store track area / available layer area. The squared utilization
    charges overlapping nets even before estimated capacity is exhausted.
    Keep unchanged nets in a background map during the discrete search.
    """
    def __init__(self, board, r):
        self.x, self.y, right, top = board.outline.bounds
        self.cell = max(4*(r['width']+r['clearance']), (right-self.x)/12, (top-self.y)/12)
        self.capacity = self.cell**2 * max(1, len(r['signal_layers']))
        self.background = defaultdict(float)

    def add(self, loads, xs, ys, pitch):
        a, b, c, d = min(xs), min(ys), max(xs), max(ys)
        # Clamp to the analysis grid even for pins initially outside the board.
        def index(value):
            return min(12, max(0, math.floor(value/self.cell)))

        cols = range(index(a-self.x), index(c-self.x)+1)
        rows = range(index(b-self.y), index(d-self.y)+1)
        length = c-a+d-b
        density = length*pitch / (self.capacity*len(rows)*len(cols))
        for key in product(cols, rows):
            loads[key] += density
        return length

    def incremental(self, loads):
        return self.cell * sum(v*(v+2*self.background.get(k, 0)) for k, v in loads.items())


def _objective(board, r, window, nets, groups, near, failed):
    """Compile only terms that can change, compressing fixed pin extrema."""
    active = set(window)
    origins = board.parts
    terms = []
    limits = defaultdict(list)
    loops, legs = [], []
    index = None
    for row in r['electrical']:
        kind = row['kind']
        if kind in ('loop', 'bypass') and active.intersection(row['refs']):
            loops.append(row)
        elif kind in ('sense', 'timing'):
            limits[row['net']].append(row['max_mil'])
        elif kind == 'pin_loop' and active.intersection(row['refs']):
            if index is None:
                index = electrical._pin_index(board.pads())
            pairs = [pair for _, _, pair in electrical._legs(row, index)]
            if all(pairs):
                legs.append((pairs, row['max_mil']))
    demand = _Demand(board, r)
    for net, pins in nets.items():
        if len(pins) < 2:
            continue
        pitch = net_width(r, net) + r['clearance']
        local = [p for p in pins if p.ref in active]
        if not local:
            xs, ys = zip(*(p.center for p in pins))
            demand.add(demand.background, xs, ys, pitch)
            continue
        fixed = [p.center for p in pins if p.ref not in active]
        if fixed:
            xs, ys = zip(*fixed)
            fixed = [(min(xs), min(ys)), (max(xs), max(ys))]
        weight = _WEIGHTS.get(r['classes'].get(net), 1)
        if net in failed:
            weight = 4*max(1, weight)
        terms.append((local, fixed, weight, limits[net], pitch))
    groups = [g for g in groups if active.intersection(g)]
    near = [p for p in near if active.intersection(p)]

    def score(loc):
        def position(p):
            x, y = origins[p.ref]
            a, b = loc[p.ref]
            return p.center[0]+(a-x), p.center[1]+(b-y)

        penalty = sum(max(0, electrical.loop_length(row, loc)-row['max_mil']) for row in loops)
        for pairs, limit in legs:
            penalty += max(0, sum(math.dist(position(a), position(b)) for a, b in pairs)-limit)
        cost = sum(_span([loc[k] for k in group]) for group in groups)
        cost += 3*sum(math.dist(loc[a], loc[b]) for a, b in near)
        loads = defaultdict(float)
        for local, fixed, weight, maxima, pitch in terms:
            xs, ys = zip(*fixed, *(position(p) for p in local))
            cost += weight*demand.add(loads, xs, ys, pitch)
            for limit in maxima:
                penalty += max(0, max(xs)-min(xs)-limit) + max(0, max(ys)-min(ys)-limit)
        return penalty, cost + demand.incremental(loads)
    return score


def _move_order(window, origins, assignment):
    """Each editor operation must land on a currently unoccupied center."""
    remaining = [k for k in window if assignment[k] != origins[k]]
    order = []
    while remaining:
        occupied = {origins[k] for k in remaining}
        ref = next((k for k in remaining if assignment[k] not in occupied), None)
        if ref is None:
            return None
        remaining.remove(ref)
        order.append(ref)
    return order


def _solve(window, pools, board, score, pitch, gap, log):
    """Exhaustive over the logged pools, with exact pair incompatibility pruning."""
    chosen = {}
    locations = board.parts.copy()
    best = None
    visited = feasible = 0

    def visit(i, pressure, travel):
        nonlocal best, visited, feasible
        if i == len(window):
            order = _move_order(window, board.parts, locations)
            if order is None:
                return
            feasible += 1
            penalty, cost = score(locations)
            rank = (penalty, cost+pressure, travel, tuple(s.xy for s in chosen.values()))
            if best is None or rank < best[0]:
                best = rank, [(k, locations[k]) for k in order], pressure
            return
        ref = window[i]
        for site in pools[ref]:
            visited += 1
            if visited % 256 == 0:
                security.checkpoint()
            extra = site.pressure
            for k, other in chosen.items():
                distance = _gap(site.bounds, other.bounds)
                if distance < gap or site.xy == other.xy:
                    break
                extra += _pressure(distance, max(pitch[ref], pitch[k]), gap)
            else:
                chosen[ref] = site
                locations[ref] = site.xy
                visit(i+1, pressure+extra, travel+site.travel)
                del chosen[ref]

    if all(pools.values()):
        visit(0, 0, 0)
    log.update(refs=window, candidates={k: [list(s.xy) for s in pool] for k, pool in pools.items()},
               combinations=math.prod(map(len, pools.values())), feasible=feasible, visited=visited,
               optimal=best is not None)
    require(best is not None, '、'.join(window)+' 没有满足板框和避让要求的位置')
    rank, moves, pressure = best
    log.update(penalty=rank[0], cost=rank[1], pressure_mil=pressure, travel_mil=rank[2])
    return moves



def _retain(sites, limit, ref, board, score, guides, anchors):
    if len(sites) <= limit:
        return sites
    # Keep a legal incumbent and sites at the coarse and vacated locations.
    # A solely greedy shortlist could discard every useful joint move.
    loc = board.parts.copy()

    def rank(site):
        loc[ref] = site.xy
        penalty, cost = score(loc)
        return penalty, cost+site.pressure, site.travel, site.xy

    ranked = sorted(sites, key=rank)
    by_xy = {s.xy: s for s in sites}
    keep = [by_xy[xy] for xy in anchors if xy in by_xy]
    for guide in guides[:2]:
        keep.extend(sorted(sites, key=lambda s: math.dist(s.xy, guide))[:2])
    return list(dict.fromkeys([ranked[0], *keep[:limit-2], *ranked]))[:limit]


def _measure(board, r, groups, near, failed):
    from .router import hpwl

    pins = defaultdict(list)
    for p in board.pads():
        if p.net:
            pins[p.net].append(p.center)
    demand = _Demand(board, r)
    loads = defaultdict(float)
    for net, points in pins.items():
        if len(points) > 1:
            xs, ys = zip(*points)
            demand.add(loads, xs, ys, net_width(r, net)+r['clearance'])
    return dict(hpwl=hpwl(board, r['classes']),
                peak_utilization=max(loads.values(), default=0),
                congestion_mil=demand.incremental(loads),
                failed_hpwl_mil=sum(_span(pins[n]) for n in sorted(failed) if n in pins),
                near_mil=sum(math.dist(board.parts[a], board.parts[b]) for a, b in near),
                group_span_mil=sum(_span([board.parts[k] for k in group]) for group in groups))


def placement(board, r, variant, targets):
    """Place on the supplied trial copy. Only targets and movable may move.

    Attach _aa after rule validation. _aa_log, if supplied, is updated in place.
    A failed window leaves the input board unchanged.
    """
    aa = r.get('_aa', {})
    mode = aa.get('mode', 'standard')
    require(mode in _MODES, '未知布局模式')
    size, budget, radius = _MODES[mode]
    selected = list(dict.fromkeys([*targets, *r['movable']]))
    groups, near = _relations(aa, board.parts)
    failed = set(aa.get('failed_nets', ()))
    report = r.get('_aa_log', {})
    report.update(mode=mode, failed_nets=sorted(failed), groups=len(groups), near=len(near),
                  exact=dict(scope='retained_sites_per_window', global_optimal=False,
                             max_combinations=budget, windows=[]))
    report.pop('after', None)
    report.pop('routability', None)
    report.pop('before', None)
    if not selected:
        return []
    security.checkpoint()
    boxes = board.bounds()
    pads = board.pads()
    routed = {c.net for c in board.copper if c.kind != 'pad'} | board.locked_nets
    fixed = set(board.locked) | set(r['fixed'])
    roles = (r.get('strategy') or {}).get('roles', {})
    fixed.update(k for k, v in roles.items() if v in FIXED_ROLES)
    fixed.update(p.ref for p in pads if p.net in routed or len(p.layers) > 1)
    for ref in selected:
        require(ref not in fixed and ref in boxes and ref in board.parts,
                ref+' 已固定、缺少几何或已有走线，无法移动')
    targets = {k: point(xy) for k, xy in targets.items()}
    required = set(r.get('reference_nets', ()))
    planes = reference_planes(r) if required else {}
    gap = r['clearance']
    interior = board.outline.buffer(-gap)
    obstacles = [*board.keepouts, *(c.shape for c in board.copper if c.kind != 'pad')]
    work = board.clone()
    moves = []
    nets = defaultdict(list)
    for p in pads:
        if p.net:
            nets[p.net].append(p)
    report['before'] = _measure(board, r, groups, near, failed)
    clusters = _clusters(selected, board.parts, nets, targets, groups, near, failed, r, variant, size)
    for window, guides in clusters:
        security.checkpoint()
        log = {}
        report['exact']['windows'].append(log)
        tree = STRtree(obstacles + [v for k, v in boxes.items() if k not in window])
        occupied = {xy for k, xy in work.parts.items() if k not in window}
        local = defaultdict(lambda: defaultdict(list))
        current = defaultdict(list)
        for p in work.pads():
            if p.net:
                current[p.net].append(p)
                if p.ref in window:
                    local[p.ref][p.net].append(p)
        score = _objective(work, r, window, current, groups, near, failed)
        pools, pitch = {}, {}
        for ref in window:
            pins = [(n, ps, [p for p in current[n] if p.ref != ref])
                    for n, ps in local[ref].items()]
            referenced = [p for n in local[ref] if n in required for p in local[ref][n]]
            pitch[ref] = gap + max((net_width(r, n) for n in local[ref]), default=r['width'])
            bounds = boxes[ref].bounds
            candidates = ([targets[ref]] if ref in targets else
                          _positions(ref, work, r, variant, guides[ref], pins, window, bounds, radius, failed))
            pools[ref] = list(_sites(ref, work, r, candidates, bounds, tree, interior, planes,
                                     referenced, pitch[ref], occupied))
        log['available'] = {k: len(v) for k, v in pools.items()}
        if math.prod(map(len, pools.values())) > budget:
            remaining = budget
            refs = sorted(window, key=lambda k: len(pools[k]))
            for i, k in enumerate(refs):
                limit = int(remaining**(1/(len(refs)-i)) + 1e-9)
                anchors = [work.parts[k], *(work.parts[v] for v in window if v != k)]
                pools[k] = _retain(pools[k], limit, k, work, score, guides[k], anchors)
                remaining //= len(pools[k])
        for ref, (x, y) in _solve(window, pools, work, score, pitch, gap, log):
            work.move(ref, x, y)
            moves.append(dict(op='place_components', ref=ref, x=x, y=y))
        for k in window:
            xy = work.parts[k]
            boxes[k] = box(*next(s.bounds for s in pools[k] if s.xy == xy))
    report['after'] = _measure(work, r, groups, near, failed)
    report['routability'] = dict(pressure_mil=sum(w['pressure_mil'] for w in report['exact']['windows']),
                                 estimate_only=True, peak_utilization=report['after']['peak_utilization'],
                                 congestion_mil=report['after']['congestion_mil'])
    security.checkpoint()
    for step in moves:
        board.move(step['ref'], step['x'], step['y'])
    return moves
