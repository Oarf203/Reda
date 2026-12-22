"""X-12..15: bounded, read-only checks of declared PCB paths, not SI/PI proofs.

See example() for the JSON schema. Coordinates and layer centre z are mm.
Pad IDs are ref.pin. Ordered path points [x, y, layer] start/end on those
pads; a same-XY layer change denotes one explicit via. Supply and return
are oppositely directed between the same two devices. For a rail, width,
thickness, via resistance, resistivity and current are scalars or [min, max].
A source identifies a user-supplied limit; its authenticity is not inferred.
Signal kinds: general, high_speed, differential, clock, sensitive. Reference
planes use closed rectangles [xmin,ymin,xmax,ymax] and an explicit list of
rectangular voids. An empty void list models an unbroken plane, not a scan.
"""
from dataclasses import dataclass
from decimal import Decimal, getcontext
import math


_CHECKS = {
    'input': ('物理预筛输入', [6, 14, 22, 38]),
    'stackup': ('叠层镜像', [6]),
    'copper': ('镜像铜厚区间', [6, 47]),
    'loop': ('引脚供回回路', [14, 33, 36]),
    'reference': ('信号参考与换层回流', [7, 10, 22, 27, 28, 35, 40]),
    'skew': ('差分对路径偏差', [24]),
    'drop': ('供回路径直流压降', [29, 30, 33, 38]),
}


def _finding(key, status, reason, followup, subjects=(), *, bounds=None, source=''):
    title, rules = _CHECKS[key.split('.')[0]]
    row = dict(id='power.' + key, title=title, rules=list(rules), status=status,
               level={'advice': 'experience', 'unknown': 'verification'}.get(status, 'conditional'),
               reason=reason, next=followup, subjects=list(dict.fromkeys(subjects)),
               risk={'refuted': 'high', 'advice': 'low'}.get(status, 'medium'), cost=2)
    if bounds:
        row['bounds'] = bounds
    if source:
        row['source'] = source
    return row


def _check(ok, why):
    if not ok:
        raise ValueError(why)


def _obj(value, name, size=32):
    _check(isinstance(value, dict) and len(value) <= size, f'{name} 需要不超过 {size} 项的对象')
    return value


def _rows(value, name, maximum, minimum=0):
    _check(isinstance(value, list) and minimum <= len(value) <= maximum,
           f'{name} 需要 {minimum}～{maximum} 项列表')
    return value


def _name(value, field='标识'):
    _check(isinstance(value, str) and 0 < len(value) <= 160
           and value.strip() == value and value.isprintable(), f'{field} 缺失或无效')
    return value


def _num(value):
    _check(type(value) in (int, float) and -1e6 <= value <= 1e6,
           '需要有限数值，绝对值不超过 1e6')
    return float(value)


def _interval(value, label, minimum=1e-9):
    _check(value is not None, f'缺少{label}')
    if not isinstance(value, list):
        value = [value, value]
    _check(len(value) == 2, f'{label} 需要数值或上下界')
    lo, hi = map(_num, value)
    _check(minimum <= lo <= hi, f'{label} 范围无效或上下界倒置')
    return lo, hi


def _source(row):
    value = row.get('source')
    return '' if value is None or value == '' else _name(value, '限值来源')


def _limit(row, field):
    if field not in row or not _source(row):
        return None
    limit = _num(row[field])
    _check(limit >= 0, f'{field} 不能为负')
    return limit


def _exceeds(value, limit):
    # Do not turn floating-point noise at equality into a counterexample.
    return value > limit and not math.isclose(value, limit, rel_tol=1e-12, abs_tol=1e-12)


