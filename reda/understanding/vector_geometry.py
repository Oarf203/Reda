"""PDF 与 SVG 共用的页内坐标和图元。只收集绘图证据，不推断电气连接。"""
import math


MAX_ITEMS = 30000
MAX_POINTS = 100000
MAX_TEXT = 256
EPS = 1e-4


class LimitError(ValueError):
    """输入或计算量超过预算，整次提取转为未决。"""


def number(n):
    v = float(n)
    if not math.isfinite(v) or abs(v) > 1e7:
        raise ValueError("非有限数或坐标越界")
    return round(v, 9)


def point(x, y):
    return [number(x), number(y)]


def clean(s):
    if len(s) > MAX_TEXT:
        raise LimitError("文本过长")
    return " ".join(s.split())


def issue(page, message):
    if message not in page["issues"] and len(page["issues"]) < 64:
        page["issues"].append(message)


def new_page(index, width, height, rotation=0):
    return dict(page=str(index), width=number(width), height=number(height), rotation=rotation,
                texts=[], primitives=[], issues=[], points=0)


def add(page, kind, **fields):
    """图元编号仅在本页内有效。文字和图形分别从 0 编号。"""
    if len(page["texts"]) + len(page["primitives"]) >= MAX_ITEMS:
        raise LimitError("图元过多")
    page["points"] += len(fields.get("points", ())) + 1
    if page["points"] > MAX_POINTS:
        raise LimitError("路径过长")
    items = page["texts" if kind == "text" else "primitives"]
    items.append(dict(kind=kind, page=page["page"], id=len(items), **fields))


def bounds(points):
    xs, ys = zip(*points)
    return [min(xs), min(ys), max(xs), max(ys)]


def path_shape(page, points, style, *, closed=False, curve=False, commands=""):
    """闭合图形保留轮廓，不能把矩形、箭头或贝塞尔控制多边形拆成导线。"""
    if len(points) < 2:
        return
    closed = closed or (len(points) > 2 and math.dist(points[0], points[-1]) < EPS)
    if not closed and not curve:
        for a, b in zip(points, points[1:]):
            add(page, "line", a=a, b=b, **style)
        return
    box = x, y, u, v = bounds(points)
    w, h = u - x, v - y
    center = point((x + u) / 2, (y + v) / 2)
    # 四段三次曲线近似的圆。除外框外还检查端点及控制点，避免把圆角方框当作圆点。
    if (closed and commands.upper().rstrip("ZH") == "MCCCC" and len(points) == 13
            and w > 0 and abs(w - h) < .03 * w
            and all(abs(math.dist(center, p) / (w / 2) - (1.14 if i % 3 else 1)) < .04
                    for i, p in enumerate(points))):
        add(page, "circle", point=center, radius=number(w / 2), **style)
        return
    kind = "curve" if curve else "polygon"
    if not curve and len(points) in (4, 5) and len({tuple(p) for p in points}) == 4:
        if all(a in (x, u) and b in (y, v) for a, b in points):
            kind = "rect"
    add(page, kind, box=box, points=points, commands=commands, closed=closed, **style)


def project(p, line):
    """返回垂足（限于线段）和距离。退化线段只能提供一个位置。"""
    x, y = line["a"]
    dx, dy = line["b"][0] - x, line["b"][1] - y
    length2 = dx * dx + dy * dy
    t = ((p[0] - x) * dx + (p[1] - y) * dy) / length2 if length2 else 0
    t = min(1, max(0, t))
    foot = point(x + t * dx, y + t * dy)
    return foot, math.dist(p, foot)
