"""X-16/17: bounded thermal, assembly, process and fixture screening.

See example() for the JSON schema. All lengths are mm in one board coordinate
system (bottom already mirrored). Temperatures, dissipation, effective theta,
body heights and process measurements accept a scalar or [low, high].
Body rectangles are [xmin, ymin, xmax, ymax] swept XY envelopes including
placement tolerances. Probe diameters are full widths; offset_mm is a radial
positioning error. exposed_mm denotes the usable circular contact diameter.

A refutation is local to the supplied model, list or window. No model, source
label, fixture map or asserted status constitutes production evidence.
"""

from math import hypot, isclose
import re


_MAX_ROWS = 64
_MAX_FINDINGS = 40
_SIDES = ('top', 'bottom')
# Group -> default rule links, action hint and cost tier.
_GROUPS = {
    'thermal': ([17, 37, 56], 'run_study', 2),
    'height': ([11, 20, 49], 'check_assembly', 2),
    'overlap': ([20, 49], 'check_assembly', 3),
    'window': ([45, 65], 'choose_process', 2),
    'probe': ([4, 21, 50, 62], 'check_assembly', 3),
    'input': ([55, 66], 'ask_requirement', 1),
}


def _label(value):
    if (type(value) is not str or not 1 <= len(value) <= 64
            or not value.isprintable() or value != value.strip()):
        raise ValueError('标识须为 1～64 字符的非空文本，不能含控制字符或首尾空格')
    return value


def _key(name):
    # Preserve ordinary references; encode other labels (including rail names)
    # losslessly in a separate namespace. Row order does not define identity.
    if re.fullmatch(r'[A-Za-z0-9_]+', name):
        return name
    return 'x-' + name.encode('utf-8').hex()


def _num(x, minimum=0):
    if type(x) not in (int, float) or not minimum <= x <= 1e6:
        raise ValueError('需要范围内的有限数值')
    return x


def _positive(x):
    if _num(x) <= 0:
        raise ValueError('尺寸或热阻必须大于零')
    return x


def _interval(value, check=_num):
    if type(value) is not list:
        return check(value), check(value)
    if len(value) != 2 or check(value[0]) > check(value[1]):
        raise ValueError('区间需用 [下限, 上限] 表示')
    return value[0], value[1]


def _coords(value, size):
    if type(value) is not list or len(value) != size:
        raise ValueError(f'需要 {size} 个坐标')
    return tuple(_num(v, -1e6) for v in value)


def _side(value):
    if value not in _SIDES:
        raise ValueError('板面需指定 top 或 bottom')
    return value


def _rows(items, field='ref'):
    if type(items) is not list or not 1 <= len(items) <= _MAX_ROWS:
        raise ValueError(f'须提供 1～{_MAX_ROWS} 项')
    names = set()
    rows = []
    for item in items:
        if type(item) is not dict:
            raise ValueError('条目须为对象')
        name = _label(item.get(field))
        if name in names:
            raise ValueError(f'{field} 重复：{name}')
        names.add(name)
        rows.append((name, item))
    return rows


def _finding(group, subjects, title, status, reason, followup, *, risk='medium',
             level='conditional', **extra):
    rules, action, cost = _GROUPS[group]
    suffix = '.'.join(map(_key, subjects[:2] if group == 'overlap' else subjects[:1]))
    return dict(id=f'production.{group}' + ('.' + suffix if suffix else ''),
                title=title, rules=rules.copy(), status=status, level=level,
                reason=reason, next=followup, subjects=subjects, risk=risk,
                action=action, cost=cost, **extra)


def _missing(group, reason, followup, subjects=None):
    return _finding(group, subjects or [], '生产评审资料待补', 'unknown',
                    reason, followup, risk='high', level='verification')


def _temperature(x):
    return _num(x, -273.15)


def _margin(available, required):
    # Normalize binary roundoff at inclusive boundaries, not a design tolerance.
    return 0 if isclose(available, required, rel_tol=1e-14) else available - required


def _junction(ambient_c, loss_w, theta_ja_c_per_w):
    ambient = _interval(ambient_c, _temperature)
    loss = _interval(loss_w)
    theta = _interval(theta_ja_c_per_w, _positive)
    # Monotone for nonnegative loss and effective theta. Extreme inputs may
    # be correlated; an enclosing interval crossing a limit isn't a witness.
    return [a + p * t for a, p, t in zip(ambient, loss, theta)]


