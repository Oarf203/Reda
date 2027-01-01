"""Read-only, layer-resolved fill and hole review. All distances are in mil."""
from collections import defaultdict
from pathlib import Path

from shapely import Point, Polygon, LineString, STRtree, get_num_coordinates
from shapely.errors import GEOSException
from shapely.ops import nearest_points, unary_union

from reda import hardware_ir
from reda.core.contracts import check_status
from reda.core import security
from reda.hardware_ir.document import number, require
from . import dfm
from .geometry import pad_shape, point, rectangle
from .coordinates import layer as placed_layer
from .spacing import resolve
from .review_schedule import Schedule, StepLimit

from .copper_graph import EPS, PLATED, VIAS, Groups, Item, pieces

DEFAULT_BUDGET = 100000


def positive(x):
    require(number(x) > 0, '尺寸必须大于零')
    return x


def label(x):
    require(isinstance(x, str) and x.strip() and len(x) <= 180, '缺少有效的对象、网络或域标识')
    return x


def area(row):
    if isinstance(row, list):
        return rectangle(row)
    if '_shape' in row:
        return row['_shape']
    if 'rect' in row:
        return rectangle(row['rect'])
    rings = [row['polygon'], *row.get('holes', [])]
    require(sum(map(len, rings)) <= 24000, '多边形超出顶点预算')
    outer, *holes = [[point(x) for x in ring] for ring in rings]
    shape = Polygon(outer, holes)
    require(shape.is_valid and shape.area > 0, '无效多边形或内环')
    return shape


def where(shape):
    p = shape.representative_point()
    return [round(p.x, 5), round(p.y, 5)]


def between(a, b):
    p, q = nearest_points(a, b)
    return Point((p.x + q.x) / 2, (p.y + q.y) / 2)


def _copper_pair(item):
    kind = 'via' if item.kind in VIAS else 'pth' if item.kind in PLATED else item.kind
    return kind, item.net


def native(params, project):
    """Use the same snapshot fence and active LCEDA records as pcb_plan and pcb_dfm."""
    from .service import load
    source, snapshot = params['source'], params['snapshot']
    require(project is not None and not set(params).intersection(
        {'pads', 'traces', 'vias', 'holes', 'fills', 'outline', 'layers', 'slots', 'pours'}),
        '工程模式需传 project，不允许覆盖原生几何')
    root = Path(project).resolve()
    common = {k: params[k] for k in ('coordinate_profile', 'spacing_profile') if k in params}
    ir, board, _, _ = load(root, source, snapshot, common)
    spec = board.coordinate_profile
    folder = (root / source).parent
    drills = dfm.FootprintDrills()
    lib, _, vias, _ = dfm.extras(folder / ir['pcb'], drills=drills)
    npth, unresolved = drills.placed(ir['components'], spec)
    require(hardware_ir.inventory(folder) == ir['files'], '孔与焊盘读取期间工程已变化')
    data = dict(params, layers=board.layers, outline=board.outline, pads=[], holes=npth, traces=[],
                fills=[], _unknown=sorted(board.unknown) + unresolved, _pcb=ir['pcb'],
                _sha=ir['files'][ir['pcb']], _files=ir['files'],
                _pours=len(board.pours), _keepouts=board.keepouts, _fill_evidence=board.fill_evidence,
                _spacing=board.rules.get('spacing'), _explicit=set(params.get('rules', {})))
    if 'clearance' in board.rules:
        data['rules'] = {'clearance': board.rules['clearance'], 'trace_gap': board.rules['trace_gap'],
                         **params.get('rules', {})}
        if 'clearance' in data['_explicit'] and 'trace_gap' not in data['_explicit']:
            data['rules']['trace_gap'] = data['rules']['clearance']
    for i, (net, layer, shape) in enumerate(board.fills):
        data['fills'].append(dict(id=f'fill:{i}', net=net, layer=layer, _shape=shape))
    for i, t in enumerate(c for c in board.copper if c.kind == 'trace'):
        data['traces'].append(dict(id=f'trace:{i}', net=t.net, layer=t.layers[0], _shape=t.shape))
    for i, v in enumerate(vias):
        if v.get('viaType', 'NORMAL') != 'NORMAL' or v.get('unusedInnerLayers'):
            continue
        data['holes'].append(dict(id=f'via:{i}', kind='via', net=v.get('netName'),
                                  center=[v['centerX'], v['centerY']], diameter=v['viaDiameter'],
                                  drill=v.get('holeDiameter')))
    pins = {(p['ref'], p['pad']): p['net'] for p in ir['pads']}
    for ref, part in ir['components'].items():
        loc = part['placement']
        table = lib.get(part.get('footprint'), {})
        for key, p in table.items():
            ident = f"{ref}.{p.get('num')}:{key}"
            net = pins.get((ref, key), '')
            try:
                hole = p.get('hole') or {}
                if number(hole.get('width') or 0) > 0:
                    shape, short, _, slot = dfm.drill(p, hole, loc, spec)
                    require(hole.get('holeType', 'ROUND') in ('ROUND', 'SLOT')
                            and type(p.get('plated')) is bool, '孔型或金属化未知')
                    row = dict(id=ident, kind='npth', net=net, _hole=shape, drill=short)
                    if p['plated']:
                        require(p['layerId'] == 12, '不支持局部镀孔')
                        row.update(kind='plated_slot' if slot else 'pth', _shape=pad_shape(p, loc, spec))
                    data['holes'].append(row)
                else:
                    layer = p['layerId']
                    require(layer in (1, 2), '缺少通孔实体')
                    data['pads'].append(dict(id=ident, net=net, _shape=pad_shape(p, loc, spec),
                                             layer=placed_layer(layer, loc)))
            except (KeyError, ValueError, TypeError, IndexError, OverflowError, GEOSException) as exc:
                data['_unknown'].append(f'{ident} 焊盘或钻孔无法还原 {exc}')
    return data


