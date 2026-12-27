"""AA-29..31. Independent, read-only checks on the resolved Board model (mil).

Use the original validated planning rules, including mechanical targets. Snapshot
binding and native record verification remain with the reader and editor.
"""
from collections import Counter, defaultdict
from dataclasses import replace
import math

from shapely import affinity
from shapely.errors import GEOSException

from reda.core import security
from reda.hardware_ir.document import number, require
from . import audit, mechanical
from .geometry import point, rectangle, track, via
from .rules import FIXED_ROLES, net_width


# Absolute mil only. Never scale the tolerance with the board coordinate.
_EPS = 1e-7
_FIELDS = {
    'place_components': {'op', 'ref', 'x', 'y'},
    'remove_routes': {'op', 'net'},
    'route_pcb': {'op', 'net', 'points', 'width', 'layer'},
    'add_via': {'op', 'net', 'x', 'y', 'diameter', 'drill'},
}


def _status(failures, unknown):
    return 'FAIL' if failures else 'UNVERIFIED' if unknown else 'PASS'


def _same_point(a, b):
    return len(a) == len(b) and math.dist(a, b) <= _EPS


def _same_shape(a, b):
    if a is None or b is None:
        return a is b
    return (a is b or a.equals_exact(b, _EPS) or a.equals(b)
            or a.normalize().equals_exact(b.normalize(), _EPS))


def _same_copper(a, b):
    if (a.layers != b.layers or a.drill != b.drill or not math.isclose(a.width, b.width, rel_tol=0, abs_tol=_EPS)
            or not _same_point(a.center, b.center) or not _same_point(a.anchor, b.anchor)):
        return False
    if len(a.path) != len(b.path):
        return False
    return (any(all(_same_point(u, v) for u, v in zip(a.path, path))
                for path in (b.path, b.path[::-1])) and _same_shape(a.shape, b.shape))


def _group(items):
    groups = defaultdict(list)
    for c in items:
        groups[c.kind, c.ref, c.pad_id, c.pin, c.net, c.layers].append(c)
    return groups


def _differences(expected, actual):
    """Compare multisets. Neither record order nor trace direction is significant."""
    def order(c):
        # Stabilize ordering for shared endpoints after native conversion.
        # The comparison itself still uses the unrounded coordinates.
        def xy(p):
            return tuple(round(v, 6) for v in p)
        return xy(c.center), sorted(map(xy, c.path)), c.width, c.drill or 0, xy(c.anchor), c.shape.bounds

    left, right = _group(expected), _group(actual)
    for key in sorted(left.keys() | right.keys(), key=str):
        a, b = left[key], right[key]
        if len(a) != len(b) or any(not _same_copper(x, y) for x, y in
                                  zip(sorted(a, key=order), sorted(b, key=order))):
            yield key


def _fill_records(board):
    # Native line numbers shift when old LINE/VIA records are removed.
    return [{k: v for k, v in row.items() if k not in ('line', 'lines')}
            for row in board.fill_evidence]


def _protected(before, after, rules, dims):
    locks, mech, design = (dims[k] for k in ('locks', 'mechanical', 'rules'))
    locks.update(components=sorted(before.locked), nets=sorted(n for n in before.locked_nets if n))
    for key in ('locked', 'locked_nets'):
        if getattr(before, key) != getattr(after, key):
            locks['failures'].append('锁定集合变化 ' + key)
    for key in ('layers', 'routable', 'physical', 'rules', 'coordinate_profile'):
        if getattr(before, key) != getattr(after, key):
            design['failures'].append('层叠、工程规则或坐标约定变化 ' + key)
    design.update(layers=list(before.layers), routable=list(before.routable),
                  signal_layers=list(rules['signal_layers']), clearance_mil=rules['clearance'])
    if not set(rules['signal_layers']) <= set(before.routable):
        design['failures'].append('信号层未启用或被锁定')
    if (before.rules.get('spacing') or {}).get('resolved') is False:
        design['unknown'].append('安全间距未解析')
    mech.update(keepouts=len(before.keepouts), mounts=len(rules['mounts_mm']))
    if before.outline is None or after.outline is None:
        mech['unknown'].append('缺少闭合板框')
    if not _same_shape(before.outline, after.outline):
        mech['failures'].append('板框或开槽变化')
    if not _same_regions(before.keepouts, after.keepouts):
        mech['failures'].append('禁布区变化')
    if (before.pours != after.pours or _fill_records(before) != _fill_records(after)
            or not _same_regions(before.fills, after.fills, fill=True)):
        dims['copper']['failures'].append('覆铜区域或缓存铜形变化')
    if any(b.pours or b.fills or b.fill_evidence for b in (before, after)):
        dims['copper']['unknown'].append('覆铜需原生重铺及复验，未计入连接')

    # Reuse the authoritative mm conversion on a separate list. Never extend
    # the caller's keepouts (Board.clone shares that list).
    constraints = replace(before, keepouts=[rectangle(z) for z in rules['keepouts']])
    change = rules['mechanical']
    targets = mechanical.accept(constraints, rules, change['snapshot'] if change else None)
    for i, area in enumerate(constraints.keepouts):
        if not any(_same_shape(area, k) for k in after.keepouts):
            mech['failures'].append('未保留规则或机械禁布区、安装孔预留')
        mount = 0 <= i - len(rules['keepouts']) < len(rules['mounts_mm'])
        if mount and before.outline is not None and not before.outline.covers(area):
            mech['failures'].append('安装孔预留越界')
    for ref, target in targets.items():
        if not _same_point(after.parts.get(ref, ()), target):
            mech['failures'].append(ref + ' 未达到机械指定位置')
    mech['targets_mil'] = {ref: list(xy) for ref, xy in sorted(targets.items())}
    return targets


