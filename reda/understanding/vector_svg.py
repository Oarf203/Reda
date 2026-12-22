"""只读 SVG 子集，使用根 viewBox 用户坐标。支持局部 use、仿射变换和基本内联样式。

可用 class 或 data-role 标记 wire/symbol/frame/junction/port/label/pin/ref/value。
data-ref、data-value、data-pin、data-name、data-net、data-scope 可放在图元或祖先 g。
不执行脚本，不请求资源，不解析 DTD。样式表、裁剪与字体排版未实现时保留问题。
"""
from decimal import Decimal
import math
import re
import xml.etree.ElementTree as ET

from . import vector_geometry as geo


MAX_BYTES = 4 * 1024**2
_NUM = r"[-+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
_TOKEN = re.compile(r"[A-Za-z]|" + _NUM)
_IDENTITY = (1, 0, 0, 1, 0, 0)
_ROLES = {
    "wire": "wire", "wires": "wire", "net": "wire", "bus": "bus",
    "junction": "junction", "connection": "junction",
    "component": "symbol", "symbol": "symbol", "body": "symbol",
    "pin": "pin", "pins": "pin", "pin-number": "pin", "pin-name": "pin_name", "pin-stub": "pin_stub",
    "label": "label", "net-label": "label", "netlabel": "label",
    "reference": "ref", "ref": "ref", "refdes": "ref", "value": "value",
    "port": "port", "power": "port", "global-label": "label",
    "border": "frame", "frame": "frame", "title": "frame", "drawing": "graphic",
    "decoration": "graphic", "graphic": "graphic", "nc": "nc", "no-connect": "nc",
}
_STYLE = ("fill", "stroke", "stroke-width", "stroke-dasharray", "visibility", "display",
          "opacity", "stroke-opacity", "fill-opacity", "font-size", "text-anchor",
          "mask", "clip-path", "filter")


def _scalar(s):
    """输入精度与拓扑协议一致。拒绝把超精度的小间隙舍入成连接点。"""
    if isinstance(s, str):
        if len(s) > 48 or not re.fullmatch(_NUM, s):
            raise ValueError("数值无效")
        if Decimal(s) != Decimal(str(geo.number(s))):
            raise ValueError("精度超限")
    return geo.number(s)


def _length(s):
    return _scalar(str(s).strip().removesuffix("px"))


def _tokens(s):
    pos = 0
    for i, m in enumerate(_TOKEN.finditer(s)):
        if i >= geo.MAX_POINTS or m.start() - pos > 256:
            raise geo.LimitError("命令过多")
        if s[pos:m.start()].strip(" \n\r\t,") or len(m[0]) > 48:
            raise ValueError("非法路径")
        pos = m.end()
        yield m[0]
    if s[pos:].strip(" \n\r\t,"):
        raise ValueError("非法路径")


def _numbers(s):
    return [_scalar(n) for n in _tokens(s)]


def _mul(m, n):
    a, b, c, d, e, f = m
    u, v, w, z, x, y = n
    return tuple(map(geo.number, (a*u+c*v, b*u+d*v, a*w+c*z, b*w+d*z, a*x+c*y+e, b*x+d*y+f)))


def _translate(x, y):
    return 1, 0, 0, 1, x, y


def _transform(s, matrix):
    if len(s) > 1024:
        raise geo.LimitError("变换过长")
    while s.strip():
        m = re.match(r"[\s,]*([a-zA-Z]+)\s*\(([^()]*)\)", s)
        if not m:
            raise ValueError("变换无效")
        name, args = m[1], _numbers(m[2])
        s = s[m.end():]
        if name == "matrix" and len(args) == 6:
            t = args
        elif name == "translate" and len(args) in (1, 2):
            t = _translate(*(args + [0])[:2])
        elif name == "scale" and len(args) in (1, 2):
            t = args[0], 0, 0, args[-1], 0, 0
        elif name == "rotate" and len(args) in (1, 3):
            a = math.radians(args[0])
            t = math.cos(a), math.sin(a), -math.sin(a), math.cos(a), 0, 0
            if len(args) == 3:
                x, y = args[1:]
                t = _mul(_translate(x, y), _mul(t, _translate(-x, -y)))
        elif name in ("skewX", "skewY") and len(args) == 1:
            k = math.tan(math.radians(args[0]))
            t = (1, 0, k, 1, 0, 0) if name == "skewX" else (1, k, 0, 1, 0, 0)
        else:
            raise ValueError("未知变换")
        matrix = _mul(matrix, t)
    if abs(matrix[0]*matrix[3] - matrix[1]*matrix[2]) < 1e-10:
        raise ValueError("退化变换")
    return matrix


