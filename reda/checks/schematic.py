"""Read-only structural checks for LCEDA folder-format SCH_PAGE records."""
import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path

from reda.core.jsonio import _unique_object, mapping


def label(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError('缺少对象标识或名称')
    return value.strip()


def point(body, x, y):
    pair = body[x], body[y]
    if not all(type(v) in (int, float) and math.isfinite(v) for v in pair):
        raise ValueError('坐标无效')
    return pair


def on_segment(p, a, b):
    if a == b:
        return False
    dx, dy = b[0]-a[0], b[1]-a[1]
    t = max(0, min(1, ((p[0]-a[0])*dx + (p[1]-a[1])*dy)/(dx*dx + dy*dy)))
    return math.hypot(p[0]-a[0]-t*dx, p[1]-a[1]-t*dy) <= 1e-6


def read_pages(raw, *, collect=None):
    pages = {}
    current = None
    for number, line in enumerate(raw.decode('utf-8-sig').split('\n'), 1):
        if not line.strip():
            continue
        try:
            head, payload = line.strip().removesuffix('|').split('||', 1)
            header = mapping(json.loads(head, object_pairs_hook=_unique_object), 'header')
            kind = label(header['type'])
            if kind == 'DOCHEAD':
                doc = mapping(json.loads(payload, object_pairs_hook=_unique_object), 'document')
                current = None
                if collect is not None:
                    collect(header, doc, number)
                if doc['docType'] == 'SCH_PAGE':
                    uuid = label(doc['uuid'])
                    if uuid in pages:
                        raise ValueError('原理图页 UUID 重复')
                    current = pages[uuid] = {}
            elif collect is not None and kind == 'META':
                collect(header, mapping(json.loads(payload, object_pairs_hook=_unique_object), 'meta'), number)
            elif current is not None and kind in ('COMPONENT','ATTR','WIRE','LINE'):
                key = label(header['id'])
                if key in current:
                    raise ValueError('图元 ID 重复')
                body = json.loads(payload, object_pairs_hook=_unique_object)
                if not isinstance(body, dict):
                    raise ValueError('图元内容无效')
                current[key] = (kind, body, number)
        except (KeyError, ValueError, TypeError) as exc:
            raise ValueError(f'第 {number} 行：{exc}') from exc
    return pages


def read_page(raw, expected):
    pages = read_pages(raw)
    if expected is None:
        if len(pages) != 1:
            raise ValueError('需要唯一原理图页，请指定 --page UUID')
        expected = next(iter(pages))
    if expected not in pages:
        raise ValueError('找不到指定原理图页 UUID')
    return expected, pages[expected]


def distinct_units(parts):
    if len(parts)<2:return False
    for field in ('ref','device','instance','footprint','mpn','value','package','supplier_part'):
        values={p.get(field) for p in parts}
        if len(values)!=1 or (field in ('device','instance','ref') and not all(values)):
            return False
    names=[p.get('unit','').rpartition('.') for p in parts]
    return (len({name for name,_,_ in names})==1 and all(name and n.isdecimal() and 0<len(n)<=4
            and int(n)>0 for name,_,n in names) and len({int(n) for _,_,n in names})==len(parts))


def inspect(records):
    wires = {key for key,(kind,_,_) in records.items() if kind=='WIRE'}
    components = {key for key,(kind,_,_) in records.items() if kind=='COMPONENT'}
    segments = defaultdict(list)
    refs, owners, names, issues = set(), set(), {}, []
    labels = []
    attrs=defaultdict(dict)
    grouped=defaultdict(list)
    for kind,body,_ in records.values():
        if kind=='ATTR' and body.get('key') in ('Unique ID','Device','Value','Footprint'):
            attrs[body['parentId']][body['key']]=body.get('value')

    def flag(code, key, **details):
        issues.append(dict(code=code, object=key, line=records[key][2], **details))

    for key,(kind,body,_) in records.items():
        if kind == 'LINE':
            group = label(body['lineGroup'])
            a = point(body,'startX','startY')
            b = point(body,'endX','endY')
            if group not in wires:
                flag('ORPHAN_LINE',key,wire=group)
            if a == b:
                flag('ZERO_LENGTH',key,wire=group,at=a)
            segments[group].append((a,b))
        elif kind == 'ATTR' and body['key'] == 'Designator':
            parent = label(body['parentId'])
            ref = label(body['value'])
            if parent not in components:
                flag('ORPHAN_DESIGNATOR', key, ref=ref)
            fields=attrs[parent]
            group=grouped[ref.casefold()]
            group.append(dict(ref=ref,unit=str(records.get(parent,('',{}))[1].get('partId','')),
                              instance=fields.get('Unique ID'),device=fields.get('Device'),
                              value=fields.get('Value'),footprint=fields.get('Footprint')))
            if (len(group)>1 and not distinct_units(group)) or parent in owners:
                flag('DUPLICATE_DESIGNATOR', key, ref=ref)
            refs.add(ref.casefold())
            owners.add(parent)
        elif kind == 'ATTR' and body['key'] == 'NET':
            group = label(body['parentId'])
            net = label(body['value'])
            if group in names and names[group] != net:
                flag('CONFLICTING_NET',key,wire=group,net=net,other=names[group])
            names[group] = net
            labels.append((key,group,net,body))
    for group in sorted(wires):
        if not segments[group]:
            flag('EMPTY_WIRE',group)
    for key,group,net,body in labels:
        if group not in wires:
            flag('ORPHAN_NET',key,net=net,wire=group)
        elif body.get('valueVisible') is not False:
            pos = point(body,'x','y')
            if not any(on_segment(pos,a,b) for a,b in segments[group]):
                flag('LABEL_OFF_WIRE',key,net=net,wire=group,at=pos)
    counts = dict(designators=len(refs), wires=len(wires), segments=sum(map(len,segments.values())),
                  labels=len(labels), nets=len(set(names.values())))
    if not issues and not (refs and wires and labels):
        raise ValueError('缺少位号、导线或网络属性，无法完成结构核验')
    return dict(status='fail' if issues else 'pass',counts=counts,issues=issues)


def audit(raw, page=None):
    report = dict(check='schematic',scope='page_structure_only',sha256=hashlib.sha256(raw).hexdigest())
    try:
        uuid, records = read_page(raw,page)
        report['page'] = uuid
        report.update(inspect(records))
    except (ValueError,KeyError,TypeError,ArithmeticError,RecursionError) as exc:
        report.update(status='unverified',error=str(exc))
    return report


def check(source, page=None):
    path = Path(source)
    if path.suffix.lower() != '.esch2':
        raise ValueError('请选择 .esch2 原理图文件')
    report = audit(path.read_bytes(),page)
    if hashlib.sha256(path.read_bytes()).hexdigest() != report['sha256']:
        raise ValueError('检查期间原理图变化，结果已失效')
    return report
