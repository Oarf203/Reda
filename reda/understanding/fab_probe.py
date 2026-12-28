"""飞针锚点和原生板数据。坐标统一为从顶面观察的 PCB 绝对 mm，底面不再镜像。"""
import json
import math
import re
from collections import Counter, defaultdict

from .fab_io import MB, MAX_ROWS
from .fab_tables import SCALE, label, number, ref_name, side

# 仅用于导出舍入，不能当作板厂公差。贴片表按轴取整到 0.001 mm。
EPS = .00051
PLACEMENT_EPS = .001
MAX_PINS = 50000


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('飞针 JSON 键重复')
        result[key] = value
    return result


def _rows(data, name, defaults):
    section = data.get(name)
    if not isinstance(section, dict) or not isinstance(section.get('rows'), list) or not section['rows']:
        raise ValueError(f'飞针 {name} 缺失或为空')
    fields = section.get('fields')
    if fields is not None:
        if not isinstance(fields, list) or len(fields) > 64:
            raise ValueError(f'飞针 {name} 字段无效')
        fields = [label(f, '飞针列名').upper() for f in fields]
        if len(set(fields)) != len(fields):
            raise ValueError(f'飞针 {name} 列重复')
    if len(section['rows']) > (MAX_ROWS if name == 'components' else MAX_PINS):
        raise ValueError('飞针行数超限')
    for line, row in enumerate(section['rows'], 1):
        if (not isinstance(row, list) or len(row) > 64 or
                (len(row) != len(fields) if fields is not None else len(row) < len(defaults))):
            raise ValueError(f'飞针 {name} 第{line}行列数不符')
        yield line, dict(zip(fields or defaults, row))


def parse_probe(raw, board_refs):
    if (len(raw) > 8 * MB or raw.count(b'[') + raw.count(b'{') > 80000
            or raw.count(b',') > 1000000):
        raise ValueError('飞针 JSON 数据超限')
    try:
        data = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=_unique, parse_constant=number,
                          parse_float=lambda v: number(float(v)))
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ValueError('飞针 JSON 格式错误或嵌套过深') from exc
    if not isinstance(data, dict):
        raise ValueError('飞针顶层必须是对象')
    unit = label(data.get('lengthUnit'), '飞针单位').casefold()
    if unit not in SCALE:
        raise ValueError('飞针单位未知')
    scale = SCALE[unit]
    comps, anchors, seen = {}, {}, set()
    known = {ref.casefold() for ref in board_refs}
    ignored_components = 0
    fields = ('COMPONENT_NO', 'COMPONENT_NAME', 'LAYER', 'X_COORDINATE', 'Y_COORDINATE', 'ANGLE')
    for line, row in _rows(data, 'components', fields):
        ref = ref_name(row.get('COMPONENT_NAME'))
        # 独立测试焊盘可能在多层重复导出。只有板上清单未使用的 PAD 编号可排除。
        if known and ref.casefold() not in known and re.fullmatch(r'PAD\d+', ref, re.I):
            ignored_components += 1
            continue
        if ref.casefold() in seen:
            raise ValueError(f'飞针器件重复 {ref}')
        seen.add(ref.casefold())
        comps[ref] = dict(ref=ref, line=line, layer=side(row.get('LAYER')),
                          x=number(row.get('X_COORDINATE')) * scale, y=number(row.get('Y_COORDINATE')) * scale,
                          rotation=number(row.get('ANGLE')) % 360)
    fields = ('PIN_NO', 'PIN_NAME', 'PIN_X', 'PIN_Y', 'LAYER', 'PIN_TYPE', 'NET_NAME')
    duplicates = ignored = 0
    for line, row in _rows(data, 'pins', fields):
        name = label(row.get('PIN_NAME'), '飞针引脚')
        ref, _, pin = name.rpartition('_')
        if (known and ref.casefold() not in known and name.casefold() not in known
                and ref not in comps and re.fullmatch(r'PAD\d+(?:_.*)?', name, re.I)):
            ignored += 1
            continue
        if ref not in comps or not pin:
            raise ValueError(f'飞针第{line}行引脚 {name} 未对应器件')
        x, y = number(row.get('PIN_X')) * scale, number(row.get('PIN_Y')) * scale
        layer = side(row.get('LAYER'), pin=True)
        pin_type = label(row.get('PIN_TYPE', ''), '引脚类型', True).upper()
        if pin_type in ('DIP', 'PTH', 'TH', 'THT'):
            layer = 'both'
        net = label(row.get('NET_NAME'), '飞针网络', True)
        shape = label(row.get('PAD_SHAPE', ''), '焊盘形状', True).upper()
        hole = number(row.get('HOLE_SIZE', 0)) * scale
        if hole < 0:
            raise ValueError(f'飞针 {ref}.{pin} 孔径为负')
        key = (ref, pin, x, y)
        if key in anchors:
            previous = anchors[key]
            if (previous['net'], previous['layer'], previous['hole'], previous['shape']) != (net, layer, hole, shape):
                raise ValueError(f'飞针 {ref}.{pin} 同坐标重复记录网络、面别或几何冲突')
            duplicates += 1
            continue
        anchors[key] = dict(ref=ref, pin=pin, net=net, x=x, y=y, layer=layer, line=line,
                            shape=shape, hole=hole)
    if not anchors:
        raise ValueError('飞针没有有效锚点')
    stats = dict(unit=unit, components=len(comps), rows=len(data['pins']['rows']), anchors=len(anchors),
                 duplicates=duplicates, ignored_pads=ignored, ignored_components=ignored_components,
                 component_rows=len(data['components']['rows']), placed_rows=len(anchors) + duplicates)
    return comps, list(anchors.values()), stats