def _same_regions(a, b, fill=False):
    if len(a) != len(b):
        return False

    def order(row):
        return (*row[:2], row[2].bounds) if fill else row.bounds

    for x, y in zip(sorted(a, key=order), sorted(b, key=order)):
        if fill:
            if x[:2] != y[:2]:
                return False
            x, y = x[2], y[2]
        if not _same_shape(x, y):
            return False
    return True


def _additions(step, board, r):
    net = step['net']
    if step['op'] == 'add_via':
        diameter, drill = number(step['diameter']), number(step['drill'])
        require(0 < drill < diameter <= 1000 and diameter == r['via'] and drill == r['drill'],
                '过孔直径或孔径不符')
        return [via(net, (step['x'], step['y']), diameter, board.layers, drill)]
    layer, width, pts = step['layer'], number(step['width']), step['points']
    layers = r['signal_layers'] or [k for k in board.routable if k in (1, 2)]
    require(type(layer) is int and layer in layers and layer in board.routable, '非授权信号层')
    require(0 < width <= 1000 and width == net_width(r, net), '走线宽度与规则不符')
    require(isinstance(pts, list) and 2 <= len(pts) <= 256
            and all(isinstance(p, list) for p in pts), '走线折线点无效')
    return [track(net, layer, a, b, width) for a, b in zip(pts, pts[1:])]


def _operations(board, r, steps, targets, dims):
    """Account for every surviving primitive and every authorized addition."""
    report = dims['operations']
    cfg = r.get('strategy') or {}
    fixed = set(board.locked) | set(r['fixed']) | set(r.get('_fixed_origins', {}))
    fixed.update(ref for ref, role in cfg.get('roles', {}).items() if role in FIXED_ROLES)
    pads = defaultdict(list)
    counts = Counter()
    old = defaultdict(list)
    for c in board.copper:
        if c.kind == 'pad':
            pads[c.ref].append(c)
            counts[c.net] += 1
            if len(c.layers) > 1 or c.net in board.locked_nets:
                fixed.add(c.ref)
        else:
            old[c.net].append(c)
    region = rectangle(cfg['region']) if 'region' in cfg else None
    if region is not None and (board.outline is None or not board.outline.covers(region)):
        dims['mechanical']['failures'].append('局部区域超出板框或包含开槽')
    allowed = set(r['route'] or [n for n, count in counts.items() if count > 1 and n not in old])
    allowed.update(r['reroute'])
    for pair in r['pairs']:
        if allowed.intersection(pair):
            allowed.update(pair)
    moves, added, removed = {}, [], set()
    positions = board.parts.copy()
    if not isinstance(steps, (list, tuple)) or len(steps) > 64:
        report['failures'].append('操作清单无效或超过 64 项')
        steps = []
    if steps and cfg.get('restore'):
        report['failures'].append('恢复模式禁止修改')
    for i, step in enumerate(steps, 1):
        security.checkpoint()
        try:
            require(isinstance(step, dict) and isinstance(step.get('op'), str)
                    and step.keys() == _FIELDS.get(step['op']), '未知操作或字段不符')
            op = step['op']
            if op == 'place_components':
                ref = step['ref']
                xy = point((step['x'], step['y']))
                require(ref in positions and ref in pads and ref not in moves, '位号未知、无焊盘或重复移动')
                require(ref in r['movable'] or ref in targets, ref + ' 未授权移动')
                require(ref not in fixed, ref + ' 已锁定、固定或通孔器件')
                # Ordinary trials rip up first. Strategy protection also binds
                # components that were already routed on the source board.
                require(not added and not any(p.net in old and (r.get('strategy') is not None
                            or p.net not in removed) for p in pads[ref]), ref + ' 已布线，禁止移动')
                require(xy not in positions.values(), ref + ' 坐标未变化或中心重叠')
                positions[ref] = moves[ref] = xy
                continue
            net = step['net']
            require(isinstance(net, str) and net and net in r['classes'], '未知网络')
            require(net not in board.locked_nets, net + ' 网络已锁定')
            if op == 'remove_routes':
                require(net in r['reroute'] and net in old and net not in removed
                        and not added and not moves, net + ' 未授权拆线、重复拆线或顺序错误')
                require(all(c.kind in ('trace', 'via') for c in old[net]), '不允许删除非走线铜')
                require(region is None or all(region.covers(c.shape) for c in old[net]), '拆线超出局部区域')
                removed.add(net)
                continue
            require(net in allowed and counts[net] >= 2, net + ' 未授权布线或焊盘不足')
            require(net not in old or net in removed, net + ' 已有走线，未获准拆除')
            new = _additions(step, board, r)
            require(region is None or all(region.covers(c.shape) for c in new), '新增铜超出局部区域')
            added.extend(new)
        except (ValueError, TypeError, KeyError, ArithmeticError, GEOSException) as exc:
            report['failures'].append(f'操作 {i} · {exc}')
    routed = {c.net for c in added if c.kind == 'trace'}
    for net in sorted((removed | {c.net for c in added}) - routed):
        report['failures'].append(net + ' 缺少对应布线')
    report.update(count=len(steps), removed=sorted(removed), routed=sorted(routed),
                  moves=sorted(moves), added=len(added))
    fixed.update(ref for ref, group in pads.items() if any(
        p.net in old and (r.get('strategy') is not None or p.net not in removed) for p in group))
    dims['locks']['fixed'] = sorted(fixed)
    retained = [c for net, group in old.items() if net not in removed for c in group]
    dims['copper'].update(retained=len(retained), removed=sum(len(old[n]) for n in removed),
                          added=len(added))
    return moves, retained + added, region