def _path(page, s, xy, style):
    tokens = list(_tokens(s))
    i = 0
    x = y = 0
    cmd = ""
    commands, pts = [], []

    def emit(closed=False):
        geo.path_shape(page, pts, style, closed=closed,
                       curve=any(c in "CSQTA" for c in commands), commands="".join(commands))

    while i < len(tokens):
        if tokens[i].isalpha():
            cmd = tokens[i]
            i += 1
        op = cmd.upper()
        if op == "Z" and pts:
            emit(True)
            x, y = start
            pts, commands, cmd = [], [], ""
            continue
        n = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7}.get(op)
        if not n or i+n > len(tokens) or (op != "M" and not pts):
            raise ValueError("路径不完整")
        args = [_scalar(v) for v in tokens[i:i+n]]
        i += n
        dx, dy = (x, y) if cmd.islower() else (0, 0)
        if op == "M":
            if pts:
                emit()
            pts, commands = [], []
            cmd = "l" if cmd.islower() else "L"
        elif op == "H":
            args = [args[0], y-dy]
        elif op == "V":
            args = [x-dx, args[0]]
        elif op == "A":
            # 端点可用，弧线不能当导线或圆点。
            args = args[-2:]
            geo.issue(page, "弧线仅记录端点")
        commands.append(op)
        for a, b in zip(args[::2], args[1::2]):
            x, y = a+dx, b+dy
            pts.append(xy(x, y))
        if op == "M":
            start = x, y
    if pts:
        emit()


def _attributes(e, parent):
    attrs = parent.copy()
    attrs.update((k, e.get(k)) for k in _STYLE if k in e.attrib)
    for pair in e.get("style", "").split(";"):
        name, _, v = pair.partition(":")
        if name.strip() in _STYLE:
            attrs[name.strip()] = v.strip()
    for k in ("ref", "pin", "value", "name", "net", "scope"):
        if "data-"+k in e.attrib:
            attrs[k] = geo.clean(e.get("data-"+k))
    if "data-target-page" in e.attrib:
        attrs["target_page"] = geo.clean(e.get("data-target-page"))
    for key in ("data-role", "data-type", "class", "id"):
        names = e.get(key, "").lower().replace("_", "-").split()
        role = next((n for n in names if n in _ROLES), None)
        if role:
            attrs["role"] = _ROLES[role]
            if role == "global-label":
                attrs["scope"] = "global"
            break
    if "data-port" in e.attrib:
        attrs.update(role="port", net=geo.clean(e.get("data-port")))
    if "data-pin" in e.attrib:
        attrs["role"] = "pin"
    return attrs


class _Builder(ET.TreeBuilder):
    """在展开带命名空间的节点名称前限制命名空间和属性。"""
    count = 0

    def start_ns(self, prefix, uri):
        if len(uri) > 256:
            raise geo.LimitError("命名空间过长")

    def start(self, tag, attrs):
        self.count += 1 + len(attrs)
        if self.count > 180000 or len(attrs) > 80:
            raise geo.LimitError("节点或属性过多")
        return super().start(tag, attrs)