def _thermal(ref, item, junction=None):
    if junction is None:
        junction = _junction(item.get('ambient_c'), item.get('loss_w'), item.get('theta_ja_c_per_w'))
    limit = _temperature(item.get('limit_c'))
    lo, hi = junction
    reason = (f'{ref} 按环境温度 + 损耗 × 有效结到环境热阻，估算结温 '
              f'{lo:g}～{hi:g} ℃，限值 {limit:g} ℃；未计额外热耦合，非实测。')
    worst, best = _margin(limit, hi), _margin(limit, lo)
    if best < 0:
        status, step = 'refuted', '复核额定工况损耗，调整散热路径后重算并测温。'
    elif worst < 0:
        status, step = 'unknown', '核实高温、高损耗和高热阻能否同时出现，优先验证临界工况。'
    else:
        status, step = 'conditional', '按同版铜皮、风道和安装状态确认热阻并做满载温升测试。'
    return _finding('thermal', [ref], '结温模型余量', status, reason, step,
                    risk='medium' if status == 'conditional' else 'high',
                    bounds=dict(junction_c=[lo, hi], limit_c=limit,
                                margin_c=[worst, best]))


def _window(feature, item):
    lo, hi = _interval(item.get('value_mm'))
    limit = _num(item.get('limit_mm'))
    direction = item.get('direction', 'min')
    if direction not in ('min', 'max'):
        raise ValueError('窗口方向只能是 min 或 max')
    floor = direction == 'min'
    preferred = item.get('preferred_mm')
    if preferred is not None:
        _num(preferred)
        if (preferred < limit if floor else preferred > limit):
            raise ValueError('推荐量产窗口不可宽于加工极限')
    extra = {}
    if 'source' in item:
        extra['source'] = _label(item['source'])
    worst, best = (lo - limit, hi - limit) if floor else (limit - hi, limit - lo)
    reason = (f'{feature} 为 {lo:g}～{hi:g} mm，给定加工极限 '
              f'{"≥" if floor else "≤"}{limit:g} mm，最小余量 {worst:g} mm。')
    if preferred is not None:
        reason += f'推荐量产{"下限" if floor else "上限"} {preferred:g} mm。'
    if best < 0:
        status, step = 'refuted', '调整尺寸或重选工艺，比对同版板厂能力表并重跑 DFM。'
    elif worst < 0:
        status, step = 'unknown', '区间跨加工极限，核实公差及最差值，调整设计使全区间进入窗口。'
    elif preferred is None:
        status, step = 'unknown', '加工极限不代表量产窗口，索取同版工艺推荐值。'
    elif (lo < preferred if floor else hi > preferred):
        status, step = 'advice', '尚在给定加工范围内，但量产裕量不足；调整尺寸或请板厂评估良率。'
    else:
        status, step = 'conditional', '与实际板厚、铜厚、工艺版本和有效报价核对后再做量产评审。'
    return _finding('window', [feature], '量产工艺窗口', status, reason, step,
                    risk='high' if worst < 0 else 'medium',
                    level='objective' if status == 'advice' else 'conditional',
                    bounds=dict(value_mm=[lo, hi], limit_mm=limit,
                                margin_mm=[worst, best], preferred_mm=preferred), **extra)


def _height(ref, item):
    lo, hi = _interval(item.get('height_mm'), _positive)
    limit = _num(item.get('height_limit_mm'))
    status = 'refuted' if lo > limit else 'unknown' if hi > limit else 'conditional'
    return _finding('height', [ref], '装配高度余量', status,
                    f'{ref} 从安装面计高 {lo:g}～{hi:g} mm，该处可用高度 {limit:g} mm，'
                    f'最小余量 {limit - hi:g} mm；仅比较给定包络。',
                    '按板厚、焊接及外壳公差复核最小可用高度，并回读同版实体。',
                    risk='medium' if status == 'conditional' else 'high',
                    bounds=dict(height_mm=[lo, hi], limit_mm=limit, margin_mm=[limit-hi, limit-lo]))


