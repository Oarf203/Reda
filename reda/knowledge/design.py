"""X-06..11: bounded, offline design review. No source here grants approval.

All sections are optional; see example(). Numbers use the units in their keys;
a scalar is a point and [min, max] is a closed interval, including output_w.
confirmed accepts field names or answers; only typed values are compared.
isolation and interface specify exact design attributes. Raw wish text is a
draft, not an acceptance limit. depends_on means *required before startup*,
not ordinary signal flow. Schematic pins follow hardware_ir's "ref.pin" keys.

parts[].supply is one observation or a list (source, topology, actual_v,
output_v, pins). Only direct uses the battery range. supply_v remains the
voltage across the device. Part and datasheet pins map numbers to functions,
pads are pad IDs. as_of and offer valid_from/valid_until are ISO calendar
dates, inclusive. tiers are {min_qty, unit_cny} at the packed order size.
"""
from collections import defaultdict
from datetime import date
from decimal import Decimal
from hashlib import sha256
from math import isfinite
import re

from reda.requirements import LABELS, parse
from . import relations


def example():
    """Synthetic inputs, deliberately containing counterexamples and gaps."""
    return {
        'text': '做一台48W逆变器，输入电压10～15V。',
        'confirmed': {'input_v': [10, 15], 'isolation': True},
        'requirements': {'output_w': 48},
        'references': [
            {'id': 'A', 'input_v': [12, 16], 'output_w': [0, 60], 'isolation': True},
            {'id': 'B', 'input_v': [9, 16], 'output_w': [0, 60], 'isolation': True},
        ],
        'blocks': [
            {'id': 'bias', 'provides': ['VDD'], 'depends_on': ['control']},
            {'id': 'control', 'requires': ['VDD', 'RESET'], 'depends_on': ['bias']},
        ],
        'parts': [{
            'ref': 'U2', 'mpn': 'DEMO-A', 'package': 'SO8', 'supply_v': [3, 3.6],
            'datasheet': {'mpn': 'DEMO-A', 'package': 'SO8', 'recommended_v': [3.3, 5]},
            'quantity': 80, 'deadline_days': 14, 'budget_cny': 120, 'lifecycle': 'active',
            'offers': [
                {'vendor': 'A', 'mpn': 'DEMO-A', 'stock': 200, 'lead_days': 5,
                 'unit_cny': 0.95, 'moq': 200},
                {'vendor': 'B', 'mpn': 'DEMO-A', 'stock': 100, 'lead_days': 7,
                 'unit_cny': 1.2, 'pack': 10},
            ],
        }],
        'schematic': {
            'intent': {'pins': {'U2.1': 'RESET', 'U3.4': 'RESET'}},
            'nets': {'RESET': ['U2.1', 'U3.4']},
            'pages': {'U2': 'control', 'U3': 'bias'}, 'ports': {'RESET': ['control']},
        },
    }


def _check(ok):
    if not ok:
        raise ValueError('invalid_design_input')


def _obj(value, limit=64):
    _check(type(value) is dict and len(value) <= limit)
    return value


def _list(value, limit):
    _check(type(value) is list and len(value) <= limit)
    return value


def _name(value):
    _check(type(value) is str and 0 < len(value) <= 80 and value == value.strip()
           and value.isprintable())
    return value


def _names(values, limit=64):
    items = {_name(x) for x in _list(values, limit)}
    _check(len(items) == len(values))
    return items


def _index(items, key, limit):
    rows = {_name(_obj(item).get(key)): item for item in _list(items, limit)}
    _check(len(rows) == len(items))
    return dict(sorted(rows.items()))


def _key(*names):
    # No list positions: IDs survive sorting, new quotes and unrelated edits.
    return sha256('\0'.join(names).encode()).hexdigest()[:16]


def _brief(names):
    items = sorted(names)
    return '、'.join(items[:4]) + (f' 等{len(items)}项' if len(items) > 4 else '')


def _number(v):
    _check(type(v) in (int, float) and abs(v) <= 10**9 and isfinite(v))
    return v


def _window(v):
    if type(v) is not list:
        v = [v, v]
    _check(len(v) == 2 and _number(v[0]) <= _number(v[1]))
    return tuple(v)


def _row(key, title, rules, status, level, reason, follow, subjects,
         risk='high', cost=1, **extra):
    return dict(id='design.' + key, title=title, rules=rules, status=status,
                level=level, reason=reason, next=follow, subjects=sorted(set(subjects))[:12],
                risk=risk, cost=cost, **extra)


