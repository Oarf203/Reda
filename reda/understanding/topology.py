"""Z13–16 仅从输入的几何和标识重建电气连接，结果不是布线或电气合格证明。

reconstruct 的输入行以 page 字符串区分页面/层次实例，行号均为各自数组的零基下标。
* segments: a,b 为 [x,y]，net 为页内标量声明，group 仅供追溯。零段不导电。
  bus=true 的主干即使没有网名也禁作标量导线。
* junctions: point 明确接通，矢量候选圆点须带 confirmed=false。四向交叉无论
  切成二、三、四段，未明确接通时仅沿无歧义共线方向延续。普通 T 接直接相连。
  仅提供形状、置信度或候选标记的记录须另有 confirmed=true 才视作明确点。
* labels: text,point,scope。local/page/sheet 限本页，global/project 显式跨页。
  port/hierarchical 需双方 target_page 互指。unknown 不参与确定连接。
  D[3:0] / D[0..3] 展开为独立成员，没有分支映射不能据此连接单个引脚。
* pins: ref,pin,point。显示名 name 不参与配对。允许附加 nc=true 明示未连接。
  evidence=inferred 仅输出命中线段供复核，禁止提升为确定的网表分配。

bounds.lower/upper 均为非零标量线段的连通分区。前者为确定关系，后者为所有
候选同时成立时的保守包络，未必能同时实现。候选不会反向影响 nets 或 pins。
所有坐标按输入单位精确处理，不吸附。超限或输入结构非法时不输出局部推断。
"""
from collections import Counter, defaultdict
import re

from .topo_geometry import MAX_CONTACTS, Partition, connect, display, point, scan
from .topo_netlist import MAX_ROWS, Diagnostics, bus_token, compare, field, identity, placeholder

__all__ = ['reconstruct', 'compare']

_LOCAL = {'local', 'page', 'sheet'}
_GLOBAL = {'global', 'project'}
_PORT = {'port', 'hierarchical'}
_RANGE = re.compile(r'([^\[\]<>]+)(?:\[([0-9]{1,6})(?::|\.\.)([0-9]{1,6})\]'
                    r'|<([0-9]{1,6}):([0-9]{1,6})>)')


def _bus(text):
    if not bus_token(text):
        return None
    match = _RANGE.fullmatch(text)
    if not match:
        return []  # 疑似总线，不退化为可直接连接的标量
    base, a, b, c, d = match.groups()
    first, last = int(a or c), int(b or d)
    if abs(first-last) >= 256:
        raise ValueError('LIMIT 单条总线超过 256 位')
    step = 1 if first <= last else -1
    return [f'{base}[{i}]' for i in range(first, last+step, step)]


def _rows(data):
    if type(data) is not dict:
        raise ValueError('需要原理图对象')
    total = 0
    rows = {}
    for key in ('segments', 'labels', 'junctions', 'pins'):
        group = data.get(key, [])
        if type(group) is not list or len(group) + total > MAX_ROWS:
            raise ValueError(f'LIMIT 四种记录合计不得超过 {MAX_ROWS} 条，且必须为列表')
        total += len(group)
        for i, row in enumerate(group):
            if type(row) is not dict:
                raise ValueError(f'{key}[{i}] 需要对象')
            field(row.get('page'), 'page')
            if type(row.get('confirmed', True)) is not bool:
                raise ValueError(f'{key}[{i}] confirmed 必须为布尔值')
            if key == 'segments' and row.get('confirmed') is False:
                # 分区只定义在已给定的导体上。导体本身存疑时不能交付局部网表。
                raise ValueError(f'UNCONFIRMED_SEGMENT segments[{i}] 导线本身未确认')
        rows[key] = group
    return rows


def _place(row):
    return row['page'], point(row.get('point'))