def _assembly(items, findings, *, heights=True):
    boxes = {}
    for ref, item in _rows(items):
        x1, y1, x2, y2 = _coords(item.get('rect_mm'), 4)
        if x1 >= x2 or y1 >= y2:
            raise ValueError('装配矩形需满足 xmin < xmax 且 ymin < ymax')
        side = _side(item.get('side'))
        if heights:
            try:
                findings.append(_height(ref, item))
            except ValueError as exc:
                findings.append(_missing('height', f'{ref}：{exc}', '补充器件高度区间和当地可用高度。', [ref]))
        for other, (face, a, b, c, d) in boxes.items():
            w, h = min(x2, c) - max(x1, a), min(y2, d) - max(y1, b)
            if w <= 0 or h <= 0:
                continue
            pair = sorted([ref, other])
            same = side == face
            findings.append(_finding(
                'overlap', pair, '同面包络交叠' if same else '双面投影复核',
                'conflict' if same else 'advice',
                f'{pair[0]} 和 {pair[1]} 投影相交 {w*h:g} mm²。' +
                ('同面矩形包络有冲突，不代表实体必然相撞。' if same else '位于不同板面，投影重叠不等于干涉。'),
                '核对同版实体、通孔伸出、插拔和返修工具空间。',
                level='verification' if same else 'experience', risk='high' if same else 'low',
                bounds=dict(overlap_mm2=w*h)))
        boxes[ref] = [side, x1, y1, x2, y2]
    return boxes


def _probe_model(probe):
    if type(probe) is not dict:
        raise ValueError('缺探针规格')
    sides = probe.get('sides')
    if type(sides) is not list or not 1 <= len(sides) <= 2:
        raise ValueError('缺夹具可探测板面')
    faces = {_side(side) for side in sides}
    tip, shaft = _positive(probe.get('tip_mm')), _positive(probe.get('shaft_mm'))
    offset = _num(probe.get('offset_mm'))
    if shaft < tip:
        raise ValueError('探针扫掠外径不可小于针尖直径')
    return faces, tip + 2 * offset, shaft / 2 + offset


def _contact(ref, item, model, boxes):
    """Minimum radial margin for a vertical approach to a circular pad."""
    faces, required, radius = model
    side = _side(item.get('side'))
    if side not in faces:
        return 'refuted', f'{ref} 位于夹具不能探测的 {side} 面', {}
    diameter = _num(item.get('exposed_mm'))
    pad = _margin(diameter, required) / 2
    bounds = dict(pad_margin_mm=pad)
    if pad < 0:
        return 'refuted', f'{ref} 裸露直径 {diameter:g} mm 小于所需 {required:g} mm', bounds
    x, y = _coords(item.get('xy_mm'), 2)
    if boxes is None:
        return 'unknown', f'{ref} 缺有效装配包络，不能判断遮挡', bounds
    nearest = min(((hypot(max(a-x, 0, x-c), max(b-y, 0, y-d)), body)
                   for body, (face, a, b, c, d) in boxes.items() if side == face),
                  default=None)
    if nearest is not None:
        distance, body = nearest
        gap = _margin(distance, radius)
        bounds['access_margin_mm'] = gap
        if gap < 0:
            return 'refuted', f'{ref} 到 {body} 包络 {distance:g} mm，所需半径 {radius:g} mm', bounds
    return 'conditional', f'{ref} 接触径向余量 {pad:g} mm，给定同面包络未阻挡垂直接近', bounds


def _candidates(data):
    required = data.get('required_nets')
    if type(required) is not list or not 1 <= len(required) <= _MAX_ROWS:
        raise ValueError(f'需列出 1～{_MAX_ROWS} 个必测网络')
    nets = {_label(net): [] for net in required}
    points = data.get('test_points')
    if points != []:
        for ref, point in _rows(points):
            net = _label(point.get('net'))
            if net in nets:
                nets[net].append((ref, point))
    return nets


