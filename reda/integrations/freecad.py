"""P10. Passive, snapshot-bound mm exchange. No project-supplied code is executed."""
import hashlib
import math
from pathlib import Path
import re
import tempfile

from reda.pcb import assembly

MM=.0254


def payload(board,r,snapshot):
    from shapely import Point
    from reda.hardware_ir.document import require
    require(board.outline is not None and not board.outline.interiors,'机械导出需要完整外框')
    def mm(v):return round(v*MM,8)
    def xy(p):return [mm(n) for n in p]
    dims=board.bounds()
    require(all(ref in dims for ref in board.parts),'机械导出缺少器件边界')
    parts=[]
    for ref,origin in sorted(board.parts.items()):
        left,bottom,right,top=dims[ref].bounds
        parts.append(dict(ref=ref,origin=xy(origin),box=list(map(mm,(left,bottom,right,top))),
                          height=r['heights_mm'].get(ref),fixed=ref in board.locked or ref in r['fixed']))
    for x,y,d in r['mounts_mm']:
        hole=Point(x/MM,y/MM).buffer(d/(2*MM))
        require(board.outline.contains(hole) and not any(c.shape.intersects(hole) for c in board.copper),
                '安装孔越界或碰到已解析的铜箔')
    return dict(schema='reda.mechanical.v1',snapshot=snapshot,unit='mm',
                outline=[xy(p) for p in board.outline.exterior.coords],
                thickness=r['thickness_mm'],margin=r['case_margin_mm'],mounts=r['mounts_mm'],parts=parts,
                status='UNVERIFIED',note='占位体采用焊盘外包框，缺失高度用 1 mm 显示；机械尺寸需实测')


def accept(board,r,snapshot):
    from reda.hardware_ir.document import number,require
    from reda.pcb.geometry import point,rectangle
    # Reserve the enclosing square on every layer, including candidate routes.
    for x,y,d in r['mounts_mm']:
        board.keepouts.append(rectangle([(x-d/2)/MM,(y-d/2)/MM,(x+d/2)/MM,(y+d/2)/MM]))
    change=r['mechanical']
    if change is None:return {}
    require(isinstance(change,dict) and set(change)=={'schema','unit','snapshot','moves','keepouts'}
            and change['schema']=='reda.mechanical.changes.v1' and change['unit']=='mm'
            and change['snapshot']==snapshot,'机械约束格式或快照不符')
    moves,keepouts=change['moves'],change['keepouts']
    require(isinstance(moves,dict) and set(moves)<=board.parts.keys() and len(moves)<=64
            and isinstance(keepouts,list) and len(keepouts)<=100,'机械位号或禁布区无效')
    require(all(isinstance(zone,list) for zone in keepouts),"机械禁布区需要矩形列表")
    board.keepouts.extend(rectangle([number(v)/MM for v in zone]) for zone in keepouts)
    return {k:tuple(round(n/MM,5) for n in point(p)) for k,p in moves.items()}


def assembly_payload(model, bindings, snapshot, **limits):
    """Add reviewed pose/model data without replacing PCB coordinates or locks."""
    if (model['schema'] != 'reda.mechanical.v1' or model['snapshot'] != snapshot
            or model['unit'] != 'mm' or not isinstance(bindings, dict)
            or set(bindings) - {row['ref'] for row in model['parts']}
            or set(limits) - {'height_limits', 'obstacles', 'board_drawing', 'pair_budget', 'solid_budget'}):
        raise ValueError('机械快照、位号或约束不符')
    parts = []
    for row in model['parts']:
        extra = bindings.get(row['ref'], {})
        if set(extra) - {'side', 'mirror', 'rotation_deg', 'mpn', 'footprint', 'step_version',
                         'model', 'envelope', 'tolerance', 'connector', 'port', 'pins'}:
            raise ValueError('模型不能覆盖 PCB 位置、边界或锁定状态')
        parts.append({**row, **extra})
    result = {**model, **limits, 'parts': parts, 'expected_snapshot': snapshot,
              'status': 'UNVERIFIED', 'authorized': False}
    if assembly.evaluate(result)['status'] == 'INVALID':
        raise ValueError('机械扩展数据无效')
    return result


