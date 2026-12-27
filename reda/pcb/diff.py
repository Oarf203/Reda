"""Structured PCB version diff: what moved, what was added or removed, and which copper changed."""
from collections import Counter
import math

from .ibom import geometry, _natural, _ring

LIMIT = 400


def _placement(ir):
    return {ref: c for ref, c in ir['components'].items() if c.get('placement')}


def _angle(a, b):
    d = (float(b) - float(a)) % 360
    return min(d, 360 - d)


def components(a_ir, b_ir):
    a, b = _placement(a_ir), _placement(b_ir)
    out = dict(added=sorted(b.keys() - a.keys(), key=_natural), removed=sorted(a.keys() - b.keys(), key=_natural),
               moved=[], rotated=[], flipped=[], changed=[])
    for ref in sorted(a.keys() & b.keys(), key=_natural):
        p, q = a[ref]['placement'], b[ref]['placement']
        distance = math.dist((p['x'], p['y']), (q['x'], q['y']))
        if distance > .01:
            out['moved'].append(dict(ref=ref, before=[p['x'], p['y']], after=[q['x'], q['y']],
                                     distance=round(distance, 2)))
        if _angle(p.get('angle', 0), q.get('angle', 0)) > .01:
            out['rotated'].append(dict(ref=ref, before=p.get('angle', 0), after=q.get('angle', 0)))
        if p.get('layerId') != q.get('layerId'):
            out['flipped'].append(dict(ref=ref, before='bottom' if p.get('layerId') == 2 else 'top',
                                       after='bottom' if q.get('layerId') == 2 else 'top'))
        for key in ('value', 'mpn', 'package', 'footprint_name'):
            if (a[ref].get(key) or '') != (b[ref].get(key) or ''):
                out['changed'].append(dict(ref=ref, field=key, before=a[ref].get(key), after=b[ref].get(key)))
    return out


def connections(a_ir, b_ir):
    a = {(p['ref'], str(p['pin'])): p['net'] for p in a_ir['pads']}
    b = {(p['ref'], str(p['pin'])): p['net'] for p in b_ir['pads']}
    rows = [dict(ref=ref, pin=pin, before=a.get((ref, pin)), after=b.get((ref, pin)))
            for ref, pin in a.keys() | b.keys() if a.get((ref, pin)) != b.get((ref, pin))]
    nets_a, nets_b = set(a.values()) - {''}, set(b.values()) - {''}
    return dict(pins=sorted(rows, key=lambda r: (_natural(r['ref']), _natural(r['pin']))),
                nets_added=sorted(nets_b - nets_a), nets_removed=sorted(nets_a - nets_b))


def _trace_key(c):
    ends = sorted(tuple(round(v, 2) for v in p) for p in c.path)
    return (c.net, c.layers[0], tuple(ends), round(c.width, 2))


def _via_key(c):
    # Keep the drill exact. A small change can cross a manufacturing threshold.
    return (c.net, tuple(round(v, 2) for v in c.center), round(c.width, 2), c.drill)


def _delta(a, b, key, row):
    before = Counter(key(c) for c in a)
    after = Counter(key(c) for c in b)
    added, removed = after - before, before - after
    return ([row(k) for k in sorted(added.elements(), key=str)],
            [row(k) for k in sorted(removed.elements(), key=str)])


def copper(a, b):
    traces = lambda board: [c for c in board.copper if c.kind == 'trace']
    vias = lambda board: [c for c in board.copper if c.kind == 'via']
    t_added, t_removed = _delta(traces(a), traces(b), _trace_key,
                                lambda k: dict(net=k[0], layer=k[1], points=[list(p) for p in k[2]], width=k[3]))
    v_added, v_removed = _delta(vias(a), vias(b), _via_key,
                                lambda k: dict(net=k[0], center=list(k[1]), diameter=k[2], drill=k[3]))
    length = {}
    for side, board in (('before', a), ('after', b)):
        for c in traces(board):
            length.setdefault(c.net, dict(before=0, after=0))[side] += math.dist(*c.path)
    nets = [dict(net=n, before=round(v['before'], 1), after=round(v['after'], 1),
                 delta=round(v['after'] - v['before'], 1))
            for n, v in sorted(length.items()) if abs(v['after'] - v['before']) > .5]
    return dict(traces_added=t_added, traces_removed=t_removed, vias_added=v_added, vias_removed=v_removed,
                net_length=nets)


def changes(a_ir, a, b_ir, b):
    parts = components(a_ir, b_ir)
    links = connections(a_ir, b_ir)
    metal = copper(a, b)
    outline = dict(changed=not (a.outline is not None and b.outline is not None and a.outline.equals(b.outline)),
                   before_area=round(a.outline.area, 1) if a.outline is not None else None,
                   after_area=round(b.outline.area, 1) if b.outline is not None else None)
    counts = {k: len(v) for k, v in {**parts, **links, **metal}.items()}
    counts['outline'] = int(outline['changed'])
    truncated = []
    for group in (parts, links, metal):
        for k, v in group.items():
            if len(v) > LIMIT:
                group[k] = v[:LIMIT]
                truncated.append(k)
    after_parts = {r: c['placement'] for r, c in _placement(b_ir).items()}
    before_parts = {r: c['placement'] for r, c in _placement(a_ir).items()}
    bounds = {ref: [round(v, 2) for v in box.bounds] for ref, box in b.bounds().items()}
    old = {ref: [round(v, 2) for v in box.bounds] for ref, box in a.bounds().items()}
    limits = set(a.unknown) | set(b.unknown)
    if any(c.kind == 'via' and c.drill is None for board in (a,b) for c in board.copper):
        limits.add('部分过孔缺少有效孔径，无法完整比较钻孔')
    return dict(schema='reda.pcb.diff.v1', counts=counts, identical=not limits and not any(counts.values()),
                components=parts, connections=links, copper=metal, outline=outline, truncated=truncated,
                view=dict(after=geometry(b),
                          before_outline=_ring(a.outline, 0) if a.outline is not None else [],
                          parts_after={r: [p['x'], p['y']] for r, p in after_parts.items()},
                          parts_before={r: [p['x'], p['y']] for r, p in before_parts.items()},
                          bounds_after=bounds, bounds_before=old),
                limits=sorted(limits))
