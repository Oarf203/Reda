"""只读 SCH_PAGE 结构核验。默认严格模式保持原判定。

audit/check/inspect 传 mode='tolerant'（或 strict=False）可继续诊断坏记录。
跳过的内容保留对象及行号，不补画、不补网名，也不能由此证明电气开路。
"""
import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path

from reda.core.jsonio import _unique_object, mapping


_MAX_BYTES = 8 * 1024**2
_MAX_LINES = 25_000
_MAX_DIAGNOSTICS = 256
_MAX_CHECKS = 300_000


def _is_tolerant(mode, strict):
    if mode not in ('strict', 'tolerant') or (strict is not None and type(strict) is not bool):
        raise ValueError('检查模式应为 strict 或 tolerant')
    if strict is True and mode == 'tolerant':
        raise ValueError('检查模式冲突')
    return mode == 'tolerant' or strict is False


def _diagnose(issues, code, key, line):
    if len(issues) < _MAX_DIAGNOSTICS:
        issues.append(dict(code=code, object=key, line=line))
    elif len(issues) == _MAX_DIAGNOSTICS:
        issues.append(dict(code='TRUNCATED', object=None, line=line))


def _short(value):
    if not isinstance(value, str) or len(value) > 512 or not value.isprintable():
        raise ValueError('无效或过长的标识')
    return label(value)


def _bounded_point(body, x, y):
    for value in point(body, x, y):
        if abs(value) > 10**9 or 0 < abs(value) < 10**-9:
            raise ValueError('坐标越界')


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


def read_pages(raw, *, collect=None, _diagnostics=None):
    pages = {}
    current = None
    tolerant = _diagnostics is not None
    if tolerant:
        if len(raw) > _MAX_BYTES or raw.count(b'\n') >= _MAX_LINES:
            raise ValueError('原理图大小或行数超限')
        lines = raw.split(b'\n')
    else:
        lines = raw.decode('utf-8-sig').split('\n')
    for number, line in enumerate(lines, 1):
        key = None
        try:
            if tolerant:
                if len(line) > 65536:
                    raise ValueError('记录过长')
                line = line.decode('utf-8-sig' if number == 1 else 'utf-8')
            if not line.strip():
                continue
            head, payload = line.strip().removesuffix('|').split('||', 1)
            header = mapping(json.loads(head, object_pairs_hook=_unique_object), 'header')
            kind = label(header['type'])
            if kind == 'DOCHEAD':
                current = None
                doc = mapping(json.loads(payload, object_pairs_hook=_unique_object), 'document')
                if collect is not None:
                    collect(header, doc, number)
                if doc['docType'] == 'SCH_PAGE':
                    uuid = (_short if tolerant else label)(doc['uuid'])
                    if uuid in pages:
                        raise ValueError('原理图页 UUID 重复')
                    current = pages[uuid] = {}
            elif collect is not None and kind == 'META':
                collect(header, mapping(json.loads(payload, object_pairs_hook=_unique_object), 'meta'), number)
            elif current is not None and kind in ('COMPONENT','ATTR','WIRE','LINE'):
                key = (_short if tolerant else label)(header['id'])
                if key in current:
                    raise ValueError('图元 ID 重复')
                body = json.loads(payload, object_pairs_hook=_unique_object)
                if not isinstance(body, dict):
                    raise ValueError('图元内容无效')
                current[key] = (kind, body, number)
        except (KeyError, ValueError, TypeError, RecursionError) as exc:
            if tolerant:
                _diagnose(_diagnostics, 'INVALID_RECORD', key, number)
                continue
            if isinstance(exc, RecursionError):
                raise
            raise ValueError(f'第 {number} 行：{exc}') from exc
    return pages


def read_page(raw, expected, *, _diagnostics=None):
    pages = read_pages(raw, _diagnostics=_diagnostics)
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