def _compare(key, row, field, unit, interval, basis, followup, subjects, bounds):
    limit = _limit(row, field)
    if limit is None:
        return _finding(key, 'unknown', basis + '；缺有来源的适用上限，未作达标判断。',
                        f'补充 {field}（{unit}）及同版规范 source。', subjects, bounds=bounds)
    lo, hi = interval
    if _exceeds(lo, limit):
        status, detail = 'refuted', '给定模型下下界已超限'
    elif not _exceeds(hi, limit):
        status, detail = 'conditional', '仅给定模型下上界未超限'
    else:
        status, detail = 'unknown', '区间跨限，需收紧不确定范围'
    return _finding(key, status, f'{basis}；上限 {limit:g} {unit}，{detail}。', followup,
                    subjects, bounds={**bounds, field: limit}, source=_source(row))


@dataclass(frozen=True)
class _Path:
    pins: tuple
    net: str
    points: tuple
    length: float
    vias: int
    spec: dict

    def segments(self):
        return zip(self.points, self.points[1:])


def _metrics(points, layers):
    lengths = []
    vias = 0
    for a, b in zip(points, points[1:]):
        if a[2] == b[2]:
            _check(a != b, '存在零长走线')
            lengths.append(math.dist(a[:2], b[:2]))
        else:
            _check(a[:2] == b[:2], '换层必须提供同 XY 的过孔两端，不能斜跨层')
            vias += 1
            lengths.append(abs(layers[a[2]]['z_mm'] - layers[b[2]]['z_mm']))
    return [math.fsum(lengths), vias]


class _Board:
    def __init__(self, data):
        self.data = data
        self.layers = {}
        self.order = {}
        self.stack = _obj(data.get('stackup'), 'stackup')
        last = -math.inf
        for i, layer in enumerate(_rows(self.stack.get('layers'), '叠层', 32, 1)):
            ident = _name(_obj(layer, '层').get('id'), '层名')
            _check(ident not in self.layers, '叠层有重复层名')
            z = _num(layer.get('z_mm'))
            _check(z > last, '叠层中心 z_mm 必须从顶到底严格递增')
            last = z
            self.layers[ident] = layer
            self.order[ident] = i
        self.paths = _obj(data.get('paths', {}), 'paths', 48)
        self.pads = _obj(data.get('pads', {}), 'pads', 96)
        self.cache = {}
        self.tasks = None
        self.routes = {}

    def point(self, raw):
        x, y, layer = _rows(raw, '焊盘或路径点 [x,y,layer]', 3, 3)
        _check(_name(layer) in self.layers, '路径引用未知层')
        return _num(x), _num(y), layer

    def path(self, ident):
        _name(ident, '路径名')
        if ident in self.cache:
            return self.cache[ident]
        spec = _obj(self.paths.get(ident), '路径 ' + ident)
        net = _name(spec.get('net'), '路径网络')
        pins = tuple(_name(spec.get(field), '端点引脚') for field in ('from', 'to'))
        points = tuple(map(self.point, _rows(spec.get('points'), '路径点', 128, 2)))
        _check(pins[0] != pins[1], '路径两端引脚相同')
        for pin, endpoint in zip(pins, (points[0], points[-1])):
            _check(all(pin.rpartition('.')[::2]), '引脚必须为 位号.脚号')
            pad = _obj(self.pads.get(pin), '焊盘 ' + pin)
            _check(pad.get('net') == net and self.point(pad.get('at')) == endpoint,
                   f'{pin} 的网络、层或焊盘端点与走线不符')
        if self.tasks is None:
            length, vias = _metrics(points, self.layers)
        else:
            # Endpoints are checked against the current pads even on a hit.
            # Keep original numeric types and every ordered [x, y, layer].
            route = [ident, net, list(pins), spec['points']]
            # The same digest covers every ordered point for dependent checks.
            metrics, self.routes[ident] = self.tasks.run(
                'geometry', [self.base, route], _metrics, points, self.layers, with_digest=True)
            length, vias = metrics
        self.cache[ident] = _Path(pins, net, points, length, vias, spec)
        return self.cache[ident]

    def circuit(self, row):
        forward = self.path(row.get('supply'))
        back = self.path(row.get('return'))
        refs = [pin.rsplit('.', 1)[0] for pin in forward.pins + back.pins]
        _check(refs[0] != refs[1] and refs[:2] == refs[2:][::-1] and forward.net != back.net,
               '需要两器件间异网且方向相反的供电、回流引脚路径')
        return forward, back


