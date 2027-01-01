"""Read-only, evidence-bound part selection and bounded whole-order comparison."""
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import date
from decimal import Decimal
from itertools import product
from math import isfinite
from pathlib import Path
import re
from urllib.parse import urlsplit

from reda.checks import datasheet, topology
from reda.core import security
from reda.core.digest import file_sha, fingerprint, sha
from reda.core.jsonio import load_json
from reda.ops.parse_eprj3 import read_pcb
from . import checked, parts, read

IDENTITY = ('manufacturer', 'mpn', 'suffix', 'package_code')
TEMPLATES = {
    'ic': {'supply_v': 'V'},
    'power': {'voltage_v': 'V', 'current_a': 'A', 'loss_w': 'W', 'junction_c': '°C'},
    'capacitor': {'bias_v': 'V', 'temperature_c': '°C', 'capacitance_f': 'F'},
    'resistor': {'resistance_ohm': 'Ω', 'power_w': 'W', 'temperature_c': '°C'},
    'connector': {'current_a': 'A', 'voltage_v': 'V', 'temperature_c': '°C'},
}
FEES = ('pcb', 'stencil', 'assembly', 'other')
PROCESSES = ('hand', 'small_batch', 'production')
MAX_SEARCH = 4096


class Problem(ValueError):
    def __init__(self, code, message, status='UNVERIFIED'):
        self.code = code
        self.status = status
        super().__init__(message)


def _need(ok, code, message):
    if not ok:
        raise Problem(code, message)


def _match(ok, code, message):
    if not ok:
        raise Problem(code, message, 'FAIL')


def _input(data):
    # Bound nested inputs before hashing, deep copying, or expanding combinations.
    stack = [(data, 0)]
    count = size = 0
    while stack:
        item, depth = stack.pop()
        count += 1
        _need(depth <= 18 and count <= 60000 and size <= 2**20, 'input_limit', '输入超出预算')
        if type(item) in (dict, list):
            _need(len(item) <= 1024, 'input_limit', '单组条目过多')
            if type(item) is dict:
                _need(all(type(k) is str and 0 < len(k) <= 128 for k in item), 'key', '字段名无效')
                size += sum(len(k.encode()) for k in item)
                item = item.values()
            stack.extend((v, depth + 1) for v in item)
        elif type(item) is str:
            _need(len(item) <= 2048, 'input_limit', '字符串过长')
            size += len(item.encode())
        elif type(item) in (int, float):
            _need(abs(item) <= 10**12 and isfinite(item), 'number', '数值无效或过大')
        else:
            _need(item is None or type(item) is bool, 'json', '仅支持 JSON 数据')
    _need(type(data) is dict and size <= 2**20, 'input', '需要有限的参数对象')


def _label(value, name):
    _need(type(value) is str and 0 < len(value) <= 128 and value == value.strip()
          and value.isprintable(), 'missing', name+' 缺失或格式无效')
    return value


def _int(value, name, low=0, high=10**9):
    _need(type(value) is int and low <= value <= high, 'integer', name+' 需为范围内整数')
    return value


def _list(values, name, limit):
    _need(type(values) is list and 0 < len(values) <= limit, 'list', f'{name} 需要 1–{limit} 项')
    return values


def _number(value):
    _need(type(value) in (float, int) and abs(value) <= 10**9 and isfinite(value),
          'dimension', '缺少有限数值或尺寸、公差无效')
    return Decimal(str(value))


def _vector(values, n=2):
    _need(type(values) is list and len(values) == n, 'dimension', f'需要 {n} 个数值')
    return tuple(map(_number, values))


def _identity(item):
    key = tuple(_label(item[k], k) if k != 'suffix' or item[k] != '' else '' for k in IDENTITY)
    _match(key[1].endswith(key[2]) and len(key[1]) > len(key[2]), 'suffix', '后缀与完整料号不符')
    return key


def _date(value):
    _need(isinstance(value, str) and re.fullmatch(r'\d{4}-\d\d-\d\d', value),
          'date', '日期应为 YYYY-MM-DD')
    return date.fromisoformat(value)


def _check(fn, *args):
    try:
        return {'status': 'PASS', **fn(*args)}
    except Problem as error:
        return dict(status=error.status, code=error.code, reason=str(error))
    except (KeyError, TypeError, ValueError, AttributeError, IndexError, ArithmeticError) as error:
        return dict(status='UNVERIFIED', code='invalid_evidence', reason='缺字段或数据无效 '+str(error)[:120])