def _probe_findings(nets, probe, boxes, findings):
    for net, candidates in nets.items():
        if not candidates:
            findings.append(_finding('probe', [net], '必测网络缺点', 'refuted',
                                     f'给定测试点表没有映射到 {net} 的点。',
                                     '核对同版网表，为该网络增加可接触测试点或补齐映射。',
                                     risk='high', level='verification'))
            continue
        attempts = []
        for ref, point in candidates:
            try:
                result = _contact(ref, point, _probe_model(probe), boxes)
            except ValueError as exc:
                result = ('unknown', f'{ref}：{exc}', {})
            attempts.append((*result, ref))
        # Accessibility is existential per required net; one blocked alternative
        # must not reject an accessible one. Missing data outranks a local failure.
        priority = {'conditional': 0, 'unknown': 1, 'refuted': 2}
        status, detail, bounds, ref = min(attempts, key=lambda row: (priority[row[0]], row[3]))
        step = {
            'conditional': '复核夹具针距、共用通道和实际压接，不能据此认定整板可测。',
            'unknown': '补全探针尺寸与偏差、可接近板面、点位及同版装配包络。',
            'refuted': '移动测试点、调整夹具方向或增加裸露面积，再复核探针通道。',
        }[status]
        rejected = sum(row[0] == 'refuted' for row in attempts)
        findings.append(_finding('probe', [net, ref], '必测网络探针可达性', status,
                                 f'{net} 的 {len(attempts)} 个点中，按夹具模型排除 {rejected} 个；{detail}。',
                                 step, risk='medium' if status == 'conditional' else 'high',
                                 bounds=bounds, level='verification'))


def evaluate(data, *, complete=False):
    """Return scoped findings only. Invalid or incomplete inputs never confer evidence."""
    if type(data) is not dict:
        return [_missing('input', '生产评审需要 JSON 对象。', '按示例提供热、装配、制造及测试数据。')]
    return _evaluate(data, None, complete)


def _evaluate(data, tasks, complete):
    findings = []
    for group, field, key, check, step in (
        ('thermal', 'thermal', 'ref', _thermal, '补齐位号、环境温度、损耗、有效热阻和结温限值。'),
        ('window', 'windows', 'feature', _window, '补齐特征、尺寸区间、方向、加工极限和同版量产推荐值。'),
    ):
        try:
            if tasks is not None:
                handlers = {group: check}
                if group == 'thermal':
                    handlers['junction'] = _junction
                previous = tasks.replay((field,), handlers)
                if previous is not None:
                    findings.extend(row for kind, row in previous if kind == group)
                    continue
            for name, item in _rows(data.get(field), key):
                if tasks is not None:
                    findings.append(_item_task(tasks, group, name, item))
                    continue
                try:
                    findings.append(check(name, item))
                except ValueError as exc:
                    findings.append(_missing(group, f'{name}：{exc}', step, [name]))
        except ValueError as exc:
            if tasks is not None and field in data:
                raise
            findings.append(_missing(group, f'{field}：{exc}', step))
    _assembly_and_probe(data, tasks, findings)
    priority = {'refuted': 0, 'conflict': 1, 'unknown': 2, 'advice': 3, 'conditional': 4}
    findings.sort(key=lambda row: (priority[row['status']], row['id']))
    if not complete and len(findings) > _MAX_FINDINGS:
        omitted = len(findings) - _MAX_FINDINGS + 1
        findings = findings[:_MAX_FINDINGS - 1]
        findings.append(_missing('input', f'输出预算不足，另有 {omitted} 项未展示，不能据此放行。',
                                 '按区域或功能分组复核，并保留邻近装配障碍。'))
    return findings


def _assembly_and_probe(data, tasks, findings):
    if tasks is not None:
        # Obstacles and contacts are coupled. Missing inputs must still take
        # the ordinary diagnostic path, never infer coverage from task counts.
        previous = tasks.replay(('bodies', 'required_nets', 'test_points', 'probe'),
                                {'height': _height, 'overlap': _envelopes, 'probe': _net_probe})
        if previous is not None:
            for kind, result in previous:
                if kind == 'overlap':
                    findings.extend(result[1])
                else:
                    findings.append(result)
            return
    try:
        if tasks is not None and 'bodies' in data:
            boxes = _assembly_tasks(tasks, data['bodies'], findings)
        else:
            boxes = _assembly(data.get('bodies'), findings)
    except ValueError as exc:
        if tasks is not None and 'bodies' in data:
            raise
        boxes = None
        findings.append(_missing('height', f'装配包络：{exc}', '补齐位号、板面、矩形包络和安装高度。'))
    try:
        nets = _candidates(data)
        probe = data.get('probe')
        if tasks is None:
            _probe_findings(nets, probe, boxes, findings)
        else:
            for net, candidates in nets.items():
                deps = [net, [point for _, point in candidates], list(_GROUPS['probe'])]
                if candidates:
                    deps.extend([probe, boxes])
                findings.append(tasks.run('probe', deps, _net_probe, net, candidates, probe, boxes))
    except ValueError as exc:
        if tasks is not None and 'required_nets' in data:
            raise
        findings.append(_missing('probe', f'测试覆盖：{exc}', '提供必测网络、点表及探针夹具规格。'))


