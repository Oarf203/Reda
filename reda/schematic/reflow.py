"""Opt-in local placement. Previous drawings supply coordinates only, never a verdict."""
import re

from reda.components import number
from reda.core import security
from reda.core.jsonio import load_json
from reda.hardware_ir import checked, inventory
from .semantics import natural, port_index, topology


def _baseline(pointer, pages):
    root = pointer.parent
    marker = load_json(checked(root, pointer.name))
    name = marker['name']
    if not re.fullmatch(r'G-[0-9a-f]{16}', name):
        raise ValueError('旧版编号无效')
    prefix = 'engineering/' + name + '/'
    report_path = checked(root, prefix + 'report.json')
    old_path = checked(root, prefix + 'physical-ir.json')
    if inventory(root/'engineering'/name) != marker['files']:
        raise ValueError('旧版文件已变化')
    report, old = load_json(report_path), load_json(old_path)
    rows = report['drawing']['readback']
    if ([set(row) for row in report['pages']] != list(map(set, pages)) or
            [set(row['positions']) for row in rows] != list(map(set, pages))):
        raise ValueError('图页边界变化')
    return old, {r:xy for row in rows for r,xy in row['positions'].items()}


def _changed(old, ir, pages):
    parts = ir['components']
    if old['components'].keys() != parts.keys() or any(
            c['group'] != old['components'][r]['group'] for r,c in parts.items()):
        raise ValueError('功能块边界变化')
    changed = {r for r,c in parts.items() if c != old['components'][r]}
    # A support part can switch owners without changing a single net.
    old_anchors, new_anchors = topology(old)[1], topology(ir)[1]
    for ref in old_anchors.keys() | new_anchors.keys():
        if old_anchors.get(ref) != new_anchors.get(ref):
            changed.add(ref)
            changed.update(a[ref] for a in (old_anchors,new_anchors) if ref in a)
    before, after = port_index(old, pages), port_index(ir, pages)
    for net in before.keys() | after.keys():
        if before.get(net) != after.get(net):
            for model in (old, ir):
                changed.update(pin.split('.')[0] for pin in model['nets'].get(net, []))
    if changed - parts.keys():
        raise ValueError('旧版引脚归属不完整')
    return changed


def prepare(ir, pages, pointer, retry=False):
    """Return a placement-only IR and report. Always route and review every page."""
    parts = ir['components']
    requested = ir['reflow']

    def full(reason):
        return ir, dict(mode='full', requested=requested, fallback=reason,
                        affected=sorted(parts, key=natural), fixed={})

    if retry:
        return full('retry')
    affected = set(requested)
    if pointer.exists():
        try:
            old, positions = _baseline(pointer, pages)
            affected.update(_changed(old, ir, pages))
        except security.AccessDenied:
            raise
        except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
            return full('旧版不可复用 ' + str(exc)[:160])
    else:
        positions = {r:[c['x'], c['y']] for r,c in parts.items() if 'x' in c}

    # Named module instances are indivisible. On flat sheets include the
    # support cluster, without pulling every consumer of a common rail in.
    _, anchors, _ = topology(ir)
    groups = {parts[r]['group'] for r in affected} - {'main'}
    affected.update(r for r,c in parts.items() if c['group'] in groups)
    affected.update(anchors[r] for r in list(affected) if r in anchors)
    affected.update(r for r,a in anchors.items() if a in affected)
    local, fixed = {}, {}
    for ref,c in parts.items():
        if c.get('locked'):
            fixed[ref] = [c['x'], c['y']]
            local[ref] = c
        elif ref in affected:
            local[ref] = {k:v for k,v in c.items() if k not in ('x','y')}
        else:
            xy = positions.get(ref)
            if (not isinstance(xy, list) or len(xy)!=2 or
                    not all(number(v) and abs(v)<=1e6 for v in xy)):
                return full('缺少可靠坐标 ' + ref)
            fixed[ref] = xy
            local[ref] = dict(c, locked=True, x=xy[0], y=xy[1])
    return dict(ir, components=local), dict(mode='local', requested=requested, fallback=None,
                                           affected=sorted(affected, key=natural), fixed=fixed)
