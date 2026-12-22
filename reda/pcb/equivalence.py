"""AA-11..14. Placement orbits for a single PCB search, before routing.

Only explicit transpositions with identical evidence generate a symmetric
group. Each generator preserves every group and distance pair setwise, fixes
named electrical endpoints, and leaves the occupied, net-labelled copper
unchanged. Disjoint supports therefore commute. Sort each orbit once instead
of enumerating its factorially many permutations.

The partitions below are independent *signature computations*. They grant
no permission to route, audit or accept fragments of a board independently.
Compare keys only within the same strategy/variant and remaining budget.
For order-sensitive routers also compare order_key (see signature).
"""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import json
import math

from shapely import affinity
from shapely.errors import GEOSException

from reda.core.digest import fingerprint, sha
from .rules import DEFAULTS, FIXED_ROLES


_INTERNAL = {'_scope', '_unchanged', '_schedule', '_aa_log'}
_RULES = frozenset(DEFAULTS) | {'engine', 'trace_gap', '_explicit_clearance',
                               '_local', '_origins', '_fixed_origins', '_aa', '_aa_parts'}
_PART = {'kind', 'footprint', 'footprint_name', 'package', 'device', 'mpn',
         'supplier_part', 'manufacturer', 'value', 'unit', 'pins', 'from_device'}
_IDENTITY = {'ref', 'object', 'instance', 'line', 'device_line', 'placement'}
_ERRORS = (KeyError, TypeError, ValueError, AttributeError, IndexError, ArithmeticError, GEOSException)


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _xy(point):
    if len(point) != 2 or not all(map(_number, point)):
        raise ValueError('position')
    return tuple(point)


def _shape(shape):
    return sha(shape.wkb) if shape is not None else None


def _copper(c):
    return (c.kind, c.net, c.layers, c.pin, c.pad_id, c.center, c.anchor,
            c.path, c.width, _shape(c.shape))


def _pad(pad, xy, layer, routed):
    if (pad.layers != (layer,) or pad.net in routed or not _text(pad.pin)
            or not _text(pad.net) or pad.path or pad.width or not pad.shape.is_valid
            or pad.shape.is_empty or not pad.shape.area > 0):
        raise ValueError('pad')
    x, y = xy

    def offset(point):
        a, b = _xy(point)
        return a - x, b - y

    # No rounding, area/bounds comparison or epsilon equality. Keep absolute
    # WKB in the state as well, in case subtraction lost a low bit.
    local = affinity.translate(pad.shape, -x, -y)
    return (pad.pin, pad.net, pad.pad_id, offset(pad.center),
            offset(pad.anchor) if pad.anchor else (), _shape(local))


def _evidence(ref, part, xy, pose, pads, routed):
    if (not isinstance(part, dict) or part.keys() - _IDENTITY - _PART
            or part.get('ref', ref) != ref or not _text(part.get('footprint'))
            or not any(_text(part.get(k)) for k in ('mpn', 'device', 'value', 'supplier_part'))):
        raise ValueError('identity')
    origin = part.get('placement')
    if pose is None:
        pose = origin
    elif (pose['x'], pose['y']) != xy:
        raise ValueError('pose')
    angle, layer = pose['angle'], pose['layerId']
    for loc in (pose, origin):
        if (loc.keys() != {'x', 'y', 'angle', 'layerId'} or not _number(loc['angle'])
                or type(loc['layerId']) is not int or layer not in (1, 2)
                or (loc['angle'], loc['layerId']) != (angle, layer)):
            raise ValueError('pose')
    pins = part['pins']
    if not pads or not pins or pins != {p.pin: p.net for p in pads} or any(
            pins[p.pin] != p.net for p in pads):
        raise ValueError('pins')
    geometry = sorted(_pad(p, xy, layer, routed) for p in pads)
    material = {k: part[k] for k in part.keys() & _PART}
    return fingerprint((material, angle, layer, geometry))


def _partition(rows):
    """Pure worker. Rows contain immutable scalars, tuples and digests only."""
    buckets = defaultdict(list)
    singles = []
    for ref, color, payload in rows:
        state = fingerprint(payload)
        if color is None:
            singles.append((ref, state))
        else:
            buckets[color].append((ref, state))
    orbits, canonical = [], []
    for color, entries in sorted(buckets.items()):
        names, states = zip(*entries)
        if len(names) > 1:
            orbits.append(names)
        canonical.append((color, names, sorted(states)))
    return fingerprint((singles, canonical)), orbits


