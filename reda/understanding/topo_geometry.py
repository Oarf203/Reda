"""拓扑内部几何。按页扫描，整数判定相交，输出坐标只作展示，不反哺判定。"""
from collections import defaultdict
from fractions import Fraction
from math import gcd, isfinite


SCALE = 10**9
MAX_WORK = 300_000
MAX_CONTACTS = 32_768
MAX_EVENTS = 4096


def point(pair):
    """接受十进制坐标，最多九位小数。拒绝超精度输入，禁止舍入吸附。"""
    if type(pair) is not list or len(pair) != 2:
        raise ValueError('需要坐标 [x,y]')
    out = []
    for value in pair:
        if (type(value) not in (int, float) or not -10**9 <= value <= 10**9
                or not isfinite(value)):
            raise ValueError('坐标无效或越界')
        if type(value) is int:
            out.append(value * SCALE)
        else:
            scaled = Fraction(str(value)) * SCALE
            if scaled.denominator != 1:
                raise ValueError('坐标精度超过九位小数')
            out.append(scaled.numerator)
    return tuple(out)


def display(p):
    return [x // SCALE if x % SCALE == 0 else x / SCALE for x in p]


class Partition:
    """并查集按大小合并，导出按原始线段下标排序，与内部代表元无关。"""
    def __init__(self, ids):
        self.parent = {i: i for i in ids}
        self.size = dict.fromkeys(self.parent, 1)

    def root(self, i):
        while self.parent[i] != i:
            self.parent[i] = self.parent[self.parent[i]]
            i = self.parent[i]
        return i

    def join(self, ids):
        it = iter(ids)
        first = next(it, None)
        if first is None:
            return
        a = self.root(first)
        for i in it:
            b = self.root(i)
            if a != b:
                if self.size[a] < self.size[b]:
                    a, b = b, a
                self.parent[b] = a
                self.size[a] += self.size[b]

    def groups(self):
        groups = defaultdict(list)
        for i in sorted(self.parent):
            groups[self.root(i)].append(i)
        return list(groups.values())


def _side(a, b, p):
    return (b[0]-a[0]) * (p[1]-a[1]) - (b[1]-a[1]) * (p[0]-a[0])


def _intersection(a, b, c, d, page, dots):
    """端点关系留给点扫描。内交点用分子/分母精确匹配显式连接点。"""
    u, v = _side(a, b, c), _side(a, b, d)
    if u == v == 0:
        if max(min(a, b), min(c, d)) < min(max(a, b), max(c, d)):
            return 'overlap', None
    elif u * v < 0 and _side(c, d, a) * _side(c, d, b) < 0:
        den = u - v
        num = (u*d[0] - v*c[0], u*d[1] - v*c[1])
        if all(n % den == 0 for n in num) and (page, tuple(n//den for n in num)) in dots:
            return None  # 点扫描会在此处连接所有命中的导线
        return 'crossing', [n / (den * SCALE) for n in num]


def scan(wires, anchors, dots):
    """线段起点先于同横坐标的查询点入队。候选检查、命中、交点分别限额。"""
    events = defaultdict(list)
    for i, (page, a, b) in wires.items():
        events[page].append((min(a[0], b[0]), 0, i))
    hits = {}
    for page, p in anchors:
        hits[page, p] = []
        events[page].append((p[0], 1, p))
    pairs = []
    work = contacts = 0
    for page, rows in events.items():
        active = {}
        for x, query, key in sorted(rows):
            work += len(active)
            if work > MAX_WORK:
                raise ValueError('LIMIT 几何候选检查超限')
            if query:
                lo = hi = key[1]
            else:
                _, a, b = wires[key]
                lo, hi = sorted((a[1], b[1]))
            expired = []
            for i, (end, low, high) in active.items():
                if end < x:
                    expired.append(i)
                    continue
                if low > hi or high < lo:
                    continue
                _, c, d = wires[i]
                if query:
                    if _side(c, d, key) == 0:
                        contacts += 1
                        if contacts > MAX_CONTACTS:
                            raise ValueError('LIMIT 点线命中超限')
                        hits[page, key].append(i)
                else:
                    event = _intersection(a, b, c, d, page, dots)
                    if event:
                        if len(pairs) >= MAX_EVENTS:
                            raise ValueError('LIMIT 交叉或重叠过多')
                        pairs.append((event[0], page, event[1], [i, key]))
            for i in expired:
                del active[i]
            if not query:
                active[key] = (max(a[0], b[0]), lo, hi)
    return hits, pairs


def _rays(wires, p, ids):
    rays = defaultdict(list)
    for i in ids:
        for x, y in wires[i][1:]:
            dx, dy = x-p[0], y-p[1]
            scale = gcd(dx, dy)
            if scale:
                rays[dx//scale, dy//scale].append(i)
    return rays


def connect(wires, hits, dots, pairs, scalar):
    """只确认共端点、无歧义 T 接和显式连接点。跨越、重叠和多义分支只提候选。"""
    lower = Partition(scalar)
    candidates = []
    for kind, page, pos, ids in pairs:
        if all(i in scalar for i in ids):
            candidates.append(dict(kind=kind, page=page, point=pos, segments=sorted(ids)))
    for (page, p), ids in hits.items():
        branches = [i for i in ids if i in scalar]
        if len(branches) < 2:
            continue
        if len(branches) != len(ids):
            # 多根支线同点接入总线，即使有圆点也缺少位号对应关系。
            candidates.append(dict(kind='bus_contact', page=page, point=display(p),
                                   segments=sorted(branches)))
            continue
        if (page, p) in dots:
            lower.join(ids)
            continue
        if all(p not in wires[i][1:] for i in ids):
            continue
        rays = _rays(wires, p, ids)
        if len(rays) >= 4:
            # 矢量图可能已在交叉处切成三段或四段。只延续无歧义的相反射线。
            for (x, y), side in rays.items():
                other = rays.get((-x, -y), [])
                if len(side) == len(other) == 1:
                    lower.join([side[0], other[0]])
            kind = 'crossing'
        elif any(len(side) > 1 for side in rays.values()):
            if len(ids) == 2:
                # 同一对重叠线已由线段相交扫描记录，不能在两个端点再计一次。
                continue
            kind = 'overlap'
        else:
            lower.join(ids)
            continue
        candidates.append(dict(kind=kind, page=page, point=display(p), segments=sorted(ids)))
    return lower, candidates
