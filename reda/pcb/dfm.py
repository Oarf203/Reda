"""DFM pre-check against a fabricator capability table.

A pre-check flags geometry the fab cannot build, or will charge extra for. It is not a
fab release: pours, unmodelled primitives and estimated text extents stay outside it.
"""
from collections import defaultdict
import json

from shapely import Point, LineString, STRtree, affinity, box
from shapely.errors import GEOSException
from shapely.ops import nearest_points

from reda.hardware_ir.edit import require, number
from reda.ops.parse_eprj3 import read_pcb
from .geometry import pad_shape, polyline
from .coordinates import layer as placed_layer, place, MM
from .ibom import geometry, physical, _natural

MIL = 1 / MM  # mil per mm
SOURCE = 'https://jlcpcb.com/capabilities/pcb-capabilities'
FETCHED = '2026-12-17'
# Millimetres, read from SOURCE on FETCHED. Recheck before ordering: fabs revise these tables.
JLCPCB = {
    'common': dict(via_hole=.15, via_diameter=.25, via_ring=.05, via_ring_preferred=.075, via_hole_preferred=.2,
                   pth_hole=.15, pth_hole_preferred=.5, npth_hole=.5, npth_slot=1.0, edge=.2, smd_gap=.15,
                   pad_track=.1, silk_width=.15, text_height=1.0, silk_pad=.15, via_hole_gap=.2,
                   pad_hole_gap=.45, board_min=3.0),
    (2, 1): dict(track=.10, space=.10, ring=.18, ring_preferred=.25, slot=.5, board_max=[670, 600]),
    (4, 1): dict(track=.09, space=.09, ring=.15, ring_preferred=.20, slot=.35, board_max=[663, 593]),
    (2, 2): dict(track=.16, space=.16, ring=.254, ring_preferred=.254, slot=.5, board_max=[670, 600]),
    (4, 2): dict(track=.15, space=.15, ring=.254, ring_preferred=.254, slot=.35, board_max=[663, 593]),
}
TITLES = dict(track_width='线宽', spacing='铜间距', edge='铜到板边', outside='铜超出板框',
              via_hole='过孔孔径', via_cost='过孔加价尺寸', via_diameter='过孔外径', via_ring='过孔环宽',
              pth_hole='通孔孔径', pth_ring='通孔环宽', slot='金属化槽宽', slot_length='槽长宽比',
              npth='非金属化孔', hole_gap='孔间距', board_size='板尺寸', silk_width='丝印线宽',
              silk_pad='丝印距焊盘', text_height='字符高度', text_width='字符线宽', text_pad='字符距焊盘')
ORDER = list(TITLES)


def profile(options, layers):
    require(isinstance(options, dict) and not set(options) - {'profile', 'copper_oz', 'overrides'}, '未知 DFM 参数')
    require(options.get('profile', 'jlcpcb') == 'jlcpcb', '暂只支持嘉立创工艺能力表')
    oz = options.get('copper_oz', 1)
    require(oz in (1, 2), '铜厚仅支持 1 oz 或 2 oz')
    values = {**JLCPCB['common'], **JLCPCB[(2 if layers <= 2 else 4, oz)]}
    if layers >= 6:
        values['board_max'] = [656, 586]
    extra = options.get('overrides', {})
    require(isinstance(extra, dict) and set(extra) <= values.keys() - {'board_max'} and
            all(type(v) in (int, float) and 0 < v < 100 for v in extra.values()), 'DFM 覆盖值无效')
    values.update(extra)
    return dict(name='嘉立创 PCB 工艺能力', source=SOURCE, fetched=FETCHED, layers=layers, copper_oz=oz,
                values=values, overridden=sorted(extra))


class Findings:
    def __init__(self):
        self.rows = {}

    def add(self, rule, level, subject, measured, limit, at, ref=None):
        key = (rule, level, subject)
        value = round(measured / MIL, 4)
        at = [round(at[0], 2), round(at[1], 2)]
        row = self.rows.get(key)
        if row is None:
            row = self.rows[key] = dict(rule=rule, title=TITLES[rule], level=level, subject=subject,
                                        measured_mm=value, limit_mm=limit, count=1, at=at, refs=[])
        else:
            row['count'] += 1
            if value < row['measured_mm']:
                row.update(measured_mm=value, at=at)
        if ref and ref not in row['refs']:
            row['refs'].append(ref)

    def report(self, cap=300):
        rows = sorted(self.rows.values(), key=lambda r: (r['level'] != 'fail', ORDER.index(r['rule']),
                                                         r['measured_mm'], _natural(r['subject'])))
        counts = defaultdict(lambda: dict(fail=0, warn=0))
        for r in rows:
            counts[r['rule']][r['level']] += r['count']
        return rows[:cap], {k: dict(title=TITLES[k], **v) for k, v in counts.items()}, len(rows) > cap


