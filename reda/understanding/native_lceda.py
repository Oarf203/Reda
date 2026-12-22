"""嘉立创原生文档的器件、物理焊盘锚点和直线提取。PCB 统一为顶视图 mm。"""
from collections import defaultdict

from .native_common import add, field, issue, number, parse, require, rotate
from .native_records import documents


def _mm(v):
    return round(number(v) * 0.0254, 9)


def _libraries(kinds, manifest):
    devices = {}
    footprints = {}
    pads = {}

    def record(table, key, value):
        if key and value:
            require(key not in table or table[key] == value, '同一库标识出现不同版本')
            table[key] = value

    for uid, dev in manifest.get('devices', {}).items():
        record(devices, uid, dev.get('attributes'))
    for uid, fp in manifest.get('footprints', {}).items():
        record(footprints, uid, field(fp.get('title')))
    for dev in kinds['DEVICE']:
        record(devices, dev.uid, dev.meta.get('attributes'))
    for fp in kinds['FOOTPRINT']:
        record(footprints, fp.uid, field(fp.meta.get('title')))
        record(pads, fp.uid, fp.rows.get('PAD'))
    return devices, footprints, pads


def _attrs(doc):
    attrs = defaultdict(dict)
    for item in doc.rows['ATTR'].values():
        key = item['key']
        if key not in ('Designator', 'Device', 'Footprint', 'Value', 'VALUE', 'Name', 'MPN',
                       'Manufacturer Part', 'Supplier Footprint', 'NET', 'Symbol',
                       'Pin Number', 'Pin Name'):
            continue
        parent = field(item['parentId'])
        value = field(item.get('value'))
        require(key not in attrs[parent] or value == attrs[parent][key], '同一对象属性冲突')
        attrs[parent][key] = value
    return attrs


def _symbols(docs):
    """按符号和分部建立索引，避免每个实例遍历整个符号库。"""
    tables = {}
    for doc in docs:
        if not doc.uid:
            continue
        attrs = _attrs(doc)
        units = defaultdict(list)
        for uid, pin in doc.rows['PIN'].items():
            unit = field(pin.get('partId'))
            units[unit].append((pin, attrs[uid].get('Pin Number'), attrs[uid].get('Pin Name')))
        require(doc.uid not in tables or tables[doc.uid] == units, '内嵌符号定义存在多版')
        tables[doc.uid] = units
    return tables


def _symbol_pins(body, part, units, out):
    unit = field(body.get('partId'))
    pins = units.get(unit)
    if pins is None and not unit and len(units) == 1:
        pins = next(iter(units.values()))
    if not pins:
        issue(out, '原理图器件缺少唯一的符号或分部定义')
        return
    angle = number(body.get('rotation', 0)) % 360
    simple = (body.get('isMirror') is False and angle % 90 == 0 and 'rotation' in body
              and body.get('yAxisDirection', 'up') == 'up')
    for pin, ident, name in pins:
        require(ident and not ident.startswith('='), '内嵌符号引脚编号无效')
        row = dict(ref=part['ref'], page=part['page'], pin=ident, net='')
        if name:
            row['name'] = name
        if simple and pin.get('yAxisDirection', 'up') == 'up':
            dx, dy = rotate(number(pin['x']), number(pin['y']), angle)
            row['point'] = [round(number(body['x'])+dx, 9), round(number(body['y'])+dy, 9)]
        else:
            issue(out, '镜像或姿态未确认的原理图符号仅保留引脚标识')
        add(out, 'pins', **row)


def _components(doc, attrs, library, out, symbols=None):
    devices, footprints, _ = library
    placed = {}
    pcb = doc.kind == 'PCB'
    for uid, body in doc.rows['COMPONENT'].items():
        direct = attrs[uid]
        local = body.get('attrs', {})
        require(isinstance(local, dict), '器件属性表无效')
        for k in ('Designator', 'Device', 'Footprint'):
            if direct.get(k) and local.get(k):
                require(direct[k] == local[k], '器件位号或库引用冲突')
        ref = field(direct.get('Designator') or local.get('Designator')).strip()
        if not ref or '?' in ref or ref.startswith('='):
            require(not pcb, 'PCB 位号缺失或未分配')
            continue  # 电源符号、图框等不从库模板生成位号
        device = field(direct.get('Device') or local.get('Device'))
        inherited = devices.get(device, {})

        def first(*keys):
            for mapping in (direct, local, inherited):
                for k in keys:
                    value = field(mapping.get(k))
                    if value and not value.startswith('='):
                        return value
            return ''

        fp = first('Footprint')
        part = dict(ref=ref, value=first('Value', 'VALUE') or first('Name'),
                    footprint=footprints.get(fp) or first('Supplier Footprint') or fp)
        if fp:
            part['footprint_id'] = fp
        mpn = first('Manufacturer Part', 'MPN')
        if mpn:
            part['mpn'] = mpn
        if pcb:
            layer = body.get('layerId')
            require(type(layer) is int and layer in (1, 2), 'PCB 器件板面无效')
            part.update(x=_mm(body['x']), y=_mm(body['y']), layer='top' if layer == 1 else 'bottom')
            if 'angle' in body:
                part['rotation'] = number(body['angle']) % 360
            else:
                issue(out, '缺少器件角度，未定位对应焊盘')
        else:
            part['page'] = doc.uid or doc.source
            _symbol_pins(body, part, symbols.get(first('Symbol'), {}), out)
        add(out, 'parts', **part)
        placed[uid] = part
    return placed