def _geometry(rows, diag):
    wires, zero, anchors, dots = {}, [], set(), set()
    for i, row in enumerate(rows['segments']):
        page = row['page']
        a, b = point(row.get('a')), point(row.get('b'))
        if type(row.get('bus', False)) is not bool:
            raise ValueError('bus 必须为布尔值')
        for key in ('net', 'group'):
            if key in row and row[key] != '':
                field(row[key], key)
        if a == b:
            diag.flag(f'ZERO_LENGTH segments[{i}] 仅保留点和网名，不建立连接')
            zero.append(dict(segment=i, page=page, point=display(a), net=row.get('net'),
                             group=row.get('group')))
        else:
            wires[i] = page, a, b
            anchors.update(((page, a), (page, b)))
    for kind in ('labels', 'pins', 'junctions'):
        for row in rows[kind]:
            anchors.add(_place(row))
    for i, row in enumerate(rows['junctions']):
        explicit = (row.get('kind', 'junction') == 'junction'
                    and 'confidence' not in row and row.get('candidate', False) is False)
        confirmed = row.get('confirmed', explicit)
        if confirmed:
            dots.add(_place(row))
        else:
            diag.flag(f'UNCONFIRMED_JUNCTION junctions[{i}] 候选圆点未证实')
    hits, pairs = scan(wires, sorted(anchors), dots)
    # 同一点被许多标签/引脚引用时也计入预算，避免重复遍历高扇出节点。
    if sum(len(hits[_place(row)]) for k in ('labels', 'pins', 'junctions')
           for row in rows[k]) > MAX_CONTACTS:
        raise ValueError('LIMIT 重复点线查询超限')
    for i, row in enumerate(rows['junctions']):
        if len(hits[_place(row)]) < 2:
            diag.flag(f'ORPHAN_JUNCTION junctions[{i}] 未命中至少两条非零线段')
    return wires, zero, dots, hits, pairs


def _declarations(rows, wires, hits, diag):
    """先区分总线和标量，避免总线主干把不同位的支线短接。"""
    buses, excluded, declarations = [], set(), []
    bits = 0
    for source in ('segments', 'labels'):
        explicit = excluded.copy()
        for i, row in enumerate(rows[source]):
            if source == 'segments':
                if i not in wires or not (row.get('net') or row.get('bus')):
                    continue
                name, scope, target, ids = row.get('net', ''), 'page', None, [i]
            else:
                name = field(row.get('text'), 'text')
                scope = field(row.get('scope', 'unknown'), 'scope')
                if row.get('binding', 'exact') != 'exact' or row.get('confirmed') is False:
                    scope = 'unknown'
                target = row.get('target_page')
                if target is not None:
                    field(target, 'target_page')
                ids = hits[_place(row)]
                if not ids:
                    diag.flag(f'LABEL_OFF_WIRE labels[{i}] 标签未命中非零导线')
            if placeholder(name):
                diag.flag(f'UNKNOWN_NET {source}[{i}] 网名为未知占位符')
                if not row.get('bus'):
                    continue
            members = _bus(name)
            if members is None and source == 'segments' and row.get('bus'):
                members = []
            if members is None:
                declarations.append((source, i, name, scope, row['page'], target, ids))
                continue
            bits += len(members)
            if bits > 4096:
                raise ValueError('LIMIT 总线展开合计超过 4096 位')
            # 在 T 接或交叉上无法选定哪根是总线时，隔离所有命中线段。
            # 已有明确主干的情况保留支线，交给 connect 判断接触关系。
            if not explicit.intersection(ids):
                excluded.update(ids)
            buses.append(dict(source=source, index=i, page=row['page'], text=name,
                              scope=scope, members=members, segments=sorted(ids)))
            diag.flag(f'BUS_UNRESOLVED {source}[{i}] 总线未提供逐位连接证据')
    groups = {(rows['segments'][i]['page'], rows['segments'][i]['group'])
              for i in excluded if rows['segments'][i].get('group')}
    excluded.update(i for i in wires
                    if (wires[i][0], rows['segments'][i].get('group')) in groups)
    return buses, excluded, declarations