class Review:
    def __init__(self, data, schedule=None):
        self.d = data
        self.schedule = schedule
        self.rules = data.get('rules', {})
        self.layers = data.get('layers', [1, 2])
        require(1 <= len(self.layers) <= 32 and all(type(k) is int and k > 0 for k in self.layers)
                and len(set(self.layers)) == len(self.layers), '层序无效')
        self.limit = data.get('budget', DEFAULT_BUDGET)
        require(type(self.limit) is int and 1 <= self.limit <= 250000, '预算无效')
        self.used = 0
        self.items, self.holes, self.rows = [], [], {}
        self.findings, self.unknown = [], []
        self.codes = set()
        self.fail = self.missing = 0
        self.outline = data.get('outline')
        if self.outline is not None and '_pcb' not in data:
            self.outline = area(self.outline)
        self.planes = defaultdict(list)
        self.connections = set()
        self.domains = data.get('domains', {})
        self.pad_ids = set()
        self.bridges = set()
        self.neck = self.rule('min_neck')
        self.spacing = data.get('_spacing')
        self.incomplete_nets = {e['net'] for e in data.get('_fill_evidence', [])
                                if not e['complete'] and isinstance(e.get('net'), str)}
        resolved = self.spacing and self.spacing['resolved']
        self.clearance = 0 if resolved and 'clearance' not in self.rules else self.rule('clearance')
        self.radius = self.spacing['max_mil'] if resolved else 0
        self.trace_gap = positive(self.rules['trace_gap']) if 'trace_gap' in self.rules else self.clearance

    def spend(self, count=1):
        if self.used + count > self.limit:
            if self.schedule is not None and self.schedule.policy == 'adaptive':
                raise StepLimit
            raise ValueError('几何或邻接检查超出预算')
        if self.schedule is not None:
            self.schedule.spend(count)
        self.used += count
        security.checkpoint()

    def note(self, code, subject, message, shape=None, layer=None, *, missing=False, **values):
        self.codes.add(code)
        target = self.unknown if missing else self.findings
        self.missing += int(missing)
        self.fail += int(not missing)
        if len(target) < 250:
            target.append(dict(code=code, subject=subject, message=message, layer=layer,
                               at=where(shape) if shape is not None and not shape.is_empty else None, **values))

    def rule(self, key):
        if key not in self.rules:
            self.note('missing_rule', key, '缺少审查阈值', missing=True)
            return 0
        return positive(self.rules[key])

    def add_row(self, row, kind):
        ident = label(row['id'])
        require(ident not in self.rows, '重复对象 ' + ident)
        self.rows[ident] = row
        self.spend()
        net = row.get('net') or ''
        domain = row.get('domain') or self.d.get('object_domains', {}).get(ident) or self.domains.get(net, '')
        if kind != 'npth':
            if not net or not domain:
                self.note('missing_intent', ident, '未指定网络或电气域', missing=True)
            if net:
                label(net)
            if domain:
                label(domain)
        return net, domain

    def drill(self, row):
        ident = row['id']
        spec = self.d.get('process', {}).get(ident, {})
        kind = row.get('kind', 'via')
        if kind == 'via':
            kind = spec.get('purpose', kind)
            require(kind in VIAS, '过孔用途未知')
        require(kind in PLATED | {'npth'}, '孔类型未知')
        net, domain = self.add_row(row, kind)
        if row.get('drilled', True) is not True or row.get('drill') is None:
            self.note('missing_drill', ident, '未回读到钻孔实体', Point(point(row['center'])) if 'center' in row else None)
            return
        size = positive(row['drill'])
        if '_hole' in row:
            shape = row['_hole']
        elif 'ends' in row:
            a, b = map(point, row['ends'])
            require(a != b and kind in ('plated_slot', 'npth'), '槽中心线无效')
            shape = LineString([a, b]).buffer(size / 2)
        else:
            require(kind != 'plated_slot', '金属化槽缺少中心线')
            shape = Point(point(row['center'])).buffer(size / 2)
        plated = kind in PLATED and row.get('plated', True) is True
        if not plated and (net or row.get('conductive') or row.get('plated') or kind in PLATED):
            self.note('npth_conduction', ident, '非金属化孔不能导通或跨接网络', shape)
        minimum = spec.get('min_finished', row.get('min_finished', self.rules.get('min_finished', {}).get(kind)))
        finished = spec.get('finished', row.get('finished'))
        tol = spec.get('tolerance', row.get('tolerance'))
        low = None
        if finished is None or tol is None or minimum is None:
            self.note('finished_unknown', ident, '需成品孔径、公差和最小要求，设计孔径无法代替',
                      shape.centroid, missing=True, kind=kind, drill=size)
        else:
            require(0 <= number(tol) < positive(finished), '成品孔公差无效')
            low = finished - tol
            if low + EPS < positive(minimum):
                self.note('finished_undersize', ident, '成品孔下限不足', shape, measured=low, limit=minimum)
        if kind in VIAS:
            for feature in ('filled', 'capped'):
                requested = spec.get(feature, row.get(feature, False))
                require(type(requested) is bool, '填孔或盖铜要求应为布尔值')
                if requested:
                    self.capability(feature, ident, shape)
        self.holes.append(dict(id=ident, kind=kind, shape=shape, low=low, plated=plated, net=net, domain=domain))
        if not plated:
            return
        pad = area(row) if any(k in row for k in ('_shape', 'rect', 'polygon')) else (
            shape.centroid.buffer(positive(row['diameter']) / 2))
        if not pad.contains(shape) or pad.boundary.intersects(shape):
            self.note('ring_breakout', ident, '孔破环，不能证明层间连接', shape)
            return
        ring = pad.boundary.distance(shape)
        if ring + EPS < self.ring:
            self.note('ring', ident, '环宽不足', shape, measured=ring, limit=self.ring)
        layers = row.get('layers', self.layers)
        require(list(layers) == list(self.layers), '仅支持完整贯穿孔')
        self.rows[ident] = dict(row, _shape=pad, _kind=kind, _net=net, _domain=domain)
        if kind not in VIAS:
            self.pad_ids.add(ident)

    def shapes(self):
        d = self.d
        if self.outline is None:
            self.note('outline_unknown', 'outline', '缺少实际板框', missing=True)
        for msg in d.get('_unknown', []):
            self.note('native_unverified', d['_pcb'], msg, missing=True)
        plated = d.get('vias') or any(h.get('kind') in PLATED for h in d.get('holes', []))
        self.ring = self.rule('min_ring') if plated else 0
        for h in d.get('holes', []):
            require('kind' in h, '须声明孔类型')
            self.drill(h)
        for v in d.get('vias', []):
            self.drill(v)
        slots = [area(s) for s in d.get('slots', [])]
        self.cuts = [h['shape'] for h in self.holes] + slots
        for h in self.holes:
            self.spend(len(slots))
            if any(slot.intersects(h['shape']) for slot in slots):
                self.note('hole_overlap', h['id'], '钻孔与开槽相交', h['shape'])
                h['plated'] = False
        cut_tree = STRtree(self.cuts)
        keepouts = d.get('_keepouts', []) + [area(r) for r in d.get('keepouts', [])]
        isolation = [area(r) for r in d.get('isolation', [])]
        isolation.extend(rectangle(r['area']) for r in d.get('electrical', []) if r['kind'] == 'isolation')
        for kind, group in [('pad', 'pads'), ('trace', 'traces'), ('fill', 'fills')]:
            for row in d.get(group, []):
                ident = row['id']
                net, domain = self.add_row(row, kind)
                if kind == 'trace' and '_shape' not in row:
                    points = row['points']
                    require(2 <= len(points) <= 4096, '走线点数无效')
                    line = LineString([point(p) for p in points])
                    require(line.length > 0, '零长度走线')
                    shape = line.buffer(positive(row['width']) / 2)
                elif kind == 'fill' and not any(k in row for k in ('rect', 'polygon', '_shape')):
                    self.note('missing_fill', ident, '轮廓意图或面积缓存无法证明连通', missing=True)
                    continue
                else:
                    shape = area(row)
                if kind == 'pad':
                    self.pad_ids.add(ident)
                self.rows[ident] = dict(row, _shape=shape, _kind=kind, _net=net, _domain=domain)
        for ident, row in self.rows.items():
            if '_kind' not in row:
                continue
            kind, shape = row['_kind'], row['_shape']
            require(shape.is_valid and not shape.is_empty and shape.area > 0, '无效铜形 ' + ident)
            self.spend(1 + int(get_num_coordinates(shape)) // 8 + len(keepouts) + len(isolation))
            layers = self.layers if kind in PLATED else [row['layer']]
            net, domain = row['_net'], row['_domain']
            if self.outline is not None and not self.outline.covers(shape):
                self.note('outside', ident, '铜超出板框或跨过板内开槽', shape.difference(self.outline))
                shape = shape.intersection(self.outline)
            for zone in isolation:
                if shape.intersects(zone):
                    self.note('isolation_crossing', ident, '铜或孔侵入隔离区', shape.intersection(zone))
            for zone in keepouts:
                if shape.intersects(zone):
                    self.note('keepout', ident, '实际铜侵入禁布区', shape.intersection(zone))
            cuts = cut_tree.query(shape, predicate='intersects')
            self.spend(len(cuts))
            if len(cuts):
                shape = shape.difference(unary_union([self.cuts[int(i)] for i in cuts]))
            parts = list(pieces(shape))
            drill_info = {}
            if kind == 'trace' and len(parts) != 1 and len(cuts)==1 and int(cuts[0])<len(self.holes):
                hole = self.holes[int(cuts[0])]
                # A clipped trace may end inside its own via. Do not infer a
                # short or a valid return path from the net name alone.
                drill_info = dict(other=hole['id'], net=net, hole_net=hole['net'],
                                  hole_kind=hole['kind'], plated=hole['plated'])
            if kind == 'trace' and len(parts) > 1:
                self.note('trace_cut', ident, '扣孔后线段分离，需复核铜环与导通',
                          row['_shape'].difference(shape), layers[0], **drill_info)
            if not parts:
                self.note('empty_copper', ident, '扣除板框、槽孔后本图元无剩余铜',
                          row['_shape'], layers[0], **drill_info)
            for layer in layers:
                require(type(layer) is int and layer in self.layers, '铜层未知')
                for part in parts:
                    self.items.append(Item(ident, kind, net, domain, layer, part))
                if kind == 'fill':
                    self.planes[net, domain, layer].extend(parts)
            if kind in PLATED and len(parts) == 1 and len(parts[0].interiors):
                self.bridges.add(ident)
        if not any(self.planes.values()):
            self.note('missing_fill', 'fills', '缺少真实重铺填充几何，不能判定覆铜连通', missing=True)
        if d.get('_pours', 0) > len(d.get('fills', [])):
            self.note('incomplete_fill', 'POURED', '部分铜区未回读到填充', missing=True)
        for key in ('process', 'object_domains', 'connections'):
            for name in d.get(key, {}):
                if name not in self.rows:
                    self.note('unknown_object', name, '规则未命中实际对象', missing=True)
        self.spend(len(self.items))
        self.tree = STRtree([c.shape for c in self.items])

    def capability(self, feature, ident, shape, layer=None, other=None):
        caps = self.d.get('capabilities', {})
        for party in ('fab', 'assembly'):
            support = caps.get(party, {})
            if (support.get(feature) is not True or not isinstance(support.get('source'), str)
                    or not support['source'].strip()):
                self.note(feature, ident, '缺少板厂或装配工艺支持依据', shape, layer,
                          other=other, party=party, missing=True)

    def hole_checks(self):
        if self.holes:
            edge, gap = self.rule('hole_edge'), self.rule('hole_copper')
        tree = STRtree([h['shape'] for h in self.holes])
        for i, hole in enumerate(self.holes):
            shape, ident = hole['shape'], hole['id']
            if not hole['plated']:
                self.bridges.discard(ident)
            if self.outline is not None:
                actual = self.outline.boundary.distance(shape) if self.outline.covers(shape) else 0
                if actual + EPS < edge or not self.outline.covers(shape):
                    self.note('hole_edge', ident, '孔到板边不足或越界', shape, measured=actual, limit=edge)
            overlaps = tree.query(shape, predicate='intersects')
            self.spend(len(overlaps))
            for j in overlaps:
                if int(j) > i:
                    self.note('hole_overlap', ident, '钻孔相交', shape, other=self.holes[int(j)]['id'])
                    self.bridges.difference_update([ident, self.holes[int(j)]['id']])
            hits = self.tree.query(shape, predicate='dwithin', distance=gap)
            self.spend(len(hits))
            seen = set()
            for idx in hits:
                c = self.items[int(idx)]
                if c.id == ident or c.id in seen:
                    continue
                seen.add(c.id)
                if (hole['kind'] in VIAS and c.kind == 'pad'
                        and self.rows[c.id]['_shape'].intersects(shape)):
                    self.capability('via_in_pad', ident, shape, c.layer, c.id)
                if hole['plated'] and hole['net'] and (hole['net'], hole['domain']) == c.key:
                    continue
                actual = shape.distance(c.shape)
                if actual + EPS < gap or actual == 0:
                    self.note('hole_copper', ident, '孔到铜不足', between(shape, c.shape), c.layer,
                              other=c.id, measured=actual, limit=gap)
        mounts = list(self.d.get('mounts', []))
        mounts.extend(dict(center=[x*dfm.MIL, y*dfm.MIL], min_finished=w*dfm.MIL)
                      for x, y, w in self.d.get('mounts_mm', []))
        matched = set()
        for i, m in enumerate(mounts):
            pos = Point(point(m['center']))
            tol = number(m.get('position_tolerance', 0))
            require(tol >= 0, '孔位公差无效')
            self.spend(len(self.holes) + 1)
            found = [h for h in self.holes if h['kind'] == m.get('kind', 'npth') and
                     h['id'] not in matched and h['shape'].centroid.distance(pos) <= tol + EPS]
            ident = m.get('id', f'mount:{i}')
            if len(found) != 1:
                self.note('missing_drill', ident, '安装孔未匹配到唯一钻孔实体', pos)
            else:
                hole = found[0]
                matched.add(hole['id'])
                if hole['low'] is None or hole['low'] + EPS < positive(m['min_finished']):
                    self.note('mount_fit', ident, '安装孔成品孔下限不足或未知', pos,
                              missing=hole['low'] is None, other=hole['id'])

    def connect(self):
        items = self.items
        groups = self.groups = Groups(len(items))
        vertical = {}
        names = defaultdict(set)
        pad_gap = self.rule('pad_gap') if len(self.pad_ids) > 1 else 0
        for i, c in enumerate(items):
            if c.net and c.domain:
                names[c.net].add(c.domain)
            if c.id in self.bridges:
                groups.join(vertical.setdefault(c.id, i), i)
            hits = self.tree.query(c.shape, predicate='dwithin',
                                   distance=max(self.clearance, self.trace_gap, pad_gap, self.radius))
            self.spend(len(hits))
            for index in hits:
                j = int(index)
                b = items[j]
                if j <= i or c.layer != b.layer:
                    continue
                distance = c.shape.distance(b.shape)
                same = c.net and c.domain and c.key == b.key
                traces = c.kind == b.kind == 'trace'
                limit = self.trace_gap if traces else self.clearance
                hit = None
                if self.spacing and not same:
                    key = 'trace_gap' if traces and 'trace_gap' in self.d['_explicit'] else 'clearance'
                    hit = resolve(self.spacing, _copper_pair(c), _copper_pair(b), {c.layer}, limit, 'rules',
                                  key in self.d['_explicit'])
                    limit = hit['limit_mil']
                    if not hit['resolved']:
                        self.note('spacing_unknown', c.id, '间距矩阵缺少适用项', layer=c.layer,
                                  other=b.id, missing=True)
                if c.id != b.id and c.id in self.pad_ids and b.id in self.pad_ids and distance + EPS < pad_gap:
                    self.note('pad_gap', c.id, '焊盘间距不足', between(c.shape, b.shape), c.layer,
                              other=b.id, measured=distance, limit=pad_gap)
                if same and distance == 0:
                    joint = c.shape.intersection(b.shape)
                    if joint.area > EPS or joint.length > EPS:
                        groups.join(i, j)
                    else:
                        self.note('point_contact', c.id, '点接触不能证明有效导通', joint, c.layer, other=b.id)
                elif not same and distance == 0 and not (c.net == b.net and (not c.domain or not b.domain)):
                    cross = bool(c.domain and b.domain and c.domain != b.domain)
                    self.note('isolation_bridge' if cross else 'short', c.id,
                              '跨电气域误连' if cross else '异网铜接触或网络归属未知',
                              between(c.shape, b.shape), c.layer, other=b.id, rule_source=hit,
                              missing=not cross and (not c.net or not b.net or c.net == b.net))
                elif not same and c.net != b.net and distance + EPS < limit:
                    self.note('clearance', c.id, '异网净距不足', between(c.shape, b.shape), c.layer,
                              other=b.id, measured=distance, limit=limit, rule_source=hit,
                              missing=not c.net or not b.net)
        for net, domains in names.items():
            if len(domains) > 1:
                self.spend(len(items))
                objects = [c.id for c in items if c.net == net]
                self.note('same_name_domains', net, '同名网络具有不同域，禁止按名字合并',
                          domains=sorted(domains), objects=objects[:12])
        pads, all_roots = defaultdict(set), defaultdict(set)
        self.fill_roots = defaultdict(set)
        for i, c in enumerate(items):
            root = groups.root(i)
            all_roots[c.key].add(root)
            if c.id in self.pad_ids:
                pads[c.key].add(root)
            if c.kind == 'fill':
                self.fill_roots[c.net, c.domain, c.layer].add(root)
        for i, c in enumerate(items):
            if c.kind == 'fill' and groups.root(i) not in pads[c.key]:
                self.note('island', c.id, '铜岛没有焊盘连接路径', c.shape, c.layer,
                          area_mil2=round(c.shape.area, 4), missing=not (c.net and c.domain))
        self.networks = []
        for key, roots in sorted(all_roots.items()):
            net, domain = key
            self.networks.append(dict(net=net, domain=domain, components=len(roots), pad_groups=len(pads[key])))
            if net and domain and len(pads[key]) > 1:
                sample = [items[i].id for i in sorted(pads[key])]
                self.note('open', net, '同域焊盘未连通', domain=domain, objects=sample[:12],
                          missing=net in self.incomplete_nets or not any(self.planes.values()))
        self.anchored = {root for group in pads.values() for root in group}

    def planes_and_necks(self):
        for key, parts in self.planes.items():
            plane = self.planes[key] = unary_union(parts)
            if not self.neck:
                continue
            for part in pieces(plane):
                core = part.buffer(-(self.neck-EPS)/2)
                lobes = list(pieces(core))
                self.spend(len(lobes) + 1)
                if len(lobes) == 1:
                    continue
                pos = part
                if lobes:
                    left = max(lobes, key=lambda p: p.area)
                    pos = between(left, unary_union([p for p in lobes if p is not left]))
                self.note('narrow_neck', key[0], '按最小颈宽向内偏移后铜区断开或消失',
                          pos, key[2], limit=self.neck, domain=key[1], regions=len(lobes))

    def returns(self):
        refs = self.d.get('references', {})
        signals, seen = set(), set()
        for c in self.items:
            if c.kind != 'trace' or c.id in seen:
                continue
            seen.add(c.id)
            signals.add(c.net)
            ref = refs.get(c.net)
            if not ref:
                self.note('reference_unknown', c.id, '未声明信号参考域和层', c.shape, c.layer, missing=True)
                continue
            layer = ref.get('layers', {}).get(str(c.layer), ref.get('layer'))
            require(type(layer) is int and layer in self.layers and layer != c.layer, '参考层未指定或不合法')
            domain = ref.get('domain', self.domains.get(ref['net']))
            key = ref['net'], domain, layer
            plane = self.planes.get(key)
            margin = number(ref.get('margin', 0))
            require(margin >= 0, '回流边距无效')
            if c.domain and domain and c.domain != domain:
                self.note('reference_domain', c.id, '信号与参考铜域不同', c.shape, layer)
            if plane is None or plane.is_empty:
                self.note('reference_missing', c.id, '目标域无实际填充几何', c.shape, layer, missing=True)
                continue
            path = self.rows[c.id]['_shape']
            corridor = path.buffer(margin) if margin else path
            if not plane.covers(corridor):
                self.note('split_reference', c.id, '信号跨参考面分割、槽孔或避空', corridor.difference(plane),
                          layer, signal=c.net, reference=ref['net'])
        for net in sorted(refs.keys() - signals):
            self.note('reference_unrouted', net, '未找到被审查信号的走线', missing=True)
        for h in self.holes:
            ref = refs.get(h['net'])
            if not ref or h['kind'] != 'via':
                continue
            layers = set(ref.get('layers', {}).values())
            if len(layers) < 2:
                continue
            radius = positive(ref['return_radius'])
            key = ref['net'], ref.get('domain', self.domains.get(ref['net']))
            self.spend(len(self.items))
            hits = defaultdict(set)
            for i, c in enumerate(self.items):
                if c.id in self.bridges and c.key == key and c.kind in VIAS and (
                        c.shape.centroid.distance(h['shape'].centroid) <= radius):
                    root = self.groups.root(i)
                    plane = self.planes.get(key + (c.layer,))
                    if root in self.anchored and plane is not None and c.shape.intersection(plane).area > EPS:
                        hits[c.id].add(c.layer)
            if not any(layers <= connected for connected in hits.values()):
                self.note('return_via', h['id'], '换参考层附近缺少连接所需参考铜的同域返回孔',
                          h['shape'], limit=radius)

    def thermal(self):
        specs = self.d.get('connections', {})
        for c in self.items:
            if c.id not in self.pad_ids:
                continue
            plane = self.planes.get((c.net, c.domain, c.layer))
            spec = specs.get(c.id, {})
            if spec.get('layer', c.layer) != c.layer:
                if plane is not None and c.shape.intersects(plane):
                    self.note('connection_unknown', c.id, '其他铜层的焊盘连接待核对', c.shape, c.layer, missing=True)
                continue
            if spec:
                self.connections.add(c.id)
            if plane is None:
                if spec:
                    self.note('connection_unknown', c.id, '无焊盘同层同域填充', c.shape, c.layer, missing=True)
                continue
            if not spec:
                if c.shape.intersects(plane):
                    self.note('connection_unknown', c.id, '未指定热焊盘或直连要求', c.shape, c.layer, missing=True)
                continue
            mode = spec['mode']
            pad = self.rows[c.id]['_shape']
            if mode == 'direct':
                if not plane.covers(pad.exterior):
                    self.note('direct_connection', c.id, '焊盘周边未连续直连覆铜', pad, c.layer)
                continue
            require(mode == 'thermal', '焊盘连接方式未知')
            gap, width = positive(spec['gap']), positive(spec['min_width'])
            count = spec['min_spokes']
            require(type(count) is int and 1 <= count <= 64, '辐条数无效')
            # Count separate copper paths across the entire relief band. Eroding each
            # path tests a width along it, so a wide mouth cannot hide a pinched spoke.
            outer = pad.buffer(gap)
            band = outer.difference(pad)
            bridges = list(pieces(plane.intersection(band)))
            self.spend(1 + len(bridges))
            good = 0
            for spoke in bridges:
                if spoke.distance(pad) > EPS or spoke.distance(outer.boundary) > EPS:
                    continue
                radius = (width-EPS)/2
                if any(path.distance(pad) <= radius+EPS and path.distance(outer.boundary) <= radius+EPS
                       for path in pieces(spoke.buffer(-radius))):
                    good += 1
            if good < count or plane.covers(band):
                self.note('thermal_spokes', c.id, '热焊盘有效辐条数量、宽度或避空不合格', c.shape,
                          c.layer, measured=good, limit=count, min_width=width)

        for ident in sorted(specs.keys() - self.connections):
            self.note('connection_unknown', ident, '指定焊盘或目标层未找到', missing=True)

    def ties(self):
        # Device terminals are endpoints, never a waiver for a physical copper short.
        pairs = set()
        for tie in self.d.get('ties', []):
            ref = label(tie['ref'])
            a, b = tie['pads']
            if not all(p in self.pad_ids and p.startswith(ref + '.') for p in (a, b)):
                self.note('tie_missing', ref, '单点器件缺少对应的两个焊盘', missing=True)
                continue
            pair = frozenset((self.rows[p]['_net'], self.rows[p]['_domain']) for p in (a, b))
            if len(pair) != 2 or pair in pairs:
                self.note('tie_duplicate', ref, '单点连接重复或两端属于同一网络', objects=[a, b])
            pairs.add(pair)
            self.spend(len(self.items))
            for p in (a, b):
                if not any(c.id == p and self.groups.root(i) in self.fill_roots[c.net, c.domain, c.layer]
                           for i, c in enumerate(self.items)):
                    self.note('tie_open', p, '单点器件端点没有同域铜区路径', missing=not self.planes)

    def run(self, scope='current'):
        self.networks = []
        stages = (self.shapes, self.hole_checks, self.connect, self.planes_and_necks,
                  self.returns, self.thermal, self.ties)
        incomplete = False
        for index, stage in enumerate(stages):
            try:
                if self.schedule is not None and self.schedule.limit == 0:
                    raise StepLimit
                stage()
            except StepLimit:
                incomplete = True
                self.schedule.deferred.extend(f'{scope}.{fn.__name__}' for fn in stages[index:])
                self.note('step_budget', scope, '几何复核预算不足，未完成的检查仍待验', missing=True)
                break
        data = self.d
        return dict(status=check_status(self.fail, self.missing),
                    authorized=False, units='mil', findings=self.findings, unknown=self.unknown,
                    counts=dict(fail=self.fail, unknown=self.missing, pads=len(self.pad_ids),
                                holes=len(self.holes), nodes=len(self.items), planes=len(self.planes)),
                    truncated=incomplete or self.fail > len(self.findings) or self.missing > len(self.unknown),
                    networks=self.networks, spent=self.used, source=data.get('source', 'json'),
                    snapshot=data.get('snapshot'), pcb_sha256=data.get('_sha'))


def _review(params, project, schedule=None, scope='current'):
    require(isinstance(params, dict) and all(not k.startswith('_') for k in params), '审查输入无效')
    allowed = {'source', 'snapshot', 'units', 'before', 'layers', 'outline', 'rules', 'domains', 'object_domains',
               'pads', 'holes', 'vias', 'traces', 'fills', 'slots', 'keepouts', 'isolation', 'electrical',
               'mounts', 'mounts_mm', 'process', 'connections', 'capabilities', 'references', 'ties', 'budget'}
    if 'source' in params:
        allowed.update(('coordinate_profile', 'spacing_profile'))
    if schedule is not None:
        allowed.add('copper_changed')
        require(type(params.get('copper_changed', False)) is bool, '改铜标记必须为布尔值')
    require(not params.keys() - allowed, '未知铜审查参数 ' + str(sorted(params.keys() - allowed)[:3]))
    require(params.get('units', 'mil') == 'mil', '铜审查使用 mil')
    if 'source' in params or 'snapshot' in params:
        data = native(params, project)
    else:
        data = params
    review = Review(data, schedule)
    result = review.run(scope)
    if '_pcb' in data:
        result.update(fill_evidence=data.get('_fill_evidence', []), coordinate_profile=data.get('coordinate_profile'))
        folder = (Path(project).resolve() / data['source']).parent
        require(hardware_ir.inventory(folder) == data['_files'], '审查期间 PCB 已变化')
    return result, review if schedule is not None and scope == 'current' else None


def _validate(value, depth=0):
    require(depth < 16, '输入嵌套过深')
    if isinstance(value, dict):
        require(len(value) <= 8000 and all(not k.startswith('_') for k in value), '对象超限或含保留字段')
        return 1 + sum(_validate(v, depth+1) for v in value.values())
    if isinstance(value, list):
        require(len(value) <= 24000, '数组超限')
        return 1 + sum(_validate(v, depth+1) for v in value)
    if isinstance(value, str):
        require(len(value) <= 1024, '文本超限')
    elif value is not None and type(value) is not bool:
        number(value)
    return 1


def _pending(result, code, message, subject='PCB'):
    if len(result['unknown']) < 250:
        result['unknown'].append(dict(code=code, subject=subject, message=message, at=None, layer=None))
    else:
        result['truncated'] = True
    result['counts']['unknown'] += 1
    if result['status'] == 'PASS':
        result['status'] = 'UNVERIFIED'


def _plan_review(params, result, review, schedule):
    """Keep physical evidence separate from the supplied geometry and its verdict."""
    before = params.get('before')
    fields = ('source', 'snapshot', 'coordinate_profile', 'layers', 'outline', 'pads', 'holes', 'vias', 'traces',
              'fills', 'slots', 'keepouts')
    changed = True if params.get('copper_changed') else None
    capacity = review.limit
    if before is not None:
        capacity += before.get('budget', DEFAULT_BUDGET)
        changed = (changed or before.get('copper_changed', False)
                   or result['pcb_sha256'] != result['before']['pcb_sha256']
                   or any(params.get(k) != before.get(k) for k in fields))
    # The displayed rows are capped. Scheduling must still see later missing evidence.
    codes = review.codes
    # Native POURED contours are a cache, even if there is one for every POUR.
    cached = '_pcb' in review.d and bool(review.d.get('_pours') or review.d.get('fills'))
    repour = cached or changed or bool(codes & {'missing_fill', 'incomplete_fill'})
    required = []
    if repour:
        required.extend(['native_repour', 'native_readback', 'full_recheck', 'native_drc'])
    elif schedule.goal == 'acceptance':
        required.extend(['native_readback', 'native_drc'])
    for task, triggers in (
        ('return_path', {'reference_unknown', 'reference_missing', 'reference_unrouted',
                         'reference_domain', 'split_reference', 'return_via'}),
        ('thermal', {'connection_unknown', 'direct_connection', 'thermal_spokes', 'narrow_neck'}),
        ('insulation', {'isolation_bridge', 'isolation_crossing', 'same_name_domains', 'clearance'}),
    ):
        if repour or schedule.goal == 'acceptance' or codes & triggers:
            required.append(task)

    geometry = result['status']
    if schedule.policy == 'adaptive':
        if repour:
            _pending(result, 'native_repour_required', '填充新鲜度未证，需原生重铺、回读、全板复核及 DRC')
        if schedule.goal == 'acceptance':
            _pending(result, 'independent_evidence', '几何预检不能证明实际回流、温升、绝缘或原生 DRC')

    # Finish both full-board reviews before spending any remaining steps on a local explanation.
    cases = [f for f in result['findings'] if f['code'] in ('trace_cut', 'empty_copper')
             and f.get('other') and review.rows[f['subject']].get('_kind') == 'trace']
    local_count = 0
    if cases and schedule.policy == 'adaptive':
        if schedule.deferred:
            schedule.deferred.append('local_copper')
        else:
            from .copper_graph import _from_review
            local = result['local_review'] = _from_review(review, result, cases)
            local_count = len(local['cases'])
            if local_count < len(cases):
                schedule.deferred.append('local_copper')
    if schedule.deferred:
        reason = '部分复核未完成，保留已发现的反例和待验项'
    elif repour:
        reason = '改铜、缺填充或仅有缓存轮廓，需同版原生重铺和独立复核'
    elif cases:
        reason = '仅对已定位到单孔的走线疑点追加局部铜路复核'
    elif required:
        reason = '按回读疑点或验收目标补充独立证据，几何连通仅限当前模型'
    else:
        reason = '已核对所给几何，未发现需单孔复核的走线疑点'
    plan = schedule.report(reason, capacity=capacity, geometry_steps=result['spent'],
                           baseline_steps=result.get('before', {}).get('spent', 0),
                           local_candidates=len(cases), local_cases=local_count,
                           native_repours=0)
    plan.update(geometry_status=geometry, copper_changed=changed, native_repour_required=repour,
                required=required, evidence=dict.fromkeys(
                    ('native_repour', 'native_drc', 'return_path', 'thermal', 'insulation'), 'UNVERIFIED'))
    return plan


def evaluate(params: dict, *, project=None, adaptive=None) -> dict:
    """Evaluate a complete read-back, optionally rechecking a previous version as well."""
    schedule = Schedule(adaptive) if adaptive is not None else None
    try:
        require(_validate(params) <= 160000, '审查输入超出预算')
        result, review = _review(params, project, schedule)
        if 'before' in params:
            previous, _ = _review(params['before'], project, schedule, 'before')
            require((previous['source'] == 'json') == (result['source'] == 'json'), '禁止混用工程与演示输入')
            result['before'] = previous
            result['recheck'] = 'incomplete' if schedule and schedule.deferred else 'full'
            if previous['unknown']:
                _pending(result, 'baseline_unknown', '基线缺证，前后复验不完整', 'before')
        if schedule is not None:
            result['scheduling'] = _plan_review(params, result, review, schedule)
            if '_pcb' in review.d and 'local_review' in result:
                folder = (Path(project).resolve() / review.d['source']).parent
                require(hardware_ir.inventory(folder) == review.d['_files'], '局部复核期间工程已变化')
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, OSError, OverflowError, GEOSException) as exc:
        result = dict(status='BLOCKED', authorized=False, findings=[], unknown=[
            dict(code='invalid_input', message=str(exc)[:300], subject='input', at=None, layer=None)])
        if schedule is not None:
            result['scheduling'] = schedule.report('输入或工程回读无效，无法确定铜审查范围')
    return dict(result, schema='reda.pcb.copper.v1', authorized=False,
                scope='只读几何和声明工艺预检，未执行原生重铺、DRC、写回或制造放行')