def _placement(before, after, moves, region, rules, dims):
    evidence = dims['placement']
    failures = evidence['failures']
    evidence.update(components=len(before.parts), moved=sorted(moves))
    if before.parts.keys() != after.parts.keys():
        failures.append('器件集合变化')
    if before.placements.keys() != after.placements.keys():
        failures.append('原生位姿集合变化')
    for ref, origin in before.parts.items():
        xy = moves.get(ref, origin)
        if not _same_point(after.parts.get(ref, ()), xy):
            failures.append(ref + ' 位置与操作清单不符')
        if ref in dims['locks']['fixed'] and not _same_point(after.parts.get(ref, ()), origin):
            dims['locks']['failures'].append(ref + ' 固定件位置改变')
        p, q = before.placements.get(ref), after.placements.get(ref)
        if p is not None and q is not None:
            if ({k: v for k, v in p.items() if k not in ('x', 'y')} !=
                    {k: v for k, v in q.items() if k not in ('x', 'y')}
                    or not _same_point((q['x'], q['y']), xy)):
                failures.append(ref + ' 原生位姿、角度或安装面变化')
    if not moves:
        return
    old, new = before.bounds(), after.bounds()
    retained = [c.shape for c in before.copper if c.kind != 'pad'
                and c.net not in dims['operations']['removed']]
    gap = rules['clearance'] - _EPS
    interior = after.outline.buffer(-gap) if after.outline is not None else None
    for ref in moves:
        if ref not in new:
            failures.append(ref + ' 缺少移动后焊盘包络')
            continue
        shape = new[ref]
        if region is not None and not (region.covers(old[ref]) and region.covers(shape)):
            failures.append(ref + ' 移动超出局部区域')
        if ref in rules['zones'] and not rectangle(rules['zones'][ref]).covers(shape):
            failures.append(ref + ' 移动超出指定分区')
        if interior is not None and not interior.covers(shape):
            failures.append(ref + ' 器件包络超出板框净距')
        if (any(shape.distance(box) < gap for k, box in new.items() if k != ref)
                or any(shape.distance(k) < gap for k in after.keepouts)
                or any(shape.distance(c) < gap for c in retained)):
            failures.append(ref + ' 器件包络与邻件、原有铜或禁布区净距不足')