def _blocks(refs, edges):
    """Connected components of the net and declared relation hypergraph."""
    parent = {ref: ref for ref in refs}

    def root(ref):
        while parent[ref] != ref:
            parent[ref] = parent[parent[ref]]
            ref = parent[ref]
        return ref

    for edge in edges:
        if not edge:
            continue
        first = root(edge[0])
        for ref in edge[1:]:
            parent[root(ref)] = first
    blocks = defaultdict(list)
    for ref in sorted(refs):
        blocks[root(ref)].append(ref)
    return list(blocks.values())


def _relations(aa, r, refs, nets, fixed):
    edges = list(nets.values())
    labels = defaultdict(list)
    allowed = set()
    for key in ('exchangeable', 'groups', 'near'):
        for index, group in enumerate(aa.get(key, ())):
            if (not isinstance(group, (tuple, list)) or len(group) < 2 or len(set(group)) != len(group)
                    or not set(group) <= refs or (key == 'near' and len(group) != 2)):
                raise ValueError('relation')
            edges.append(group)
            if key == 'exchangeable':
                # Do not close overlapping permissions transitively.
                if allowed.intersection(group):
                    raise ValueError('exchangeable')
                allowed.update(group)
            for ref in group:
                labels[ref].append((key, index))
    for group in (*r.get('groups', ()), *r.get('pairs', ())):
        edges.append([ref for net in group for ref in nets.get(net, ())])
    for row in r.get('electrical', ()):
        if row['kind'] in ('loop', 'bypass', 'pin_loop'):
            named = list(row['refs'])
            if row['kind'] == 'pin_loop':
                named.extend(pin.rpartition('.')[0] for key in ('supply', 'return_pins')
                             for pin in row[key])
            if not set(named) <= refs:
                raise ValueError('electrical')
            fixed.update(named)
            edges.append(named)
        elif row['kind'] not in ('isolation', 'sense', 'timing'):
            raise ValueError('electrical')
    return allowed, labels, _blocks(refs, edges)


def _moves(board, moves, parts, origins):
    """Undo the edits in reverse. A legal landing must have been vacant."""
    positions = {k: _xy(xy) for k, xy in board.parts.items()}
    occupied = set(positions.values())
    if len(occupied) != len(positions):
        raise ValueError('overlap')
    moved = set()
    for op in reversed(moves):
        ref = op['ref']
        if (op.keys() != {'op', 'ref', 'x', 'y'} or op['op'] != 'place_components'
                or ref in moved or _xy((op['x'], op['y'])) != positions[ref]):
            raise ValueError('moves')
        if ref in origins:
            start = _xy(origins[ref])
        else:
            loc = parts[ref]['placement']
            start = _xy((loc['x'], loc['y']))
        if start in occupied:
            raise ValueError('occupied')
        occupied.remove(positions[ref])
        occupied.add(start)
        moved.add(ref)
    return moved


def _proof(board, r, targets, moves, aa, pads, nets, routed):
    refs = board.parts.keys()
    if (aa.get('mode') not in ('light', 'standard', 'full')
            or aa.keys() - {'mode', 'exchangeable', 'groups', 'near', 'failed_nets', 'rounds', 'priority'}
            or r.keys() - _RULES - _INTERNAL or board.unknown or board.pours or board.fills
            or board.outline is None or board.outline.is_empty or not board.outline.is_valid
            or board.rules.keys() - {'name', 'clearance', 'trace_gap', 'spacing', 'min_width', 'max_width'}
            or not board.rules.get('spacing', {'resolved': True})['resolved']
            or any(c.kind not in ('pad', 'via', 'trace') or
                   (c.kind == 'pad' and c.ref not in refs) for c in board.copper)):
        raise ValueError('unsupported')
    parts = r.get('_aa_parts', {})
    strategy = r.get('strategy') or {}
    roles = strategy.get('roles', {})
    movable = set(r.get('movable', ()))
    fixed = set(board.locked) | set(r.get('fixed', ())) | set(targets)
    fixed.update(r.get('_fixed_origins', {}))
    fixed.update((r.get('mechanical') or {}).get('moves', {}))
    fixed.update(k for k, role in roles.items() if role in FIXED_ROLES)
    if (strategy.keys() - {'roles', 'region', 'restore', 'processes', 'as_of'}
            or not (movable | fixed | pads.keys() | board.placements.keys()) <= refs):
        raise ValueError('constraints')
    moved = _moves(board, moves, parts, r.get('_origins', {}))

    allowed, labels, blocks = _relations(aa, r, refs, nets, fixed)
    rejected, colors, distances = {}, {}, {}
    for ref in sorted(allowed):
        if ref not in movable or ref in fixed:
            rejected[ref] = 'protected'
            continue
        try:
            part, xy = parts[ref], _xy(board.parts[ref])
            evidence = _evidence(ref, part, xy, board.placements.get(ref), pads[ref], routed)
            origin = part['placement']
            start = _xy((origin['x'], origin['y']))
            if (_xy(r.get('_origins', {}).get(ref, start)) != start
                    or (ref not in moved and xy != start)):
                raise ValueError('origin')
            constraints = [(ref in table, table.get(ref)) for table in (
                roles, r.get('zones', {}), r.get('fanout', {}), r.get('heights_mm', {}))]
            colors[ref] = fingerprint((evidence, labels[ref], constraints))
            if ref in moved:
                distances[ref] = math.dist(start, xy)
        except _ERRORS:
            rejected[ref] = 'unproven'
    return blocks, colors, rejected, moved, distances