def _envelopes(items):
    findings = []
    boxes = _assembly(items, findings, heights=False)
    return [boxes, findings]


def _net_probe(net, candidates, probe, boxes):
    findings = []
    _probe_findings({net: candidates}, probe, boxes, findings)
    return findings[0]


def _item_task(tasks, group, name, item):
    rules = list(_GROUPS[group])
    if group == 'window':
        return tasks.run(group, [item, rules], _window, name, item)
    inputs = [item.get(k) for k in ('ambient_c', 'loss_w', 'theta_ja_c_per_w')]
    junction = tasks.run('junction', [name, *inputs], _junction, *inputs)
    deps = [name, junction, item.get('limit_c'), rules]
    return tasks.run(group, deps, _thermal, name, item, junction)


def _assembly_tasks(tasks, bodies, findings):
    geometry = []
    for ref, item in _rows(bodies):
        geometry.append(dict(ref=ref, side=item.get('side'), rect_mm=item.get('rect_mm')))
        deps = [ref, item.get('height_mm'), item.get('height_limit_mm'), list(_GROUPS['height'])]
        findings.append(tasks.run('height', deps, _height, ref, item))
    boxes, overlaps = tasks.run('overlap', [geometry, list(_GROUPS['overlap'])], _envelopes, geometry)
    findings.extend(overlaps)
    return boxes


def _incremental(data, tasks, *, complete=False):
    """Form a fresh work list. Missing groups use the ordinary diagnostics."""
    fields = {
        'thermal': {'ref', 'ambient_c', 'loss_w', 'theta_ja_c_per_w', 'limit_c'},
        'windows': {'feature', 'value_mm', 'direction', 'limit_mm', 'preferred_mm', 'source'},
        'bodies': {'ref', 'side', 'rect_mm', 'height_mm', 'height_limit_mm'},
        'test_points': {'ref', 'net', 'side', 'xy_mm', 'exposed_mm'},
    }
    if not data or data.keys() - fields.keys() - {'probe', 'required_nets'}:
        raise ValueError('仅缓存已知的生产字段')
    unchanged = tasks.match_fields(data, _incremental)
    for field, allowed in fields.items():
        if field in unchanged:
            continue
        items = data.get(field, [])
        if (type(items) is not list or len(items) > _MAX_ROWS
                or any(type(item) is not dict or item.keys() - allowed for item in items)):
            raise ValueError('生产条目缺失或未识别')
    if 'probe' not in unchanged and ('probe' in data or data.get('test_points')):
        probe = data.get('probe')
        if type(probe) is not dict or probe.keys() - {'sides', 'tip_mm', 'shaft_mm', 'offset_mm'}:
            raise ValueError('探针字段缺失或未识别')
        _probe_model(probe)
    if 'test_points' not in unchanged:
        for point in data.get('test_points', []):
            _label(point.get('net'))
            _label(point.get('ref'))
            _side(point.get('side'))
            _coords(point.get('xy_mm'), 2)
            _num(point.get('exposed_mm'))
    return _evaluate(data, tasks, complete)


def example():
    """Synthetic inputs only, not recommended limits or a fabrication profile."""
    return {
        'thermal': [dict(ref='Q1', ambient_c=[40, 50], loss_w=[3, 4],
                         theta_ja_c_per_w=[30, 35], limit_c=125)],
        'bodies': [
            dict(ref='Q1', side='top', rect_mm=[2, 2, 6, 5],
                 height_mm=[2.1, 2.4], height_limit_mm=2.3),
            dict(ref='C1', side='bottom', rect_mm=[3, 3, 4, 4],
                 height_mm=1, height_limit_mm=2),
        ],
        'windows': [
            dict(feature='track', value_mm=[0.11, 0.13], direction='min',
                 limit_mm=0.1, preferred_mm=0.15, source='示例工艺 R1'),
        ],
        'required_nets': ['GND', 'BOOT'],
        'test_points': [
            dict(ref='TP1', net='GND', side='top', xy_mm=[6.3, 3], exposed_mm=1),
            dict(ref='TP2', net='BOOT', side='top', xy_mm=[9, 3], exposed_mm=1),
        ],
        'probe': dict(sides=['top'], tip_mm=0.4, shaft_mm=1.0, offset_mm=0.1),
    }