def example() -> dict:
    """Small synthetic read-back with a reference break, for desktop use."""
    return dict(
        outline=[-10, 0, 200, 100], layers=[1, 2],
        domains={'GND': 'logic', 'CLK': 'logic'},
        rules=dict(min_neck=4, clearance=3, pad_gap=4, min_ring=2, hole_edge=4, hole_copper=3),
        pads=[dict(id='J1.1', net='GND', layer=2, rect=[20, 20, 32, 32]),
              dict(id='J2.1', net='GND', layer=2, rect=[160, 20, 172, 32])],
        fills=[dict(id='G1', net='GND', layer=2,
                    polygon=[[10, 10], [190, 10], [190, 90], [10, 90]],
                    holes=[[[96, 35], [104, 35], [104, 85], [96, 85]]])],
        traces=[dict(id='L1', net='CLK', layer=1, points=[[25, 60], [175, 60]], width=4)],
        references={'CLK': dict(net='GND', layer=2)},
        connections={'J1.1': dict(mode='direct'), 'J2.1': dict(mode='direct')},
        holes=[dict(id='H1', kind='npth', center=[0, 25], drill=8, finished=8,
                    tolerance=0.2, min_finished=7.5)],
        mounts=[dict(id='M1', center=[0, 25], min_finished=7.5)])
