"""Z12 按页绑定位号、参数、引脚和标签。所有距离均在当前页的用户坐标系内。

显式 SVG 属性优先。PDF 和普通文字只给候选。无法区分的线、位号或脚号不任选其一。
只从引脚编号识别物理引脚，显示名允许为空，不由网络名补齐。
"""
from collections import Counter, defaultdict
import math
import re

from .vector_geometry import EPS, LimitError, issue, project


_REF = re.compile(r"(?:[RCLDUQJPFYXTKSZHBMW]|IC|CN|JP|SW|FB|LED|TP|USB|RV|BT|ANT|BZ|LS|"
                  r"CON|CR|DIP|OSC|MK|HDR|BAT|KEY|XTAL|TVS|FET|NTC|PTC|CH|FL|XF|RELAY|"
                  r"VR|RN|RT|DS|ZD|RP|CP)\d{1,7}[A-Z]?", re.I)
_CUSTOM_REF = re.compile(r"[A-Za-z][A-Za-z0-9_+-]{0,30}\d[A-Za-z]?")
_PIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_+/-]{0,31}")
_INLINE = re.compile(r"([A-Za-z]{1,8}\d{1,7}[A-Za-z]?)[.:]([A-Za-z0-9_+-]{1,16})")
_VALUE = re.compile(r"(?:\d+(?:\.\d+)?(?:[RrKkMm]\d*|[pnumkMµμ]?(?:[FfHhΩ]|[oO]hm)|[pnuµμ])"
                    r"|(?:DNP|NC/NA|0R)|[A-Z]{2,12}\d{3,}[A-Za-z0-9_.-]*)")
_LABEL = re.compile(r"[\w+~/#-][\w.+~/#\[\]<>:\-]{0,95}")
_SCOPE = {"page", "local", "sheet", "global", "project", "hierarchical", "port", "unknown"}


def _unique(rows, margin=EPS):
    """最优候选和次优候选间需有足够间隔。"""
    rows.sort(key=lambda pair: pair[0])
    if rows and (len(rows) == 1 or rows[1][0] > rows[0][0] + margin):
        return rows[0][1]


def _origin(p):
    if "point" in p:
        return p["point"]
    if "box" in p:
        x, y, u, v = p["box"]
        return [(x+u)/2, (y+v)/2]
    return p["a"]


def _parts(page):
    texts = page["texts"]
    refs, values = {}, []
    counts = Counter(t["color"] for t in texts if _REF.fullmatch(t["text"]))
    totals = Counter(t["color"] for t in texts)
    # 密集图纸中，单个引脚名也可能形如位号。优先使用整页重复出现的位号文字样式。
    peak = max(counts.values(), default=0)
    for t in texts:
        role, s = t.get("role"), t["text"]
        if role == "value":
            t["class"] = "value"
            values.append(t)
            continue
        if role not in (None, "ref", "symbol") or "scope" in t or "net" in t:
            continue
        name, _, tail = s.partition(" ")
        if not (role == "ref" or _REF.fullmatch(name) or name == t.get("ref")):
            continue
        if not _CUSTOM_REF.fullmatch(name) or (t.get("ref") and t["ref"] != name):
            issue(page, "位号格式或分组标注冲突")
            t["class"] = "unresolved"
            continue
        if (not role and not t.get("ref") and peak >= 12 and counts[t["color"]] < peak
                and counts[t["color"]] / totals[t["color"]] < .12):
            t["class"] = "unresolved"
            issue(page, "存在与主要位号样式不一致的文字")
            continue
        if name in refs:
            issue(page, "同页位号重复，未合并为多个器件")
            refs[name]["ambiguous"] = True
            t["class"] = "unresolved"
            continue
        t["class"] = "ref"
        refs[name] = dict(ref=name, value=t.get("value") or tail, x=t["point"][0], y=t["point"][1],
                          page=page["page"], text_id=t["id"])
    # 允许只有 data-ref 的符号，位置取符号的中心。引脚自身不能作为器件中心。
    for p in page["primitives"]:
        ref = p.get("ref")
        if not ref or p["class"] == "pin" or not _CUSTOM_REF.fullmatch(ref):
            continue
        x, y = _origin(p)
        row = refs.setdefault(ref, dict(ref=ref, value="", x=x, y=y, page=page["page"], primitive=p["id"]))
        if p.get("value"):
            if row["value"] and row["value"] != p["value"]:
                issue(page, "同一位号有冲突的器件参数")
                row["ambiguous"] = True
            else:
                row["value"] = p["value"]
    for t in texts:
        same_layer = (peak >= 12 and counts[t["color"]] == peak
                      and peak >= .25*totals[t["color"]] and len(t["text"]) <= 64)
        if ("class" not in t and not t.get("role") and "scope" not in t and "net" not in t and t["text"]
                and (_VALUE.fullmatch(t["text"]) or same_layer)):
            values.append(t)
    if len(values)*len(refs) > 500000:
        raise LimitError("位号配对超限")
    assigned = defaultdict(list)
    for t in values:
        candidates = []
        for ref, part in refs.items():
            if part.get("ambiguous") or part["value"] or (t.get("ref") and t["ref"] != ref):
                continue
            d = math.dist(t["point"], (part["x"], part["y"]))
            if t.get("ref") == ref or d <= 3*t["size"]:
                candidates.append((d, ref))
        choice = _unique(candidates, t["size"]*.15)
        if choice:
            assigned[choice].append((candidates[0][0], t))
        if candidates:
            t["class"] = "value"
    for ref, options in assigned.items():
        v = _unique(options, .5)
        if v:
            refs[ref].update(value=v["text"], value_id=v["id"])
        else:
            issue(page, "器件参数配对有歧义")
    if any(not part["value"] for part in refs.values()):
        issue(page, "部分器件参数未读出")
    return refs