def signature(board, r, targets, moves):
    """Return a placement key and diagnostics without modifying the inputs.

    light uses one serial block, standard decomposes the proof, full also
    evaluates independent blocks concurrently. All modes use the same proof.
    Unknown constraints retain the exact labelled state. The key includes
    operation count, moved geometry and the displacement multiset per orbit.
    order_key additionally binds the physical pad traversal used for routing.
    """
    aa = r.get('_aa') or {}
    mode = aa.get('mode') if isinstance(aa, dict) else None
    pads, nets, absolute = defaultdict(list), defaultdict(list), defaultdict(list)
    routed, other, order = set(board.locked_nets), [], []
    for c in board.copper:
        record = _copper(c)
        if c.kind == 'pad' and c.ref in board.parts:
            pads[c.ref].append(c)
            absolute[c.ref].append(record)
            if c.net:
                nets[c.net].append(c.ref)
                order.append(record)
        else:
            routed.add(c.net)
            other.append((c.ref, record))
    rules = {k: v for k, v in r.items() if k not in _INTERNAL}
    context = (rules, targets, board.layers, board.routable, board.physical, board.rules,
               board.coordinate_profile, sorted(board.locked), sorted(board.locked_nets),
               sorted(board.unknown), _shape(board.outline), list(map(_shape, board.keepouts)),
               board.pours, [(n, layer, _shape(s)) for n, layer, s in board.fills], other)
    try:
        context_key = fingerprint(context)
        order_hash = fingerprint(order)
        blocks, colors, rejected, moved, distances = _proof(
            board, r, targets, moves, aa, pads, nets, routed)
        poses = {ref: tuple(sorted(loc.items())) for ref, loc in board.placements.items()}
        if any(not _number(loc['angle']) or not _number(loc['x']) or not _number(loc['y'])
               for loc in board.placements.values()):
            raise ValueError('pose')
    except _ERRORS:
        # Never use a shared sentinel as a cache key on a failed proof.
        raw = ('aa.exact.v1', context, board.parts, board.placements, absolute, moves, order)
        # Invalid numeric evidence still needs a labelled diagnostic key.
        key = sha(json.dumps(raw, ensure_ascii=True, allow_nan=True).encode())
        return dict(key=key, order_key=key, mode=mode, orbits=[],
                    partitions=1, workers=1, parallel=False, permutations=1, rejected={},
                    fallback=True)

    if mode == 'light':
        blocks = [sorted(board.parts)]
    jobs = []
    for block in blocks:
        rows = []
        for ref in block:
            state = (tuple(board.parts[ref]), poses.get(ref), tuple(absolute[ref]), ref in moved)
            rows.append((ref, colors.get(ref), state))
        jobs.append(tuple(rows))
    workers = min(4, len(jobs)) if mode == 'full' and jobs else 1
    if workers > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(_partition, jobs))
    else:
        results = list(map(_partition, jobs))
    orbits = sorted(list(group) for _, groups in results for group in groups)
    for ref in sorted(colors.keys() - {k for group in orbits for k in group}):
        rejected[ref] = 'distinct'
    travel = [sorted(distances[k] for k in group if k in distances) for group in orbits]
    key = fingerprint(('aa.orbit.v1', context_key, len(moves), travel, [h for h, _ in results]))
    return dict(key=key, order_key=fingerprint((key, order_hash)), mode=mode, orbits=orbits,
                partitions=len(jobs), workers=workers, parallel=workers > 1,
                permutations=math.prod(math.factorial(len(g)) for g in orbits),
                rejected=rejected, fallback=False)
