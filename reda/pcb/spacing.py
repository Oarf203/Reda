"""SAFE 下三角间距表（内部 mil）。不按数值大小反推对象顺序或选择器。

spacing_profile 由来源适配器提供 source 和 indices，索引从零开始。
支持一条全局基准或按层覆盖的基准。附加约束同基准取严，不以优先级猜测
放宽某网。行可声明 layerId、layers、selector（nets 为任一端命中，layers
为公共层），或 selectorId 引用同结构的 RULE_SELECTOR。未知语义一律待验。
"""
import json
from types import SimpleNamespace

from reda.hardware_ir.document import number, require
from .coordinates import MM


def _name(v):
    require(type(v) is str and 0 < len(v) <= 180 and v.strip() and v.isprintable(), '规则标识无效')
    return v


def _mapping(spec):
    if spec is None:
        return None
    require(type(spec) is dict and spec.keys() == {'source', 'indices'}, '需要间距来源与矩阵索引')
    indices = spec['indices']
    require(type(indices) is dict and {'trace', 'pad', 'via'} <= indices.keys()
            <= {'trace', 'pad', 'via', 'fill', 'pth'}
            and all(type(i) is int and 0 <= i < 32 for i in indices.values())
            and len(set(indices.values())) == len(indices), '对象索引缺失、重复或无效')
    return dict(source=_name(spec['source']), indices=dict(indices))


def _scope(row, selectors, used, layers):
    scope = {}
    if 'selectorId' in row:
        key = _name(row['selectorId'])
        require(key in selectors and 'selector' not in row, '无法解析间距选择器引用')
        scope = selectors[key]
        used.add(key)
    elif 'selector' in row:
        scope = row['selector']
    require(type(scope) is dict and scope.keys() <= {'layers', 'nets'}
            and ('selector' not in row and 'selectorId' not in row or scope), '不支持的间距选择器')
    require(sum(k in row for k in ('layers', 'layerId')) + ('layers' in scope) <= 1, '间距层范围冲突')
    ls = [row['layerId']] if 'layerId' in row else row.get('layers', scope.get('layers', list(layers)))
    require(type(ls) is list and 1 <= len(ls) <= 32 and all(type(i) is int and i in layers for i in ls)
            and len(set(ls)) == len(ls), '间距层范围无效')
    nets = scope.get('nets', [])
    require(type(nets) is list and int('nets' in scope) <= len(nets) <= 128
            and len({_name(n) for n in nets}) == len(nets), '网络选择器无效')
    return list(ls), list(nets)


def _table(row, spec):
    matrix = row['content']
    # 仅铜对象块采用下三角结构。后续非铜约束行可省略对角线，不能套用铜表规则。
    size = max(spec['indices'].values())+1 if spec else 7
    require(type(matrix) is list and size <= len(matrix) <= 32
            and all(type(r) is list and len(r) == i+1 for i, r in enumerate(matrix[:size])),
            '安全间距缺少完整的铜对象下三角表')
    block = [[number(v) for v in r] for r in matrix[:size]]
    if spec:
        indices = spec['indices']
        require(all(v >= 0 for r in block for v in r)
                and all(block[max(i, j)][min(i, j)] > 0 for i in indices.values() for j in indices.values()),
                '对象间距必须大于零')
        return block, None
    gaps = {v for r in block[1:] for v in r}
    require(len(gaps) == 1 and 0 < block[0][0] <= min(gaps), '非均匀矩阵缺少来源对象索引')
    return block, min(gaps)


