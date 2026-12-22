"""只读 KiCad 文本 S 表达式。仅解读直接子项，不载入外部符号库、子页或模型。"""
from collections import defaultdict
import re

from .native_common import add, field, issue, number, require, rotate


class _Quoted(str):
    """区分数字网络号和新版带引号的纯数字网络名。"""


_TOKEN = re.compile(r'\s+|;[^\n]*|[()]|"(?:[^"\\]++|\\.)*+"|[^\s();"\\]+')
_ESCAPE = {'n': '\n', 'r': '\r', 't': '\t', '"': '"', '\\': '\\'}


def _tree(data, expected):
    text = data.decode('utf-8-sig')
    require('\0' not in text, 'KiCad 文档含空字符')
    stack = [[]]
    offset = count = 0
    while offset < len(text):
        match = _TOKEN.match(text, offset)
        require(match, 'KiCad 字符串或转义无效')
        raw = match.group()
        offset = match.end()
        if raw[0].isspace() or raw[0] == ';':
            continue
        count += 1
        require(count <= 600000 and len(raw) <= 1024*1024, 'KiCad 标记数或单项长度超限')
        if raw == '(':
            require(len(stack) <= 64, 'KiCad 文档嵌套过深')
            stack[-1].append([])
            stack.append(stack[-1][-1])
        elif raw == ')':
            require(len(stack) > 1 and stack[-1] and type(stack[-1][0]) is str,
                    'KiCad 括号或节点无效')
            if stack[-1][0] in ('kicad_sch', 'kicad_pcb'):
                require(len(stack) == 2, 'KiCad 文档嵌入其他设计')
            stack.pop()
        elif raw[0] == '"':
            value = re.sub(r'\\(.)', lambda m: _ESCAPE.get(m[1], m[0]), raw[1:-1])
            stack[-1].append(_Quoted(value))
        else:
            stack[-1].append(raw)
    require(len(stack) == 1 and len(stack[0]) == 1 and isinstance(stack[0][0], list)
            and stack[0][0][0] == expected, '需要唯一且完整的 KiCad 文档')
    return stack[0][0]


def _all(node, *tags):
    return (n for n in node if isinstance(n, list) and n[0] in tags)


def _one(node, tag):
    found = list(_all(node, tag))
    require(len(found) <= 1, 'KiCad 同一节点属性重复')
    return found[0] if found else None


def _atom(node, index=1):
    return str(field(node[index])) if node else ''