# Only comparable dimensions participate. No inference of tolerances or units
# from a model name, title, quoted wattage, or a maximum rating.
_UNITS = dict(input_v='V', output_v='V', output_w='W', output_hz='Hz',
              temp_c='℃', battery_v='V', charge_ma='mA')
_LABEL = dict(LABELS, temp_c='环境温度', isolation='隔离', interface='接口',
              load_range='负载', power_boundary='功率口径', function='功能',
              protection='保护条件', unparsed='待解释条件')
_PRIORITY = ('power_boundary', 'isolation', 'input_v', 'load_range', 'function',
             'interface', 'protection', 'battery_v', 'cells', 'output_w',
             'output_v', 'output_hz', 'temp_c', 'charge_ma', 'board_mm')


def _conditions(record):
    out = {}
    for field in _UNITS:
        if field in record:
            out[field] = _window(record[field])
            if field in ('output_w', 'output_hz', 'charge_ma'):
                _check(out[field][0] >= 0)
    if 'isolation' in record:
        _check(type(record['isolation']) is bool)
        out['isolation'] = record['isolation']
    if 'interface' in record:
        out['interface'] = _name(record['interface'])
    return out


def _difference(field, need, actual):
    if field in _UNITS:
        if actual[0] <= need[0] <= need[1] <= actual[1]:
            return None
        witness = need[0] if need[0] < actual[0] else need[1]
        return f'{_LABEL[field]} {witness}{_UNITS[field]} 不在 {actual[0]}～{actual[1]}{_UNITS[field]} 内'
    if need != actual:
        return f'{_LABEL[field]}要求 {need}，申报 {actual}'
    return None


def _separates(field, a, b):
    if field in _UNITS:
        return a[1] < b[0] or b[1] < a[0]
    return a != b


def _questions(text, known, refs):
    _check(type(text) is str and 0 < len(text) <= 8000)
    draft = parse(text)
    pending = {p['field']: p['question'] for p in draft['pending']}
    conflicts = {p['field']: p for p in draft['conflicts']}
    fields = draft['fields']
    if re.search(r'高速|USB|DDR|HDMI|以太网|PCIe', text, re.I):
        pending['interface'] = '接口具体协议、代际和目标数据率是什么？'
    if re.search(r'户外|工业|车载|高温|低温', text):
        pending['temp_c'] = '板子工作环境的最低、最高温度各是多少℃？'
    if 'power_boundary' in pending:
        watts = fields.get('output_w', {}).get('value')
        target = f'{watts} W' if type(watts) in (int, float) else '额定功率'
        pending['power_boundary'] = f'{target} 指逆变器交流端还是下游负载端？辅助用电计入哪一侧？'
    if 'load_range' in pending:
        pending['load_range'] = '负载类型、持续功率和启动峰值（含持续时间）分别是多少？'
    if 'isolation' in pending:
        pending['isolation'] = '输入输出是否需要隔离，保护和耐压条件是什么？'
    if 'input_v' in fields and fields['input_v']['operator'] != 'range':
        pending['input_v'] = '所述输入是标称值还是极限值？请给出带载最低和最高输入电压。'

    # A disjoint pair cannot both cover a point answer. Count only surviving
    # pairs with explicit domains; don't invent probabilities for missing data.
    ranked = []
    for key, question in pending.items():
        if key in known:
            continue
        values = [r[key] for r in refs if key in r]
        splits = sum(_separates(key, a, b) for i, a in enumerate(values) for b in values[:i])
        priority = _PRIORITY.index(key) if key in _PRIORITY else len(_PRIORITY)
        rank = (key not in conflicts, -splits, priority, key)
        ranked.append((rank, key, question))
    for (_, negative, _, _), key, question in sorted(ranked)[:3]:
        label = _LABEL.get(key, '设计条件')
        reason = f'许愿中尚未确定{label}，不能作为筛选依据。'
        if key in conflicts:
            reason = label + '：' + conflicts[key]['reason'] + '，不能任选一项。'
        if negative:
            reason += f'有 {-negative} 对候选在此条件上不相交，可据此缩小检索范围。'
        yield _row('ask.' + key, '确认' + label, [2, 3], 'conflict' if key in conflicts else 'unknown',
                   'decision', reason, question, ['wish', key],
                   'high' if key in conflicts or negative or key in _PRIORITY[:9] else 'medium',
                   question=question, action='ask_requirement')