def native(rows, *, pins=False):
    """只复制核对所需字段。x/y 默认 mm，若提供 unit 必须明确可转换。"""
    if not isinstance(rows, list) or len(rows) > (MAX_PINS if pins else MAX_ROWS):
        raise ValueError('原生数据类型错误或数量超限')
    result, seen = [], set()
    for line, item in enumerate(rows, 1):
        if not isinstance(item, dict):
            raise ValueError(f'原生第{line}行需要字典')
        ref = ref_name(item.get('ref'))
        row = dict(ref=ref, line=line)
        if ('x' in item) != ('y' in item):
            raise ValueError(f'原生 {ref} 坐标不完整')
        if 'x' in item:
            unit = label(item.get('unit', 'mm'), '原生单位').casefold()
            if unit not in SCALE:
                raise ValueError(f'原生 {ref} 坐标单位未知')
            row.update(x=number(item['x']) * SCALE[unit], y=number(item['y']) * SCALE[unit])
        if 'layer' in item:
            row['layer'] = side(item['layer'], pins)
        if pins:
            pin = item.get('pin')
            if type(pin) is int and 0 <= pin < 10**12:
                pin = str(pin)
            row.update(pin=label(pin, '原生引脚'), net=label(item.get('net'), '原生网络', True))
        else:
            if ref.casefold() in seen:
                raise ValueError(f'原生位号重复 {ref}')
            seen.add(ref.casefold())
            for key in ('footprint', 'value', 'mpn'):
                row[key] = label(item.get(key, ''), key, True)
            if 'rotation' in item:
                row['rotation'] = number(item['rotation']) % 360
        result.append(row)
    return result


def _cell(x, y):
    return math.floor(x / EPS), math.floor(y / EPS)


def _near(x, y):
    a, b = _cell(x, y)
    for i in range(a - 1, a + 2):
        for j in range(b - 1, b + 2):
            yield i, j


def _index(rows, limit):
    cells = defaultdict(list)
    for key, x, y, row in rows:
        bucket = cells[key, _cell(x, y)]
        if len(bucket) >= limit:
            raise ValueError('同一区域锚点过密，不能唯一匹配')
        bucket.append((x, y, row))
    return cells


def _matches(index, key, row):
    x, y = row['x'], row['y']
    for cell in _near(x, y):
        for a, b, other in index.get((key, cell), ()):
            if math.hypot(x - a, y - b) <= EPS:
                yield other


def _explicit_nc(pins, intent):
    """Only an independently supplied, complete, exact map can explain empty nets."""
    names = {}
    for p in pins:
        key = p['ref'], p['pin']
        name = '.'.join(key)
        if names.setdefault(name, key) != key:
            raise ValueError('引脚意图名称有歧义 '+name)
    if not isinstance(intent, dict) or not intent or names.keys() != intent.keys():
        raise ValueError('独立接线意图未完整覆盖原生引脚')
    for p in pins:
        name = p['ref']+'.'+p['pin']
        if intent[name] != p['net']:
            raise ValueError('独立接线意图与原生网络不一致 '+name)
    return {names[name] for name, net in intent.items() if net == ''}