class FootprintDrills:
    """Recognize only the footprint MULTI circles corroborated by R3's NPTH export."""

    def __init__(self):
        self.board_layers = []
        self.layers = defaultdict(list)
        self.fills = defaultdict(dict)

    def collect(self, doc, uid, head, body):
        if doc not in ('FOOTPRINT', 'PCB'):
            return
        if head['type'] == 'LAYER':
            # Library layer IDs are in the record key. PCB layers can repeat the ID in the body.
            try:
                key = json.loads(head['id'])
            except (KeyError, TypeError, ValueError):
                key = None
            declared = body.get('layerId')
            if key == ['LAYER', 12] or declared == 12:
                valid = (key == ['LAYER', 12] and type(key[1]) is int and
                         ('layerId' not in body or type(declared) is int and declared == 12) and
                         body.get('layerType') == 'MULTI' and body.get('use') is True)
                layers = self.layers[uid] if doc == 'FOOTPRINT' else self.board_layers
                layers.append(valid)
        elif doc == 'FOOTPRINT' and head['type'] == 'FILL' and body.get('layerId') in (12, 47, '12', '47'):
            # Layer 47 (HOLE) has no verified shape mapping here. Report it as unresolved.
            key = head.get('id')
            entries = self.fills[uid]
            entries[key] = None if key in entries else body

    def placed(self, components, coordinate_profile=None):
        holes, unknown = [], []
        for ref, part in components.items():
            uid, loc = part.get('footprint'), part.get('placement')
            for key, fill in self.fills.get(uid, {}).items():
                require(len(holes) + len(unknown) < 40000, '封装孔数量超出预算')
                name = f'{ref}.npth:{key}'
                try:
                    require(uid and isinstance(key, str) and key and loc and loc['layerId'] in (1, 2),
                            '封装身份或安装面不明')
                    require(fill is not None, '封装填充 ID 重复')
                    require(self.layers.get(uid) == [True] and self.board_layers == [True]
                            and type(fill['layerId']) is int and fill['layerId'] == 12,
                            '未确认唯一启用的封装与 PCB MULTI 层')
                    require(fill.get('fillStyle') == 'SOLID' and fill.get('netName') == ''
                            and fill.get('isBridgingCopper') is False and fill.get('networkList') == []
                            and fill.get('refs') == [] and fill.get('plated', False) is False
                            and fill.get('conductive', False) is False, '填充属性不足以确认非金属孔')
                    path = fill.get('path')
                    require(isinstance(path, list) and len(path) == 4 and path[0] == 'CIRCLE',
                            '未支持的封装孔轮廓')
                    x, y, radius = map(number, path[1:])
                    require(radius > 0, '封装孔半径无效')
                    center = place(Point(x, y), loc, coordinate_profile)
                    holes.append(dict(id=name, kind='npth', center=[center.x, center.y], drill=2 * radius))
                except (KeyError, TypeError, ValueError) as exc:
                    unknown.append(f'{name} {exc}')
        return holes, unknown


def extras(path, *, drills=None):
    """Second read for what the routing geometry ignores: holes, silk and text."""
    lib, silk, vias, texts = defaultdict(dict), defaultdict(list), [], []
    state = dict(doc='', uid='')

    def collect(head, body, line):
        tag = head['type']
        if drills is not None:
            drills.collect(state['doc'], state['uid'], head, body)
        if tag == 'DOCHEAD':
            state.update(doc=body['docType'], uid=body.get('uuid'))
        elif state['doc'] == 'FOOTPRINT':
            if tag == 'PAD':
                lib[state['uid']][head['id']] = body
            elif tag in ('POLY', 'FILL') and body.get('layerId') in (3, 4):
                silk[state['uid']].append((tag, body))
        elif state['doc'] == 'PCB':
            if tag == 'VIA':
                vias.append(body)
            elif tag in ('STRING', 'ATTR') and body.get('layerId') in (3, 4):
                texts.append((tag, body))
    read_pcb(path, collect=collect)
    return lib, silk, vias, texts