def _review_wish(data):
    confirmed = data.get('confirmed', {})
    if type(confirmed) is list:
        known = _names(confirmed)
        confirmed = {}
    else:
        known = set()
        for key, answer in _obj(confirmed).items():
            if answer is None or answer == '':
                continue
            if type(answer) is str:
                if _name(answer).casefold() in ('待定', '未知', '待确认', 'unknown'):
                    continue
            elif type(answer) is list:
                if key == 'board_mm':
                    _check(len(answer) == 2 and all(_number(v) > 0 for v in answer))
                else:
                    _window(answer)
            elif type(answer) is not bool:
                _number(answer)
            known.add(_name(key))
        # Free text can settle the user's question without being usable as a
        # numeric range. Do not silently parse units or treat it as evidence.
        confirmed = {k: confirmed[k] for k in known
                     if k == 'interface' or type(confirmed[k]) is not str}
    req = _obj(data.get('requirements', {}))
    need, explicit = _conditions(req), _conditions(confirmed)
    conflicts = {k for k in need.keys() & explicit.keys() if need[k] != explicit[k]}
    need.update(explicit)
    for field in sorted(conflicts):
        del need[field]
        yield _row('requirement.' + field, '结构化需求与确认值不一致', [2, 3], 'conflict',
                   'decision', f'{_LABEL[field]} 在需求与确认表中取值不同，暂停按此项筛选。',
                   '核实需求版本与量纲，统一两处取值后再比较参考设计。', [field], action='ask_requirement')
    surviving = []
    for rid, ref in _index(data.get('references', []), 'id', 24).items():
        cap = _conditions(ref)
        missing = need.keys() - cap.keys()
        diff = [s for k in sorted(need.keys() & cap.keys()) if (s := _difference(k, need[k], cap[k]))]
        reason = '；'.join(diff)
        if not diff:
            surviving.append(cap)
        if conflicts:
            reason += ('；' if reason else '') + '存在未解决的需求冲突。'
        elif not need:
            reason = '未给出可比较的结构化需求，标题相似不能支持迁移。'
        elif missing:
            reason += ('；' if reason else '') + '缺少' + _brief(_LABEL[k] for k in missing) + '的适用条件。'
        status = 'refuted' if diff else ('unknown' if reason else 'conditional')
        yield _row('reference.' + _key(rid), '参考设计直接迁移范围', [2, 3, 65], status, 'conditional',
                   f'{rid}：' + (reason or f'所填 {len(need)} 项范围覆盖需求，未核对原文与组合工况。'),
                   '排除直接照搬，按越界工况重新检索。' if diff else '核对同版原文的测试条件、降额和组合工况。',
                   [rid, *need], 'high' if diff else 'medium', action='search_reference')
    if 'text' in data:
        yield from _questions(data['text'], known | need.keys(), surviving)


def _blocks(items):
    blocks = _index(items, 'id', 64)
    dependencies, sources = {}, defaultdict(set)
    for name, block in blocks.items():
        dependencies[name] = _names(block.get('depends_on', []))
        for signal in _names(block.get('provides', [])):
            sources[signal].add(name)
    if not blocks:
        yield _row('startup.empty', '缺少功能框图', [1, 3], 'unknown', 'decision',
                   '未列出功能块，无法检查启动依赖。', '列出供电、控制、接口及其启动前置条件。',
                   ['blocks'], action='select_topology')
        return
    for name, block in blocks.items():
        missing = dependencies[name] - blocks.keys()
        if missing:
            yield _row('startup.missing.' + _key(name), '启动依赖未定义', [1, 52], 'unknown', 'conditional',
                       f'{name} 的前置块 {_brief(missing)} 不在框图内。',
                       '补充外部源或修正依赖名称，核对上电顺序。', [name, *missing], action='select_topology')
        for signal in sorted(_names(block.get('requires', []))):
            drivers = sources[signal] - {name}
            if len(drivers) == 1:
                continue
            reason = '没有声明外部来源' if not drivers else '存在多个候选来源：' + _brief(drivers)
            yield _row('signal.' + _key(name, signal), '功能块输入来源待定', [1, 52], 'unknown',
                       'verification', f'{name} 需要 {signal}，{reason}。',
                       '标明实际驱动块；若为共享总线，核对仲裁、上拉与使能状态。',
                       [name, signal, *drivers], action='plan_schematic')

    # Remove ready layers first. A blocked consumer is not necessarily on a
    # cycle: only mutually reachable prerequisites form a startup deadlock.
    remaining, layers = set(blocks), []
    while remaining:
        ready = {n for n in remaining if dependencies[n] <= blocks.keys() - remaining}
        if not ready:
            break
        layers.append(ready)
        remaining -= ready
    if not remaining and len(layers) > 1:
        flow = ' → '.join(_brief(layer) for layer in layers[:5])
        yield _row('startup.order', '声明的启动先后关系', [1, 52], 'conditional', 'conditional',
                   f'按前置关系分 {len(layers)} 批：{flow}。仅为逻辑顺序，不含电压建立时间。',
                   '按器件时序表核对各批电源稳定、复位释放和时钟有效窗口。',
                   blocks, 'medium', action='select_topology')
    reach = {}
    for n in remaining:
        seen, todo = set(), [n]
        while todo:
            step = todo.pop()
            new = (dependencies[step] & remaining) - seen
            seen.update(new)
            todo.extend(new)
        reach[n] = seen
    for n in sorted(remaining):
        if n not in reach[n]:
            continue
        cycle = sorted(m for m in reach[n] if n in reach[m])
        if n == cycle[0]:
            yield _row('startup.cycle.' + _key(*cycle), '启动前置条件相互等待', [1, 3, 52],
                       'conflict', 'conditional', f'{_brief(cycle)} 互为启动前提，按声明不存在先启动的块。',
                       '核对冷启动供电及默认使能，分开运行反馈与真正的启动前提。',
                       cycle, action='select_topology')


