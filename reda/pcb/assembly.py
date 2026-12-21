"""Bounded, read-only assembly screening in mm. No CAD or file access in evaluate()."""
from hashlib import sha256
from itertools import combinations, product
import json
import math
import re

from .review_schedule import Schedule

EPS = 1e-8
MAX_BODIES = 96
MAX_PAIRS = 5000
MAX_SOLIDS = 64


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _json_id(params):
    """Bound the entire input, including ignored display metadata, before hashing."""
    left = 40000

    def visit(value, depth):
        nonlocal left
        left -= 1
        _require(left >= 0 and depth <= 14, 'JSON 超出预算')
        if type(value) is dict:
            for key, child in value.items():
                _require(type(key) is str, '需要字符串键')
                visit(key, depth + 1)
                visit(child, depth + 1)
        elif type(value) is list:
            for child in value:
                visit(child, depth + 1)
        elif type(value) is str:
            left -= len(value) // 32
            _require(len(value) <= 4096 and left >= 0, '字段过长')
        elif value is not None and type(value) is not bool:
            _num(value)

    visit(params, 0)
    raw = json.dumps(params, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return sha256(raw.encode()).hexdigest()


def _num(x, minimum=-1e6):
    _require(type(x) in (int, float) and minimum <= x <= 1e6, '尺寸或坐标无效')
    return x


def _vec(value, n):
    _require(type(value) is list and len(value) == n, f'需要 {n} 个坐标')
    return [_num(x) for x in value]


def _box(value, n=3):
    b = _vec(value, 2*n)
    _require(all(b[i+n] > b[i] for i in range(n)), '包络尺寸无效')
    return b


def _label(s):
    _require(type(s) is str and s.strip() and len(s) <= 256, '缺少标识')
    return s


def _rows(rows, limit):
    _require(type(rows) is list and len(rows) <= limit, '列表无效或超出预算')
    return rows


def _budget(params, name, cap):
    value = params.get(name, cap)
    _require(type(value) is int and 0 <= value <= cap, name + ' 超出范围')
    return value


def _transform(p, thickness, datum):
    """Rotate about PCB Z after turning bottom parts 180 degrees about local Y."""
    x, y = _vec(p['origin'], 2)
    angle = math.radians(_num(p.get('rotation_deg', 0)))
    c, s = math.cos(angle), math.sin(angle)
    bottom = p.get('side') == 'bottom'
    sign, z0 = (-1, 0) if bottom else (1, thickness)

    def world(q):
        u, v, w = [a-b for a, b in zip(q, datum)]
        return [x + sign*u*c - v*s, y + sign*u*s + v*c, z0 + sign*w]
    return world


def _bounds(box, world):
    points = [world(corner) for corner in product(*zip(box[:3], box[3:]))]
    return [op(axis) for op in (min, max) for axis in zip(*points)]


def _grow(b, tol):
    return [v-tol for v in b[:3]] + [v+tol for v in b[3:]]


def _gap(a, b):
    # Signed separating-axis margin. Negative means overlap on all three axes.
    return max(max(a[i]-b[i+3], b[i]-a[i+3]) for i in range(3))


def _swept(a, delta, b):
    """Intersect the three open time intervals for a linearly translating box."""
    start, stop = 0., 1.
    for i, d in enumerate(delta):
        low, high = b[i]-a[i+3], b[i+3]-a[i]
        if abs(d) <= EPS:
            if low >= -EPS or high <= EPS:
                return False
        else:
            t0, t1 = sorted((low/d, high/d))
            start, stop = max(start, t0), min(stop, t1)
    return start < stop


def _inside(box, outline):
    # Check the center by parity and exclude boundary segments entering the open
    # rectangle. Testing only four corners misses concave edge cutouts.
    x, y = (box[0]+box[3])/2, (box[1]+box[4])/2
    inside = False
    for (u, v), (r, s) in zip(outline, outline[1:]):
        if (v > y) != (s > y) and x < (r-u)*(y-v)/(s-v)+u:
            inside = not inside
        if _swept([u, v, 0, u, v, 1], [r-u, s-v, 0], box[:2]+[0]+box[3:5]+[1]):
            return False
    return inside


def _binding(p):
    model = p.get('model')
    if p.get('placeholder') or not model or model.get('placeholder'):
        return 'MODEL_MISSING'
    if (model.get('format') != 'STEP' or model.get('unit') != 'mm'
            or set(model) - {'format', 'unit', 'mpn', 'footprint', 'version', 'sha256', 'origin'}
            or any(not p.get(k) or p[k] != model.get(k) for k in ('mpn', 'footprint'))
            or not p.get('step_version') or model.get('version') != p['step_version']
            or not re.fullmatch('[a-f0-9]{64}', model.get('sha256', ''))):
        return 'MODEL_BINDING_MISMATCH'
    for key in ('mpn', 'footprint', 'version'):
        _label(model[key])
    _vec(model['origin'], 3)
    return None


def _drawing_checks(params, mounts, issue):
    drawing = params.get('board_drawing')
    if not drawing:
        issue('BOARD_DRAWING_MISSING', 'PCB', missing=True)
        return
    tol = _num(drawing['tolerance'], 0)
    if abs(params['thickness'] - _num(drawing['thickness'], EPS)) > tol + EPS:
        issue('THICKNESS_MISMATCH', 'PCB')
    expected = _rows(drawing['mounts'], 100)
    if len(mounts) != len(expected):
        issue('HOLE_COUNT', 'PCB')
    remaining = list(mounts)
    for row in expected:
        x, y, d = _vec(row, 3)
        _num(d, EPS)
        matches = [m for m in remaining if math.hypot(m[0]-x, m[1]-y) <= tol + EPS
                   and abs(m[2]-d) <= tol + EPS]
        if len(matches) != 1:
            issue('HOLE_MISMATCH', 'PCB', expected=row)
        else:
            remaining.remove(matches[0])


def _pin_checks(p, world, issue):
    pins = p.get('pins')
    if not pins:
        issue('PIN_DATA_MISSING', p['ref'], missing=True)
        return
    pin1, pin2 = [world(_vec(pins[k], 3)) for k in ('first', 'second')]
    tol = _num(pins['tolerance'], 0)
    if math.dist(pin1[:2], _vec(pins['expected_xy'], 2)) > tol + EPS:
        issue('PIN1_MISMATCH', p['ref'], measured=pin1[:2])
    pitch = math.dist(pin1[:2], pin2[:2])
    if abs(pitch - _num(pins['expected_pitch'], EPS)) > tol + EPS:
        issue('PITCH_MISMATCH', p['ref'], measured=pitch)


def _port(p, world, tol, issue):
    port = p.get('port')
    if not port:
        if p.get('connector'):
            issue('PORT_DATA_MISSING', p['ref'], missing=True)
        return None
    plug = _bounds(_box(port['plug']), world)
    opening = _box(port['opening'])
    delta = [v-o for v, o in zip(world(_vec(port['travel'], 3)), world([0, 0, 0]))]
    _require(math.hypot(*delta) > EPS, '插拔行程不能为零')
    if 'tolerance' not in port:
        issue('PORT_TOLERANCE_MISSING', p['ref'], missing=True)
    tol += _num(port.get('tolerance', 0), 0)
    gap = min(min(plug[i]-opening[i], opening[i+3]-plug[i+3]) for i in range(3))
    if gap < tol - EPS:
        issue('PORT_MISALIGNED' if gap < -EPS else 'PORT_TOLERANCE',
              p['ref'], margin_mm=gap, worst_mm=gap-tol)
    return p['ref'], plug, delta, tol


def _part(p, params, outline, kernel, issue):
    ref = _label(p['ref'])
    side = p.get('side', 'top')
    _require(side in ('top', 'bottom'), '未知安装面')
    bottom = side == 'bottom'
    if not all(k in p for k in ('side', 'rotation_deg', 'mirror')):
        issue('POSE_MISSING', ref, missing=True)
    if 'mirror' in p and p['mirror'] is not bottom:
        issue('BOTTOM_MIRROR' if bottom else 'TOP_MIRROR', ref)
    if 'tolerance' not in p:
        issue('TOLERANCE_MISSING', ref, missing=True)
    tol = _num(p.get('tolerance', 0), 0)
    t = params['thickness']
    error = _binding(p)
    datum = [0, 0, 0] if error else p['model']['origin']
    world = _transform(p, t, datum)
    actual = None
    if error:
        issue(error, ref, missing=(error == 'MODEL_MISSING'))
    elif kernel is None:
        issue('STEP_UNVERIFIED', ref, missing=True)
    elif p.get('mirror') is bottom and 'side' in p and 'rotation_deg' in p:
        actual, failure = kernel.load(p, t)
        if failure:
            issue(failure, ref, missing=True)
    if 'envelope' in p:
        box = _bounds(_box(p['envelope']), world)
    elif actual:
        box = actual
    else:
        l, b, r, u = _box(p['box'], 2)
        h = p.get('height')
        if h is None:
            issue('HEIGHT_MISSING', ref, missing=True)
            h = 1
        _num(h, EPS)
        box = [l, b, -h, r, u, 0] if bottom else [l, b, t, r, u, t+h]
        issue('PAD_BOX_ONLY', ref, missing=True)
    if actual:
        if any(actual[i] < box[i]-1e-5 or actual[i+3] > box[i+3]+1e-5 for i in range(3)):
            issue('STEP_OUTSIDE_ENVELOPE', ref, measured=actual)
        box = actual
    # Leads can enter real holes. The exported board alone cannot establish that.
    if box[2] < t - EPS and box[5] > EPS:
        issue('BOARD_INTRUSION', ref, depth_mm=min(t, box[5])-max(0, box[2]))
    if (bottom and box[2] >= 0) or (not bottom and box[5] <= t):
        issue('WRONG_BOARD_SIDE', ref)
    height = -box[2] if bottom else box[5]-t
    limit = params.get('height_limits', {}).get(side)
    if limit is None:
        issue('HEIGHT_LIMIT_MISSING', ref, missing=True)
    elif height + tol > _num(limit, EPS) + EPS:
        issue('OVERHEIGHT' if height > limit + EPS else 'HEIGHT_TOLERANCE', ref,
              height_mm=height, worst_mm=height+tol, limit_mm=limit)
    if not _inside(_grow(box, tol), outline):
        issue('BOARD_EDGE' if not _inside(box, outline) else 'EDGE_TOLERANCE', ref)
    _pin_checks(p, world, issue)
    return (ref, box, tol), _port(p, world, tol, issue)


def _screen(params, kernel=None, schedule=None):
    token = _json_id(params)
    _require(type(params) is dict and params.get('unit') == 'mm'
             and params.get('schema', 'reda.mechanical.v1') == 'reda.mechanical.v1',
             '需要毫米制机械交换数据')
    snapshot = _label(params['snapshot'])
    _num(params['thickness'], EPS)
    outline = [_vec(v, 2) for v in _rows(params['outline'], 1024)]
    _require(len(outline) >= 4 and outline[0] == outline[-1], '需要闭合板框')
    _require(abs(sum(x*b-y*a for (x, y), (a, b) in zip(outline, outline[1:]))) > EPS,
             '板框面积无效')
    parts = _rows(params['parts'], MAX_BODIES)
    obstacles = _rows(params.get('obstacles', []), MAX_BODIES)
    _require(parts and len(parts)+len(obstacles) <= MAX_BODIES, '器件为空或超出预算')
    refs = [_label(p['ref']) for p in parts+obstacles]
    _require(len(set(refs)) == len(refs), '位号重复')
    budget = _budget(params, 'pair_budget', MAX_PAIRS)
    if schedule is not None and schedule.limit is not None:
        budget = min(budget, schedule.limit)
    solid_budget = _budget(params, 'solid_budget', MAX_SOLIDS)
    issues = []
    cost = dict(pairs=0, excluded=0, candidates=0, solid_checks=0, sweeps=0)
    total = len(refs)*(len(refs)-1)//2

    def issue(code, ref, missing=False, **detail):
        issues.append(dict(code=code, ref=ref, severity='unknown' if missing else 'risk', **detail))

    if params.get('expected_snapshot', snapshot) != snapshot:
        issue('STALE_SNAPSHOT', 'PCB')
    mounts = [_vec(v, 3) for v in _rows(params.get('mounts', []), 100)]
    for x, y, diameter in mounts:
        _num(diameter, EPS)
    if mounts:
        issue('MOUNTS_NOT_DRILL_PROOF', 'PCB', missing=True)
    _drawing_checks(params, mounts, issue)
    for x, y, diameter in mounts:
        r = diameter/2
        if not _inside([x-r, y-r, 0, x+r, y+r, 1], outline):
            issue('MOUNT_EDGE', 'PCB', center=[x, y])
    bodies, sweeps = [], []
    for p in parts:
        body, sweep = _part(p, params, outline, kernel, issue)
        bodies.append(body)
        if sweep:
            sweeps.append(sweep)
    for item in obstacles:
        if 'tolerance' not in item:
            issue('TOLERANCE_MISSING', item['ref'], missing=True)
        bodies.append((item['ref'], _box(item['box']), _num(item.get('tolerance', 0), 0)))
    shapes = kernel.shapes if kernel else {}
    exhausted = False
    for (a, box, ta), (b, other, tb) in combinations(bodies, 2):
        if cost['pairs'] >= budget:
            break
        cost['pairs'] += 1
        gap = _gap(box, other)
        if gap >= ta+tb-EPS:
            cost['excluded'] += 1
            continue
        cost['candidates'] += 1
        if a in shapes and b in shapes and cost['solid_checks'] < solid_budget:
            cost['solid_checks'] += 1
            result = kernel.compare(a, b)
            if result is not None:
                volume, distance = result
                if volume > 0:
                    issue('SOLID_COLLISION', a, other=b, volume_mm3=volume)
                elif distance < ta+tb-EPS:
                    issue('TOLERANCE_INTERFERENCE', a, other=b, gap_mm=distance,
                          worst_mm=distance-ta-tb, method='solid')
                continue
            issue('SOLID_CHECK_FAILED', a, other=b, missing=True)
        elif a in shapes and b in shapes:
            exhausted = True
        issue('ENVELOPE_COLLISION' if gap < -EPS else 'TOLERANCE_INTERFERENCE',
              a, other=b, gap_mm=gap, worst_mm=gap-ta-tb, method='envelope')
    if exhausted:
        issue('SOLID_BUDGET', 'PCB', missing=True)
    for ref, plug, delta, tol in sweeps:
        for other, box, tb in bodies:
            if ref == other:
                continue
            if cost['pairs']+cost['sweeps'] >= budget:
                break
            cost['sweeps'] += 1
            if _swept(plug, delta, box):
                issue('INSERTION_BLOCKED', ref, other=other)
            elif _swept(_grow(plug, tol+tb), delta, box):
                issue('INSERTION_TOLERANCE', ref, other=other)
    expected = total + len(sweeps)*(len(refs)-1)
    if cost['pairs'] + cost['sweeps'] < expected:
        issue('PAIR_BUDGET', 'PCB', missing=True, required=expected)
    real = sorted(shapes)
    placeholders = [p['ref'] for p in parts if p['ref'] not in shapes]
    coverage = dict(total=len(parts), real=len(real), ratio=len(real)/len(parts),
                    real_refs=real, placeholders=placeholders)
    status = 'BLOCKED' if any(i['severity'] == 'risk' for i in issues) else (
        'UNVERIFIED' if issues else 'SCREENED')
    return dict(status=status, authorized=False, snapshot=snapshot, input_sha256=token,
                coverage=coverage, issues=issues, cost=cost,
                envelopes=[dict(ref=r, box=b, worst=_grow(b, t)) for r, b, t in bodies],
                scope='assembly_screening', unit='mm')


def _run(params, kernel=None, schedule=None):
    try:
        return _screen(params, kernel, schedule)
    except (TypeError, AttributeError, ValueError, KeyError, OverflowError) as exc:
        return dict(status='INVALID', authorized=False,
                    issues=[dict(code='INVALID_INPUT', severity='unknown', detail=str(exc)[:256])])


def _plan_solids(params, result, schedule):
    """Plan only unresolved pairs. A binding is never evidence of a loaded solid."""
    if result['status'] == 'INVALID':
        return schedule.report('装配输入无效，未申请实体检查')
    cost, issues = result['cost'], result['issues']
    schedule.spend(cost['pairs'] + cost['sweeps'])
    missing = {i['ref'] for i in issues if i['code'] in ('MODEL_MISSING', 'MODEL_BINDING_MISMATCH')}
    pose = {i['ref'] for i in issues if i['code'] in ('POSE_MISSING', 'TOP_MIRROR', 'BOTTOM_MIRROR')}
    stale = any(i['code'] == 'STALE_SNAPSHOT' for i in issues)
    parts = {p['ref'] for p in params['parts']}
    limit = params.get('solid_budget', MAX_SOLIDS)
    requests = 0
    reviews = []
    unexamined = 0
    for issue in issues:
        if issue['code'] == 'PAIR_BUDGET':
            unexamined = issue['required'] - schedule.used
            schedule.deferred.append('envelope_pairs')
        if issue.get('method') != 'envelope':
            continue
        a, b = issue['ref'], issue['other']
        pair = {a, b}
        if stale:
            state = 'stale_snapshot'
        elif pair & missing:
            state = 'needs_model'
        elif pair & pose:
            state = 'needs_pose'
        elif not pair <= parts:
            state = 'needs_obstacle_geometry'
        elif requests >= limit:
            state = 'deferred'
            if 'solid_review' not in schedule.deferred:
                schedule.deferred.append('solid_review')
        else:
            requests += 1
            state = 'requested' if schedule.policy == 'adaptive' else 'would_request'
        reviews.append(dict(ref=a, other=b, code=issue['code'], state=state))
        if schedule.policy == 'adaptive':
            # An overlap of bounding boxes is not a witnessed solid collision.
            issue['severity'] = 'unknown'
    if schedule.policy == 'adaptive' and issues and not any(i['severity'] == 'risk' for i in issues):
        result['status'] = 'UNVERIFIED'
    if unexamined:
        reason = '配对预算不足，未查的静态或插拔干涉仍待验'
    elif stale:
        reason = '板快照已变化，需重新导出装配数据'
    elif reviews:
        reason = '公差包络不能排除干涉，仅对具备模型与姿态的疑点对申请实体复核'
    else:
        reason = '静态包络筛查未发现需实体求交的配对，模型覆盖与插拔风险单独保留'
    plan = schedule.report(reason, capacity=params.get('pair_budget', MAX_PAIRS), **cost,
                           missing_models=len(missing), would_request=requests,
                           solid_requests=requests if schedule.policy == 'adaptive' else 0,
                           unexamined_pairs=unexamined)
    plan.update(solid_review=reviews, model_gaps=sorted(missing), solid_status='UNVERIFIED')
    return plan


def evaluate(params: dict, *, adaptive=None) -> dict:
    """Passive JSON only. Optional steps bound static and insertion pairs together."""
    if adaptive is None:
        return _run(params)
    schedule = Schedule(adaptive)
    result = _run(params, schedule=schedule)
    result['scheduling'] = _plan_solids(params, result, schedule)
    return result


def example() -> dict:
    """Synthetic J1 plug hits the screw midway. U1 and J1 overlap only at tolerance."""
    return dict(schema='reda.mechanical.v1', snapshot='demo-t15-r1', unit='mm',
                outline=[[0, 0], [30, 0], [30, 20], [0, 20], [0, 0]],
                thickness=1.6, margin=2, mounts=[], height_limits=dict(top=6, bottom=3),
                board_drawing=dict(thickness=1.6, mounts=[], tolerance=.05),
                parts=[
                    dict(ref='J1', origin=[10, 10], side='top', mirror=False, rotation_deg=0,
                         box=[8, 8, 12, 12], height=4, fixed=True,
                         tolerance=.1, envelope=[-2, -2, 0, 2, 2, 4], connector=True,
                         pins=dict(first=[-1, 0, 0], second=[1, 0, 0], expected_xy=[9, 10],
                                   expected_pitch=2, tolerance=.05),
                         port=dict(plug=[2, -1, 1, 4, 1, 3], travel=[12, 0, 0],
                                   opening=[11, 8, 2, 15, 12, 5.5], tolerance=.1)),
                    dict(ref='U1', origin=[6.85, 10], side='top', mirror=False, rotation_deg=0,
                         box=[5.85, 9, 7.85, 11], height=2, fixed=False,
                         tolerance=.1, envelope=[-1, -1, 0, 1, 1, 2],
                         pins=dict(first=[0, 0, 0], second=[0, 1, 0], expected_xy=[6.85, 10],
                                   expected_pitch=1, tolerance=.05))],
                obstacles=[dict(ref='screw', box=[18, 9, 0, 19, 11, 6], tolerance=.05)])