class _FreeCAD:
    """The directory is selected by the local operator, never by exchange JSON."""
    def __init__(self, directory, app, part):
        root = Path(directory)
        if root.anchor.startswith(('\\\\', '//')):
            raise ValueError('仅支持本地模型目录')
        self.directory = root.resolve(strict=True)
        if not self.directory.is_dir():
            raise ValueError('需要本地 STEP 模型目录')
        self.app, self.part = app, part
        self.shapes = {}
        self.bytes_left = 64 * 1024**2
        self.attempts = 0

    def _read(self, digest):
        # The only filename component is an already validated lowercase SHA-256.
        path = self.directory / (digest + '.step')
        if path.is_symlink() or not path.is_file() or path.resolve() != path:
            return None, 'STEP_NOT_FOUND'
        limit = min(self.bytes_left, 16 * 1024**2)
        if not limit or path.stat().st_size > limit:
            return None, 'STEP_SIZE_LIMIT'
        with path.open('rb') as stream:
            data = stream.read(limit+1)
        self.bytes_left = max(0, self.bytes_left-len(data))
        if len(data) > limit:
            return None, 'STEP_SIZE_LIMIT'
        if hashlib.sha256(data).hexdigest() != digest:
            return None, 'STEP_HASH_MISMATCH'
        # Restrict the exchange to self-contained Part 21 files in millimetres.
        text = data.translate(None, b' \r\n\t').upper()
        if (not text.startswith(b'ISO-10303-21;HEADER;')
                or not text.endswith(b'END-ISO-10303-21;') or b'DATA;' not in text
                or any(tag in text for tag in (b'EXTERNAL_SOURCE', b'EXTERNALLY_DEFINED',
                                                b'REFERENCE;', b'DOCUMENT_FILE('))):
            return None, 'STEP_UNSUPPORTED'
        units = re.findall(rb'SI_UNIT\(([^()]{1,48}),\.METRE\.\)', text)
        # A conversion-based angle (degree) is common. Reject conversion-based
        # lengths even when the conversion factor itself mentions millimetres.
        converted = re.findall(rb"CONVERSION_BASED_UNIT\('([^']{0,64})'", text)
        if (not units or set(units) != {b'.MILLI.'}
                or len(converted) != text.count(b'CONVERSION_BASED_UNIT(')
                or any(name not in (b'DEGREE', b'DEGREES') for name in converted)):
            return None, 'STEP_UNIT_UNVERIFIED'
        # Import exactly the bytes that were hashed, without sibling attachments.
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / 'part.step'
            copy.write_bytes(data)
            shape = self.part.read(str(copy))
        if (shape.isNull() or not shape.Solids or not shape.isValid()
                or not math.isfinite(shape.Volume) or shape.Volume <= 0):
            return None, 'STEP_INVALID_SOLID'
        return shape, None

    def load(self, row, thickness):
        self.attempts += 1
        try:
            model = row['model']
            shape, failure = self._read(model['sha256'])
            if failure:
                return None, failure
            app = self.app
            bottom = row['side'] == 'bottom'
            rotation = app.Rotation(app.Vector(0, 0, 1), row['rotation_deg'])
            if bottom:
                rotation = rotation.multiply(app.Rotation(app.Vector(0, 1, 0), 180))
            target = app.Vector(*row['origin'], 0 if bottom else thickness)
            shift = target - rotation.multVec(app.Vector(*model['origin']))
            shape.Placement = app.Placement(shift, rotation).multiply(shape.Placement)
            b = shape.BoundBox
            box = assembly._box([b.XMin, b.YMin, b.ZMin, b.XMax, b.YMax, b.ZMax])
        except Exception:
            # OCCT import/placement failures cannot count as model coverage.
            return None, 'STEP_READ_FAILED'
        self.shapes[row['ref']] = shape
        return box, None

    def compare(self, a, b):
        first, second = self.shapes[a], self.shapes[b]
        try:
            common = first.common(second)
            if not common.isValid():
                return None
            volume = common.Volume
            distance = first.distToShape(second)[0] if not volume else 0
            if all(math.isfinite(v) and v >= 0 for v in (volume, distance)):
                return volume, distance
        except Exception:
            return None
        return None


def inspect_steps(params, directory):
    """FreeCAD-only local API. Return a JSON report and separately the placed shapes."""
    preliminary = assembly.evaluate(params)
    if preliminary['status'] == 'INVALID' or any(
            i['code'] == 'STALE_SNAPSHOT' for i in preliminary['issues']):
        return preliminary, {}
    try:
        import FreeCAD
        import Part
    except ImportError:
        preliminary['issues'].append(dict(code='FREECAD_UNAVAILABLE', ref='PCB', severity='unknown'))
        return preliminary, {}
    kernel = _FreeCAD(directory, FreeCAD, Part)
    report = assembly._run(params, kernel)
    if report['status'] == 'INVALID':
        return report, {}
    report['cost'].update(step_reads=kernel.attempts, step_bytes=64*1024**2-kernel.bytes_left)
    return report, kernel.shapes
