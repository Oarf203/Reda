"""Z06 表格。按列名和坐标语义对齐，不用扩展名推断分隔符或把备注当成料号。"""
import csv
import io
import math
import re
import xml.etree.ElementTree as ET

from .fab_io import MAX_COLS, MAX_ROWS, MB, archive, decode, read_file


def label(value, field, optional=False):
    if not isinstance(value, str) or len(value) > 256 or any(
            ord(c) < 32 or 0xd800 <= ord(c) <= 0xdfff for c in value):
        raise ValueError(f'{field} 文本无效或过长')
    value = value.strip()
    if not value and not optional:
        raise ValueError(f'{field} 为空')
    return value


def ref_name(value):
    ref = label(value, '位号')
    if not re.fullmatch(r'[A-Za-z_\u3400-\u9fff][\w.+/-]{0,62}', ref) or ref.casefold() in (
            'none', 'null', 'n/a', 'dnp', 'nc', 'na', 'ref', 'designator', '位号'):
        raise ValueError(f'位号无效 {ref}')
    return ref


def number(value):
    if isinstance(value, str):
        if len(value) > 40 or not re.fullmatch(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)', value):
            raise ValueError('数值格式无效')
        value = float(value)
    if type(value) not in (int, float) or abs(value) > 1e8 or not math.isfinite(value):
        raise ValueError('数值非有限或越界')
    return float(value)


def side(value, pin=False):
    sides = {'t': 'top', 'top': 'top', 'toplayer': 'top', 'f.cu': 'top', '顶层': 'top',
             'b': 'bottom', 'bottom': 'bottom', 'bottomlayer': 'bottom', 'b.cu': 'bottom',
             '底层': 'bottom', 'both': 'both', 'multi': 'both', '双面': 'both'}
    layer = sides.get(label(value, '层面').casefold().replace(' ', ''))
    if layer is None or (not pin and layer == 'both'):
        raise ValueError('层面未知')
    return layer


SCALE = {'mm': 1, '毫米': 1, 'mil': .0254, 'mils': .0254, 'in': 25.4, 'inch': 25.4}
UNITS = '|'.join(SCALE)


def coordinate(value, unit=''):
    if isinstance(value, str):
        match = re.fullmatch(r'([+\-0-9.]+)\s*(' + UNITS + r')?', value.casefold())
        if not match:
            raise ValueError('坐标格式无效')
        value, suffix = match.groups()
        if suffix and unit and SCALE.get(unit) != SCALE[suffix]:
            raise ValueError('坐标单位冲突')
        unit = suffix or unit
    if not isinstance(unit, str) or unit not in SCALE:
        raise ValueError('坐标缺少明确单位或单位未知')
    return number(value) * SCALE[unit]


def _xml(data):
    if len(data) > 5 * MB or data.count(b'<') > 200000 or b'\0' in data or b'<!' in data:
        raise ValueError('不支持的 XML 声明或节点超限')
    try:
        return ET.fromstring(data.decode('utf-8-sig'))
    except ET.ParseError as exc:
        raise ValueError('XLSX XML 格式错误') from exc