def drill(p, hole, loc, coordinate_profile=None):
    w = number(hole['width'])
    h = number(hole.get('height') or w)
    require(w > 0 and h > 0, '钻孔尺寸无效')
    slot = hole.get('holeType', 'ROUND') != 'ROUND' and abs(w - h) > 1e-6
    if slot:
        x, y = max(w - h, 0) / 2, max(h - w, 0) / 2
        local = LineString([(-x, -y), (x, y)]).buffer(min(w, h) / 2)
    else:
        local = Point(0, 0).buffer(min(w, h) / 2)
    local = affinity.rotate(local, number(p.get('padAngle', 0)), origin=(0, 0))
    local = affinity.translate(local, number(p['centerX']), number(p['centerY']))
    return place(local, loc, coordinate_profile), min(w, h), max(w, h), slot


def label(c):
    if c.kind == 'pad':
        return f'{c.ref}.{c.pin}'
    return ('走线 ' if c.kind == 'trace' else '过孔 ') + (c.net or '无网络')


def check(path, ir, board, options):
    layers = len(board.layers)
    prof = profile(options, layers)
    v = prof['values']
    mil = {k: x * MIL for k, x in v.items() if not isinstance(x, list)}
    found = Findings()
    limits = set(board.unknown)
    drills = FootprintDrills()
    lib, silk, via_records, texts = extras(path, drills=drills)
    spec = board.coordinate_profile
    npth, unresolved = drills.placed(ir['components'], spec)
    limits.update(unresolved)
    traces = [c for c in board.copper if c.kind == 'trace']
    pads = board.pads()

    for c in traces:
        if c.width < mil['track'] - 1e-6:
            found.add('track_width', 'fail', label(c), c.width, v['track'], c.shape.centroid.coords[0])

    # Different-net copper on a shared layer. Unnamed copper counts as its own net.
    items = board.copper
    widest = max(mil['space'], mil['smd_gap'], mil['pad_track'])
    seen = set()
    for layer in board.layers:
        group = [i for i, c in enumerate(items) if layer in c.layers]
        tree = STRtree([items[i].shape for i in group])
        for gi, i in enumerate(group):
            a = items[i]
            for gj in tree.query(a.shape, predicate='dwithin', distance=widest):
                j = group[int(gj)]
                if j <= i or (i, j) in seen:
                    continue
                b = items[j]
                if (a.net and a.net == b.net) or (a.kind == b.kind == 'pad' and (a.ref, a.pin) == (b.ref, b.pin)):
                    continue
                seen.add((i, j))
                kinds = {a.kind, b.kind}
                need = 'smd_gap' if kinds == {'pad'} else 'pad_track' if 'pad' in kinds else 'space'
                d = a.shape.distance(b.shape)
                if d < mil[need] - 1e-6:
                    p, q = nearest_points(a.shape, b.shape)
                    names = sorted((label(a), label(b)), key=_natural)
                    found.add('spacing', 'fail', ' ↔ '.join(names), d, v[need], ((p.x+q.x)/2, (p.y+q.y)/2))

    if board.outline is not None:
        edge = board.outline.boundary
        for c in items:
            at = c.shape.centroid.coords[0]
            if not board.outline.covers(c.shape):
                found.add('outside', 'fail', label(c), 0, v['edge'], at)
                continue
            d = edge.distance(c.shape)
            if d < mil['edge'] - 1e-6:
                p = nearest_points(edge, c.shape)[0]
                found.add('edge', 'fail', label(c), d, v['edge'], (p.x, p.y))
        l, b, r, t = board.outline.bounds
        dims = sorted(((r - l) / MIL, (t - b) / MIL), reverse=True)
        if dims[1] < v['board_min']:
            found.add('board_size', 'fail', f'{dims[0]:.1f} × {dims[1]:.1f} mm', dims[1] * MIL, v['board_min'], (l, b))
        if dims[0] > max(v['board_max']) or dims[1] > min(v['board_max']):
            found.add('board_size', 'fail', f'{dims[0]:.1f} × {dims[1]:.1f} mm', dims[0] * MIL, v['board_max'][0], (l, b))
    else:
        limits.add('无有效板框，未检查板边距离和尺寸')
        dims = []

    holes = []
    if npth:
        limits.add('封装 MULTI 圆孔按设计直径预检，成品孔径与公差待确认')
    for row in npth:
        at, size, name = row['center'], row['drill'], row['id']
        holes.append(('npth', Point(at).buffer(size / 2), name))
        if size < mil['npth_hole'] - 1e-6:
            found.add('npth', 'fail', name, size, v['npth_hole'], at)
    for body in via_records:
        try:
            hole, dia = number(body['holeDiameter']), number(body['viaDiameter'])
            at = (number(body['centerX']), number(body['centerY']))
        except (KeyError, TypeError, ValueError):
            limits.add('过孔记录缺少孔径')
            continue
        name = '过孔 ' + (body.get('netName') or '无网络')
        if hole < mil['via_hole'] - 1e-6:
            found.add('via_hole', 'fail', name, hole, v['via_hole'], at)
        elif hole < mil['via_hole_preferred'] - 1e-6 or (hole < .3 * MIL - 1e-6 and dia < .45 * MIL - 1e-6):
            found.add('via_cost', 'warn', name, hole, v['via_hole_preferred'], at)
        if dia < mil['via_diameter'] - 1e-6:
            found.add('via_diameter', 'fail', name, dia, v['via_diameter'], at)
        ring = (dia - hole) / 2
        if ring < mil['via_ring'] - 1e-6:
            found.add('via_ring', 'fail', name, ring, v['via_ring'], at)
        elif ring < mil['via_ring_preferred'] - 1e-6:
            found.add('via_ring', 'warn', name, ring, v['via_ring_preferred'], at)
        holes.append(('via', Point(at).buffer(hole / 2), name))

    for ref, c in ir['components'].items():
        loc, table = c.get('placement'), lib.get(c.get('footprint'))
        if not loc or not table:
            continue
        for p in table.values():
            hole = p.get('hole')
            name = f'{ref}.{p.get("num")}'
            try:
                # SMD pads carry a zero-size hole record.
                if hole is None or hole == {} or number(hole['width']) == 0:
                    continue
                require(hole.get('holeType', 'ROUND') in ('ROUND', 'SLOT')
                        and type(p.get('plated')) is bool, '钻孔类型或金属化不明')
                shape, short, long, slot = drill(p, hole, loc, spec)
                pad = pad_shape(p, loc, spec)
            except (ValueError, TypeError, KeyError, IndexError, OverflowError, GEOSException):
                limits.add(ref + ' 钻孔或焊盘几何不完整')
                continue
            at = shape.centroid.coords[0]
            plated = bool(p.get('plated'))
            holes.append(('pad', shape, name))
            if not plated:
                need = 'npth_slot' if slot else 'npth_hole'
                if short < mil[need] - 1e-6:
                    found.add('npth', 'fail', name, short, v[need], at)
                continue
            if slot:
                if short < mil['slot'] - 1e-6:
                    found.add('slot', 'fail', name, short, v['slot'], at)
                if long < 2 * short - 1e-6:
                    found.add('slot_length', 'warn', name, long, round(2 * short / MIL, 4), at)
            elif short < mil['pth_hole'] - 1e-6:
                found.add('pth_hole', 'fail', name, short, v['pth_hole'], at)
            elif short < mil['pth_hole_preferred'] - 1e-6:
                found.add('pth_hole', 'warn', name, short, v['pth_hole_preferred'], at)
            ring = pad.exterior.distance(shape) if pad.covers(shape) else 0
            if ring < mil['ring'] - 1e-6:
                found.add('pth_ring', 'fail', name, ring, v['ring'], at)
            elif ring < mil['ring_preferred'] - 1e-6:
                found.add('pth_ring', 'warn', name, ring, v['ring_preferred'], at)

    if holes:
        tree = STRtree([h[1] for h in holes])
        widest = max(mil['via_hole_gap'], mil['pad_hole_gap'])
        for i, (kind, shape, name) in enumerate(holes):
            for j in tree.query(shape, predicate='dwithin', distance=widest):
                j = int(j)
                if j <= i:
                    continue
                other = holes[j]
                need = 'via_hole_gap' if kind == other[0] == 'via' else 'pad_hole_gap'
                d = shape.distance(other[1])
                if d < mil[need] - 1e-6 and not (kind == other[0] == 'pad' and name == other[2]):
                    p, q = nearest_points(shape, other[1])
                    found.add('hole_gap', 'fail', ' ↔ '.join(sorted((name, other[2]), key=_natural)), d,
                              v[need], ((p.x+q.x)/2, (p.y+q.y)/2))

    # Silk legibility and silk on pads. Fabs usually clip silk off pads, so these are warnings.
    sides = {'top': [c.shape for c in pads if 1 in c.layers], 'bottom': [c.shape for c in pads if 2 in c.layers]}
    trees = {k: STRtree(s) if s else None for k, s in sides.items()}

    def near_pad(shape, side):
        tree = trees[side]
        if tree is None:
            return None
        hits = tree.query(shape, predicate='dwithin', distance=mil['silk_pad'])
        if not len(hits):
            return None
        return min(shape.distance(sides[side][int(k)]) for k in hits)

    silk_lines = unparsed = fills = 0
    for ref, c in ir['components'].items():
        loc, items_ = c.get('placement'), silk.get(c.get('footprint'), [])
        if not loc:
            continue
        owner = (c.get('footprint_name') or ref) + ' 封装丝印'
        for tag, body in items_:
            if tag == 'FILL':
                fills += 1
                continue
            path = body.get('path') or []
            try:
                if path and path[0] == 'CIRCLE':
                    cx, cy, r = map(number, path[1:4])
                    line = Point(cx, cy).buffer(r).exterior
                else:
                    line = LineString(polyline(path))
                width = number(body.get('width') or 0)
                shape = place(line.buffer(max(width, .01) / 2), loc, spec)
                layer = placed_layer(body['layerId'], loc)
                require(not shape.is_empty, '丝印为空')
            except (ValueError, TypeError, KeyError, IndexError, OverflowError, GEOSException):
                unparsed += 1
                continue
            side = 'top' if layer == 3 else 'bottom'
            silk_lines += 1
            at = shape.centroid.coords[0]
            if 0 < width < mil['silk_width'] - 1e-6:
                found.add('silk_width', 'warn', owner, width, v['silk_width'], at, ref)
            d = near_pad(shape, side)
            if d is not None and d < mil['silk_pad'] - 1e-6:
                found.add('silk_pad', 'warn', owner, d, v['silk_pad'], at, ref)

    text_count = 0
    for tag, body in texts:
        if tag == 'ATTR':
            if not body.get('valueVisible') or body.get('x') is None or not body.get('value'):
                continue
            text = (str(body['key']) + ': ' if body.get('keyVisible') else '') + str(body['value'])
        else:
            text = str(body.get('text') or '')
        if not text.strip():
            continue
        try:
            x, y = number(body['x']), number(body['y'])
            size, stroke = number(body.get('fontSize') or 0), number(body.get('strokeWidth') or 0)
        except (KeyError, TypeError, ValueError):
            unparsed += 1
            continue
        text_count += 1
        subject = text.replace('\n', ' ')[:24]
        if size < mil['text_height'] - 1e-6:
            found.add('text_height', 'warn', subject, size, v['text_height'], (x, y))
        if 0 < stroke < mil['silk_width'] - 1e-6:
            found.add('text_width', 'warn', subject, stroke, v['silk_width'], (x, y))
        lines = text.split('\n')
        w = max(sum(.62 if ord(ch) < 128 else 1.0 for ch in row) for row in lines) * size
        h = size * len(lines)
        horizontal, _, vertical = str(body.get('origin') or 'LEFT_BOTTOM').partition('_')
        x0 = x - {'CENTER': w / 2, 'RIGHT': w}.get(horizontal, 0)
        y0 = y - {'MIDDLE': h / 2, 'TOP': h}.get(vertical, 0)
        shape = affinity.rotate(box(x0, y0, x0 + w, y0 + h), number(body.get('angle') or 0), origin=(x, y))
        d = near_pad(shape, 'top' if body['layerId'] == 3 else 'bottom')
        if d is not None and d < mil['silk_pad'] - 1e-6:
            found.add('text_pad', 'warn', subject, d, v['silk_pad'], (x, y))

    if board.pours:
        limits.add('覆铜未参与间距与板边检查，需原生重铺后复验')
    if unparsed:
        limits.add(f'{unparsed} 个丝印或字符图元未解析')
    if fills:
        limits.add(f'{fills} 个丝印填充未检查')
    if text_count:
        limits.add('字符范围按字号估算，字符距焊盘仅作提示')
    rows, counts, truncated = found.report()
    fail = sum(c['fail'] for c in counts.values())
    warn = sum(c['warn'] for c in counts.values())
    status = 'FAIL' if fail else 'UNVERIFIED' if limits else 'WARN' if warn else 'PASS'
    return dict(schema='reda.pcb.dfm.v1', profile=prof, status=status,
                fail=fail, warn=warn, findings=rows, counts=counts, truncated=truncated,
                board=dict(layers=layers, size_mm=[round(s, 2) for s in dims]),
                checked=dict(traces=len(traces), pads=len(pads), vias=len(via_records), holes=len(holes),
                             silk=silk_lines, texts=text_count),
                limits=sorted(limits), geometry=geometry(board), authorized=False, at_unit='mil',
                fill_evidence=board.fill_evidence, physical=physical(board),
                note='DFM 预检只对照工艺能力表检查已建模几何，不是制造放行；下单前以厂家当期工艺能力表和工程确认为准。')