def _names(declarations, lower, upper, diag):
    """先收集每个物理连通组的名称，再决定哪些远端同名标签可以合并。"""
    physical = defaultdict(set)
    named = defaultdict(list)
    possible = defaultdict(list)
    by_text = defaultdict(list)
    uncertain = set()
    ports = defaultdict(list)
    label_ids = {}
    for source, i, name, scope, page, target, ids in declarations:
        if not ids:
            continue
        roots = {lower.root(j) for j in ids if j in lower.parent}
        certain = len(roots) == 1 and all(j in lower.parent for j in ids)
        if not certain:
            diag.flag(f'AMBIGUOUS_LABEL {source}[{i}] 无唯一标量导线')
        by_text[name].extend(sorted(roots))
        if scope in _LOCAL:
            key = ('page', page, name)
        elif scope in _GLOBAL:
            key = ('global', name)
        elif scope in _PORT and target and target != page:
            key = ('port', min(page, target), max(page, target), name)
        else:
            diag.flag(f'UNKNOWN_SCOPE {source}[{i}] 作用域或目标页未确认')
            uncertain.add(name)
            continue
        possible[key].extend(sorted(roots))
        if certain:
            root = next(iter(roots))
            if key[0] == 'port':
                ports[key].append((page, root, i))
                continue
            physical[root].add(name)
            named[key].append(root)
            if source == 'labels':
                label_ids[i] = root

    for key, entries in ports.items():
        # 互指且每一端唯一。不能用另一页同名但没有明确指向的标签补全端口。
        if len({page for page, _, _ in entries}) != 2 or len({r for _, r, _ in entries}) != 2:
            diag.flag('UNPAIRED_PORT 跨页端口缺少唯一且相互指向的对端')
            continue
        for _, root, i in entries:
            physical[root].add(key[-1])
            named[key].append(root)
            label_ids[i] = root
    for name in sorted(uncertain):
        upper.join(by_text[name])
    for ids in possible.values():
        upper.join(ids)
    # 冲突组绝不能把两个本来独立的同名标签族串起来。
    for root, names in physical.items():
        if len(names) > 1:
            diag.flag(f'CONFLICTING_NET segments[{root}] 同一导体出现多个网名', fail=True)
    for entries in named.values():
        lower.join(root for root in entries if len(physical[root]) == 1)
    names, labels = defaultdict(set), defaultdict(list)
    for root, texts in physical.items():
        names[lower.root(root)].update(texts)
    for i, root in label_ids.items():
        labels[lower.root(root)].append(i)
    return names, labels


def _nets(rows, wires, lower, names, labels, diag):
    nets, lookup = [], {}
    counts = Counter(name for texts in names.values() if len(texts) == 1 for name in texts)
    for ids in lower.groups():
        root = lower.root(ids[0])
        pages = sorted({wires[i][0] for i in ids})
        texts = sorted(names[root])
        name = texts[0] if len(texts) == 1 else None
        if not texts:
            diag.flag(f'UNNAMED_NET segments[{ids[0]}] 无确定网名')
        if name and counts[name] > 1:
            # 同名局部网导出到扁平网表时需区分页，防止比较器或下游按名称误合并。
            name = f'{pages[0]}::{name}'
            if len(name) > 256 or name in counts:
                name = None
                diag.flag('AMBIGUOUS_NAME 局部网限定名过长或与原名冲突')
        groups = sorted({rows['segments'][i]['group'] for i in ids
                         if rows['segments'][i].get('group')})
        item = dict(id=f'N{ids[0]}', name=name, names=texts, pages=pages, groups=groups,
                    segments=ids, labels=labels[root], pins=[])
        nets.append(item)
        lookup[root] = item
    flat = Counter(item['name'] for item in nets)
    for item in nets:
        if item['name'] and flat[item['name']] > 1:
            item['name'] = None
            diag.flag(f"AMBIGUOUS_NAME {item['id']} 作用域无法唯一限定")
    return nets, lookup