def _sheet(data):
    files = dict(archive(data, 12 * MB))
    sheets = [v for k, v in files.items() if k.startswith('xl/worksheets/') and k.endswith('.xml')]
    if len(sheets) != 1:
        raise ValueError('XLSX 需要唯一工作表')
    shared = []
    if 'xl/sharedStrings.xml' in files:
        shared = [''.join(s.itertext()) for s in _xml(files['xl/sharedStrings.xml']).findall('{*}si')]
    previous = 0
    for row in _xml(sheets[0]).iterfind('.//{*}sheetData/{*}row'):
        line = int(row.get('r', str(previous + 1)))
        if line <= previous or line > MAX_ROWS + 1:
            raise ValueError('XLSX 行号无效或超限')
        previous = line
        values = []
        for cell in row.findall('{*}c'):
            addr = re.fullmatch('([A-Z]{1,2})([1-9][0-9]{0,5})', cell.get('r', ''))
            if not addr or int(addr[2]) != line or cell.find('{*}f') is not None:
                raise ValueError(f'XLSX 第{line}行单元格地址或公式不支持')
            col = 0
            for ch in addr[1]:
                col = col * 26 + ord(ch) - 64
            if not len(values) < col <= MAX_COLS:
                raise ValueError(f'XLSX 第{line}行列错位或超限')
            typ = cell.get('t', 'n')
            value = cell.findtext('{*}v') or ''
            if typ == 's':
                if not re.fullmatch('[0-9]{1,6}', value) or int(value) >= len(shared):
                    raise ValueError('XLSX 共享字符串索引错误')
                value = shared[int(value)]
            elif typ == 'inlineStr':
                value = ''.join(cell.itertext())
            elif typ not in ('n', 'str', 'b'):
                raise ValueError(f'XLSX 第{line}行单元格类型未知')
            values.extend([''] * (col - len(values) - 1))
            values.append(value)
        if values:
            yield line, values


def _csv(text, sep):
    reader = csv.reader(io.StringIO(text, newline=''), delimiter=sep, strict=True)
    try:
        for row in reader:
            if row:
                yield reader.line_num, row
    except csv.Error as exc:
        raise ValueError(f'第{reader.line_num}行 CSV 格式错误') from exc


_ALIASES = {
    'ref': ('designator', 'ref', 'reference', 'refdes', 'references', '位号', '器件位号', '元件位号'),
    'qty': ('quantity', 'qty', '数量', '用量'),
    'value': ('value', '参数', '值', '元件值', '标称值'),
    'footprint': ('footprint', 'package', '封装', '封装名', '封装名称'),
    'mpn': ('mpn', 'manufacturerpart', 'manufacturerpartnumber', 'manufacturerpartno', '型号', '制造商料号', '厂商料号'),
    'supplier_part': ('supplierpart', 'supplierpartnumber', 'supplierpartno', '供应商料号', '供应商编号', 'lcscpart'),
    'comment': ('comment', '备注', '注释'),
    'device': ('device', '器件'),
    'x': ('refx', 'x', 'posx', '参考点x', '原点x', '坐标x', 'x坐标'),
    'y': ('refy', 'y', 'posy', '参考点y', '原点y', '坐标y', 'y坐标'),
    'layer': ('layer', 'side', '面别', '层', '层面', '所在层'),
    'rotation': ('rotation', 'rot', 'angle', '角度', '旋转角度', '旋转'),
    'unit': ('unit', 'units', '单位', 'lengthunit'),
}
_NAMES = {name: key for key, aliases in _ALIASES.items() for name in aliases}


def _header(row):
    if len(row) > MAX_COLS:
        raise ValueError('表格列数超限')
    keys, units = [], {}
    for raw in row:
        name = re.sub(r'[\s_.#-]', '', label(raw, '表头').casefold())
        match = re.fullmatch(r'(.+?)(?:\((' + UNITS + r')\)|\[(' + UNITS + r')\])', name)
        if match:
            name = match[1]
        key = _NAMES.get(name, name)
        if not key or key in keys:
            raise ValueError(f'重复或歧义列名 {raw}')
        if match and key in ('x', 'y'):
            units[key] = match[2] or match[3]
        keys.append(key)
    if 'ref' not in keys:
        raise ValueError('缺少位号列 Designator/Ref')
    return keys, units


def _rows(data, xlsx):
    if xlsx:
        rows = _sheet(data)
        header = next(rows, (0, []))[1]
        return rows, *_header(header), 'xlsx', ''
    encoding, text = decode(data)
    if '\0' in text or len(text.partition('\n')[0]) > 8192:
        raise ValueError('表头过长或文本含 NUL')
    candidates = []
    error = '没有有效表头或分隔符'
    for sep in ('\t', ',', ';', '|'):
        rows = _csv(text, sep)
        try:
            header = next(rows, (0, []))[1]
            if len(header) > 1:
                candidates.append((rows, *_header(header), encoding, sep))
        except ValueError as exc:
            error = str(exc)
    if len(candidates) != 1:
        raise ValueError('分隔符有歧义' if candidates else error)
    return candidates[0]