def parse(data: bytes) -> list[dict]:
    raw = data.decode("utf-8-sig")
    if "\x00" in raw or re.search(r"<!\s*(?:DOCTYPE|ENTITY)|<\?xml-stylesheet", raw, re.I):
        raise ValueError("不接受外部声明或实体")
    if raw.count("<") > 65000:
        raise geo.LimitError("元素过多")
    root = ET.fromstring(raw, parser=ET.XMLParser(target=_Builder()))
    if root.tag not in ("svg", "{http://www.w3.org/2000/svg}svg"):
        raise ValueError("根元素无效")
    ids = {}
    for i, e in enumerate(root.iter()):
        if i >= geo.MAX_ITEMS:
            raise geo.LimitError("元素或属性过多")
        if "id" in e.attrib:
            if e.get("id") in ids:
                raise ValueError("重复 id")
            ids[e.get("id")] = e
    box = _numbers(root.get("viewBox", ""))
    if box and (len(box) != 4 or min(box[2:]) <= 0):
        raise ValueError("viewBox 无效")
    if not box:
        try:
            box = [0, 0, _length(root.get("width", 0)), _length(root.get("height", 0))]
        except ValueError:
            box = [0, 0, 0, 0]
    page = geo.new_page(1, *box[2:])
    page["viewBox"] = box
    visits = work = 0

    def visit(e, matrix, parent, depth=0, used=False):
        nonlocal visits, work
        visits += 1
        work += sum(map(len, e.attrib.values())) + len(e.text or "")
        if depth > 48 or visits > geo.MAX_ITEMS or work > 8*1024**2:
            raise geo.LimitError("引用或嵌套超限")
        tag = e.tag.removeprefix("{http://www.w3.org/2000/svg}")
        if tag in ("title", "desc", "metadata", "defs") or (tag == "symbol" and not used):
            return
        if tag in ("style", "script", "image", "foreignObject", "mask", "clipPath"):
            geo.issue(page, "已忽略样式表、脚本、图像或裁剪内容")
            return
        attrs = _attributes(e, parent)
        if any(len(v) > 256 for v in attrs.values()):
            raise geo.LimitError("属性过长")
        if attrs.get("display") == "none" or geo.number(attrs.get("opacity", 1)) == 0:
            return
        if any(attrs.get(k, "none") != "none" for k in ("clip-path", "mask", "filter")):
            geo.issue(page, "带裁剪或滤镜的图元未参与判断")
            return
        matrix = _transform(e.get("transform", ""), matrix)
        a, b, c, d, tx, ty = matrix

        def xy(x, y):
            return geo.point(a*x+c*y+tx, b*x+d*y+ty)

        def val(k):
            return _length(e.get(k, 0))

        if tag == "use":
            href = e.get("href", e.get("{http://www.w3.org/1999/xlink}href", ""))
            if not href.startswith("#") or href[1:] not in ids:
                geo.issue(page, "未解析外部或缺失的引用")
                return
            visit(ids[href[1:]], _mul(matrix, _translate(val("x"), val("y"))), attrs, depth+1, True)
            return
        if tag in ("svg", "g", "a", "symbol"):
            if (tag == "svg" and depth) or (tag == "symbol" and "viewBox" in e.attrib):
                geo.issue(page, "跳过嵌套视口")
                return
            for child in e:
                visit(child, matrix, attrs, depth+1)
            return
        if attrs.get("visibility") in ("hidden", "collapse"):
            return
        hints = {k: attrs[k] for k in ("role", "ref", "pin", "name", "value", "net", "scope",
                                       "target_page") if k in attrs}
        stroke, fill = attrs.get("stroke", ""), attrs.get("fill", "black")
        if stroke.lower() in ("none", "transparent") or geo.number(attrs.get("stroke-opacity", 1)) == 0:
            stroke = ""
        if fill.lower() in ("none", "transparent") or geo.number(attrs.get("fill-opacity", 1)) == 0:
            fill = ""
        if tag == "text":
            if not (fill or stroke):
                return
            if len(e) > 128:
                raise geo.LimitError("文字分段过多")
            spans = list(e)
            if spans and any(t.tag.split("}")[-1] != "tspan" or len(t) for t in spans):
                geo.issue(page, "复杂文字排版未解析")
                return
            x = val("x") + val("dx")
            y = val("y") + val("dy")
            if spans and any(t.attrib for t in spans):
                geo.issue(page, "tspan 的独立样式和布局需复核")
                if "x" in spans[0].attrib:
                    x = _length(spans[0].get("x"))
                if "y" in spans[0].attrib:
                    y = _length(spans[0].get("y"))
                if any(set(t.attrib) & {"x", "y", "dx", "dy"} for t in spans[1:]):
                    return
            s = geo.clean("".join(e.itertext()))
            size = _length(attrs.get("font-size", 10))
            if size <= 0:
                return
            width = len(s) * size * .56
            anchor = xy(x, y)
            x -= {"middle": .5, "end": 1}.get(attrs.get("text-anchor"), 0)*width
            geo.add(page, "text", point=anchor, start=xy(x, y), end=xy(x+width, y), text=s, color=fill or stroke,
                    angle=geo.number(math.degrees(math.atan2(b, a))),
                    size=geo.number(size*math.hypot(c, d)), **hints)
            return
        width = _length(attrs.get("stroke-width", 1))
        if width <= 0 or (("stroke" in attrs or "stroke-opacity" in attrs) and not stroke):
            stroke = ""
        elif not stroke and tag in ("line", "polyline", "path"):
            stroke = "unspecified"
            geo.issue(page, "无显式描边的线条仅为候选")
        style = dict(width=geo.number(width*math.sqrt(abs(a*d-b*c))), stroke=stroke, fill=fill,
                     dashed=attrs.get("stroke-dasharray", "none") not in ("", "none"), **hints)
        if tag == "line":
            geo.add(page, "line", a=xy(val("x1"), val("y1")), b=xy(val("x2"), val("y2")), **style)
        elif tag in ("polyline", "polygon"):
            nums = _numbers(e.get("points", ""))
            if len(nums) % 2 or len(nums) < 4:
                raise ValueError("顶点无效")
            pts = [xy(x, y) for x, y in zip(nums[::2], nums[1::2])]
            geo.path_shape(page, pts, style, closed=tag == "polygon")
        elif tag == "path":
            _path(page, e.get("d", ""), xy, style)
        elif tag == "rect":
            x, y, w, h = val("x"), val("y"), val("width"), val("height")
            if w > 0 and h > 0:
                geo.path_shape(page, [xy(x,y), xy(x+w,y), xy(x+w,y+h), xy(x,y+h)], style, closed=True)
        elif tag in ("circle", "ellipse"):
            x, y = val("cx"), val("cy")
            rx, ry = (val("r"),)*2 if tag == "circle" else (val("rx"), val("ry"))
            if min(rx, ry) <= 0:
                return
            w, h = math.hypot(a*rx, c*ry), math.hypot(b*rx, d*ry)
            round_dot = abs(w-h) < .03*w and abs(a*b*rx**2 + c*d*ry**2) < .03*w*h
            geo.add(page, "circle" if round_dot else "ellipse", point=xy(x,y),
                    radius=geo.number(max(w, h)), **style)
        else:
            geo.issue(page, "存在未解析的 SVG 元素")

    visit(root, _IDENTITY, {})
    return [page]