def _rail(part):
    """Resolve pin voltage from declarations, never from a wish or net name alone."""
    observations = part.get('supply', [])
    if type(observations) is dict:
        observations = [observations]
    evidence, modes, ranges = [], set(), set()
    nets = defaultdict(set)

    def record(source, mode='unknown', voltage=None, pins=None):
        _check(mode in ('direct', 'regulated', 'unknown'))
        item = dict(source=_name(source), topology=mode)
        if mode != 'unknown':
            modes.add(mode)
        if voltage is not None:
            interval = _window(voltage)
            item['actual_v'] = list(interval)
            ranges.add(interval)
        if pins is not None:
            item['pins'] = {_name(k): _name(v) for k, v in _obj(pins, 32).items()}
            for pin, net in item['pins'].items():
                nets[pin].add(net)
        evidence.append(item)

    if 'supply_v' in part:
        _check(part['supply_v'] is not None)
        record(part.get('supply_source', 'supply_v'), voltage=part['supply_v'])
    for entry in _list(observations, 8):
        _check(not _obj(entry).keys() - {'source', 'topology', 'actual_v', 'output_v', 'pins', 'mpn'})
        mode = entry.get('topology', 'unknown')
        source = entry.get('source', 'supply')
        if 'mpn' in entry and _name(entry['mpn']) != part.get('mpn'):
            evidence.append(dict(source=_name(source), mpn=entry['mpn'], applicable=False))
            continue
        if 'output_v' in entry:
            _check(mode == 'regulated' and entry['output_v'] is not None)
        record(source, mode, entry.get('actual_v', entry.get('output_v')), entry.get('pins'))
        if 'mpn' in entry:
            evidence[-1]['mpn'] = entry['mpn']
        if 'output_v' in entry and 'actual_v' in entry:
            record(source, mode, entry['output_v'])
    if 'direct' in modes:
        for source, voltage in part['_battery'].items():
            record(source, 'direct', voltage)
    conflict = len(modes) > 1 or len(ranges) > 1 or any(len(v) > 1 for v in nets.values())
    mode = 'conflict' if conflict else next(iter(modes), 'unknown')
    voltage = None if conflict or not ranges else list(next(iter(ranges)))
    return dict(topology=mode, actual_v=voltage, evidence=evidence)


def _rail_question(ref, rail):
    if rail['actual_v'] is not None or rail['topology'] == 'conflict':
        return None
    if rail['topology'] == 'regulated':
        return f'{ref} 的稳压输出最低和最高电压各是多少 V？'
    if rail['topology'] == 'direct':
        return f'{ref} 直连的电池在带载时最低和最高电压各是多少 V？'
    return f'{ref} 直接接电池，还是由稳压电源供电？若有稳压，请提供输出范围。'


def _fit_value(key, value):
    if key == 'pins':
        return {_name(pin): _name(role) for pin, role in _obj(value, 256).items()}
    if key == 'pads':
        return sorted(_names(value, 256))
    return _name(value)