def _pin_position(part, pad, pin, out):
    if not pad or 'rotation' not in part:
        issue(out, '焊盘库或器件姿态缺失，仅保留引脚网络')
        return {}
    require(field(pad['num']) == pin, '焊盘号和网络分配不符')
    x, y = number(pad['centerX']), number(pad['centerY'])
    layer = pad['layerId']
    require(type(layer) is int, '焊盘层无效')
    # centerX/Y 是局部电气锚点，不加铜形偏移。底面先翻转局部 Y，再逆时针旋转。
    if part['layer'] == 'bottom':
        y = -y
        if layer in (1, 2):
            layer = 3-layer
    if layer not in (1, 2, 12) or layer == 12 and pad.get('plated') is False:
        issue(out, '焊盘层或金属化状态未确认')
        return {}
    dx, dy = rotate(x, y, part['rotation'])
    return dict(x=round(part['x'] + dx*0.0254, 9), y=round(part['y'] + dy*0.0254, 9),
                layer={1: 'top', 2: 'bottom', 12: 'both'}[layer])


def _pins(board, placed, footprints, out):
    seen = set()
    for key, row in board.rows['PAD_NET'].items():
        items = parse(key)
        require(isinstance(items, list) and len(items) == 4 and items[0] == 'PAD_NET',
                '焊盘网络标识无效')
        parent, pin, pad_id = map(field, items[1:])
        require(parent in placed, '焊盘找不到所属器件')
        net = field(row['padNet'])
        if not pin and not net:
            continue
        require(pin, '带网络焊盘缺少编号')
        part = placed[parent]
        token = (parent, pad_id or pin)
        require(token not in seen, '同一物理焊盘存在多条分配')
        seen.add(token)
        pad = footprints.get(part.get('footprint_id'), {}).get(pad_id)
        add(out, 'pins', ref=part['ref'], pin=pin, net=net, pad=pad_id,
            **_pin_position(part, pad, pin, out))


def _layers(doc):
    layers = {1: 'top', 2: 'bottom'}
    inner = set()
    positions = {}

    def ident(key, row):
        value = row.get('layerId')
        if value is None:
            value = parse(key)[1]
        require(type(value) is int, '层号无效')
        return value

    for k, row in doc.rows['LAYER'].items():
        if row.get('use') and row.get('layerType') in ('INNER', 'SIGNAL', 'PLANE', 'POWER'):
            inner.add(ident(k, row))
    if inner:
        for k, row in doc.rows['LAYER_PHYS'].items():
            i = ident(k, row)
            if i in inner or i in layers:
                positions[i] = number(row['zIndex'])
        if (positions.keys() == inner | layers.keys() and len(set(positions.values())) == len(positions)
                and positions[1] == min(positions.values()) and positions[2] == max(positions.values())):
            for index, layer in enumerate(sorted(inner, key=positions.get), 1):
                layers[layer] = f'inner{index}'
    return layers


def _lines(doc, attrs, out):
    pcb = doc.kind == 'PCB'
    layers = _layers(doc) if pcb else {}
    page = doc.uid or ('PCB' if pcb else doc.source)
    for key, row in doc.rows['LINE'].items():
        scale = _mm if pcb else number
        a = [scale(row['startX']), scale(row['startY'])]
        b = [scale(row['endX']), scale(row['endY'])]
        if pcb:
            layer = row['layerId']
            require(type(layer) is int, '走线层号无效')
            if layer not in layers:
                if row.get('netName') or layer not in range(3, 13):
                    issue(out, '未确认铜层次序，已略过对应线段')
                continue
            line = dict(layer=layers[layer], net=field(row.get('netName')),
                        group=field(row.get('groupId') or key))
            if 'width' in row:
                line['width'] = _mm(row['width'])
                require(line['width'] > 0, '走线宽度无效')
            add(out, 'tracks', a=a, b=b, page=page, **line)
        else:
            group = field(row.get('lineGroup'))
            if not group:
                issue(out, '原理图直线缺少导线组，已略过')
                continue
            if group not in doc.rows['WIRE']:
                issue(out, '线段引用的导线组缺失')
            add(out, 'segments', a=a, b=b, page=page, group=group, net=attrs[group].get('NET', ''))


def extract(files, ext, out):
    kinds, manifest = documents(files, ext, out)
    library = _libraries(kinds, manifest)
    out['schematic_unit'] = 'lceda'
    if kinds['PCB']:
        board = kinds['PCB'][0]
        attrs = _attrs(board)
        placed = _components(board, attrs, library, out)
        _pins(board, placed, library[2], out)
        for key, row in board.rows['VIA'].items():
            if row.get('viaType') != 'NORMAL':
                issue(out, '非普通过孔的层跨度不明，未纳入通孔候选')
                continue
            hole, diameter = _mm(row['holeDiameter']), _mm(row['viaDiameter'])
            require(0 < hole < diameter, '过孔孔径或外径无效')
            add(out, 'vias', group=key, x=_mm(row['centerX']), y=_mm(row['centerY']),
                net=field(row.get('netName')), drill=hole, diameter=diameter, layer='both')
        _lines(board, attrs, out)
        out['parts_source'] = 'pcb'
    else:
        out['parts_source'] = 'schematic'
        symbols = _symbols(kinds['SYMBOL'])
        issue(out, '仅有原理图，未推断引脚网络与 PCB 位置')
    for page in kinds['SCH_PAGE']:
        attrs = _attrs(page)
        if not kinds['PCB']:
            _components(page, attrs, library, out, symbols)
        _lines(page, attrs, out)