def compare_pins(pins, anchors, problem, *, intent=None):
    """同引脚允许多物理焊盘，匹配不唯一或复用同一锚点一律诊断。"""
    by_pin = defaultdict(list)
    for row in anchors:
        by_pin[row['ref'], row['pin']].append(row)
    index = _index(((key, p['x'], p['y'], p) for key, group in by_pin.items() for p in group), 8)
    used = set()
    checked = nc = 0
    matched_nets = set()
    explicit = _explicit_nc(pins, intent) if intent is not None else set()
    aliases = Counter(p['net'].casefold() for p in anchors) if explicit else {}
    assigned = {p['net'].casefold() for p in pins} if explicit else set()
    for row in pins:
        key = row['ref'], row['pin']
        where = f'原生/飞针 {key[0]}.{key[1]}'
        matches = list(_matches(index, key, row)) if 'x' in row else by_pin[key]
        if len(matches) != 1 or matches[0]['line'] in used:
            problem(f'{where} 坐标缺失、不一致或锚点不唯一')
            continue
        other = matches[0]
        used.add(other['line'])
        if 'x' not in row:
            problem(f'{where} 原生缺坐标，无法核实锚点', unknown=True)
        if key in explicit:
            # LCEDA emits a synthetic NET_n for each unused pad. Repeated
            # through-hole rows were already deduplicated by parse_probe.
            alias = other['net'].casefold()
            if (not re.fullmatch(r'NET_[1-9][0-9]*', other['net']) or alias in assigned
                    or aliases[alias] != 1 or len(by_pin[key]) != 1):
                problem(f'{where} NC 飞针网名不是唯一的独立占位符')
            else:
                nc += 1
        elif not row['net'] or not other['net']:
            problem(f'{where} 网络名缺失，未核实', unknown=True)
        elif row['net'] != other['net']:
            problem(f'{where} 网络不一致')
        else:
            checked += 1
            matched_nets.add(row['net'])
        if 'layer' not in row:
            problem(f'{where} 原生缺层面，未核实', unknown=True)
        elif row['layer'] != other['layer']:
            problem(f'{where} 层面不一致')
    for row in anchors:
        if row['line'] not in used:
            problem(f'飞针 {row["ref"]}.{row["pin"]} 第{row["line"]}行缺原生对应锚点')
    result = dict(matched=len(used), nets=checked, expected=len(pins))
    if intent is not None:
        # "nets" is the legacy count of physical pads with matching nets.
        result.update(explicit_nc=nc, connected_pads=checked, distinct_nets=len(matched_nets))
    return result


def compare_cam(anchors, flashes, holes, problem):
    """只把可核对的普通闪绘与通孔当作几何旁证。异形焊盘不能用重心替代锚点。"""
    copper = _index(((layer, x, y, True) for layer, points in flashes.items() for x, y in points), 32)
    drills = _index(((None, x, y, size) for x, y, size in holes), 16)
    matched = through = skipped = 0
    for row in anchors:
        where = f'飞针 {row["ref"]}.{row["pin"]}'
        layers = ('top', 'bottom') if row['layer'] == 'both' else (row['layer'],)
        if row['layer'] == 'both' and holes:
            if any(not row['hole'] or abs(size - row['hole']) <= EPS for size in _matches(drills, None, row)):
                through += 1
            else:
                problem(f'{where} 与钻孔位置或孔径不一致')
        if row['shape'] and row['shape'] not in ('C', 'O', 'R', 'RECT', 'CIRCLE', 'OVAL'):
            skipped += 1
            continue
        for layer in layers:
            if layer in flashes:
                if any(_matches(copper, layer, row)):
                    matched += 1
                else:
                    problem(f'{where} 在 {layer} 未找到对应 Gerber 闪绘', unknown=True)
    if skipped:
        problem(f'{skipped} 个异形或未知形状的焊盘，未核实 Gerber 铜形边界', unknown=True)
    return dict(flash_matches=matched, holes_matched=through, other_shapes=skipped)