def _application(part):
    ref, sheet = part['ref'], _obj(part.get('datasheet', {}))
    rail = _rail(part)
    missing, mismatches, conflicts = [], [], []
    for item in (part, sheet):
        if 'mpn' in item:
            _name(item['mpn'])
    bound = 'mpn' in part and part['mpn'] == sheet.get('mpn')
    manual = {k: _name(sheet[k]) for k in ('mpn', 'revision', 'source') if k in sheet}
    checks = dict(mpn='conditional' if bound else 'unknown')
    if not bound:
        missing.append('完整订货号匹配的手册')
    expected = _name(part['datasheet_revision']) if 'datasheet_revision' in part else None
    checks['revision'] = 'unknown'
    if bound and expected and sheet.get('revision') and expected != sheet['revision']:
        conflicts.append(f"手册修订 {sheet['revision']} 与指定版本 {expected} 不同")
        checks['revision'] = 'conflict'
        bound = False
    elif bound and 'revision' in manual and 'source' in manual:
        checks['revision'] = 'conditional'
    elif bound and (expected or manual.keys() - {'mpn'} or 'supply' in part):
        missing.append('手册修订或出处')
        if expected and 'revision' not in manual:
            bound = False
    for key, label in [('package', '封装'), ('pins', '引脚功能'), ('pads', '焊盘'), ('footprint', '封装库标识')]:
        actual = _fit_value(key, part[key]) if key in part else None
        required = _fit_value(key, sheet[key]) if key in sheet else None
        checks[key] = 'unknown'
        if not bound:
            continue
        if not actual or not required:
            if key == 'package' or key in part or key in sheet or ('supply' in part and key in ('pins', 'pads')):
                missing.append(label)
        elif actual != required:
            detail = f' {actual} 与手册 {required}' if key in ('package', 'footprint') else '与手册'
            conflicts.append(label + detail + '不同')
            checks[key] = 'conflict'
        else:
            checks[key] = 'conditional'
    if rail['topology'] == 'conflict':
        conflicts.append('供电资料不一致，需核对' + _brief(e['source'] for e in rail['evidence']))
    for key, rating, label, unit in [('supply_v', 'recommended_v', '供电', 'V'),
                                     ('temp_c', 'temp_c', '环境温度', '℃')]:
        if key == 'temp_c' and key not in part and rating not in sheet:
            continue
        need = rail['actual_v'] if key == 'supply_v' else (_window(part[key]) if key in part else None)
        limit = _window(sheet[rating]) if rating in sheet else None
        checks[key] = 'unknown'
        if key == 'supply_v' and rail['topology'] == 'conflict':
            checks[key] = 'conflict'
            continue
        if not bound:
            continue
        if limit:
            manual[rating] = list(limit)
        if not need or not limit:
            missing.append(label + '工况或推荐工作区间')
        elif need[0] < limit[0] or need[1] > limit[1]:
            bad = need[0] if need[0] < limit[0] else need[1]
            mismatches.append(f'{label} {bad}{unit} 超出所填推荐区间 {limit[0]}～{limit[1]}{unit}')
            checks[key] = 'refuted'
            if key == 'supply_v':
                rail['witness_v'] = bad
        else:
            checks[key] = 'conditional'
    status = 'refuted' if mismatches else 'conflict' if conflicts else 'unknown' if missing else 'conditional'
    findings = mismatches + conflicts + (['缺少' + _brief(missing)] if missing else [])
    if not findings:
        findings.append('所填条件相容，仅限已列项目，原文及实物仍需复核')
    if rail['actual_v'] is not None and 'supply' in part:
        low, high = rail['actual_v']
        sources = _brief({e['source'] for e in rail['evidence'] if e.get('actual_v')})
        pins = _brief({f'{ref}.{pin} 接 {net}' for e in rail['evidence']
                       for pin, net in e.get('pins', {}).items()})
        findings.append(f'{pins + "，" if pins else ""}引脚供电 {low}～{high} V（{sources}）')
    if manual.get('source'):
        findings.append(f"手册 {manual.get('mpn', '')} {manual['source']}")
    return _row('part.' + _key(ref), '器件应用条件核对', [3, 49, 52, 65], status,
                'conditional', f'{ref}：' + '；'.join(findings),
                '按完整订货号复核手册推荐工作条件和封装图，再比对同版供电网络与焊盘。',
                [ref, part.get('mpn', ref)], 'medium' if status == 'conditional' else 'high',
                cost=2, action='inspect_part_fit', checks=checks, rail=rail, manual=manual)


def _count(value, minimum=1):
    _check(type(value) is int and minimum <= value <= 10**9)
    return value


def _day(value):
    parsed = date.fromisoformat(_name(value))
    _check(parsed.isoformat() == value)
    return parsed