def _num(raw):
    require(type(raw) is str and len(raw) <= 32 and re.fullmatch(
            r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)', raw), 'KiCad 数值格式无效')
    return number(float(raw))


def _xy(node):
    require(node and len(node) >= 3, 'KiCad 坐标缺失')
    return [_num(node[1]), _num(node[2])]


def _rotation(at):
    return _num(at[3]) % 360 if len(at) > 3 and at[3] != 'unlocked' else 0


def _properties(node):
    props = {}
    for item in _all(node, 'property', 'fp_text'):
        key = _atom(item).lower()
        if key not in ('reference', 'value', 'footprint', 'mpn', 'manufacturer part'):
            continue
        value = _atom(item, 2)
        if item[0] == 'fp_text' and value in ('${REFERENCE}', '${VALUE}'):
            continue
        require(key not in props or props[key] == value, 'KiCad 位号或器件属性冲突')
        props[key] = value
    return props


def _part(props, footprint):
    ref = props.get('reference', '').strip()
    require(ref and '?' not in ref and '${' not in ref, 'KiCad 位号缺失或未分配')
    row = dict(ref=ref, value=props.get('value', ''), footprint=footprint)
    mpn = props.get('mpn') or props.get('manufacturer part')
    if mpn:
        row['mpn'] = mpn
    return row


def _layer(name):
    if name in ('F.Cu', 'B.Cu'):
        return 'top' if name == 'F.Cu' else 'bottom'
    inner = re.fullmatch(r'In([1-9][0-9]?)\.Cu', name)
    return 'inner'+inner[1] if inner else ''


def _net(node, nets, out):
    net = _one(node, 'net')
    if not net:
        return ''
    key = _atom(net)
    require(len(net) in (2, 3), '网络声明无效')
    if len(net) == 2 and isinstance(net[1], _Quoted):
        return key
    require(key.isascii() and key.isdecimal(), '网络号无效')
    if len(net) == 3:
        name = _atom(net, 2)
        require(nets.setdefault(key, name) == name and (key != '0' or not name),
                'KiCad 网络号与网名冲突')
        return name
    if key not in nets and key != '0':
        issue(out, '网络号未在板级网络表定义')
    return nets.get(key, '')


def _pcb(root, out):
    out['parts_source'] = 'pcb'
    nets = {}
    for item in _all(root, 'net'):
        if len(item) == 2 and isinstance(item[1], _Quoted):
            continue
        key = _atom(item)
        require(key.isascii() and key.isdecimal() and key not in nets and len(item) == 3,
                '板级网络声明重复或无效')
        nets[key] = _atom(item, 2)
        require(key != '0' or not nets[key], '无连接网络号被赋予网名')
    for obj in _all(root, 'footprint', 'module'):
        props = _properties(obj)
        if not props.get('reference') and not any(_all(obj, 'pad')):
            issue(out, '忽略无位号的图形封装')
            continue
        part = _part(props, _atom(obj))
        at = _one(obj, 'at')
        x, y = _xy(at)
        angle = _rotation(at)
        side = _layer(_atom(_one(obj, 'layer')))
        require(side in ('top', 'bottom'), 'KiCad 封装板面无效')
        add(out, 'parts', **part, x=x, y=-y, rotation=angle, layer=side)
        for pad in _all(obj, 'pad'):
            pin = _atom(pad)
            net = _net(pad, nets, out)
            if not pin or _atom(pad, 2) == 'np_thru_hole':
                require(not net, '有网络的焊盘没有引脚编号')
                continue
            row = dict(ref=part['ref'], pin=pin, net=net)
            local = _one(pad, 'at')
            if local:
                dx, dy = _xy(local)
                # 文件中的背面封装已反映翻面。焊盘自身角度只影响铜形。
                dx, dy = rotate(dx, -dy, angle)
                row.update(x=round(x+dx, 9), y=round(-y+dy, 9))
            else:
                issue(out, 'KiCad 焊盘缺少锚点')
            layers = _one(pad, 'layers') or []
            copper = {_layer(s) for s in layers[1:] if isinstance(s, str)} - {''}
            if '*.Cu' in layers or 'F&B.Cu' in layers or {'top', 'bottom'} <= copper:
                row['layer'] = 'both'
            elif len(copper) == 1:
                row['layer'] = copper.pop()
            else:
                issue(out, '未确认 KiCad 焊盘层')
            name = _atom(_one(pad, 'pinfunction'))
            if name:
                row['name'] = name
            add(out, 'pins', **row)
    for index, trace in enumerate(_all(root, 'segment')):
        layer = _layer(_atom(_one(trace, 'layer')))
        if not layer:
            issue(out, '略过无法确定铜层的 KiCad 走线')
            continue
        a, b = (_xy(_one(trace, k)) for k in ('start', 'end'))
        label = _atom(_one(trace, 'uuid') or _one(trace, 'tstamp')) or f'segment-{index}'
        width = _one(trace, 'width')
        extra = {}
        if width:
            extra['width'] = _num(width[1])
            require(extra['width'] > 0, '走线宽度无效')
        add(out, 'tracks', a=[a[0], -a[1]], b=[b[0], -b[1]], page='PCB',
            group=label, layer=layer, net=_net(trace, nets, out), **extra)
    for index, obj in enumerate(_all(root, 'via')):
        layers = _one(obj, 'layers') or []
        if set(layers[1:]) != {'F.Cu', 'B.Cu'} or 'blind' in obj or 'micro' in obj:
            issue(out, 'KiCad 非普通通孔或层对未知，未纳入通孔候选')
            continue
        x, y = _xy(_one(obj, 'at'))
        hole, diameter = (_num(_one(obj, k)[1]) for k in ('drill', 'size'))
        require(0 < hole < diameter, 'KiCad 过孔孔径或外径无效')
        add(out, 'vias', group=_atom(_one(obj, 'uuid')) or f'via-{index}',
            net=_net(obj, nets, out), x=x, y=-y, drill=hole, diameter=diameter, layer='both')
    if any(_all(root, 'arc', 'zone')):
        issue(out, 'KiCad 弧线和铜区未还原')


def _library(root):
    # 只索引内嵌符号中明示的引脚。键含 unit 和 body style，不在实例间展开库。
    library = defaultdict(list)
    for symbol in _all(_one(root, 'lib_symbols') or [], 'symbol'):
        name = _atom(symbol)
        for body in _all(symbol, 'symbol'):
            match = re.search(r'_([0-9]+)_([0-9]+)$', _atom(body))
            if not match:
                continue
            for pin in _all(body, 'pin'):
                key = (name, match[1], match[2], _atom(_one(pin, 'number')))
                library[key].append(_xy(_one(pin, 'at')))
    return library


def _schematic(root, out):
    page = _atom(_one(root, 'uuid')) or '1'
    out.update(parts_source='schematic', schematic_unit='mm', pages=[page])
    labels = defaultdict(set)
    for tag, scope in (('label', 'local'), ('global_label', 'global'),
                       ('hierarchical_label', 'hierarchical')):
        for obj in _all(root, tag):
            pt = _xy(_one(obj, 'at'))
            name = _atom(obj)
            require(name, 'KiCad 网络标签为空')
            add(out, 'labels', text=name, point=pt, scope=scope, page=page)
            labels[tuple(pt)].add(name)
    for obj in _all(root, 'junction'):
        add(out, 'junctions', page=page, point=_xy(_one(obj, 'at')), confirmed=True)
    for index, wire in enumerate(_all(root, 'wire')):
        pts = [_xy(n) for n in _all(_one(wire, 'pts') or [], 'xy')]
        require(len(pts) >= 2, 'KiCad 导线端点缺失')
        group = _atom(_one(wire, 'uuid')) or f'wire-{index}'
        for a, b in zip(pts, pts[1:]):
            left, right = labels[tuple(a)], labels[tuple(b)]
            # 不遍历高扇出标签集合，不把交叉或同名标签当成已验证的连通性。
            net = ''
            if len(left) <= 1 and len(right) <= 1 and len(left | right) <= 1:
                net = next(iter(left or right), '')
            else:
                issue(out, '导线端点网名冲突')
            add(out, 'segments', a=a, b=b, net=net, page=page, group=group)
    library = _library(root)
    projects = set()
    for symbol in _all(root, 'symbol'):
        props = _properties(symbol)
        if props.get('reference', '').startswith('#'):
            issue(out, '未推导电源符号及其隐式网络')
            continue
        part = _part(props, props.get('footprint', ''))
        add(out, 'parts', **part, page=page)
        paths = []
        for proj in _all(_one(symbol, 'instances') or [], 'project'):
            projects.add(_atom(proj))
            paths.extend(_all(proj, 'path'))
        require(len(projects) <= 1 and len(paths) <= 1, 'KiCad 多工程或多个层次实例，需明确选择')
        if paths:
            ref = _atom(_one(paths[0], 'reference'))
            require(not ref or ref == part['ref'], '图页实例位号与符号冲突')
        location = _one(symbol, 'at')
        angle = _rotation(location) if location else 0
        simple = location and angle % 90 == 0 and not _one(symbol, 'mirror')
        lib = _atom(_one(symbol, 'lib_id'))
        unit = _atom(_one(symbol, 'unit')) or '1'
        style = _atom(_one(symbol, 'convert')) or '1'
        for pin in _all(symbol, 'pin'):
            ident = field(_atom(pin), required=True)
            data = dict(page=page, ref=part['ref'], pin=ident, net='')
            matches = [library.get((lib, u, v, ident), []) for u in {unit, '0'} for v in {style, '0'}]
            if simple and sum(map(len, matches)) == 1:
                dx, dy = next(p[0] for p in matches if p)
                x, y = _xy(location)
                dx, dy = rotate(dx, dy, angle)
                point = [round(x+dx, 9), round(y-dy, 9)]
                names = labels[tuple(point)]
                data.update(point=point, net=next(iter(names)) if len(names) == 1 else '')
            else:
                issue(out, '符号引脚缺少唯一可定位的内嵌定义，仅保留编号')
            add(out, 'pins', **data)
    if any(_all(root, 'sheet', 'bus', 'bus_entry', 'hierarchical_label', 'no_connect')):
        issue(out, '未展开子图、总线或层次网络，未判定悬空引脚')
    issue(out, '原理图仅提取显式对象和端点标签，未求解电气连通性')


def extract(data, ext, out):
    root = _tree(data, ext[1:])
    _one(root, 'version')
    if ext == '.kicad_pcb':
        _pcb(root, out)
    else:
        _schematic(root, out)