def _usable(records, issues):
    """容错只隔离无法检查的记录，保留其他图元，限制重复位号和标签的乘积开销。"""
    out = {}
    lengths, labels, refs = defaultdict(int), defaultdict(int), defaultdict(int)
    if type(records) is not dict or len(records) > _MAX_LINES:
        raise ValueError('记录数超限或输入无效')
    for key, record in records.items():
        code, number, ident = 'INVALID_RECORD', None, None
        try:
            ident = _short(key)
            kind, body, line = record
            if type(line) is not int or not 0 < line <= _MAX_LINES or type(body) is not dict:
                raise ValueError()
            number = line
            if kind == 'LINE':
                group = _short(body['lineGroup'])
                code = 'INVALID_POINT'
                _bounded_point(body, 'startX', 'startY')
                _bounded_point(body, 'endX', 'endY')
                lengths[group] += 1
            elif kind == 'COMPONENT':
                if 'partId' in body:
                    _short(body['partId'])
            elif kind == 'ATTR':
                attr = _short(body['key'])
                if attr in ('NET','Designator','Unique ID','Device','Value','Footprint'):
                    parent = _short(body['parentId'])
                    value = body.get('value')
                    if attr == 'NET':
                        code = 'EMPTY_NET' if value is None or (
                            isinstance(value, str) and not value.strip()) else 'INVALID_NET'
                        _short(value)
                        if type(body.get('valueVisible', True)) is not bool:
                            raise ValueError('可见性无效')
                        if body.get('valueVisible') is not False:
                            code = 'INVALID_POINT'
                            _bounded_point(body, 'x', 'y')
                            labels[parent] += 1
                    elif attr == 'Designator':
                        refs[_short(value).casefold()] += 1
                    elif value is not None and value != '':
                        _short(value)
            elif kind != 'WIRE':
                raise ValueError()
            out[key] = record
        except (KeyError, ValueError, TypeError, ArithmeticError):
            _diagnose(issues, code, ident, number)
    work = sum(n * lengths[k] for k, n in labels.items()) + sum(n*n for n in refs.values())
    if work > _MAX_CHECKS:
        raise ValueError('位号分组或标签查线计算量超限')
    return out


def inspect(records, *, mode='strict', strict=None):
    if _is_tolerant(mode, strict):
        return _tolerant_report(records, [])
    return _inspect(records)


def _inspect(records, *, tolerant=False):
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
        if tolerant and len(issues) >= _MAX_DIAGNOSTICS:
            _diagnose(issues, code, key, records[key][2])
            return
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
        if tolerant:
            return dict(status='unverified', counts=counts, issues=[
                dict(code='INCOMPLETE_PAGE', object=None, line=None)])
        raise ValueError('缺少位号、导线或网络属性，无法完成结构核验')
    return dict(status='fail' if issues else 'pass',counts=counts,issues=issues)


def _tolerant_report(records, issues):
    try:
        result = _inspect(_usable(records, issues), tolerant=True)
    except (ValueError, KeyError, TypeError, ArithmeticError, RecursionError) as exc:
        return dict(mode='tolerant', status='unverified', error=str(exc), issues=issues)
    if issues and result['status'] == 'pass':
        result['status'] = 'unverified'
    result.update(mode='tolerant', issues=issues + result['issues'])
    return result


def audit(raw, page=None, *, mode='strict', strict=None):
    if not isinstance(raw, (bytes, bytearray)):
        return dict(check='schematic', scope='page_structure_only', status='unverified',
                    error='需要原理图字节串')
    if (mode == 'tolerant' or strict is False) and len(raw) > _MAX_BYTES:
        return dict(check='schematic', scope='page_structure_only', mode='tolerant',
                    status='unverified', issues=[], error='原理图大小超限')
    report = dict(check='schematic',scope='page_structure_only',sha256=hashlib.sha256(raw).hexdigest())
    try:
        issues = None
        if _is_tolerant(mode, strict):
            issues = []
            report.update(mode='tolerant', issues=issues)
            if page is not None:
                _short(page)
        uuid, records = read_page(raw, page, _diagnostics=issues)
        report['page'] = uuid
        report.update(inspect(records) if issues is None else _tolerant_report(records, issues))
    except (ValueError,KeyError,TypeError,ArithmeticError,RecursionError) as exc:
        report.update(status='unverified',error=str(exc))
    return report


def check(source, page=None, *, mode='strict', strict=None):
    path = Path(source)
    if path.suffix.lower() != '.esch2':
        raise ValueError('请选择 .esch2 原理图文件')
    tolerant = _is_tolerant(mode, strict)

    def read():
        if not tolerant:
            return path.read_bytes()
        with path.open('rb') as stream:
            return stream.read(_MAX_BYTES + 1)

    report = audit(read(), page, mode=mode, strict=strict)
    if 'sha256' in report and hashlib.sha256(read()).hexdigest() != report['sha256']:
        raise ValueError('检查期间原理图变化，结果已失效')
    return report
