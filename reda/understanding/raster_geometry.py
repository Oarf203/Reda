"""栅格几何。只将有连续墨迹的横竖线压成中心线，不跨白缝连接。"""
from collections import defaultdict
from itertools import combinations
import re
from typing import NamedTuple

from PIL import Image

from .raster_input import _Invalid


MAX_LINES = 1600
MAX_EVENTS = 2048
INK = re.compile(rb'\xff+')


def _runs(mask):
    data = mask.tobytes()
    width, height = mask.size
    count = 0
    for y in range(height):
        row = data[y*width:(y+1)*width]
        for match in INK.finditer(row):
            count += 1
            if count > 200_000:
                raise _Invalid('图像笔画过密，请缩小复查区域')
            yield y, match.start(), match.end()-1


def blobs(mask):
    """按相邻行重叠的像素段构造八连通外接框，不为每个前景像素分配对象。"""
    previous, current = [], []
    last = -1
    parents, boxes = [], []

    def root(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    for y, a, b in _runs(mask):
        if y != last:
            previous = current if y == last+1 else []
            last, current, cursor = y, [], 0
        while cursor < len(previous) and previous[cursor][1] < a-1:
            cursor += 1
        k, owner = cursor, None
        while k < len(previous) and previous[k][0] <= b+1:
            idx = root(previous[k][2])
            if owner is None:
                owner = idx
            elif idx != owner:
                parents[idx] = owner
                xa, ya, xb, yb, area = boxes[idx]
                dst = boxes[owner]
                dst[:] = [min(xa, dst[0]), min(ya, dst[1]), max(xb, dst[2]), max(yb, dst[3]), area+dst[4]]
            k += 1
        if owner is None:
            owner = len(parents)
            if owner >= 20000:
                raise _Invalid('连通区域过多，请缩小复查区域')
            parents.append(owner)
            boxes.append([a, y, b+1, y+1, 0])
        dst = boxes[owner]
        dst[0], dst[2], dst[3] = min(dst[0], a), max(dst[2], b+1), y+1
        dst[4] += b-a+1
        current.append((a, b, owner))
    return [box for i, box in enumerate(boxes) if parents[i] == i]


class _Line(NamedTuple):
    vertical: bool
    at: int
    start: int
    end: int
    thickness: int

    def point(self, pos):
        return [self.at, pos] if self.vertical else [pos, self.at]

    def covers(self, pos):
        return self.at-(self.thickness-1)//2 <= pos <= self.at+self.thickness//2


def _lines(mask, vertical, scale, offset):
    if vertical:
        mask = mask.transpose(Image.Transpose.TRANSPOSE)
    # 复查时也保留较短引脚。相邻行须两端都近似重合，不能吞并交叉点。
    minimum = 10 if scale == 1 else 16
    last = -2
    previous, active = {}, {}
    groups = []
    for y, start, end in _runs(mask):
        if end-start+1 < minimum:
            continue
        if last != y:
            previous = active if last == y-1 else {}
            last, active = y, {}
        match = next((previous[x] for x in range(start-2*scale, start+2*scale+1)
                      if x in previous and abs(previous[x][3]-end) <= 2*scale), None)
        if match:
            match[1] = y
        else:
            if len(groups) >= 8000:
                raise _Invalid('直线笔画过多，请缩小复查区域')
            match = [y, y, start, end]
            groups.append(match)
        active[match[2]] = match
    result = []
    pixels = mask.load()
    for low, high, a, b in groups:
        width = (high-low)//scale+1
        if width > 12 or b-a+1 < 3*(high-low+1):
            continue
        # 圆点和字形旁瓣的短弦两侧仍有大面积墨迹，不能重复计作细线。
        if b-a < 40*scale and any(
                0 <= y < mask.height and
                sum(bool(pixels[a+(b-a)*k//6, y]) for k in range(1, 6)) >= 4
                for y in (low-1, high+1)):
            continue
        result.append(_Line(vertical, (low+high)//(2*scale)+offset[not vertical],
                            a//scale+offset[vertical], b//scale+offset[vertical], width))
    if len(result) > MAX_LINES:
        raise _Invalid('线段数量超限，请缩小复查区域')
    return result


def _lead(line, edge):
    """仅收取与边界相接且向外延伸的端点，排除拐角。"""
    if not edge.start+2 < line.at < edge.end-2:
        return None
    for end, far in ((line.start, line.end), (line.end, line.start)):
        if edge.covers(end) and abs(far-edge.at) >= 5:
            return line.point(edge.at)
    return None


def _bodies(horiz, vert, out):
    # 四条闭合边界单独隔离。两片等长平行板须各有一个反向的居中引出端。
    borders, bodies = set(), []
    checks = 0
    for upper, lower in combinations(horiz, 2):
        if (lower.at-upper.at < 8 or abs(upper.start-lower.start) > 2
                or abs(upper.end-lower.end) > 2):
            continue
        checks += len(vert)+1
        if checks > 500_000:
            raise _Invalid('矩形匹配预算用尽，请缩小复查区域')
        sides = [v for v in vert if abs(v.start-upper.at) <= max(2, upper.thickness//2)
                 and abs(v.end-lower.at) <= max(2, lower.thickness//2)
                 and min(abs(v.at-upper.start), abs(v.at-upper.end)) <= max(2, v.thickness//2)]
        if len(sides) == 2:
            left, right = sorted(sides, key=lambda v: v.at)
            if right.at-left.at < 8:
                continue
            edges = (upper, lower, left, right)
            borders.update(edges)
            bodies.append(('rectangle', edges, [left.at, upper.at, right.at+1, lower.at+1]))
            if len(bodies) > 256:
                raise _Invalid('闭合图形过多，请缩小复查区域')

    leads = defaultdict(list)
    for parallel, other in ((vert, horiz), (horiz, vert)):
        for edge in parallel:
            for line in other:
                if line in borders:
                    continue
                point = _lead(line, edge)
                if point:
                    leads[edge].append((line, point))
                    if len(leads[edge]) > 128:
                        raise _Invalid('单边引脚候选过多')
    for parallel in (vert, horiz):
        plates = [e for e in parallel if e not in borders and len(leads[e]) == 1]
        for a, b in combinations(plates, 2):
            if (a in borders or b in borders or not 3 <= b.at-a.at <= min(32, a.end-a.start)
                    or abs(a.start-b.start) > 2 or abs(a.end-b.end) > 2):
                continue
            first, second = leads[a][0][0], leads[b][0][0]
            if (first.start >= a.at-3 or second.end <= b.at+3 or abs(first.at-second.at) > 2
                    or abs(first.at-(a.start+a.end)/2) > 2):
                continue
            borders.update((a, b))
            x, y = a.point(a.start)
            right, bottom = b.point(b.end)
            bodies.append(('parallel_plates', (a, b), [x, y, right+1, bottom+1]))
    if len(bodies) > 256:
        raise _Invalid('符号数量超限')
    terminals = {}
    for i, (kind, edges, box) in enumerate(bodies):
        x, y, right, bottom = box
        symbol_id = f's{i+1}'
        pins = []
        for edge in edges:
            for line, point in leads[edge]:
                if line in borders:
                    continue
                pos = point[line.vertical]
                side = abs(line.end-pos) < abs(line.start-pos)
                # 框内的文字笔画不能成为外部引脚。
                if (line.start+line.end)/2 < pos and pos != box[line.vertical]:
                    continue
                if (line.start+line.end)/2 > pos and pos != box[2+line.vertical]-1:
                    continue
                if (line, side) in terminals:
                    raise _Invalid('同一端点匹配多个符号，请局部复核')
                terminals[line, side] = pos
                pins.append(dict(ref='', pin='', point=point, page='1', symbol_id=symbol_id))
        out['symbols'].append(dict(id=symbol_id, kind=kind, bbox=box, page='1', pin_count=len(pins)))
        if pins:
            out['parts'].append(dict(ref='', value='', x=(x+right-1)//2, y=(y+bottom-1)//2,
                                     page='1', symbol_id=symbol_id))
            out['pins'].extend(pins)
        else:
            if '闭合轮廓无可辨引脚，未作为器件或导线' not in out['issues']:
                out['issues'].append('闭合轮廓无可辨引脚，未作为器件或导线')
    return borders, terminals


def _dot(mask, out, x, y, horizontal, vertical):
    # 对角四个象限全有额外墨迹才认作点。两像素粗线的偶数宽度有半像素偏移。
    scale = out['scale']
    dx, dy = out['region'][:2]
    pixels = mask.load()
    quadrant = []
    for i, j in ((-1, -1), (-1, 1), (1, -1), (1, 1)):
        u = (x-dx+i*((vertical.thickness-(i < 0))//2+1))*scale
        v = (y-dy+j*((horizontal.thickness-(j < 0))//2+1))*scale
        if not 0 <= u < mask.width or not 0 <= v < mask.height:
            return 'unknown'
        quadrant.append(bool(pixels[u, v]))
    if all(quadrant):
        return 'dot'
    return 'unknown' if any(quadrant) else 'crossing'


def _review_box(out, x, y):
    a, b, c, d = out['region']
    return [max(x-16, a), max(y-16, b), min(x+17, c), min(y+17, d)]


def _trim(line, perpendicular, terminals):
    """粗 T 接和弯角只在两笔重叠范围内收短到中心，禁止延长到分离的线。"""
    a = terminals.get((line, False), line.start)
    b = terminals.get((line, True), line.end)
    for other in perpendicular:
        if not (other.start <= line.at <= other.end and a <= other.at <= b):
            continue
        if other.covers(a) and (line, False) not in terminals:
            a = other.at
        if other.covers(b) and (line, True) not in terminals:
            b = other.at
    if a >= b:
        raise _Invalid('端点退化，请局部复核')
    return line._replace(start=a, end=b)


def trace(mask, out):
    offset = out['region'][:2]
    horiz, vert = (_lines(mask, vertical, out['scale'], offset) for vertical in (False, True))
    if len(horiz)+len(vert) > MAX_LINES or len(horiz)*len(vert) > 300_000:
        raise _Invalid('线段组合超限，请缩小复查区域')
    # 裁剪边恰好沿着一条导线时，无法判定垂直笔画是否穿过它。
    # 省略沿裁剪边的线，避免给下游制造共端点或 T 接。
    x0, y0, x1, y1 = out['region']
    clipped = {h for h in horiz if (h.covers(y0) and y0 > 0) or
               (h.covers(y1-1) and y1 < out['height'])}
    clipped.update(v for v in vert if (v.covers(x0) and x0 > 0) or
                   (v.covers(x1-1) and x1 < out['width']))
    if clipped:
        out['issues'].append('裁剪边与线条重合，已排除边沿线条，请扩大区域复查')
        horiz = [h for h in horiz if h not in clipped]
        vert = [v for v in vert if v not in clipped]
    borders, terminals = _bodies(horiz, vert, out)
    horiz = [h for h in horiz if h not in borders]
    vert = [v for v in vert if v not in borders]
    axes = defaultdict(list)
    wires = [[], []]
    for line in horiz+vert:
        wire = _trim(line, horiz if line.vertical else vert, terminals)
        axes[wire.vertical, wire.at].append(wire)
        wires[wire.vertical].append(wire)
        out['segments'].append(dict(a=wire.point(wire.start), b=wire.point(wire.end), page='1'))
    for row in axes.values():
        row.sort(key=lambda line: line.start)
        for before, after in zip(row, row[1:]):
            if 2 <= after.start-before.end <= 7:
                out['gaps'].append(dict(a=before.point(before.end), b=after.point(after.start),
                                        page='1', region=_review_box(out, *before.point(before.end))))
    for h in wires[0]:
        for v in wires[1]:
            x, y = v.at, h.at
            if not (h.start <= x <= h.end and v.start <= y <= v.end):
                continue
            if len(out['crossings']) >= MAX_EVENTS:
                raise _Invalid('交叉点过多，请缩小复查区域')
            h_end, v_end = x in (h.start, h.end), y in (v.start, v.end)
            if h_end and v_end:
                continue
            kind = 'tee' if h_end or v_end else _dot(mask, out, x, y, h, v)
            out['crossings'].append(dict(point=[x, y], page='1', kind=kind,
                                         region=_review_box(out, x, y)))
            if kind in ('dot', 'tee'):
                out['junctions'].append(dict(point=[x, y], page='1', kind=kind))
    if out['gaps']:
        out['issues'].append('发现共线断点，未自动跨越空隙')
    if any(row['kind'] in ('crossing', 'unknown') for row in out['crossings']):
        out['issues'].append('无点或不明确的内部交叉未连接，请按 region 局部复核')


def _dominant(rgb):
    sample = rgb.resize((48, 48), Image.Resampling.NEAREST)
    return max(sample.quantize(colors=8).convert('RGB').getcolors())[1]


def _difference(rgb, color, threshold):
    from PIL import ImageChops
    channels = [channel.point([255 if abs(value-base) >= threshold else 0 for value in range(256)])
                for channel, base in zip(rgb.split(), color)]
    return ImageChops.lighter(ImageChops.lighter(channels[0], channels[1]), channels[2])


def locate(rgb, out):
    """按边缘背景、板面主色及局部明暗差定位。所有尺寸均为像素，未做透视标定。"""
    from PIL import ImageFilter, ImageStat
    out['issues'].append('PCB 照片仅供定位，无法确认网络、板层、封装及实际尺寸')
    if min(rgb.size) < 8:
        return
    w, h = rgb.size
    dx, dy = out['region'][:2]

    def record(kind, x, y, right, bottom):
        if len(out['locations']) >= 512:
            raise _Invalid('PCB 定位候选过多，请缩小选区')
        out['locations'].append(dict(kind=kind, page='1', bbox=[dx+x, dy+y, dx+right, dy+bottom],
                                     point=[dx+(x+right-1)//2, dy+(y+bottom-1)//2]))

    corners = [rgb.getpixel(p) for p in ((0, 0), (w-1, 0), (w-1, h-1), (0, h-1))]
    background = tuple(sorted(channel)[1] for channel in zip(*corners))
    # 小尺度模糊抑制 JPEG 噪点。没有清晰板框时仍可在整幅或选区中搜索。
    smooth = rgb.filter(ImageFilter.BoxBlur(1))
    board = (0, 0, w, h)
    for x, y, r, b, count in sorted(blobs(_difference(smooth, background, 48)),
                                    key=lambda row: -row[4]):
        if count < 0.18*w*h:
            break
        if 0 < x < r < w and 0 < y < b < h and count >= 0.55*(r-x)*(b-y):
            board = (x, y, r, b)
            record('board', *board)
            break
    left, top = board[:2]
    surface = smooth.crop(board)
    base = _dominant(surface)
    gray = surface.convert('L')
    level = Image.new('RGB', (1, 1), base).convert('L').getpixel((0, 0))
    budget = 2*surface.width*surface.height
    for x, y, r, b, count in blobs(_difference(surface, base, 60)):
        width, height = r-x, b-y
        if (min(width, height) < 4 or count < width*height*0.35
                or not 0 < x < r < surface.width or not 0 < y < b < surface.height):
            continue
        budget -= width*height
        if budget < 0:
            raise _Invalid('定位候选重叠过多，请缩小选区')
        value = ImageStat.Stat(gray.crop((x, y, r, b))).mean[0]
        center = gray.getpixel(((x+r-1)//2, (y+b-1)//2))
        if 0.75 <= width/height <= 1.33 and center < value-38 and value > level:
            kind = 'hole'
        elif value > level+38:
            kind = 'pad'
        elif value < level-28:
            kind = 'component'
        else:
            kind = 'contrast'
        record(kind, x+left, y+top, r+left, b+top)