def read_rules(records, board, spacing_profile=None, selector_records=()):
    """仅在所有适用基准可解析时启用表。拒绝重复基准、未绑定的选择器。"""
    spec = _mapping(spacing_profile)
    require(len(records) <= 512 and len(selector_records) <= 256, '规则记录超出预算')
    selectors, used, tables, errors = {}, set(), [], []
    for key, body in selector_records:
        try:
            key = _name(key)
            require(key not in selectors, '选择器标识重复')
            selectors[key] = body
        except ValueError as exc:
            errors.append(str(exc))
    seen_safe = False
    rejected = []
    for key, data in records:
        name, index = None, None
        try:
            require(type(key) is str and len(key) <= 512, '规则键无效')
            parts = json.loads(key)
            require(type(parts) is list and len(parts) == 3, '规则键无效')
            tag, kind, raw_name = parts
            require(tag == 'RULE' and type(data) is dict, '规则记录无效')
            if kind not in ('SAFE', 'TRACK'):
                continue
            # NORMAL 是未选用的规则模板，独立选择器若未能绑定仍会报告。
            if data.get('ruleState') == 'NORMAL':
                continue
            name = _name(raw_name)
            ctx = data['ruleContext']
            if kind == 'TRACK':
                if data.get('ruleState') == 'DEFAULT':
                    tracks = ctx['track']['content']
                    if len(tracks) == 1:
                        lo, hi = number(tracks[0]['stroMin']), number(tracks[0]['stroMax'])
                        require(0 < lo <= hi, '线宽规则无效')
                        board.rules.update(min_width=lo, max_width=hi)
                    else:
                        board.unknown.add('分层线宽规则待核对')
                continue
            seen_safe = True
            rows = ctx['safeSpacing']
            require(data.get('ruleState') == 'DEFAULT' and type(ctx) is dict and ctx.get('isForAll') == 'ALL'
                    and not any(k in ctx or k in data for k in ('selector', 'selectorId', 'layers', 'layerId', 'nets'))
                    and type(rows) is list and 1 <= len(rows) <= 32, '间距规则状态或适用范围待核对')
            for index, row in enumerate(rows):
                require(type(row) is dict and type(row.get('isOpen')) is bool, '间距规则开关不明')
                if not row['isOpen']:
                    continue
                require(len(tables) < 32 and row.keys() <= {'content', 'isOpen', 'selector', 'selectorId',
                        'layers', 'layerId', 'name', 'id', 'columnNames'}, '间距规则行超限或含未知范围')
                require(row.get('columnNames', []) == [], '存在未映射的原生矩阵列名')
                # 旧原生 ALL 单表用 layerId=1 作代表行，不是仅顶层约束。
                # 自定义逐层表或含选择器的表必须逐层验证覆盖范围。
                if (len(rows) == 1 and row.get('columnNames') == [] and type(row.get('layerId')) is int
                        and row['layerId'] == 1 and not row.keys() & {'selector', 'selectorId', 'layers'}):
                    row = {k: v for k, v in row.items() if k != 'layerId'}
                ls, nets = _scope(row, selectors, used, board.layers)
                block, uniform = _table(row, spec)
                tables.append(dict(name=name, row=index, layers=ls, nets=nets, matrix=block,
                                   unmodeled_tail_rows=len(row['content'])-len(block),
                                   uniform=uniform, selector_id=row.get('selectorId')))
        except (ValueError, KeyError, IndexError, TypeError, OverflowError, RecursionError) as exc:
            errors.append(str(exc)[:160] if type(exc) is ValueError else '规则键、字段或矩阵无效')
            if len(rejected) < 32:
                rejected.append(dict(rule=name, row=index, reason=errors[-1]))
    if set(selectors) != used:
        errors.append('存在未解析的 RULE_SELECTOR')
    if not (seen_safe or errors or spec):
        return
    for layer in board.layers:
        bases = [t for t in tables if not t['nets'] and layer in t['layers']]
        if len(bases) != 1:
            errors.append(f'层 {layer} 间距基准缺失或冲突')
    if errors:
        board.unknown.add('不支持的安全间距矩阵')
        board.unknown.update(errors[:8])
    max_gap = max((v for t in tables for row in t['matrix'] for v in row), default=0) if not errors else 0
    board.rules['spacing'] = dict(unit='mil', profile=spec, tables=tables, resolved=not errors,
                                  errors=errors[:16], rejected=rejected, max_mil=max_gap)
    if not errors and not spec and len(tables) == 1:
        t = tables[0]
        board.rules.update(name=t['name'], trace_gap=t['matrix'][0][0], clearance=t['uniform'])