def _hit(anchors, lines, radius):
    """精确命中优先，近邻投影必须唯一。退化线不能为附近的对象提供吸附目标。"""
    best = {}
    for pos in anchors:
        for line in lines:
            x, y = pos
            a, b = line["a"], line["b"]
            if not (min(a[0],b[0])-radius <= x <= max(a[0],b[0])+radius
                    and min(a[1],b[1])-radius <= y <= max(a[1],b[1])+radius):
                continue
            q, d = project(pos, line)
            if d <= radius and (a != b or d == 0):
                best[tuple(q)] = min(d, best.get(tuple(q), math.inf))
    choices = sorted((d, list(pt)) for pt, d in best.items())
    if not choices:
        return None, None
    if len(choices) > 1 and choices[1][0] <= choices[0][0] + radius*.15:
        return None, "ambiguous"
    d, where = choices[0]
    return where, "exact" if d == 0 else "near"


def _body(pos, bodies):
    near = []
    for body in bodies:
        x, y, u, v = body["box"]
        if (x-EPS <= pos[0] <= u+EPS and y-EPS <= pos[1] <= v+EPS
                and min(abs(pos[0]-x), abs(pos[0]-u), abs(pos[1]-y), abs(pos[1]-v)) < EPS):
            near.append(body)
    return near[0] if len(near) == 1 else None


def _owner(pos, refs, size, body):
    if body:
        if body.get("ref"):
            return body["ref"]
        x, y, u, v = body["box"]
        # 大型器件的位号常紧贴左上角。按轮廓距离判断，不能从中心或远端引脚量起。
        candidates = []
        for ref, part in refs.items():
            a, b = part["x"], part["y"]
            d = math.hypot(max(x-a, a-u, 0), max(y-b, b-v, 0))
            if d < 2*size and not part.get("ambiguous"):
                candidates.append((d, ref))
        return _unique(candidates, .3*size)
    candidates = []
    for ref, part in refs.items():
        x, y = part["x"], part["y"]
        d = math.dist(pos, (x, y))
        if d < 4*size and not part.get("ambiguous"):
            candidates.append((d, ref))
    return _unique(candidates, .4*size)


def _pin_name(end, contact, body, texts, size):
    """只在同一器件框内，沿短线向内寻找同一基线上的最近文字。"""
    x, y, u, v = body["box"]
    length = math.dist(end, contact)
    dx, dy = [(a-b)/length for a, b in zip(end, contact)]
    choices = []
    for t in texts:
        if (t.get("class") not in (None, "text", "unresolved", "pin_name")
                or t.get("role") not in (None, "pin_name") or t["text"].isdigit()
                or not _LABEL.fullmatch(t["text"])):
            continue
        a, b = [(p+q)/2 for p, q in zip(t["point"], t["end"])]
        if not (x < a < u and y < b < v):
            continue
        along = (a-end[0])*dx + (b-end[1])*dy
        across = (b-end[1])*dx - (a-end[0])*dy
        if 0 < along <= 3*size and abs(across) < .55*size:
            choices.append((along, t))
    return _unique(choices, .6*size)


