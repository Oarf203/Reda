"""Interactive assembly view (iBOM): footprints on the board plus a BOM grouped for placement.

Geometry comes from the same version-bound read as the PCB plan. It is a picture of the
current file, not proof that the assembled board matches.
"""
import re
from .coordinates import MM, pose
from reda.hardware_ir.document import require


def physical(board):
    """原生物理板的毫米视图。完整轮廓不做显示简化，锚点与铜形质心分列。"""
    remaining = 500000

    def xy(point):
        return [x * MM for x in point]

    def ring(line):
        nonlocal remaining
        remaining -= len(line.coords)
        require(remaining >= 0, '毫米轮廓输出超出预算')
        return [xy(p) for p in line.coords]

    outline = board.outline
    return dict(unit='mm', view='top', coordinate_profile=board.coordinate_profile,
                status='UNVERIFIED', authorized=False, limits=sorted(board.unknown),
                outline=ring(outline.exterior) if outline is not None else [],
                cutouts=[ring(r) for r in outline.interiors] if outline is not None else [],
                layers=list(board.layers),
                parts=[dict(ref=ref, native_angle_deg=loc['angle'], **pose(loc, board.coordinate_profile))
                       for ref, loc in board.placements.items()],
                pads=[dict(ref=p.ref, pin=p.pin, pad_id=p.pad_id, net=p.net, layers=list(p.layers),
                           anchor=xy(p.anchor) if p.anchor else None, centroid=xy(p.center),
                           polygon=ring(p.shape.exterior)) for p in board.pads()],
                vias=[dict(net=c.net, center=xy(c.center), diameter=c.width * MM)
                      for c in board.copper if c.kind == 'via'],
                traces=[dict(net=c.net, layer=c.layers[0], points=[xy(p) for p in c.path], width=c.width * MM)
                        for c in board.copper if c.kind == 'trace'])


def _ring(shape, tolerance=.3):
    shape = shape.simplify(tolerance)
    if shape.geom_type != 'Polygon':
        shape = shape.envelope
    return [[round(x, 2), round(y, 2)] for x, y in shape.exterior.coords]


def geometry(board, traces=True):
    """Drawable board geometry in mil. Pads keep their true outline, not just a bounding box."""
    outline = board.outline
    data = dict(unit='mil',
                outline=_ring(outline, 0) if outline is not None else [],
                cutouts=[[[round(x, 2), round(y, 2)] for x, y in r.coords] for r in outline.interiors]
                if outline is not None else [],
                layers=list(board.layers),
                pads=[dict(ref=p.ref, pin=p.pin, pad_id=p.pad_id, anchor=list(p.anchor),
                           net=p.net, layers=list(p.layers), poly=_ring(p.shape))
                      for p in board.pads()],
                vias=[dict(net=c.net, center=list(c.center), diameter=c.width)
                      for c in board.copper if c.kind == 'via'])
    data['traces'] = [dict(net=c.net, layer=c.layers[0], points=[list(p) for p in c.path], width=c.width)
                      for c in board.copper if c.kind == 'trace'] if traces else []
    return data


def _natural(ref):
    return [int(t) if t.isdigit() else t for t in re.split(r'(\d+)', ref)]


def parts(board, ir):
    bounds = board.bounds()
    rows = []
    for ref, c in ir['components'].items():
        loc = c.get('placement')
        if not loc:
            continue
        box = bounds.get(ref)
        rows.append(dict(ref=ref, x=loc['x'], y=loc['y'], angle=loc.get('angle', 0),
                         side='bottom' if loc.get('layerId') == 2 else 'top',
                         bounds=[round(v, 2) for v in box.bounds] if box is not None else
                         [loc['x']-10, loc['y']-10, loc['x']+10, loc['y']+10]))
    return sorted(rows, key=lambda r: _natural(r['ref']))


def groups(ir, placed):
    """Group by value, package and part number so one row is one reel or tray."""
    bom = ir.get('bom') or {}
    table = {}
    for ref in sorted(bom.keys() | ir['components'].keys(), key=_natural):
        part = dict(ir['components'].get(ref, {}))
        for k, v in (bom.get(ref) or {}).items():
            if v:
                part[k] = v
        value, mpn = part.get('value') or '', part.get('mpn') or ''
        package = part.get('package') or part.get('footprint_name') or ''
        key = '\x1f'.join((re.sub(r'\d+$', '', ref), value, package, mpn))
        row = table.setdefault(key, dict(key=key, value=value, package=package, mpn=mpn,
                                         supplier_part=part.get('supplier_part') or '', refs=[],
                                         top=0, bottom=0, unplaced=[]))
        row['refs'].append(ref)
        side = placed.get(ref)
        if side:
            row[side] += 1
        else:
            row['unplaced'].append(ref)
    rows = list(table.values())
    for row in rows:
        row['qty'] = len(row['refs'])
    return sorted(rows, key=lambda r: (_natural(r['refs'][0])[0], -r['qty'], _natural(r['refs'][0])))


def build(board, ir, source, snapshot):
    placed = parts(board, ir)
    sides = {p['ref']: p['side'] for p in placed}
    rows = groups(ir, sides)
    return dict(schema='reda.pcb.ibom.v1', source=source, pcb=ir['pcb'], snapshot=snapshot, unit='mil',
                physical=physical(board), fill_evidence=board.fill_evidence,
                geometry=geometry(board), parts=placed, groups=rows,
                summary=dict(parts=len(placed), lines=len(rows), top=sum(r['top'] for r in rows),
                             bottom=sum(r['bottom'] for r in rows),
                             unplaced=sorted({ref for r in rows for ref in r['unplaced']}, key=_natural)),
                limits=sorted(board.unknown), status='UNVERIFIED', authorized=False,
                note='装配图取自当前 PCB 文件快照，仅用于核对和贴装引导，不代表实物验收。')