def _pads(before, after, moves, dims):
    pins, geom = dims['pin_nets'], dims['pad_geometry']
    original, actual = before.pads(), after.pads()
    pins.update(before=len(original), after=len(actual), nets=len({p.net for p in original if p.net}))
    geom.update(checked=len(original), tolerance_mil=_EPS)

    def mapping(pads):
        return Counter((p.ref, p.pad_id, p.pin, p.net) for p in pads)

    a, b = mapping(original), mapping(actual)
    for ref, ident, pin, net in sorted((a-b).keys() | (b-a).keys(), key=str):
        pins['failures'].append(f'{ref}.{pin} 焊盘 {ident} 与网络 {net} 映射或数量变化')
    if not original:
        geom['unknown'].append('缺少焊盘几何')
    for ref in sorted(before.parts.keys() - {p.ref for p in original}):
        geom['unknown'].append(ref + ' 缺少焊盘几何')
    expected = []
    for p in original:
        if not p.pin or p.ref not in before.parts:
            pins['unknown'].append(p.ref + ' 缺少引脚或器件依据')
        if p.ref in moves:
            x, y = before.parts[p.ref]
            dx, dy = moves[p.ref][0]-x, moves[p.ref][1]-y
            p = replace(p, shape=affinity.translate(p.shape, dx, dy),
                        center=(p.center[0]+dx, p.center[1]+dy),
                        anchor=(p.anchor[0]+dx, p.anchor[1]+dy) if p.anchor else ())
        expected.append(p)
    for _, ref, ident, pin, _, _ in _differences(expected, actual):
        geom['failures'].append(f'{ref}.{pin} 焊盘 {ident} 几何、层或锚点不符')


def _check_copper(after, expected, dims):
    evidence = dims['copper']
    actual = [c for c in after.copper if c.kind != 'pad']
    evidence.update(traces=sum(c.kind == 'trace' for c in actual),
                    vias=sum(c.kind == 'via' for c in actual))
    for kind, _, _, _, net, layers in _differences(expected, actual):
        evidence['failures'].append(f'{net} {kind} 层 {layers} 铜形、尺寸或数量与操作不符')
    if any(c.kind not in ('trace', 'via') for c in actual):
        evidence['unknown'].append('存在未建模铜图元')
    if any(c.kind=='via' and c.drill is None for c in actual):
        evidence['unknown'].append('部分过孔缺少有效孔径，需核对原始设计')
    elif evidence['vias']:
        evidence['unknown'].append('过孔设计孔径仅用于几何核对，实际成孔尺寸待验证')


def _full_audit(after, rules, evidence):
    # Audit the supplied result, never the expected geometry or a cached score.
    fresh = audit.audit(replace(after, _index=None), {k: v for k, v in rules.items() if k != '_scope'})
    evidence['failures'].extend(fresh['failures'])
    evidence['unknown'].extend(fresh['unknown'])
    evidence.update(open=list(fresh['open']), nets=len(fresh['nets']),
                    spacing_findings=fresh['spacing']['count'], electrical=len(fresh['electrical']))
    if fresh['status'] == 'FAIL' and not fresh['failures']:
        evidence['failures'].append('独立全板审计失败')
    if fresh['open'] or fresh['status'] != 'PASS':
        if not fresh['unknown'] and not fresh['failures']:
            evidence['unknown'].append('全板审计缺证或存在未确认连通的网络')
    return fresh


def verify(before, after, rules, steps) -> dict:
    """Check an independent replay or native readback against the original board.

    PASS is scoped to the resolved geometry and supplied rules. No result
    authorizes publication, manufacturing or release.
    """
    security.checkpoint()
    dims = {key: dict(failures=[], unknown=[]) for key in
            ('locks', 'mechanical', 'rules', 'operations', 'placement', 'pad_geometry',
             'pin_nets', 'copper', 'audit')}
    dims['rules']['unknown'].extend(before.unknown | after.unknown)
    report = dict(schema='reda.pcb.assurance.v1', dimensions=dims, release=False,
                  authorized=False, native_drc='UNVERIFIED', audit=None)
    try:
        targets = _protected(before, after, rules, dims)
        moves, expected, region = _operations(before, rules, steps, targets, dims)
        _placement(before, after, moves, region, rules, dims)
        _pads(before, after, moves, dims)
        _check_copper(after, expected, dims)
    except (security.AccessDenied, security.ApprovalRequired):
        raise
    except (ValueError, KeyError, TypeError, IndexError, ArithmeticError, AttributeError, GEOSException) as exc:
        dims['operations']['failures'].append(f'无法核对工程或操作 · {exc}')
        for key, evidence in dims.items():
            if key != 'audit' and not evidence['failures']:
                evidence['unknown'].append('工程保护检查未完成')
    try:
        report['audit'] = _full_audit(after, rules, dims['audit'])
    except (security.AccessDenied, security.ApprovalRequired):
        raise
    except (ValueError, KeyError, TypeError, IndexError, ArithmeticError, AttributeError, GEOSException) as exc:
        dims['audit']['unknown'].append(f'全板审计未完成 · {exc}')
    failures, unknown = set(), set()
    for evidence in dims.values():
        for key in ('failures', 'unknown'):
            evidence[key] = sorted(set(evidence[key]))
        failures.update(evidence['failures'])
        unknown.update(evidence['unknown'])
        evidence['status'] = _status(evidence['failures'], evidence['unknown'])
    report.update(status=_status(failures, unknown), failures=sorted(failures), unknown=sorted(unknown))
    return report