def _manual(card, line, day):
    doc = card['manual']
    identity = _identity(card['identity'])
    _match(_identity(doc['identity']) == identity, 'identity', '手册制造商、完整料号、后缀或封装代码不符')
    link = urlsplit(doc['url'])
    _need(link.scheme == 'https' and link.hostname and not link.username and not link.fragment
          and not re.search(r'[\s\\]', doc['url']), 'origin', '缺少原厂 HTTPS 原文地址')
    for key in ('document', 'revision', 'reviewer'):
        _label(doc[key], key)
    _need(doc['confirmed'] is True and doc['method'] == 'pdf' and doc['source'] == 'manufacturer',
          'review', '仅接受已复核的原厂 PDF，扫描、OCR、曲线及封装族图待复核')
    _need(type(doc['pages']) is list and len(doc['pages']) == len(set(doc['pages'])),
          'page', '需要不重复的原文页列表')
    _need(re.fullmatch('[a-f0-9]{64}', doc['sha256']) and doc['sha256'] == card['sha256'],
          'digest', '手册摘要缺失或已改变')
    _need(doc['revision'] == card['revision'] and _date(doc['reviewed_on']) <= day <= _date(doc['valid_until']),
          'revision', '手册版次或复核日期已失效，请刷新')
    count = _int(doc['page_count'], 'page_count', 1, 2000)
    template = TEMPLATES[line['kind']]
    _need(set(line['conditions']) == set(template), 'conditions', '工况未覆盖用途模板或存在未建模条件')
    if line['kind'] == 'power':
        _need(doc['soa_reviewed'] is True, 'soa', '需复核工况对应的安全工作区')
    if line['kind'] == 'connector':
        _match(_label(line['direction'], '插拔方向') == doc['direction'], 'direction', '插拔方向不符')
    evidence = {}
    for field, base in template.items():
        row = doc['limits'][field]
        page = _int(row['page'], 'page', 1, count)
        _need(re.fullmatch(fr'p{page}t[1-9]\d{{0,3}}r[1-9]\d{{0,3}}', row['row'])
              and page in doc['pages'] and all(type(p) is int and 1 <= p <= count for p in doc['pages']),
              'page', field+' 缺原文页或表格行')
        _match(row['mpn'] == identity[1], 'variant', field+' 行不属于该完整料号')
        _need(row['kind'] == 'recommended' and datasheet._section(row['title']) == 'recommended'
              and row['method'] == 'pdf' and row['grade'] == 'B' and row['applies'] is True,
              'recommended', field+' 不是适用的已复核推荐工作条件表格')
        headers = [datasheet.HEADERS.get(h.upper().rstrip('.')) for h in _list(row['headers'], '表头', 32)]
        _need(all(headers.count(k) == 1 for k in ('min', 'max', 'unit')),
              'headers', field+' 缺少明确上下限和单位表头')
        _label(row['footnotes'], '脚注条件')
        unit, scale = datasheet.UNITS[row['unit']]
        _need(unit == base, 'unit', field+' 单位维度不符')
        lo, hi = (v * _number(scale) for v in _vector(row['range']))
        a, b = _vector(line['conditions'][field])
        _need(lo < hi and a <= b and (field != 'supply_v' or lo > 0), 'range', field+' 区间无效')
        _match(lo <= a and b <= hi, 'operating_range', field+' 超出推荐工况')
        evidence[field] = dict(page=page, row=row['row'], url=doc['url']+f'#page={page}',
                               headers=row['headers'], footnotes=row['footnotes'], unit=base,
                               limits=[float(lo), float(hi)], actual=[float(a), float(b)])
    return dict(identity=card['identity'], document=doc['document'], revision=doc['revision'],
                sha256=doc['sha256'], reviewer=doc['reviewer'], evidence=evidence)


def _scale(unit):
    _need(unit in ('mm', 'mil'), 'unit', '长度单位只支持 mm 或 mil')
    return Decimal('0.0254') if unit == 'mil' else Decimal(1)


