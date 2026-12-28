"""Fail-closed reader for this project's LCEDA Pro 4.1.128 Gerber/Excellon subset.

Shapes use mm in the top-side coordinate system. Only positive 4.5 files,
circular strokes, the apertures below and single-contour regions are supported.
"""
import math
import re
from collections import defaultdict

from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def capsule(a, b, diameter):
    shape = Point(a) if a == b else LineString([a, b])
    return shape.buffer(diameter / 2, quad_segs=24)


def flash(at, kind, dims):
    x, y = at
    if kind == 'C':
        return capsule(at, at, dims[0])
    if kind == 'RoundRect':
        d, x1, y1, x2, y2 = dims
        u = max(abs(x1), abs(x2))
        v = max(abs(y1), abs(y2))
        return box(x-u, y-v, x+u, y+v).buffer(d/2, quad_segs=24)
    w, h = dims
    if kind == 'R':
        return box(x-w/2, y-h/2, x+w/2, y+h/2)
    require(kind == 'O', f'Unsupported aperture {kind}')
    dx, dy = max(w-h, 0)/2, max(h-w, 0)/2
    return capsule((x-dx, y-dy), (x+dx, y+dy), min(w, h))


def arc(a, b, i, j, sign):
    x, y = a[0]+i, a[1]+j
    r = math.hypot(i, j)
    require(r > 0 and abs(r - math.dist(b, (x, y))) < .001, 'Invalid circular arc')
    start = math.atan2(-j, -i)
    end = math.atan2(b[1]-y, b[0]-x)
    span = sign * (((end-start) * sign) % math.tau or math.tau)
    # Maximum angle of 3 degrees and chord sag of about 0.5 um.
    count = max(2, math.ceil(abs(span) * max(60/math.pi, math.sqrt(r/.004))))
    for n in range(1, count):
        t = start + span*n/count
        yield x+r*math.cos(t), y+r*math.sin(t)
    yield b


def parse_plot(text, *, flashes=None):
    require('%FSLAX45Y45*%' in text and '%MOMM*%' in text and
            text.rstrip().endswith('M02*'), 'Expected complete absolute 4.5 mm plot')
    apertures = {}
    groups = defaultdict(list)
    region = pos = tool = group = None
    for s in text.splitlines():
        if s.startswith('G04 '):
            if s.endswith(' Start*'):
                group = s[4:-7]
            continue
        if s in ('', '%FSLAX45Y45*%', '%MOMM*%', 'M02*', 'G75*'):
            continue
        if s.startswith('%AMRoundRect*') and s.endswith('*%'):
            continue
        if m := re.fullmatch(r'%ADD(\d+)(C|R|O|RoundRect),([0-9.X-]+)\*%', s):
            apertures[m[1]] = (m[2], list(map(float, m[3].split('X'))))
            continue
        if m := re.fullmatch(r'G54D(\d+)\*', s):
            tool = apertures[m[1]]
            continue
        if s == 'G36*':
            require(region is None, 'Nested region')
            region = []
            continue
        if s == 'G37*':
            require(region and len(region) >= 4 and math.dist(region[0], region[-1]) < .001,
                    'Unclosed region')
            # LCEDA uses a retraced segment to join cut-outs to the outer contour.
            geom = Polygon(region).buffer(0)
            require(geom.is_valid and not geom.is_empty, 'Empty region')
            groups[group].append(geom)
            region = None
            continue
        m = re.fullmatch(r'G0([123])X(-?\d+)Y(-?\d+)(?:I(-?\d+)J(-?\d+))?D0([123])\*', s)
        require(m and group, 'Unsupported plot instruction ' + s[:80])
        target = int(m[2])/100000, int(m[3])/100000
        action = m[6]
        if action == '3':
            require(region is None, 'Unexpected flash')
            groups[group].append(flash(target, *tool))
            if flashes is not None and group in ('Pad', 'Via'):
                flashes[group].append((target, *tool))
        elif action == '2':
            if region is not None:
                require(not region, 'Multiple contours')
                region.append(target)
        else:
            path = [pos]
            if m[1] == '1':
                path.append(target)
            else:
                path.extend(arc(pos, target, int(m[4])/100000, int(m[5])/100000,
                                1 if m[1] == '3' else -1))
            if region is not None:
                region.extend(path[1:])
            else:
                require(tool[0] == 'C', 'Noncircular draw')
                groups[group].append(LineString(path).buffer(tool[1][0]/2, quad_segs=24))
        pos = target
    require(region is None, 'Unfinished region')
    return dict(groups)


def union(plot):
    return unary_union([obj for items in plot.values() for obj in items])


def drills(text):
    require('METRIC,LZ,0000.00000' in text and text.rstrip().endswith('M30'),
            'Unrecognized drill format')
    tools = {}
    tool = None
    result = []
    for s in text.splitlines():
        if not s or s.startswith(';') or s in ('M48', 'METRIC,LZ,0000.00000', '%', 'G05', 'G90', 'M30'):
            continue
        if m := re.fullmatch(r'T(\d+)C(\d+\.\d+)', s):
            tools[m[1]] = float(m[2])
        elif m := re.fullmatch(r'T(\d+)', s):
            tool = tools[m[1]]
        else:
            m = re.fullmatch(r'X([-.\d]+)Y([-.\d]+)(?:G85X([-.\d]+)Y([-.\d]+))?', s)
            require(m and tool, 'Unsupported drill instruction ' + s)
            a = float(m[1]), float(m[2])
            b = (float(m[3]), float(m[4])) if m[3] else a
            result.append((a, b, tool))
    return result