def _stackup(board, row, key):
    layers = list(board.layers.values())
    if len(layers) < 2:
        return _finding(key, 'advice', '仅一层，不能比较镜像间距。', '复核板厂的单层工艺要求。')
    z = [Decimal(str(layer['z_mm'])) for layer in layers]
    gaps = [b - a for a, b in zip(z, z[1:])]
    delta = float(max(abs(a - b) for a, b in zip(gaps, reversed(gaps))))
    # Compare nominal centre spacings, not dielectric thickness or warpage.
    return _compare(key, row, 'max_gap_delta_mm', 'mm', (delta, delta),
                    f'镜像铜层中心间距最大差 {delta:g} mm，不代表介质、铜平衡或翘曲',
                    '用板厂叠层复核铜厚、介质、铜分布和翘曲。', board.layers,
                    {'gap_delta_mm': delta})


def _copper(board, row, key):
    layers = list(board.layers.values())
    _check(len(layers) > 1, '单层没有镜像层')
    lo = hi = 0
    for i in range(len(layers) // 2):
        a, b = _interval(layers[i].get('copper_um'), '成品铜厚 μm')
        c, d = _interval(layers[-1-i].get('copper_um'), '成品铜厚 μm')
        lo = max(lo, a - d, c - b)
        hi = max(hi, abs(a - d), abs(b - c))
    return _compare(key, row, 'max_copper_delta_um', 'μm', (lo, hi),
                    f'独立厚度区间下镜像铜厚最大差 {lo:g}～{hi:g} μm，非残铜率',
                    '复核板厂成品铜厚公差和镜像层铜分布。', board.layers,
                    {'copper_delta_um': [lo, hi]})


def _loop(board, row, key):
    a, b = board.circuit(row)
    total = a.length + b.length
    # Close at package pins only for the XY projection. Chords are not copper.
    points = a.points + b.points
    area = abs(math.fsum(x * v - y * u for (x, y, _), (u, v, _) in
                         zip(points, points[1:] + points[:1]))) / 2
    bounds = dict(supply_mm=a.length, return_mm=b.length, loop_mm=total,
                  via_count=a.vias + b.vias, xy_algebraic_area_mm2=area)
    return _compare(key, row, 'max_loop_mm', 'mm', (total, total),
                    f'焊盘间供电 {a.length:g} + 回流 {b.length:g} mm（含换层，不含封装内部）；'
                    f'引脚直弦闭合的 XY 代数面积绝对值 {area:g} mm²，可抵消，非电感',
                    '复核引脚和回流铜，比较缩短两条路径或减少换层的方案。', a.pins + b.pins, bounds)


def _resistance(board, path, rho):
    # rho [Ω·mm²/m] * length [mm] / area [mm²] -> mΩ.
    width = _interval(path.spec.get('width_mm'), '线宽 mm')
    via = _interval(path.spec.get('via_mohm'), '单孔电阻 mΩ') if path.vias else (0, 0)
    terms = [[path.vias * value] for value in via]
    for a, b in path.segments():
        if a[2] != b[2]:
            continue
        thickness = _interval(board.layers[a[2]].get('copper_um'), '成品铜厚 μm')
        length = math.dist(a[:2], b[:2])
        for i in (0, 1):
            terms[i].append(rho[i] * length * 1000 / (width[1-i] * thickness[1-i]))
    return tuple(map(math.fsum, terms))


def _drop(board, row, key):
    a, b = board.circuit(row)
    _check(row.get('topology') == 'series', '需明确单支路串联模型，不能推断平面或并联分流')
    current = _interval(row.get('current_a'), '电流 A', 0)
    rho = _interval(row.get('rho_ohm_mm2_m'), '工况电阻率 Ω·mm²/m')
    ra, rb = _resistance(board, a, rho), _resistance(board, b, rho)
    resistance = [x + y for x, y in zip(ra, rb)]
    drop = [r * i for r, i in zip(resistance, current)]
    return _compare(key, row, 'max_drop_mv', 'mV', drop,
                    f'供回串联铜线与过孔直流估算 {drop[0]:g}～{drop[1]:g} mV，'
                    '不含接触、分流、瞬态或自热反馈',
                    '复核温度下的电阻率、成品铜厚和孔阻范围；按最重负载测两端压降。',
                    a.pins + b.pins, dict(resistance_mohm=resistance, drop_mv=drop))


def _differential(board, row):
    a, b = board.path(row.get('path')), board.path(row.get('mate'))
    ends = {pin.rsplit('.', 1)[0] for pin in a.pins}
    _check(a.net != b.net and len(ends) == 2 and ends == {p.rsplit('.', 1)[0] for p in b.pins},
           '差分路径须异网且有相同收发端器件')
    return a, b


def _skew(board, row, key):
    a, b = _differential(board, row)
    delta = abs(a.length - b.length)
    return _compare(key, row, 'max_skew_mm', 'mm', (delta, delta),
                    f'两路含孔几何长度差 {delta:g} mm，非传播时延差',
                    '按接口规范核对封装延时、介质、耦合及分段匹配。', a.pins + b.pins,
                    dict(length_mm=a.length, mate_mm=b.length, skew_mm=delta))


def _rect(value):
    x, y, u, v = map(_num, _rows(value, '平面矩形', 4, 4))
    _check(x < u and y < v, '参考面或空洞矩形范围无效')
    return x, y, u, v


def _touches(a, b, rect):
    """Clip a line segment against both slabs; include tangency."""
    lo, hi = 0.0, 1.0
    for i in (0, 1):
        delta = b[i] - a[i]
        if delta == 0:
            if not rect[i] <= a[i] <= rect[i+2]:
                return False
        else:
            t, u = (rect[i] - a[i]) / delta, (rect[i+2] - a[i]) / delta
            lo, hi = max(lo, min(t, u)), min(hi, max(t, u))
    return lo <= hi


@dataclass(frozen=True)
class _Plane:
    index: int
    net: str
    rect: tuple
    voids: tuple

    def covers(self, a, b):
        x, y, u, v = self.rect
        return (all(x <= p[0] <= u and y <= p[1] <= v for p in (a, b))
                and not any(_touches(a, b, hole) for hole in self.voids))


def _plane(board, layer):
    ref = _name(board.layers[layer].get('reference'), '相邻参考层')
    _check(ref in board.layers and abs(board.order[ref] - board.order[layer]) == 1,
           '未确定相邻参考层，不能据此推断实际回流')
    spec = board.layers[ref]
    return _Plane(board.order[ref], _name(spec.get('net'), '参考平面网络'),
                  _rect(spec.get('outline_mm')),
                  tuple(map(_rect, _rows(spec.get('voids_mm'), '显式平面空洞表', 32))))


def _stitch(board, point, p, q):
    _check(p.net == q.net, '换参考网络，需另查耦合与回流方案，不能假设共地')
    distances = []
    for via in _rows(board.data.get('return_vias'), '回流过孔表', 64):
        if _name(_obj(via, '回流过孔').get('net')) != p.net:
            continue
        start, end = _rows(via.get('span'), '过孔层跨', 2, 2)
        _check(_name(start) in board.order and _name(end) in board.order, '回流孔层跨无效')
        i, j = sorted((board.order[start], board.order[end]))
        xy = tuple(map(_num, _rows(via.get('xy_mm'), '回流孔坐标', 2, 2)))
        if all(i <= plane.index <= j and plane.covers(xy, xy) for plane in (p, q)):
            distances.append(math.dist(point[:2], xy))
    _check(distances, '未找到覆盖两个同网参考面的回流孔，需核实回流路径')
    return min(distances)


def _reference(board, row, key):
    kind = row.get('kind')
    _check(kind in ('general', 'high_speed', 'differential', 'clock', 'sensitive'),
           '缺少有效信号类别 kind')
    required = row.get('require_continuity', False)
    _check(type(required) is bool, 'require_continuity 必须是布尔值')
    names = [_name(row.get('path'))]
    if kind == 'differential':
        names.append(_name(row.get('mate')))
        paths = _differential(board, row)
    else:
        paths = (board.path(names[0]),)
    if kind == 'general' and not required and 'max_stitch_mm' not in row:
        return _finding(key, 'advice', '普通信号未指定连续参考要求，不套用高速规则。',
                        '结合边沿、接口和叠层确认是否需专项检查。', names)
    source = _source(row)
    limit = _limit(row, 'max_stitch_mm')
    hits = checked = 0
    distances, issues = [], []
    planes = {}
    for path in paths:
        for a, b in path.segments():
            try:
                for layer in (a[2], b[2]):
                    if layer not in planes:
                        planes[layer] = _plane(board, layer)
                p, q = planes[a[2]], planes[b[2]]
                _check(path.net not in (p.net, q.net), '信号本身不能充当其回流参考网络')
                checked += 1
                if p == q:
                    hits += not p.covers(a, b)
                else:
                    hits += not (p.covers(a, a) and q.covers(b, b))
                    distances.append(_stitch(board, a, p, q))
            except ValueError as exc:
                issues.append(str(exc))

    bounds = dict(reference_hits=hits, checked_segments=checked)
    reason = f'声明的相邻参考面矩形模型：走线中心线触及空洞或越界 {hits} 段'
    worst = max(distances, default=None)
    if worst is not None:
        bounds['worst_stitch_mm'] = worst
        reason += f'；换参考层最远的最近同网回流孔为 {worst:g} mm'
        if limit is None:
            issues.append('缺有来源的回流孔距离上限')
        else:
            bounds['max_stitch_mm'] = limit
            reason += f'，上限 {limit:g} mm'
    if not (required and source):
        issues.append('未提供适用的连续参考要求及来源')
    if issues:
        reason += '；' + '；'.join(dict.fromkeys(issues[:2]))
    violation = (hits and required and source) or (
        worst is not None and limit is not None and _exceeds(worst, limit))
    status = 'refuted' if violation else 'unknown' if issues else 'conditional'
    return _finding(key, status, reason + '。不证明真实回流或阻抗。',
                    '核对同版平面边界、反焊盘与回流孔表；对换参考网络另查耦合。', names,
                    bounds=bounds, source=source)


def _run(checker, board, raw, key):
    if board.tasks is not None:
        return _task(checker, board, raw, key)
    try:
        return checker(board, _obj(raw, key), key)
    except ValueError as exc:
        return _finding(key, 'unknown', f'资料不足：{exc}。', '核对同版焊盘、走线、叠层和工况输入后重算。')


def _checks(board):
    groups = [('loops', 'loop', _loop), ('rails', 'drop', _drop),
              ('signals', 'reference', _reference)]
    results = [_run(_stackup, board, board.stack, 'stackup')]
    if 'max_copper_delta_um' in board.stack:
        results.append(_run(_copper, board, board.stack, 'copper'))
    for field, prefix, checker in groups:
        for i, spec in enumerate(_rows(board.data.get(field, []), field, 8)):
            results.append(_run(checker, board, spec, f'{prefix}.{i}'))
            if field == 'signals' and isinstance(spec, dict) and spec.get('kind') == 'differential':
                results.append(_run(_skew, board, spec, f'skew.{i}'))
    return results


def evaluate(data):
    """Evaluate one power-domain object. At most 34 findings; never writes the input."""
    try:
        data = _obj(data, '物理预筛')
        _check(data.get('unit', 'mm') == 'mm', '请统一换算坐标为 mm')
        return _checks(_Board(data))
    except ValueError as exc:
        return [_finding('input', 'unknown', f'无法预筛：{exc}。', '按示例核对单位、叠层和清单规模后分批提交。')]


def _fields(row, allowed):
    _check(type(row) is dict and len(row) <= len(allowed) and not row.keys() - allowed,
           '仅缓存已知的电气字段')


def _route_id(value):
    value = _name(value)
    _check(all(c.isalnum() or c in '_+-' for c in value), '仅缓存板内走线标识')
    return value


def _projection(data):
    """Only these two positions can describe routes. All strings and nested
    fields still pass the bounded generic guard before any task lookup.
    """
    _fields(data, {'unit', 'stackup', 'pads', 'paths', 'loops', 'rails', 'signals', 'return_vias'})
    _check(data.get('unit', 'mm') == 'mm', '坐标单位需为 mm')
    routes = _obj(data.get('paths', {}), 'paths', 48)
    for name, spec in routes.items():
        _route_id(name)
        _fields(spec, {'net', 'from', 'to', 'points', 'width_mm', 'via_mohm'})
        _rows(spec.get('points'), '路径点', 128, 2)
    signals = []
    rows = _rows(data.get('signals', []), 'signals', 8)
    _check(type(rows) is list, '信号清单需为 JSON 数组')
    for row in rows:
        _fields(row, {'path', 'mate', 'kind', 'require_continuity', 'max_stitch_mm',
                      'max_skew_mm', 'source'})
        ident = _route_id(row.get('path'))
        _check(ident in routes, '缺少走线')
        if 'mate' in row:
            _route_id(row['mate'])
        for limit in ('max_skew_mm', 'max_stitch_mm'):
            if limit in row:
                _check(_num(row[limit]) >= 0, '信号上限无效')
        signals.append({('route' if k == 'path' else k): v for k, v in row.items()})
    return {('routes' if k == 'paths' else k): signals if k == 'signals' else v
            for k, v in data.items()}


def _restore(projected):
    """Reverse the two guarded key aliases without changing order or adding fields."""
    if 'signals' in projected:
        projected['signals'] = [{('path' if k == 'route' else k): v for k, v in row.items()}
                                for row in projected['signals']]
    return {('paths' if k == 'routes' else k): v for k, v in projected.items()}


def _incremental(data, tasks):
    """Reject untyped or oversized members, including unreferenced geometry."""
    board = _Board(data)
    _fields(board.stack, {'layers', 'source', 'max_gap_delta_mm', 'max_copper_delta_um'})
    for layer in board.layers.values():
        _fields(layer, {'id', 'z_mm', 'copper_um', 'reference', 'net', 'outline_mm', 'voids_mm'})
        if 'copper_um' in layer:
            _interval(layer['copper_um'], '成品铜厚')
        if 'outline_mm' in layer:
            _rect(layer['outline_mm'])
        for rect in _rows(layer.get('voids_mm', []), '平面空洞', 32):
            _rect(rect)
        for field in ('reference', 'net'):
            if field in layer:
                _name(layer[field])
    for pin, pad in board.pads.items():
        _fields(pad, {'net', 'at'})
        _check(all(_name(pin).rpartition('.')[::2]), '引脚必须为 位号.脚号')
        _name(pad.get('net'))
        board.point(pad.get('at'))
    for via in _rows(data.get('return_vias', []), '回流过孔', 64):
        _fields(via, {'net', 'span', 'xy_mm'})
        _name(via.get('net'))
        for layer in _rows(via.get('span'), '过孔层跨', 2, 2):
            _check(_name(layer) in board.layers, '回流孔层跨无效')
        for coord in _rows(via.get('xy_mm'), '回流孔坐标', 2, 2):
            _num(coord)
    board.tasks = tasks
    board.base = tasks.digest([data.get('unit'), board.stack['layers'], 'binary64'])
    for ident, spec in board.paths.items():
        for field in ('width_mm', 'via_mohm'):
            if field in spec:
                _interval(spec[field], field)
        board.path(ident)
    return _checks(board)


def _task(checker, board, raw, key):
    kind = key.split('.')[0]
    deps = [board.base, key, list(_CHECKS[kind])]
    if kind in ('stackup', 'copper'):
        limit = 'max_gap_delta_mm' if kind == 'stackup' else 'max_copper_delta_um'
        row = {k: raw[k] for k in (limit, 'source') if k in raw}
        if kind == 'stackup':
            deps.append(str(getcontext()))
    elif kind in ('loop', 'drop'):
        fields = {'supply', 'return', 'source'}
        fields.update({'topology', 'current_a', 'rho_ohm_mm2_m', 'max_drop_mv'}
                      if kind == 'drop' else {'max_loop_mm'})
        _fields(raw, fields)
        row = raw
        for field in ('supply', 'return'):
            ident = _route_id(row.get(field))
            path = board.path(ident)
            deps.append(board.routes[ident])
            if kind == 'drop':
                deps.append(path.spec.get('width_mm'))
                if path.vias:
                    deps.append(path.spec.get('via_mohm'))
    else:
        row = {k: v for k, v in raw.items() if k not in ('path', 'mate')}
        if kind == 'skew':
            row.pop('require_continuity', None)
            row.pop('max_stitch_mm', None)
        else:
            row.pop('max_skew_mm', None)
        names = [raw['path']]
        if raw.get('kind') == 'differential':
            names.append(_route_id(raw.get('mate')))
        for ident in names:
            board.path(ident)
            deps.append(board.routes[ident])
        if kind == 'reference' and any(board.path(n).vias for n in names):
            deps.append(board.data.get('return_vias'))
    _source(row)
    for field, value in row.items():
        if field.startswith('max_'):
            _check(_num(value) >= 0, '上限无效')
    deps.append(row)
    return board.tasks.run(kind, deps, checker, board, raw, key)


def example():
    """Synthetic geometry and limits, not manufacturing defaults."""
    source = '演示项目约束 R1（仅示例）'
    layers = [
        dict(id='Top', z_mm=0, copper_um=35, reference='G1'),
        dict(id='G1', z_mm=0.2, copper_um=18, net='GND', outline_mm=[-1, -2, 10, 6], voids_mm=[]),
        dict(id='G2', z_mm=0.8, copper_um=18, net='GND', outline_mm=[-1, -2, 10, 6], voids_mm=[]),
        dict(id='Bottom', z_mm=1, copper_um=35, reference='G2'),
    ]
    pads, paths = {}, {}

    def route(name, net, start, end, points):
        pads[start] = dict(net=net, at=list(points[0]))
        pads[end] = dict(net=net, at=list(points[-1]))
        paths[name] = {'net': net, 'from': start, 'to': end, 'points': points, 'width_mm': 0.5}

    route('feed', 'VDD', 'U1.OUT', 'U2.VDD',
          [[0, 0, 'Top'], [0, -1.5, 'Top'], [3, -1.5, 'Top'], [3, 0, 'Top']])
    route('back', 'GND', 'U2.GND', 'U1.GND', [[3, 1, 'Top'], [0, 1, 'Top']])
    for net, y in [('DP', 3), ('DN', 4)]:
        route(net, net, 'U2.' + net, 'J1.' + net,
              [[1, y, 'Top'], [5, y, 'Top'], [5, y, 'Bottom'], [9, y, 'Bottom']])
    pair = {'supply': 'feed', 'return': 'back', 'source': source}
    return dict(unit='mm', stackup=dict(layers=layers, max_gap_delta_mm=0.01,
                                       max_copper_delta_um=2, source=source),
                pads=pads, paths=paths, loops=[dict(pair, max_loop_mm=8)],
                rails=[dict(pair, topology='series', current_a=[1, 2],
                            rho_ohm_mm2_m=0.0175, max_drop_mv=12)],
                signals=[dict(kind='differential', path='DP', mate='DN', max_skew_mm=0.1,
                              require_continuity=True, max_stitch_mm=0.6, source=source)],
                return_vias=[dict(net='GND', span=['Top', 'Bottom'], xy_mm=[5, 3.5])])