def _pattern(data):
    """Map each numbered feature to top-view mm, without guessing a best-fit reflection."""
    scale = _scale(data['unit'])
    ox, oy = _vector(data['origin'])
    rotation = _int(data['rotation'], 'rotation', -360, 360)
    _need(rotation % 90 == 0 and data['view'] in ('top', 'bottom') and type(data['mirror']) is bool,
          'frame', '缺少已知视图、镜像或直角旋转')
    pins = {}
    for pad in _list(data['pads'], '焊盘或引脚', 128):
        pin = _label(pad['pin'], 'pin')
        _need(pin not in pins, 'duplicate_pin', pin+' 引脚重复')
        x, y = _vector(pad['xy'])
        x, y = x-ox, y-oy
        if (data['view'] == 'bottom') != data['mirror']:
            x = -x
        for _ in range((rotation // 90) % 4):
            x, y = -y, x
        w, h = _vector(pad['size'])
        hole = _vector(pad['hole'])
        _need(min(w, h) > 0 and (hole == (0, 0) or min(hole) > 0)
              and pad['shape'] in ('rect', 'oval', 'ellipse')
              and pad['role'] in ('pin', 'thermal', 'post', 'anode', 'cathode', 'positive', 'negative'),
              'pad', pin+' 焊盘类型、孔径或尺寸无效')
        if rotation % 180:
            w, h = h, w
            hole = hole[::-1]
        pins[pin] = dict(xy=(x*scale, y*scale), size=(w*scale, h*scale),
                         hole=tuple(d*scale for d in hole), role=pad['role'],
                         net=pad.get('net'), shape=pad['shape'])
    _need(data['pin1'] in pins, 'pin1', '缺少 1 脚定位')
    return pins


def _geometry(card, line, native):
    geo = card['geometry']
    drawing = geo['drawing']
    _need(drawing['method'] == 'pdf' and drawing['confirmed'] is True
          and drawing['sha256'] == card['sha256'] and drawing['package_code'] == card['identity']['package_code']
          and _int(drawing['page'], '图页', 1, card['manual']['page_count']) in card['manual']['pages'],
          'drawing', '缺已复核的本料号封装图或图页')
    _label(drawing['figure'], '封装图号')
    _match(_identity(drawing['identity']) == _identity(card['identity']),
           'drawing_identity', '封装图不属于本订货料号')
    body = geo['body']
    scale = _scale(body['unit'])
    dims, spread = _vector(body['size'], 3), _vector(body['tolerance'], 3)
    envelope = _vector(line['max_body_mm'], 3)
    _need(all(d > t >= 0 for d, t in zip(dims, spread)), 'body', '本体尺寸或公差无效')
    upper = [(d+t)*scale for d, t in zip(dims, spread)]
    _match(all(d <= m for d, m in zip(upper, envelope)), 'clearance', '实体长宽高含公差后超出空间')
    tol = _number(geo.get('tolerance_mm'))
    _need(0 <= tol <= 1, 'tolerance', '封装匹配公差缺失或超界')
    actual = native if native is not None else line['actual']
    lead, land, pads = map(_pattern, (geo['leads'], geo['land'], actual))
    _match(geo['leads']['pin1'] == geo['land']['pin1'] == actual['pin1'], 'pin1', '1 脚标识不符')
    _match(lead.keys() == land.keys() == pads.keys(), 'pin_set',
           '引脚、散热焊盘或定位柱不一致 '+str(sorted((set(lead) | set(land) | set(pads)) -
                                          (set(lead) & set(land) & set(pads))))[:160])
    errors = []
    for pin, spec in land.items():
        foot, metal = pads[pin], lead[pin]
        if not spec['role'] == foot['role'] == metal['role'] or spec['shape'] != foot['shape']:
            errors.append(pin+' 极性、用途或形状')
        if spec['role'] == 'thermal':
            _need(_label(spec['net'], '散热焊盘接法') and foot['net'], 'thermal_net', '散热焊盘接法待复核')
            if foot['net'] != spec['net']:
                errors.append(pin+' 散热网络')
        for key, title in (('xy', '中心或脚距'), ('size', '焊盘长宽'), ('hole', '孔径或槽')):
            if any(abs(a-b) > tol for a, b in zip(spec[key], foot[key])):
                errors.append(pin+' '+title)
        def form(hole):
            return 'none' if not hole[0] else 'round' if hole[0] == hole[1] else 'slot'
        if form(spec['hole']) != form(foot['hole']) or (spec['role'] == 'post' and not foot['hole'][0]):
            errors.append(pin+' 钻孔类型')
        # Leads may be shorter than lands. Require physical overlap, or fit inside a drilled hole.
        for axis in (0, 1):
            offset = abs(metal['xy'][axis] - foot['xy'][axis])
            if foot['hole'][axis]:
                if 2*offset + metal['size'][axis] > foot['hole'][axis]:
                    errors.append(pin+' 引脚或定位柱无法入孔')
            elif 2*offset >= metal['size'][axis] + foot['size'][axis]:
                errors.append(pin+' 引脚未落在焊盘上')
    # Independent span/pitch bound catches opposite endpoints drifting in opposite directions.
    for axis in (0, 1):
        delta = [pads[k]['xy'][axis]-land[k]['xy'][axis] for k in land]
        if max(delta)-min(delta) > tol:
            errors.append('引脚间距或跨距')
    _match(not errors, 'geometry', '、'.join(dict.fromkeys(errors))[:480])
    return dict(pads=len(pads), max_body_mm=list(map(float, upper)), drawing=drawing,
                source='epcb2' if native is not None else 'declared')


def _assembly(card, process):
    review = card['assembly'][process]
    _label(review['source'], '装配复核来源')
    _label(review['reviewer'], '工艺复核人')
    for key in ('land', 'mask', 'paste', 'stencil', 'thermal_vias', 'access'):
        _need(review[key] in ('pass', 'conflict'), 'assembly', process+' '+key+' 工艺缺证')
        _match(review[key] == 'pass', 'assembly', process+' '+key+' 与代工能力冲突，请复核差异')
    return dict(source=review['source'], process=process)


def _project(project, data):
    source = _label(data['source'], 'source')
    _need(project is not None and re.fullmatch(r'[\w .()/-]+\.eprj3', source, re.I)
          and all(s and s not in ('.', '..') for s in source.split('/')),
          'source', '需要受信任项目及其子目录工程相对路径')
    root = Path(project).resolve()
    ir = read(root, source)
    _need(ir['snapshot'] == data['snapshot'], 'snapshot', '工程版本已变化，请更新快照')
    _need(ir['pcb'] and ir['enet'], 'project', '需有同版 PCB 和独立 ENET 引脚证据')
    _match(not ir['baseline']['failures'], 'project', '工程冲突 '+str(ir['baseline']['failures'][:4]))
    ctx = _evidence_context(root, ir, '工程证据发生变化')
    bound = ctx['bound']
    library = _pad_library(bound(ir['pcb']))
    bound(ir['pcb'])
    bound(ir['enet'])
    table, digest = parts.catalog(root)
    return dict(ctx, library=library, table=table, digest=digest)


def _evidence_context(root, ir, changed):
    """Only bind the netlist here. A failed baseline may still allow a supply review."""
    folder = Path(ir['source']).parent
    def bound(name):
        path = checked(root, (folder/name).as_posix())
        _need(file_sha(path) == ir['files'][name], 'snapshot', changed)
        return path
    enet = topology.from_netlist(load_json(bound(ir['enet'])))
    return dict(ir=ir, names=enet.parts, bound=bound, reports={})


def _pad_library(path, *, require_uuid=False):
    """Supply reviews require each footprint ID. Selection ignores unidentifiable documents."""
    library = {} if require_uuid else defaultdict(dict)
    footprint = None

    def collect(head, body, number):
        nonlocal footprint
        if head['type'] == 'DOCHEAD':
            footprint = body if body['docType']=='FOOTPRINT' else None
            if require_uuid and footprint is not None:
                library.setdefault(footprint['uuid'], {})
        elif footprint is not None and head['type']=='PAD':
            uid = footprint.get('uuid')
            if require_uuid or uid:
                pads = library[uid]
                _need(head['id'] not in pads, 'duplicate_pad', '重复封装焊盘')
                pads[head['id']] = body

    read_pcb(path, collect=collect)
    return library


def _native(ctx, line):
    """LCEDA local footprint coordinates are already independent of board placement."""
    ref = line['ref']
    ir = ctx['ir']
    part = ir['components'][ref]
    lib = ctx['library'][part['footprint']]
    assigned = {p['pad']: p for p in ir['pads'] if p['ref'] == ref}
    _need(len(assigned) == sum(p['ref'] == ref for p in ir['pads']) and assigned.keys() == lib.keys(),
          'pads', '原生实体焊盘与网络映射不完整或重复')
    pads = []
    for key, p in lib.items():
        num = str(p['num'])
        _match(num == str(assigned[key]['pin']), 'pin', '实体焊盘编号与网络映射不符')
        _need(not p.get('specialPad') and not p.get('padOffsetX') and not p.get('padOffsetY')
              and p['layerId'] in (1, 12) and _number(p.get('padAngle', 0)) % 90 == 0,
              'native_pad', '异形、分层、偏心或斜焊盘需单独复核')
        metal = p['defaultPad']
        hole = p.get('hole') or {}
        width = hole.get('width', 0)
        drill = [width, hole.get('height') or width]
        _need((not width and p['layerId'] == 1) or (width and p['layerId'] == 12
              and (hole.get('holeType', 'ROUND') == 'ROUND') == (drill[0] == drill[1])),
              'native_hole', '孔型或层不明')
        size = [metal['width'], metal['height']]
        if p.get('padAngle', 0) % 180:
            size.reverse()
            drill.reverse()
        pads.append(dict(pin=num, role=line['roles'][num], net=assigned[key]['net'],
                         xy=[p['centerX'], p['centerY']], size=size, hole=drill,
                         shape=metal['padType'].lower()))
    return dict(unit='mil', origin=line['origin_mil'], rotation=line['rotation'],
                view='top', mirror=False, pin1=line['pin1'], pads=pads)


def _project_manual(ctx, card, manual):
    """Re-read only the selected pages, once per document and page set."""
    doc = card['manual']
    name = _label(doc['file'], '工程内手册路径')
    _need(name.lower().endswith('.pdf') and ctx['ir']['files'].get(name) == doc['sha256'],
          'manual_file', '手册不在工程快照或文件摘要不同')
    pages = {field['page'] for field in manual['evidence'].values()} | {card['geometry']['drawing']['page']}
    key = name, tuple(sorted(pages))
    if key not in ctx['reports']:
        _need(len(ctx['reports']) < 16, 'pdf_budget', '本轮最多回读 16 组手册页')
        report = datasheet.extract(ctx['bound'](name), engine='off', pages=pages)
        _need(report['sha256'] == doc['sha256'], 'manual_file', '回读时手册已改变')
        ctx['reports'][key] = report
    report = ctx['reports'][key]
    _need(report['page_count'] == doc['page_count'] and pages <= {
        p['page'] for p in report['pages'] if p['method'] == 'pdf' and p['characters'] > 0},
        'manual_pages', '工程 PDF 页数不符、缺页或扫描页未复核')
    records = {r['id']: r for r in report['records']}
    mpn = re.escape(card['identity']['mpn'])
    for field, item in manual['evidence'].items():
        record = records[item['row']]
        _need(record['page'] == item['page'] and record['method'] == 'pdf' and record['grade'] == 'B'
              and record['kind'] == 'recommended' and datasheet._section(record['title']) == 'recommended'
              and re.search(r'(?<![\w.+/-])'+mpn+r'(?![\w.+/-])', record['name']+' '+record['title']),
              'manual_variant', field+' 原文表格未明确列出完整订货料号或推荐条件')
        limits = record['values']
        _match(limits['unit'] == item['unit'] and [limits['min'], limits['max']] == item['limits']
               and [h.upper() for h in item['headers']] == record['headers'],
               'manual_binding', field+' 与原文表头、单位或限值不同')
    return name


def _binding(ctx, card, line, manual):
    ref = line['ref']
    ir = ctx['ir']
    part = dict(ir['components'][ref], pin_names=ctx['names'][ref]['pin_names'])
    model = card['identity']['mpn']
    _match(part.get('mpn') == line['current'], 'current', ref+' 工程原料号不符')
    if model == line['current'] and part.get('manufacturer'):
        _match(part['manufacturer'] == card['identity']['manufacturer'], 'manufacturer', ref+' 制造商不符')
    filename = _project_manual(ctx, card, manual)
    row = ctx['table'].get(model)
    if line['kind'] != 'ic':
        result = parts.compatibility(part, row)
        _match(not result['failures'], 'compatibility', str(result['failures']))
        _need(not result['unknown'], 'compatibility', str(result['unknown']))
        return dict(ref=ref, source='catalog+ENET', file=filename)
    result = parts.screen_rows(ir, ref, part, ctx['table'], [model])[model]
    _match(not result['failures'], 'screen', '、'.join(result['failures']))
    _need(not result['unknown'], 'screen', '、'.join(result['unknown']))
    proof, supply = result['manual'], result['supply']
    field = manual['evidence']['supply_v']
    _match(proof['file'] == filename and proof['sha256'] == manual['sha256']
           and proof['rows']['range'] == field['row']
           and proof['reviewer'] == manual['reviewer'] and supply['recommended_v'] == field['limits'],
           'manual_binding', '与本版 PDF 表格、复核或供电限值冲突')
    a, b = field['actual']
    _match(a <= supply['actual_v'][0] <= supply['actual_v'][1] <= b,
           'rails', '工况未覆盖工程实际供电')
    return dict(ref=ref, source='screen', file=proof['file'], rows=proof['rows'], actual_v=supply['actual_v'])


def _quote(offer, card, day, currency, suppliers):
    _match(_identity(offer['identity']) == _identity(card['identity']), 'quote_identity', '报价完整身份不符')
    _need(offer['currency'] == currency, 'currency', '币种不同，缺少统一报价')
    _need(_date(offer['quoted_on']) <= day <= _date(offer['expires']),
          'expired', '报价已过期或尚未生效，请刷新')
    vendor = _label(offer['supplier'], 'supplier')
    terms = suppliers[vendor]
    _label(offer['source'], '报价来源')
    _need(terms['scope'] == 'per_supplier' and terms['currency'] == currency,
          'shipping', '运费合单范围或币种不明确')
    _int(terms['shipping_fen'], 'shipping_fen')
    _int(terms['tax_bps'], 'tax_bps', 0, 10000)
    _need(type(offer['tax_included']) is bool, 'tax', '未知含税状态')
    _int(offer['lead_days'], 'lead_days', 0, 3650)
    _int(offer['stock'], 'stock')
    _int(offer['moq'], 'moq', 1)
    _int(offer['pack'], 'pack', 1)
    previous = 0
    for step in _list(offer['tiers'], 'tiers', 32):
        _need(type(step) is list and len(step) == 2, 'tier', '阶梯价格式无效')
        _int(step[0], '阶梯起点', previous + 1)
        _int(step[1], '阶梯单价分', 1)
        previous = step[0]
    _need(offer['tiers'][0][0] <= offer['moq'], 'tier', '起订量没有报价')
    return dict(supplier=vendor)


def _buy(offer, need):
    """For all-units pricing only the first reachable pack in each tier can win."""
    pack = offer['pack']
    tiers = offer['tiers']
    best = None
    for i, (start, price) in enumerate(tiers):
        qty = (max(need, start, offer['moq']) + pack-1)//pack*pack
        if qty > offer['stock'] or (i+1 < len(tiers) and qty >= tiers[i+1][0]):
            continue
        item = (qty*price, qty, price)
        if best is None or item < best:
            best = item
    if best is None:
        return None
    total, qty, price = best
    return dict(quote=offer['id'], part=offer['part'], supplier=offer['supplier'], required=need,
                ordered=qty, surplus=qty-need, unit_fen=price, subtotal_fen=total,
                lead_days=offer['lead_days'], tax_included=offer['tax_included'])


def _order(items, suppliers, fixed, good, replacements, choices):
    taxable = Counter()
    for item in items:
        taxable[item['supplier']] += 0 if item['tax_included'] else item['subtotal_fen']
    fees = {v: dict(shipping_fen=suppliers[v]['shipping_fen'],
                    tax_fen=(taxable[v]*suppliers[v]['tax_bps']+5000)//10000) for v in sorted(taxable)}
    total = fixed + sum(sum(f.values()) for f in fees.values()) + sum(i['subtotal_fen'] for i in items)
    return dict(items=list(items), choices=choices, suppliers=fees, fixed_fen=fixed,
                cash_fen=total, lead_days=max(i['lead_days'] for i in items), changes=replacements,
                surplus=sum(i['surplus'] for i in items),
                per_good_fen=(2*total+good)//(2*good) if good else None)


def _frontier(orders):
    # Sort by cost then lead time then swaps. For identical objectives show a single representative.
    orders.sort(key=lambda o: (o['cash_fen'], o['lead_days'], o['changes'], o['surplus']))
    fastest = {}
    front = []
    for i, order in enumerate(orders):
        swaps, days = order['changes'], order['lead_days']
        if any(n <= swaps and t <= days for n, t in fastest.items()):
            continue
        fastest[swaps] = days
        front.append(i)
    return front


def _scenario(scene, lines, cards, eligible, offers, suppliers, budget):
    process = scene['process']
    _need(process in PROCESSES, 'process', '工艺场景无效')
    boards = _int(scene['boards'], 'boards', 1, 1000000)
    good = scene.get('good_boards')
    if good is not None:
        _int(good, 'good_boards', 1, boards)
    fixed = scene['fees_fen']
    _need(set(fixed) == set(FEES), 'fees', '需列清制板、钢网、贴装及其他费用，未知不可按零算')
    fixed_total = sum(_int(fixed[k], k) for k in FEES)
    limit = _int(scene.get('max_lead_days', 3650), 'max_lead_days', 0, 3650)
    usable = defaultdict(list)
    issues, unquoted = [], set()
    for offer in offers:
        if offer['lead_days'] <= limit:
            usable[offer['part']].append(offer)
        else:
            issues.append(dict(quote=offer['id'], code='deadline', reason='交期超出场景限制'))
    options = []
    for line in lines:
        ref = line['ref']
        candidates = [k for k in eligible[ref, process] if usable[k]]
        if not candidates:
            unquoted.add(ref)
            issues.append(dict(ref=ref, code='unquoted', reason='没有满足证据、工艺和交期的有效报价'))
        options.append(candidates)
    orders = []
    shortages = set()
    exhausted = False
    start = budget[0]
    for mix in product(*options):
        if not budget[0]:
            exhausted = True
            break
        if budget[0] % 64 == 0:
            security.checkpoint()
        budget[0] -= 1
        demand = Counter()
        changes = 0
        choices = {}
        for part, line in zip(mix, lines):
            demand[part] += boards*line['per_board'] + line['spares']
            changes += int(cards[part]['identity']['mpn'] != line['current'])
            choices[line['ref']] = part
        buckets = []
        for key, qty in demand.items():
            buys = []
            for offer in usable[key]:
                buy = _buy(offer, qty)
                if buy:
                    buys.append(buy)
                elif offer['id'] not in shortages:
                    issues.append(dict(quote=offer['id'], code='stock', required=qty, reason='按起订及包装取整后库存不足'))
                    shortages.add(offer['id'])
            if not buys:
                unquoted.add(key)
            buckets.append(buys)
        for items in product(*buckets):
            if budget[0] % 64 == 0:
                security.checkpoint()
            if not budget[0]:
                exhausted = True
                break
            budget[0] -= 1
            orders.append(_order(items, suppliers, fixed_total, good, changes, choices))
        if exhausted:
            break
    frontier = _frontier(orders)
    status = 'BUDGET_EXHAUSTED' if exhausted else 'PASS' if orders else 'UNVERIFIED'
    if exhausted:
        issues.append(dict(code='budget', reason='搜索预算耗尽，仅列已核算订单，不能确认最优或无解'))
    return dict(status=status, process=process, boards=boards, issues=issues,
                unquoted=sorted(unquoted), orders=orders, frontier=frontier if not exhausted else [],
                explored=start-budget[0], complete=not exhausted)


def _evaluate(data, project):
    _input(data)
    _need(not data.keys() - {'cards', 'bom', 'quotes', 'suppliers', 'scenarios', 'as_of', 'currency',
                             'budget', 'source', 'snapshot'}, 'params', '有未支持的选料字段')
    day = _date(data['as_of'])
    currency = data['currency']
    _need(currency == 'CNY', 'currency', '仅支持人民币分，不自动换汇')
    cards = data['cards']
    _need(type(cards) is dict and 1 <= len(cards) <= 64, 'cards', '需要 1–64 张证据卡')
    identities = set()
    for name, card in cards.items():
        _label(name, 'card')
        identity = _identity(card['identity'])
        _need(identity not in identities, 'duplicate_part', '同一完整身份请共用一张证据卡')
        identities.add(identity)
    lines = _list(data['bom'], 'bom', 64)
    scenes = _list(data['scenarios'], 'scenarios', 3)
    processes = [s['process'] for s in scenes]
    _need(len(set(processes)) == len(processes) and set(processes) <= set(PROCESSES),
          'process', '场景重复或工艺不明')
    refs = set()
    for line in lines:
        ref = _label(line['ref'], 'ref')
        _need(ref not in refs, 'ref', '重复位号 '+ref)
        refs.add(ref)
        _label(line['current'], 'current')
        _int(line['per_board'], 'per_board', 1, 10000)
        _int(line['spares'], 'spares', 0, 1000000)
        options = _list(line['candidates'], 'candidates', 20)
        _need(len(options) == len(set(options)) and set(options) <= cards.keys(),
              'candidates', '重复或未定义的候选料')
    _need(sum(len(line['candidates']) for line in lines) <= 160, 'limit', '候选总数超过 160')
    budget = [_int(data.get('budget', MAX_SEARCH), 'budget', 1, MAX_SEARCH)]
    ctx = _project(project, data) if 'source' in data or 'snapshot' in data else None
    if ctx:
        _need(refs == ctx['ir']['bom'].keys() and all(line['per_board'] == 1 for line in lines),
              'bom_coverage', '整单位号须与工程 BOM 一致，每个位号单板用量为 1')
    issues, checks = [], {}
    eligible = defaultdict(list)
    for line in lines:
        security.checkpoint()
        ref = line['ref']
        checks[ref] = {}
        native = _check(lambda: dict(pattern=_native(ctx, line))) if ctx else None
        for name in line['candidates']:
            card = cards[name]
            result = checks[ref][name] = dict(manual=_check(_manual, card, line, day))
            if native and native['status'] != 'PASS':
                result['geometry'] = native
            else:
                result['geometry'] = _check(_geometry, card, line, native['pattern'] if native else None)
            if ctx and result['manual']['status'] == 'PASS':
                result['project'] = _check(_binding, ctx, card, line, result['manual'])
            valid = all(r['status'] == 'PASS' for r in result.values())
            for process in processes:
                result[process] = _check(_assembly, card, process)
                if valid and result[process]['status'] == 'PASS':
                    eligible[ref, process].append(name)
            issues.extend(dict(ref=ref, part=name, stage=k, **r) for k, r in result.items() if r['status'] != 'PASS')
    suppliers = data.get('suppliers', {})
    offers, ids = [], set()
    quotes = data.get('quotes', [])
    _need(type(quotes) is list and len(quotes) <= 128, 'quotes', '报价最多 128 项')
    for i, offer in enumerate(quotes):
        key = _label(offer['id'], 'quote.id')
        _need(key not in ids, 'quote_id', '报价编号重复')
        ids.add(key)
        row = _check(_quote, offer, cards.get(offer.get('part')), day, currency, suppliers)
        if row['status'] == 'PASS':
            offers.append(offer)
        else:
            issues.append(dict(quote=key, index=i, **row))
    comparisons = []
    for scene in scenes:
        result = _check(_scenario, scene, lines, cards, eligible, offers, suppliers, budget)
        if 'reason' in result:
            issues.append(dict(process=scene['process'], **result))
        else:
            issues.extend(dict(process=scene['process'], **entry) for entry in result['issues'])
        comparisons.append(result)
    statuses = {c['status'] for c in comparisons}
    status = ('BUDGET_EXHAUSTED' if 'BUDGET_EXHAUSTED' in statuses else
              'PASS' if statuses == {'PASS'} else 'UNVERIFIED')
    dependencies = dict(design=fingerprint([cards, lines, data.get('snapshot')]),
                        pricing=fingerprint([currency, quotes, suppliers, scenes, data['as_of']]))
    result = dict(status=status, authorized=False, as_of=data['as_of'], currency=currency,
                  checks=checks, issues=issues, scenarios=comparisons, dependencies=dependencies,
                  evidence_mode='project' if ctx else 'declared',
                  quote_change=['cost', 'ranking'], scope='仅离线比较给定证据与报价，不授权采购、换料或投板')
    if ctx:
        result.update(source=data['source'], snapshot=data['snapshot'], catalog=ctx['digest'],
                      project_unknown=ctx['ir']['baseline']['unknown'])
    return result


def evaluate(params: dict, *, project=None) -> dict:
    """Only an explicit trusted keyword may supply a filesystem root."""
    try:
        return _evaluate(params, project)
    except Problem as exc:
        issue = dict(status=exc.status, code=exc.code, reason=str(exc))
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, ArithmeticError,
            OSError, ImportError, RecursionError) as exc:
        issue = dict(status='UNVERIFIED', code='input_or_project', reason='输入或工程缺证 '+str(exc)[:160])
    return dict(status=issue['status'], authorized=False, issues=[issue], checks={}, scenarios=[])


def example() -> dict:
    """Synthetic records only. This fixture never resolves or opens its reserved example URL."""
    identity = dict(manufacturer='Example', mpn='EX100QDR', suffix='QDR', package_code='Q4E')
    digest = sha(b'synthetic EX100QDR manual v2')
    row = dict(page=3, row='p3t1r1', mpn=identity['mpn'], kind='recommended', method='pdf',
               grade='B', title='Recommended Operating Conditions', applies=True,
               headers=['Parameter', 'MIN', 'MAX', 'UNIT'], unit='V', range=[3, 6],
               footnotes='TA 0–70 °C, continuous')
    manual = dict(identity=identity.copy(), url='https://example.invalid/EX100QDR.pdf',
                  source='manufacturer', document='EX100', revision='2', sha256=digest,
                  reviewed_on='2026-01-01', valid_until='2026-12-31', confirmed=True, reviewer='fixture',
                  method='pdf', page_count=8, pages=[3, 6], limits=dict(supply_v=row))
    pads = [dict(pin=str(i), xy=[x, y], size=[0.6, 1.0], role='pin', shape='rect', hole=[0, 0])
            for i, (x, y) in enumerate([(-1, -1), (1, -1), (1, 1), (-1, 1)], 1)]
    pads.append(dict(pin='5', xy=[0, 0], size=[0.8, 0.8], role='thermal',
                     shape='rect', hole=[0, 0], net='GND'))
    land = dict(unit='mm', rotation=0, origin=[0, 0], mirror=False, view='top', pin1='1', pads=pads)
    leads = deepcopy(land)
    for pad in leads['pads'][:4]:
        pad['size'] = [0.4, 0.5]
    geometry = dict(drawing=dict(method='pdf', confirmed=True, figure='Fig 4', page=6, sha256=digest,
                                 identity=identity.copy(),
                                 package_code=identity['package_code']),
                    body=dict(size=[2.6, 2.6, 1], unit='mm', tolerance=[0.1, 0.1, 0.1]),
                    leads=leads, land=land, tolerance_mm=0.05)
    assembly = dict(source='fixture process v1', reviewer='fixture', land='pass', mask='pass',
                    paste='pass', stencil='pass', thermal_vias='pass', access='pass')
    card = dict(identity=identity, revision='2', sha256=digest, manual=manual, geometry=geometry,
                assembly={k: assembly.copy() for k in PROCESSES})
    line = dict(ref='U1', current=identity['mpn'], per_board=2, spares=0, candidates=['U'],
                kind='ic', conditions=dict(supply_v=[4.5, 5.5]), max_body_mm=[3, 3, 1.2],
                actual=deepcopy(land))
    quotes = [dict(id=k, supplier=k, source='fixture '+k, part='U', currency='CNY',
                   identity=identity.copy(), quoted_on='2026-01-01', expires='2026-12-31',
                   stock=2000, lead_days=days, moq=moq, pack=1, tiers=[[1, price]], tax_included=True)
              for k, moq, price, days in [('A', 100, 30, 1), ('B', 1, 55, 3)]]
    suppliers = {k: dict(currency='CNY', shipping_fen=0, tax_bps=0, scope='per_supplier') for k in ('A', 'B')}
    return dict(as_of='2026-06-01', currency='CNY', cards={'U': card}, bom=[line],
                suppliers=suppliers, quotes=quotes, scenarios=[dict(process='hand', boards=10,
                fees_fen=dict.fromkeys(FEES, 0))])