def resolve(spacing, a, b, layers, fallback, source='default', explicit=False):
    """返回最严适用阈值及来源。a/b 为 (对象类型, 网络名)。"""
    default = dict(limit_mil=fallback, source=source, layer=min(layers), resolved=not spacing and fallback is not None)
    if spacing and not spacing['resolved']:
        default['rejected'] = spacing['rejected'][:1]
    if not spacing or not spacing['resolved']:
        return default
    kinds = [a[0], b[0]]
    spec = spacing['profile']
    indices = spec['indices'] if spec else {}
    if 'pth' not in indices:
        kinds = ['pad' if k == 'pth' else k for k in kinds]
    if spec and any(k not in indices for k in kinds):
        return default
    best = None
    for t in spacing['tables']:
        if t['nets'] and not (a[1] in t['nets'] or b[1] in t['nets']):
            continue
        common = layers.intersection(t['layers'])
        if not common:
            continue
        if spec:
            i, j = sorted((indices[k] for k in kinds), reverse=True)
            gap = t['matrix'][i][j]
            cell = [i, j]
        elif kinds == ['trace', 'trace']:
            gap, cell = t['matrix'][0][0], [0, 0]
        else:
            gap, cell = t['uniform'], None
        if best is None or gap > best['limit_mil']:
            best = dict(limit_mil=gap, source='SAFE', rule=t['name'], row=t['row'], cell=cell,
                        layer=min(common), selector_id=t['selector_id'], selector_nets=t['nets'], resolved=True,
                        mapping=spec['source'] if spec else '均匀铜区')
    if best is None:
        return default
    if explicit and fallback > best['limit_mil']:
        return dict(default, resolved=True, native=best)
    return best


def evaluate(params: dict) -> dict:
    """纯字典单次查询。rules 为原生 RULE 的 {id,body} 列表，a/b 为 {kind,net}。"""
    require(type(params) is dict and params.keys() <= {'rules', 'selectors', 'spacing_profile', 'layers',
            'layer', 'a', 'b'}, '间距查询字段无效')
    layers = params.get('layers', [1, 2])
    require(type(layers) is list and 1 <= len(layers) <= 32
            and all(type(k) is int and 0 < k < 10000 for k in layers)
            and len(set(layers)) == len(layers) and type(params.get('layer')) is int
            and params['layer'] in layers, '层范围无效')
    board = SimpleNamespace(layers=tuple(layers), rules={}, unknown=set())

    def records(key):
        rows = params.get(key, [])
        require(type(rows) is list and len(rows) <= 512 and
                all(type(r) is dict and r.keys() == {'id', 'body'} for r in rows), '规则记录无效')
        return [(r['id'], r['body']) for r in rows]

    def obj(key):
        row = params.get(key)
        require(type(row) is dict and row.keys() == {'kind', 'net'}
                and row['kind'] in ('trace', 'pad', 'via', 'pth', 'fill'), '铜对象无效')
        return row['kind'], _name(row['net'])

    read_rules(records('rules'), board, params.get('spacing_profile'), records('selectors'))
    spacing = board.rules.get('spacing')
    hit = resolve(spacing, obj('a'), obj('b'), {params['layer']}, None, 'unknown')
    ok = bool(spacing and hit['resolved'] and not board.unknown)
    return dict(status='RESOLVED' if ok else 'UNVERIFIED', authorized=False,
                limit_mm=hit['limit_mil']*MM if ok else None, evidence=hit,
                unknown=sorted(board.unknown) or ([] if ok else ['缺少适用的对象间距证据']))