def _priced_inputs(part, as_of):
    """Recheck the time window on every call before any pure pricing reuse."""
    quotes = [_obj(q) for q in _list(part.get('offers', []), 16)]
    dated = as_of is not None or any('valid_from' in q or 'valid_until' in q for q in quotes)
    today = _day(as_of) if as_of is not None else date.today() if dated else None
    active, excluded = [], []
    for quote in quotes:
        reason = None
        if quote.get('mpn') != part.get('mpn'):
            # A different suffix can never be priced as a substitute.
            active.append(quote)
            continue
        if quote.get('currency', 'CNY') != 'CNY':
            reason = '币种不匹配'
        elif dated:
            start = _day(quote['valid_from']) if 'valid_from' in quote else date.min
            end = _day(quote['valid_until']) if 'valid_until' in quote else None
            if not end:
                reason = '缺有效期'
            elif start > end:
                reason = '有效期倒置'
            elif end < today:
                reason = '已过期'
            elif start > today:
                reason = '尚未生效'
        if reason:
            excluded.append(dict(source=_name(quote.get('source', quote.get('vendor', 'offers'))),
                                 reason=reason))
        else:
            active.append(quote)
    return dict(part, offers=active, excluded=excluded, as_of=today.isoformat() if today else None)


def _tier(quote, order):
    prices = {}
    if 'unit_cny' in quote:
        prices[0] = _number(quote['unit_cny'])
    for tier in _list(quote.get('tiers', []), 32):
        _check(_obj(tier).keys() == {'min_qty', 'unit_cny'})
        threshold = _count(tier['min_qty'])
        _check(threshold not in prices)
        prices[threshold] = _number(tier['unit_cny'])
    _check(all(p > 0 for p in prices.values()))
    threshold = max((n for n in prices if n <= order), default=None)
    if threshold is None:
        return None
    return Decimal(str(prices[threshold])), threshold