def _pins(rows, hits, lower, lookup, diag):
    keys = [identity(row) for row in rows['pins']]
    counts = Counter(keys)
    pins = []
    for i, (row, (ref, pin)) in enumerate(zip(rows['pins'], keys)):
        ids = hits[_place(row)]
        roots = {lower.root(j) for j in ids if j in lower.parent}
        nc = row.get('nc', False)
        if type(nc) is not bool:
            raise ValueError('nc 必须为布尔值')
        item = dict(ref=ref, pin=pin, net=None)
        if row.get('name'):
            item['name'] = field(row['name'], 'name')
        if counts[ref, pin] > 1:
            diag.flag(f'DUPLICATE_PIN pins[{i}] 物理引脚重复，未覆盖或归并', fail=True)
        elif row.get('confirmed') is False or row.get('evidence', 'annotation') != 'annotation':
            diag.flag(f'UNCONFIRMED_PIN pins[{i}] 引脚归属仅为候选')
            item['candidate_segments'] = sorted(ids)
        elif nc and ids:
            diag.flag(f'CONNECTED_NC pins[{i}] 明示未连接的引脚命中导线', fail=True)
        elif nc:
            item.update(net='', nc=True)
        elif not ids:
            diag.flag(f'PIN_OFF_WIRE pins[{i}] 引脚未命中非零导线')
        elif len(roots) != 1 or any(j not in lower.parent for j in ids):
            diag.flag(f'AMBIGUOUS_PIN pins[{i}] 无唯一标量网络')
            item['candidate_segments'] = sorted(ids)
        else:
            net = lookup[next(iter(roots))]
            item['net'] = net['name']
            net['pins'].append(dict(ref=ref, pin=pin))
        pins.append(item)
    return pins


def reconstruct(data: dict) -> dict:
    """返回 JSON 字典。net=null 表示未知，不可用空名、组号或候选补全。

    status=pass 只表示输入范围内重建无未决项。跨来源一致性须另用 compare。
    资源上限见 topo_geometry 及 topo_netlist，超限时 bounds=null。
    """
    diag = Diagnostics()
    try:
        rows = _rows(data)
        if (data.get('issues') or data.get('truncated')
                or data.get('status') in ('unknown', 'unverified', 'fail')):
            diag.flag('UPSTREAM 输入含未解决的诊断或已截断')
        wires, zero, dots, hits, pairs = _geometry(rows, diag)
        buses, excluded, declarations = _declarations(rows, wires, hits, diag)
        scalar = wires.keys() - excluded
        lower, candidates = connect(wires, hits, dots, pairs, scalar)
        upper = Partition(scalar)
        for group in lower.groups():
            upper.join(group)
        for candidate in candidates:
            upper.join(candidate['segments'])
        names, labels = _names(declarations, lower, upper, diag)
        for candidate in candidates:
            ids = candidate['segments']
            candidate['unresolved'] = len({lower.root(j) for j in ids}) > 1
            if candidate['unresolved']:
                kind = candidate['kind'].upper()
                diag.flag(f'AMBIGUOUS_{kind} segments[{ids[0]}] 交叉或重叠仅作候选')
        nets, lookup = _nets(rows, wires, lower, names, labels, diag)
        pins = _pins(rows, hits, lower, lookup, diag)
        if not nets:
            diag.flag('NO_NET 没有可重建的标量导线')
        if not pins:
            diag.flag('NO_PINS 无引脚证据，不能核验网表')
        possible = upper.groups()
        bounds = dict(lower=[net['segments'] for net in nets], upper=possible,
                      min_nets=len(possible), max_nets=len(nets))
        return dict(**diag.report(), nets=nets, pins=pins, bounds=bounds,
                    candidates=candidates, zero_length=zero, buses=buses)
    except ValueError as exc:
        return dict(status='unverified', issues=[f'INVALID_INPUT {exc}'], nets=[], pins=[],
                    bounds=None, candidates=[], zero_length=[], buses=[])