def _flag(p, endpoints):
    """仅接受有唯一导线端点的五边形旗标，且两条斜边必须共用一个尖端。"""
    if (p["kind"] != "polygon" or len(p["points"]) not in (5, 6)
            or p.get("role") not in (None, "port") or p.get("ref")):
        return None
    pts = [tuple(q) for q in p["points"]]
    if pts[-1] == pts[0]:
        pts.pop()
    if len(pts) != 5 or len(set(pts)) != 5:
        return None
    diag = [set((a, b)) for a, b in zip(pts, pts[1:]+pts[:1]) if a[0] != b[0] and a[1] != b[1]]
    hits = endpoints.intersection(pts)
    if len(diag) == 2 and diag[0] & diag[1] and len(hits) == 1:
        return list(hits.pop())


def bind(page, out):
    refs = _parts(page)
    out.update(parts=list(refs.values()), pins=[], labels=[], ports=[], unbound=[])
    lines = out["segments"]
    stubs = [p for p in page["primitives"] if p["class"] == "pin_stub" and p["kind"] == "line"
             and p["stroke"] and p["a"] != p["b"]]
    bodies = [p for p in page["primitives"] if p["class"] == "symbol" and p["kind"] == "rect"]
    endpoints = {tuple(q) for line in lines if line["a"] != line["b"] for q in (line["a"], line["b"])}
    pins = defaultdict(list)
    proposed_names = defaultdict(list)
    work = 0

    def spend(n):
        nonlocal work
        work += n
        if work > 2000000:
            raise LimitError("标注配对超限")

    def pending(p, reason):
        issue(page, reason)
        out["unbound"].append(dict(page=page["page"], point=_origin(p), kind=p["kind"], id=p["id"],
                                   reason=reason))

    def pin(p, ref, number, name, anchors, infer=False):
        size = p.get("size", 10)
        pos = anchors[0]
        point = None
        body = None
        if infer and stubs:
            spend(len(stubs))
            near = []
            for stub in stubs:
                _, distance = project(pos, stub)
                if distance <= .65*size:
                    near.append((distance, stub))
            stub = _unique(near, .15*size)
            if stub:
                contacts = [q for q in (stub["a"], stub["b"]) if tuple(q) in endpoints]
                if len(contacts) != 1:
                    pending(p, "引脚短线缺少唯一导线端点")
                    return
                point = contacts[0]
                pos = stub["a"] if point == stub["b"] else stub["b"]
            elif near:
                pending(p, "引脚短线配对有歧义")
                return
        if point is not None or not ref:
            spend(len(bodies))
            body = _body(pos, bodies)
        if not ref:
            infer = True
            spend(len(refs))
            ref = _owner(pos, refs, size, body)
        if (not ref or not _CUSTOM_REF.fullmatch(ref) or not _PIN.fullmatch(number)
                or number.casefold() == "unknown" or refs.get(ref, {}).get("ambiguous")):
            pending(p, "缺少明确的位号或引脚编号")
            return
        if point is not None and body is not None and not name:
            spend(len(page["texts"]))
            display = _pin_name(pos, point, body, page["texts"], size)
            if display:
                proposed_names[display["id"]].append((ref, number))
        if point is None:
            spend(len(lines)*len(anchors))
            point, method = _hit(anchors, lines, .65*size if p["kind"] == "text" else 0)
            if point is None or (method == "near" and tuple(point) not in endpoints):
                pending(p, "引脚未唯一命中导线")
                return
            infer = infer or method == "near"
        row = dict(page=page["page"], ref=ref, pin=number, name=name, point=point,
                   evidence="inferred" if infer else "annotation")
        row["text_id" if p["kind"] == "text" else "primitive"] = p["id"]
        pins[ref, number].append(row)
        p["class"] = "pin"

    def label(p, s, anchors, port):
        if not s:
            pending(p, "空白端口或标签没有网名")
            return
        scope = p.get("scope", "port" if port else "unknown").lower()
        if scope not in _SCOPE:
            scope = "unknown"
        spend(len(lines)*len(anchors))
        radius = .8*p.get("size", 0)
        point, method = _hit(anchors, lines, radius)
        if point is None:
            if p.get("role") or "scope" in p or method == "ambiguous":
                pending(p, "端口或标签未唯一命中导线")
            return
        if method == "near":
            issue(page, "标签按距离投影，作用域需复核")
            scope = "unknown"
        if scope == "unknown":
            issue(page, "标签作用域不明，不跨页合并")
        row = dict(page=page["page"], text=s, point=point, scope=scope, binding=method)
        row["text_id" if p["kind"] == "text" else "primitive"] = p["id"]
        if p.get("target_page"):
            row["target_page"] = p["target_page"]
        out["labels"].append(row)
        if port:
            out["ports"].append(row)
        p["class"] = "port" if port else "label"

    for p in page["primitives"]:
        role = p.get("role")
        flag = _flag(p, endpoints)
        if flag is not None and not p.get("net") and not p.get("name"):
            x, y, u, v = p["box"]
            spend(len(page["texts"]))
            inside = [t for t in page["texts"] if "class" not in t and _LABEL.fullmatch(t["text"])
                      and t.get("role") in (None, "port", "label")
                      and x <= t["point"][0] <= u and y <= t["point"][1] <= v]
            if len(inside) == 1:
                label(inside[0], inside[0]["text"], [flag], True)
                p["class"] = "port"
                issue(page, "旗标端口按轮廓与文字推断，跨页关系待复核")
                continue
        if role not in ("pin", "port", "label"):
            continue
        if flag is not None:
            anchors = [flag]
        elif p["kind"] == "line":
            anchors = [p["a"], p["b"]]
        elif "point" in p:
            anchors = [p["point"]]
        else:
            anchors = p.get("points", [])
        if not anchors:
            pending(p, "复杂轮廓没有指定接入点")
        elif role == "pin":
            pin(p, p.get("ref"), p.get("pin", ""), p.get("name", ""), anchors)
        else:
            label(p, p.get("net") or p.get("name", ""), anchors, role == "port")
    for t in page["texts"]:
        s, role = t["text"], t.get("role")
        if "class" in t:
            continue
        t["class"] = role or "text"
        if role in ("frame", "nc", "graphic", "pin_name") or not t["size"] > 0:
            continue
        if role in ("port", "label", "bus") or "scope" in t or t.get("net"):
            label(t, t.get("net") or s, [t["point"]], role == "port")
            continue
        inline = _INLINE.fullmatch(s)
        if inline and _CUSTOM_REF.fullmatch(inline[1]):
            pin(t, inline[1], inline[2], t.get("name", ""), [t["point"]])
        elif role == "pin" or (t.get("ref") and "pin" in t):
            number = t.get("pin", s)
            name = t.get("name", s if number != s else "")
            pin(t, t.get("ref"), number, name, [t["point"]])
        elif re.fullmatch(r"\d{1,5}", s):
            pin(t, t.get("ref"), s, "", [t["point"]], True)
        elif role != "symbol" and _LABEL.fullmatch(s) and not _VALUE.fullmatch(s):
            if s.upper() not in ("NC", "N/C", "N.C.", "DNP") and not s.isdigit():
                label(t, s, [t["point"]], False)
    # 反向也要唯一，不能让同一文字同时给两个引脚命名。
    for text_id, keys in proposed_names.items():
        t = page["texts"][text_id]
        if len(keys) == 1 and len(pins[keys[0]]) == 1 and t["class"] in ("text", "unresolved", "pin_name"):
            pins[keys[0]][0].update(name=t["text"], name_id=text_id)
            t["class"] = "pin_name"
    for rows in pins.values():
        alternatives = {tuple(r["point"]) for r in rows}
        names = {r["name"] for r in rows if r["name"]}
        if len(alternatives) > 1 or len(names) > 1:
            issue(page, "同一引脚有冲突的位置或名称，未绑定")
            continue
        row = rows[0]
        row["name"] = next(iter(names), "")
        out["pins"].append(row)
    if any(p["evidence"] == "inferred" for p in out["pins"]):
        issue(page, "部分引脚由数字和邻近位置推断，需原生数据复核")
    if not out["pins"]:
        issue(page, "未绑定引脚，不能确认连接关系")