def _supply(part):
    ref = part['ref']
    if 'mpn' in part:
        _name(part['mpn'])
    qty = _count(part['quantity']) if 'quantity' in part else None
    deadline = _count(part['deadline_days'], 0) if 'deadline_days' in part else None
    budget = _number(part['budget_cny']) if 'budget_cny' in part else None
    _check(budget is None or budget >= 0)
    lifecycle = _name(part.get('lifecycle', 'unknown')).lower()
    choices, gaps, late, short, foreign = [], 0, 0, 0, 0
    for quote in _list(part.get('offers', []), 16):
        _obj(quote)
        if 'mpn' not in quote or 'mpn' not in part:
            gaps += 1
            continue
        if _name(quote['mpn']) != part['mpn']:
            foreign += 1
            continue
        if qty is None or not {'vendor', 'stock', 'lead_days'} <= quote.keys():
            gaps += 1
            continue
        vendor = _name(quote['vendor'])
        pack = _count(quote.get('pack', 1))
        order = ((max(_count(quote.get('moq', 1)), qty) + pack - 1) // pack) * pack
        tier = _tier(quote, order)
        if tier is None:
            gaps += 1
            continue
        price, threshold = tier
        stock = _count(quote['stock'], 0)
        lead = _count(quote['lead_days'], 0)
        if stock < order:
            short += 1
        elif deadline is not None and lead > deadline:
            late += 1
        else:
            choices.append((price * order, lead, order, vendor, _name(quote.get('source', vendor)),
                            quote.get('valid_until', ''), price, threshold))
    reasons = [item['source'] + ' 报价' + item['reason'] for item in part['excluded']]
    if foreign:
        reasons.append(f'{foreign} 条非同料号报价不计作可用替代')
    if gaps:
        reasons.append(f'{gaps} 条缺批量、料号或报价条件')
    if short or late:
        reasons.append(f'按整包起订量库存不足 {short} 条，超过交期 {late} 条')
    if lifecycle in ('eol', 'obsolete', 'nrnd', '停产', '不推荐新设计'):
        reasons.append('生命周期预警：' + lifecycle)
    elif lifecycle not in ('active', '在产'):
        reasons.append('在产状态待核实')
    risk, status = 'high', 'unknown'
    bounds = {}
    if choices:
        total, lead, order, vendor, source, expiry, price, threshold = min(choices)
        vendors = len({q[3].casefold() for q in choices})
        bounds = dict(order_qty=order, lot_cny=float(total), lead_days=lead, vendors=vendors,
                      vendor=vendor, source=source, unit_cny=float(price), min_qty=threshold or 1,
                      valid_until=expiry or None, as_of=part['as_of'])
        if not expiry:
            reasons.append('无有效期，仅作估算，时效待核实')
        reasons.append(f'所填可选报价中 {vendor} 订 {order} 件合计 {total} 元，交期 {lead} 天，不含额外费用')
        over = budget is not None and total > Decimal(str(budget))
        if over:
            reasons.append(f'高于该行预算 {budget} 元')
        if vendors == 1:
            reasons.append('仅一个可选供应商')
        status = 'advice' if over or vendors == 1 or lifecycle not in ('active', '在产') else 'conditional'
        if not over and lifecycle in ('active', '在产'):
            risk = 'medium' if vendors == 1 else 'low'
    else:
        reasons.append('未找到满足已填条件的同料号报价，不能推断市场缺货')
    return _row('supply.' + _key(ref), '采购批量与供货风险', [3, 51, 63], status, 'objective',
                f'{ref}：' + '；'.join(reasons), '复核报价有效期、分档单价、在产状态及第二来源；替代料另做应用审查。',
                [ref, part.get('mpn', ref)], risk, bounds=bounds, excluded=part['excluded'],
                action='inspect_part_fit')


_PURCHASE = {'quantity', 'deadline_days', 'budget_cny', 'lifecycle', 'offers'}


def _fit_rows(inputs):
    return [_application(inputs)]


def _price_rows(inputs):
    return [_supply(inputs)]


def _compute(kind, inputs, evaluate_rows, scope):
    if type(scope) is not str or not scope.strip() or len(scope) > 200 or not scope.isprintable():
        return evaluate_rows(inputs)[0]
    rows, hit = relations.checked('design.v1.' + kind + ':' + scope, inputs, evaluate_rows)
    row, = rows
    return dict(row, execution='reused' if hit else 'ran')


def _fit_inputs(data, part):
    fit = {k: v for k, v in part.items() if k not in _PURCHASE}
    observations = part.get('supply', [])
    if type(observations) is dict:
        observations = [observations]
    direct = any(_obj(e).get('topology') == 'direct' and ('mpn' not in e or e['mpn'] == part.get('mpn'))
                 for e in _list(observations, 8))
    battery = {}
    if direct:
        for key in ('battery_v', 'input_v'):
            for name in ('requirements', 'confirmed'):
                obj = data.get(name)
                if type(obj) is dict and key in obj and type(obj[key]) in (int, float, list):
                    battery[name + '.' + key] = list(_window(obj[key]))
            if key == 'battery_v' and key in part:
                battery[key] = list(_window(part[key]))
            if battery:
                break
    return dict(fit, _battery=battery)


def _parts(data, scope):
    text = data.get('text', '')
    battery = type(text) is str and bool(re.search(r'电池|battery', text[:8000], re.I))
    battery |= any(type(data.get(k)) is dict and 'battery_v' in data[k] for k in ('requirements', 'confirmed'))
    for part in _index(data['parts'], 'ref', 80).values():
        ref = part['ref']
        try:
            row = _compute('part', _fit_inputs(data, part), _fit_rows, scope)
            powered = 'datasheet' in part or re.fullmatch(r'(U|IC)\d+[A-Z]?', ref, re.I)
            if 'supply' in part or 'battery_v' in part or (battery and powered):
                question = _rail_question(ref, row['rail'])
                if question:
                    row.update(question=question, next=question, action='ask_requirement', cost=1)
            yield row
        except ValueError:
            yield _invalid('part', ref)
        try:
            purchase = {k: v for k, v in part.items() if k in _PURCHASE or k in ('ref', 'mpn')}
            yield _compute('supply', _priced_inputs(purchase, data.get('as_of')), _price_rows, scope)
        except ValueError:
            yield _invalid('supply', ref)


def _pin(value):
    ref, sep, pin = _name(value).rpartition('.')
    _check(ref and sep and pin)
    return ref


def _schematic(section):
    doc = _obj(section)
    pages = {_name(ref): _name(page) for ref, page in _obj(doc.get('pages', {}), 512).items()}
    ports = {_name(n): _names(names) for n, names in _obj(doc.get('ports', {}), 256).items()}
    labels = _names(doc.get('labels', []), 256)
    nets = {_name(n): _names(pins, 512) for n, pins in _obj(doc.get('nets', {}), 256).items()}
    _check(sum(map(len, nets.values())) <= 4096)
    actual = defaultdict(set)
    for net, pins in nets.items():
        for pin in pins:
            _pin(pin)
            actual[pin].add(net)
    intent = _obj(_obj(doc.get('intent', {})).get('pins', {}), 4096)
    if not intent or not nets:
        yield _row('schematic.scope', '缺少可对照的连线意图', [1, 52, 55], 'unknown', 'verification',
                   '原理图网络与独立引脚意图未成对提供，不能据标签推断连接正确。',
                   '提供同一版的意图引脚表与原理图导出网络。', ['schematic'], action='plan_schematic')
    conflicts = set()
    for pin in sorted(actual.keys() | intent.keys()):
        ref = _pin(pin)
        wanted = intent.get(pin)
        if wanted is not None and wanted != '':
            _name(wanted)
        found = actual.get(pin, set())
        if len(found) > 1 or (pin in intent and nets and found != ({wanted} if wanted else set())):
            conflicts.update(found)
            if wanted:
                conflicts.add(wanted)
            yield _row('pin.' + _key(pin), '引脚连线存在冲突', [52, 55], 'conflict', 'hard',
                       f'{pin} 意图 {wanted or ("不连接" if pin in intent else "未给出")}，导出网络 {_brief(found) or "未连接"}。',
                       '先比对引脚编号、同名标签作用域和跨页端口，再运行 ERC 与网表差异检查。',
                       [ref, pin, *found], action='plan_schematic')
    extra = actual.keys() - intent.keys()
    if intent and extra:
        yield _row('schematic.extra', '意图未覆盖的连接', [52, 55], 'unknown', 'verification',
                   f'原理图引脚 {_brief(extra)} 未列入意图表。', '确认意图表是否完整，再核对新增连接。',
                   extra, action='plan_schematic')

    for net, pins in sorted(nets.items()):
        if net in conflicts:
            continue
        refs = {_pin(pin) for pin in pins}
        sheets = {pages[r] for r in refs if r in pages}
        missing = sheets - ports.get(net, set())
        if len(pins) < 2:
            issue, reason, follow = '单端网络待核', '导出端点不足两个', '核实是否存在未导出的端口、测试点或有意悬空。'
        elif len(sheets) > 1 and missing:
            issue, reason, follow = '跨页网络缺少端口说明', f'{_brief(missing)} 未声明端口', '对照跨页端口、全局标签及方向，检查每页入口和出口。'
        elif refs - pages.keys():
            issue, reason, follow = '网络分页信息不足', f'{_brief(refs - pages.keys())} 缺少页号', '补充符号所在页，确认是否需要跨页端口。'
        elif len(sheets) == 1 and len(pins) == 2 and net in labels:
            yield _row('wire.' + _key(net), '同页双端点可比较直连', [1, 52], 'advice', 'experience',
                       f'{net} 的两个端点在同一页且使用标签。', '比较直连与标签的交叉数；仅在不破坏分组时考虑直连。',
                       [net, *refs], 'low', action='plan_schematic')
            continue
        else:
            continue
        yield _row('net.' + _key(net), issue, [52, 55], 'unknown', 'verification',
                   f'{net}：{reason}。', follow, [net, *refs], 'medium', action='plan_schematic')


def evaluate(data, *, scope=None, complete=False):
    """Return up to 40 rows by default, or every finding for paged preflight.

    Optional caller-owned project/board/round scope enables process-local part reuse.
    """
    if type(data) is not dict:
        return [_invalid('input')]
    rows = []
    for field, checker in [('wish', _review_wish), ('blocks', _blocks),
                           ('parts', _parts), ('schematic', _schematic)]:
        if field != 'wish' and field not in data:
            continue
        try:
            if field == 'parts':
                findings = list(_parts(data, scope))
            else:
                findings = list(checker(data if field == 'wish' else data[field]))
        except ValueError:
            findings = [_invalid(field)]
        rows.extend(findings)
    # A missing rail determines whether the operating limit can be compared.
    rows.sort(key=lambda row: (row['status'] not in ('conflict', 'refuted'),
                               ('high', 'medium', 'low').index(row['risk']),
                               not (row['id'].startswith('design.part.') and 'question' in row)))
    if complete is not True and len(rows) > 40:
        rows[39:] = [_row('limit', '审查结果已截断', [55, 66], 'unknown', 'decision',
                          f'本轮另有 {len(rows) - 39} 项未展示，不能视为已处理。',
                          '按功能块拆分输入并保留跨块接口后重新审查。', ['design'])]
    return rows


def _invalid(field, ref=''):
    key = 'invalid.' + field + ('.' + _key(ref) if ref else '')
    return _row(key, '设计审查输入无效', [2, 66], 'unknown', 'decision',
                f'{ref} {field} 的格式、数量上限、唯一标识或区间不满足约定，未评估此节。'.strip(),
                '对照示例检查字段类型、单位、上下界和重复标识，分批重新提交。', [ref or field])