def table(data, *, xlsx=False, expected=None):
    rows, keys, units, encoding, delimiter = _rows(data, xlsx)
    kind = 'pnp' if set(keys) & {'x', 'y', 'midx', 'midy', 'rotation'} else 'bom'
    if expected and kind != expected:
        raise ValueError(f'字段与预期 {expected} 不符')
    if kind == 'pnp' and not {'x', 'y', 'rotation', 'layer'} <= set(keys):
        raise ValueError('贴片表缺 Ref X/Y、Layer 或 Rotation，Mid/Pad 不代表原点')
    if kind == 'bom' and not set(keys) & {'value', 'footprint', 'mpn', 'supplier_part', 'comment'}:
        raise ValueError('BOM 缺少物料列')
    seen, items, purchases = set(), [], []
    count = 0
    # 共享字符串及成组位号会放大内存和最终序列化结果，另限逻辑展开量。
    budget = 12 * MB
    for line, cells in rows:
        if xlsx and len(cells) < len(keys):
            cells += [''] * (len(keys) - len(cells))
        if len(cells) != len(keys):
            raise ValueError(f'第{line}行列数不一致')
        count += 1
        if count > MAX_ROWS or any(len(s) > 4096 for s in cells):
            raise ValueError(f'第{line}行超出表格资源上限')
        if not any(s.strip() for s in cells):
            continue
        row = {k: v.strip() for k, v in zip(keys, cells)}
        try:
            meta = {k: label(row.get(k, ''), k, True) for k in
                    ('footprint', 'value', 'mpn', 'supplier_part', 'comment', 'device')}
            cost = 240 + sum(len(s.encode('utf-8')) for s in meta.values())
            qty = row.get('qty', '')
            if 'qty' in row and (not re.fullmatch('[0-9]{1,6}', qty) or int(qty) < 1):
                raise ValueError('数量无效')
            if kind == 'bom' and not row['ref'] and (meta['mpn'] or meta['supplier_part']) and not meta['footprint']:
                budget -= cost
                if budget < 0:
                    raise ValueError('外购物料展开超限')
                purchases.append(dict(meta, line=line, quantity=int(qty) if qty else None))
                continue
            refs = re.split(r'\s*[,，、;；]\s*|\s+', row['ref'])
            if kind == 'pnp':
                if len(refs) != 1:
                    raise ValueError('贴片行应只有一个位号')
                unit = row.get('unit', '').casefold()
                for axis in ('x', 'y'):
                    if unit and axis in units and SCALE.get(unit) != SCALE[units[axis]]:
                        raise ValueError('表头与行单位冲突')
                    meta[axis] = coordinate(row[axis], units.get(axis, unit))
                meta.update(layer=side(row['layer']), rotation=number(row['rotation'].removesuffix('°')) % 360)
            if qty and int(qty) != len(refs):
                raise ValueError('Quantity 数量与位号数不一致')
            budget -= cost * len(refs)
            if budget < 0 or len(items) + len(refs) > MAX_ROWS:
                raise ValueError('位号展开数超限')
            for value in refs:
                ref = ref_name(value)
                if ref.casefold() in seen:
                    raise ValueError(f'重复位号 {ref}')
                seen.add(ref.casefold())
                items.append(dict(meta, ref=ref, line=line))
        except ValueError as exc:
            raise ValueError(f'第{line}行 {row["ref"][:64]} {exc}') from exc
    if not items:
        raise ValueError(f'{kind.upper()} 空表、仅表头或没有板上位号')
    return dict(kind=kind, encoding=encoding, delimiter=delimiter, rows=count, items=items, purchases=purchases)


def read_bom(path):
    """供旧硬件模型复用。外购物料单列，保留位号和原行号。"""
    return table(read_file(path), xlsx=path.suffix.lower() == '.xlsx', expected='bom')
