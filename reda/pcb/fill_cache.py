"""POURED 仅是重铺缓存。无效子项可定位，只有完整且唯一匹配的整组可作预检。"""
from collections import Counter, defaultdict
import json
import math

from shapely import LineString, Polygon, affinity, get_num_coordinates
from shapely.errors import GEOSException
from shapely.ops import unary_union

from reda.hardware_ir.document import require, number
from .coordinates import MM, polyline

_ERRORS = (ValueError, KeyError, TypeError, IndexError, ArithmeticError, GEOSException)
_MAX_ITEMS = 4096
_MAX_POINTS = 100000


def _identifier(s):
    return type(s) is str and 0 < len(s) <= 256 and s.isprintable() and bool(s.strip())


def _join(shapes):
    require(shapes, '覆铜没有有效子项')
    result = unary_union(shapes)
    require(result.is_valid and not result.is_empty and result.area > 0
            and get_num_coordinates(result) <= _MAX_POINTS, '覆铜合并结果无效或超限')
    # 原生缓存坐标单位为 10 mil。内核仍使用 mil。
    return affinity.scale(result, 10, 10, origin=(0, 0))


def _parse(items, budget):
    report = dict(total=0, valid=0, failed=0, skipped=0, errors=[], complete=False,
                  area_mm2=None, status='UNVERIFIED', connectivity_proof=False)
    if type(items) is not list or not items:
        report['reason'] = '缺少非空 pourFill 数组'
        return report, None
    report['total'] = len(items)
    shapes = []
    for index, item in enumerate(items):
        if budget['items'] <= 0 or budget['points'] <= 0:
            report['skipped'] = len(items)-index
            report['reason'] = '铺铜子项或顶点超出预算'
            break
        budget['items'] -= 1
        pos = None
        try:
            require(type(item) is dict and type(item.get('fill')) is bool, '铺铜子项或填充类型无效')
            paths = item.get('path')
            require(type(paths) is list and 1 <= len(paths) <= 512, '缺少路径或路径数量超限')
            rings = []
            for pos, path in enumerate(paths):
                require(type(path) is list, '子路径应为坐标数组')
                pts = polyline(path)
                budget['points'] -= len(pts)
                require(len(pts) <= 12000 and budget['points'] >= 0, '子路径或总顶点数超限')
                if item['fill']:
                    # 同一端点经原生浮点序列化可相差若干末位，只吸收舍入误差。
                    require(len(pts) >= 4 and math.dist(pts[0], pts[-1]) <= 1e-9, '覆铜边界未闭合')
                    pts[-1] = pts[0]
                rings.append(pts)
            pos = None
            if item['fill']:
                parts = [Polygon(rings[0], rings[1:])]
            else:
                width = number(item.get('strokeWidth'))
                require(width > 0, '描边宽度无效')
                parts = []
                for pos, pts in enumerate(rings):
                    line = LineString(pts)
                    require(line.length > 0 and line.is_simple, '描边退化或自交')
                    shape = line.buffer(width/2)
                    budget['points'] -= int(get_num_coordinates(shape))
                    require(budget['points'] >= 0, '描边顶点超限')
                    parts.append(shape)
            require(all(p.is_valid and not p.is_empty and p.area > 0 for p in parts), '无效覆铜轮廓或内环')
            report['valid'] += 1
            shapes.extend(parts)
        except _ERRORS as exc:
            report['failed'] += 1
            if len(report['errors']) < 64:
                report['errors'].append(dict(item=index, path=pos,
                    reason=str(exc)[:120] if type(exc) is ValueError else '路径数据或几何运算无效'))
    report['truncated'] = report['failed'] > len(report['errors']) or bool(report['skipped'])
    if report['valid'] != report['total']:
        return report, None
    try:
        shape = _join(shapes)
    except _ERRORS:
        report['reason'] = '覆铜合并失败或超限'
        return report, None
    report.update(complete=True, area_mm2=shape.area*MM**2)
    return report, shape


def _budget():
    return dict(items=_MAX_ITEMS, points=_MAX_POINTS)


def inspect_fill(params: dict) -> dict:
    """诊断一个原生缓存组，子项和路径下标从 0 起算。不会返回 Shapely 对象。"""
    require(type(params) is dict and params.keys() == {'pourFill'}, '需要单个 pourFill 数组')
    return _parse(params['pourFill'], _budget())[0]


def read_fill(items):
    """兼容内核旧接口。子项残缺时禁止返回部分铜形。"""
    report, shape = _parse(items, _budget())
    require(shape is not None, report.get('reason', '覆铜缓存轮廓无效'))
    return shape


def collect_fills(board, pours, caches):
    if not pours and not caches:
        return
    require(len(pours) + len(caches) <= 2048, '铺铜组数超限')
    board.unknown.add('覆铜需原生重铺及复验，未计入连接')
    groups = defaultdict(list)
    budget = _budget()
    for key, body, line in caches:
        try:
            require(type(key) is str and len(key) <= 512, '缓存键超限')
            tag, ident = json.loads(key)
            require(tag == 'POURED' and _identifier(ident), '缓存键无效')
            groups[ident].append((line, body))
        except (ValueError, TypeError, RecursionError):
            board.unknown.add('覆铜缓存标识无效')
            board.fill_evidence.append(dict(line=line, status='UNVERIFIED', complete=False,
                                            connectivity_proof=False, reason='缓存键无效'))
    counts = Counter(key for key, _ in pours if _identifier(key))
    partial = set()
    candidates = []
    for key, body in pours:
        net, layer = body.get('netName'), body.get('layerId')
        ident = key if _identifier(key) else None
        data = dict(id=ident, net=net, layer=layer, path=body.get('path'), area_mil2=None)
        board.pours.append(data)
        records = groups.pop(ident, [])
        problem = None
        if not ident or counts[ident] != 1 or len(records) > 1:
            problem = '铜区或缓存标识重复、缺失'
        elif not records:
            problem = '未回读到铺铜缓存'
        elif not _identifier(net) or type(layer) is not int or layer not in board.layers:
            problem = '网络或铜层未确定'
        elif (records[0][1].get('netName', net) != net or
              type(records[0][1].get('layerId', layer)) is not int or records[0][1].get('layerId', layer) != layer):
            problem = '铜区和缓存网络或层不一致'
        if problem:
            info = dict(reason=problem, complete=False, status='UNVERIFIED', connectivity_proof=False,
                        lines=[line for line, _ in records])
            shape = None
        else:
            line, record = records[0]
            info, shape = _parse(record.get('pourFill'), budget)
            info['line'] = line
        info.update(id=ident, net=net, layer=layer, used_for_screening=False)
        board.fill_evidence.append(info)
        if shape is None:
            board.unknown.add('覆铜缓存轮廓无效')
            if _identifier(net):
                partial.add(net)
        else:
            data['area_mil2'] = round(shape.area, 3)
            candidates.append((info, shape))
    for ident, rows in groups.items():
        board.unknown.add('覆铜缓存缺少对应铜区')
        board.fill_evidence.append(dict(id=ident, lines=[line for line, _ in rows], status='UNVERIFIED',
                                        complete=False, connectivity_proof=False, reason='无匹配铜区'))
    for info, shape in candidates:
        if info['net'] in partial:
            info['reason'] = '同网存在不完整铜区，不参与连通预检'
        else:
            info['used_for_screening'] = True
            board.fills.append((info['net'], info['layer'], shape))
