"""Z10–11 图元分类、点线接触和交叉证据。分组统计只在当前页有效。"""
from collections import Counter, defaultdict
import math

from . import topo_geometry
from .vector_geometry import EPS, LimitError, issue


def _style(line):
    return line["stroke"], line["width"]


def _styles(lines):
    """从重复端点、方向、长度多样性识别整页的布线样式和重复引脚短线。

    样式只是辅助证据。单色、小样本、显式分层的图页不依赖固定颜色或线宽。
    """
    groups = defaultdict(list)
    for line in lines:
        if not line.get("role") and line["stroke"] and not line["dashed"]:
            groups[_style(line)].append(line)
    wire, pin = set(), set()
    for style, group in groups.items():
        ends, lengths = Counter(), Counter()
        axis = 0
        for line in group:
            a, b = line["a"], line["b"]
            if a != b:
                ends.update((tuple(a), tuple(b)))
                lengths[round(math.dist(a, b), 3)] += 1
                axis += int(a[0] == b[0] or a[1] == b[1])
        count = lengths.total()
        if count < 12 or axis < count * .8:
            continue
        shared = 2*count - len(ends)
        if shared >= count * .3 and len(lengths) >= 3:
            wire.add(style)
        elif shared < count * .2 and max(lengths.values()) >= count * .7:
            pin.add(style)
    return wire if len(groups) > 1 else set(), pin


def _frame(p, page):
    if not page["width"] or not page["height"]:
        return False
    x, y, w, h = page.get("viewBox", (0, 0, page["width"], page["height"]))
    if p["kind"] == "rect":
        a, b, u, v = p["box"]
        return u-a >= .85*w and v-b >= .85*h
    if p["kind"] != "line":
        return False
    (a, b), (u, v) = p["a"], p["b"]
    return ((abs(u-a) >= .85*w and b == v and min(abs(b-y), abs(b-y-h)) <= .06*h)
            or (abs(v-b) >= .85*h and a == u and min(abs(a-x), abs(a-x-w)) <= .06*w))


def classify(page):
    """输出仅包含待核实候选。零长度对象原位保留，不参与交点计算。"""
    out = dict(segments=[], zero_length=[], junctions=[], crossings=[], branches=[], overlaps=[])
    lines = [p for p in page["primitives"] if p["kind"] == "line"]
    wire, pin = _styles(lines)
    for p in page["primitives"]:
        role = p.get("role")
        if role:
            p["class"] = role
        elif _frame(p, page):
            p["class"] = "frame"
        elif p["kind"] != "line":
            p["class"] = "symbol"
        elif p.get("ref") and not p.get("net"):
            p["class"] = "symbol"
        elif p.get("net") or not wire or _style(p) in wire:
            p["class"] = "wire"
        elif _style(p) in pin:
            p["class"] = "pin_stub"
        else:
            p["class"] = "graphic"
        if p["kind"] != "line":
            continue
        if not p["stroke"] or p["dashed"]:
            if p["class"] == "wire":
                p["class"] = "graphic"
                issue(page, "无描边或虚线不作为导线")
            continue
        if p["class"] not in ("wire", "bus"):
            continue
        row = dict(a=p["a"], b=p["b"], page=page["page"], primitive=p["id"])
        if "net" in p:
            row["net"] = p["net"]
        if p["class"] == "bus":
            row["bus"] = True
            issue(page, "总线需另行解析")
        if p["a"] == p["b"]:
            out["zero_length"].append(row)
            issue(page, "零长度线段仅保留坐标和标注")
        out["segments"].append(row)
    if len(out["segments"]) > 12000:
        raise LimitError("导线数量超限")
    if not out["segments"]:
        issue(page, "未识别到候选导线")
    if any(p["class"] == "wire" and not p.get("role") for p in lines):
        issue(page, "导线按几何与样式推断，需复核符号、边框和布线")
    _contacts(page, out)
    return out


def _contacts(page, out):
    """与拓扑共用精确点线扫描，不做网络聚类。完整线、拆线和斜交按射线计数。"""
    key = page["page"]
    wires = {}
    anchors = set()
    circles = defaultdict(list)
    for seg in out["segments"]:
        if seg["a"] == seg["b"] or seg.get("bus"):
            continue
        a, b = topo_geometry.point(seg["a"]), topo_geometry.point(seg["b"])
        wires[seg["primitive"]] = key, a, b
        anchors.update(((key, a), (key, b)))
    for p in page["primitives"]:
        if p["kind"] != "circle" or p.get("role") not in (None, "junction") or p.get("ref"):
            continue
        if not p["fill"] or p["fill"].lower() in ("transparent", "white", "#fff", "#ffffff", "1", "1,1,1"):
            if p.get("role"):
                issue(page, "空心或遮挡圆不能确认接通")
            continue
        pos = key, topo_geometry.point(p["point"])
        anchors.add(pos)
        circles[pos].append(p)
    try:
        hits, events = topo_geometry.scan(wires, sorted(anchors), set())
    except ValueError as exc:
        raise LimitError("点线计算超限") from exc
    for kind, _, pos, ids in events:
        if kind == "overlap":
            out["overlaps"].append(dict(page=key, primitives=ids))
            issue(page, "存在共线重叠，未合并")
    marked = set()
    for (_, pos), ids in hits.items():
        at = topo_geometry.display(pos)
        rays = set()
        for i in ids:
            for x, y in wires[i][1:]:
                dx, dy = x-pos[0], y-pos[1]
                scale = math.gcd(dx, dy)
                if scale:
                    rays.add((dx//scale, dy//scale))
        dots = circles.get((key, pos), ())
        if dots:
            explicit = any(p.get("role") == "junction" for p in dots)
            candidates = [p for p in dots if p.get("role") == "junction"
                          or EPS < p["radius"] <= max(3, 4*p["width"])]
            if candidates and len(ids) >= 2:
                for p in candidates:
                    p["class"] = "junction" if explicit else "junction_candidate"
                out["junctions"].append(dict(page=key, point=at, confirmed=explicit,
                                             primitives=[p["id"] for p in candidates]))
                if explicit:
                    marked.add(tuple(at))
                else:
                    issue(page, "实心圆为候选连接点，待复核")
            elif explicit:
                issue(page, "标注连接点没有精确命中两条非退化导线")
        if len(rays) == 3:
            out["branches"].append(dict(page=key, point=at, primitives=ids))
        if len(rays) >= 4 and tuple(at) not in marked and any(pos in wires[i][1:] for i in ids):
            out["crossings"].append(dict(page=key, point=at, primitives=ids))
    for kind, _, pos, ids in events:
        if kind == "crossing" and tuple(pos) not in marked:
            out["crossings"].append(dict(page=key, point=pos, primitives=ids))
    if out["crossings"]:
        issue(page, "无明确连接点的四向交叉未判为接通")
