"""Bounded projections of unpacked Gateway v2 observations, not release evidence."""
from hashlib import sha256
import math
import re


_LIBRARY = {'devices': 'search_devices', 'footprints': 'search_footprints',
            'models3d': 'search_models3d'}
_ACTIONS = dict(_LIBRARY, pcb='get_snapshot', schematic='get_snapshot', stackup='get_stackup',
                drc='run_drc', erc='run_drc', netlist='get_netlist', unrouted='get_unrouted')
_ENVELOPE = {'ok', 'action', 'warnings', 'truncated', 'partial', 'hasMore'}
_FIELDS = {
    'get_snapshot': {'components', 'componentTotal', 'counts', 'outlineCount', 'outlineIds',
                     'outlines', 'activeDocument', 'otherCount', 'otherPrimitives', 'wireCount'},
    'get_stackup': {'stackup'},
    'run_drc': {'target', 'total', 'totalCount', 'passed', 'errorCount', 'warningCount',
                'state', 'failedItems', 'incomplete', 'violations', 'groups'},
    'get_netlist': {'format', 'empty', 'netlist'},
    'get_unrouted': {'unroutedCount', 'unrouted'},
    'search_devices': {'scope', 'query', 'total', 'count', 'devices'},
    'search_footprints': {'scope', 'items'},
    'search_models3d': {'scope', 'items'},
}
_PAGE = 10
_INVALID = '观测字段缺失或无效'
_SHORT = '明细截断或计数不符'
_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}')
_REF = re.compile(r'[A-Za-z]{1,12}[0-9]{1,10}(?:[A-Za-z]|[.][A-Za-z0-9]{1,4})?')
_LABEL = re.compile(r'[A-Za-z0-9一-鿿][A-Za-z0-9一-鿿 ._()+,%×-]{0,79}')
_SENSITIVE = re.compile(
    r'token|secret|password|passwd|bearer|credential|authorization|api[ _-]?key|private[ _-]?key|'
    r'(?:^|[ ._-])(?:sk[-_]|gh[pousr]_|github_pat_|xox[baprs]-|hf_|akia|asia[0-9A-Z]{16}|'
    r'aiza|eyj|ssh-|basic |key[ _-])|\.\.|\.(?:json|net|pem|key|env|txt|log|js|exe|epro2?)$',
    re.I)
_NUMBER = re.compile(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,3})?')


def _require(ok):
    if not ok:
        raise ValueError(_INVALID)


def _text(value, pattern=_LABEL):
    _require(type(value) is str and len(value) <= 80 and pattern.fullmatch(value)
             and value == value.strip() and not _SENSITIVE.search(value))
    return value


def library_args(action, query):
    """Build only bounded system-library reads; never accept a caller-supplied tool name."""
    _require(type(action) is str and action in _LIBRARY and type(query) is str and len(query) <= 80)
    query = _text(query.strip(' '))
    _require(re.fullmatch(r'[\w][\w .()+-]*', query))
    key = 'lcsc' if action == 'devices' and re.fullmatch(r'C[0-9]{1,16}', query) else 'query'
    return {'action': _LIBRARY[action], 'scope': 'system', 'limit': _PAGE, key: query}


def _count(value):
    _require(type(value) is int and 0 <= value <= 2**31-1)
    return value


def _number(value):
    # Schematic pickField returns strings, even for zero. PCB getters return numbers.
    if type(value) is str and len(value) <= 32 and _NUMBER.fullmatch(value):
        value = float(value)
    _require(type(value) in (int, float) and abs(value) <= 1e9 and math.isfinite(value))
    return value


def _rows(rows, limit, issues, total=None):
    _require(type(rows) is list)
    if len(rows) > limit or (total is not None and total != len(rows)):
        issues.append(_SHORT)
    result = rows[:limit]
    _require(all(type(row) is dict and row for row in result))
    return result


def _field(row, key):
    # plainComponent retains original getState_* capitalization and adds two aliases.
    alt = key[0].upper() + key[1:]
    if key in row and alt in row:
        _require(type(row[key]) is type(row[alt]) and row[key] == row[alt])
    return row.get(key, row.get(alt))


def _snapshot(action, data, issues):
    pcb = action == 'pcb'
    rows = data.get('components')
    _require(type(rows) is list)
    total = _count(data.get('componentTotal', None if pcb else len(rows)))
    rows = _rows(rows, 200, issues, total)
    summary = dict(componentTotal=total, componentCount=len(rows))
    if pcb:
        _require(not any(k in data for k in ('wireCount', 'otherCount', 'otherPrimitives')))
        counts = data.get('counts')
        _require(type(counts) is dict)
        for key in ('tracks', 'vias', 'pours', 'fills'):
            summary[key] = _count(counts.get(key))
        count = summary['outlineCount'] = _count(data.get('outlineCount'))
        for key in ('outlineIds', 'outlines'):
            _require(type(data.get(key)) is list and len(data[key]) == count)
        if not (total or count or any(summary[k] for k in ('tracks', 'vias', 'pours', 'fills'))):
            issues.append('画布为空，需复核')
    else:
        _require(not any(k in data for k in ('counts', 'outlineCount', 'outlineIds', 'outlines')))
        summary['wireCount'] = _count(data.get('wireCount'))
        other = summary['otherCount'] = _count(data.get('otherCount'))
        _rows(data.get('otherPrimitives'), 200, issues, other)
        # Unlike PCB, this gateway has no componentTotal on schematic pages.
        if 'componentTotal' not in data and (issues or len(rows) == 200):
            summary['componentTotal'] = None
            if len(rows) == 200:
                issues.append('原理图器件达到返回上限')
        if not total:
            issues.append('原理图未返回器件')
    items, refs, ids = [], set(), set()
    for row in rows:
        ref = _text(_field(row, 'designator'), _REF)
        pid = _text(_field(row, 'primitiveId'), _ID)
        if pid in ids or ref.upper() in refs:
            issues.append('器件标识重复')
        refs.add(ref.upper())
        ids.add(pid)
        item = dict(ref=ref, primitiveId=pid)
        for key in ('x', 'y', 'rotation'):
            item[key] = _number(_field(row, key))
        if not pcb:
            pins = _rows(row.get('pins'), 64, issues)
            if not pins:
                issues.append('未返回器件引脚')
            elif len(pins) == 64:
                issues.append('引脚达到返回上限')
            for pin in pins:
                _text(pin.get('pinNumber'), _ID)
                _number(pin.get('x'))
                _number(pin.get('y'))
            item['pinCount'] = len(pins)
        items.append(item)
    return summary, items


def _check(action, data, issues):
    target = 'pcb' if action == 'drc' else 'schematic'
    _require(data.get('target') == target and type(data.get('passed')) is bool)
    total, errors, warns = (_count(data.get(k)) for k in ('total', 'errorCount', 'warningCount'))
    rows = _rows(data.get('violations'), 200, issues, total)
    summary = dict(target=target, total=total, totalCount=total, errorCount=errors,
                   warningCount=warns, passed=data['passed'])
    if errors + warns != total or ('totalCount' in data and _count(data['totalCount']) != total):
        issues.append(_SHORT)
    if warns:
        issues.append('检查含警告')
    detailed = any(k in data for k in ('state', 'failedItems', 'incomplete'))
    if detailed:
        failed = _count(data.get('failedItems'))
        state = data.get('state')
        _require(state in ('passed', 'failed', 'incomplete', 'checking', 'notChecked', 'unknown')
                 and type(data.get('incomplete')) is bool)
        summary.update(state=state, failedItems=failed, incomplete=data['incomplete'])
        if failed or data['incomplete'] or state != ('failed' if total else 'passed'):
            issues.append('检查未完成或状态矛盾')
    elif action == 'drc':
        issues.append('缺少详细检查覆盖信息')
    if (data['passed'] and errors) or (not data['passed'] and not total):
        issues.append('检查结论与计数矛盾')
    items = []
    for row in rows:
        # errorType can be a rule name. Never copy the free-text message, code or groups.
        kind = _text(row.get('type')).lower()
        item = dict(type=kind if kind in ('error', 'warn', 'warning') else 'violation')
        pos = row.get('position')
        if pos is not None:
            _require(type(pos) is dict)
            item.update(x=_number(pos.get('x')), y=_number(pos.get('y')))
        items.append(item)
    if not detailed and warns != sum(item['type'] in ('warn', 'warning') for item in items):
        issues.append(_SHORT)
    if issues and summary['passed']:
        summary['passed'] = None
    return summary, items


def _netlist(data, issues):
    fmt, raw = data.get('format'), data.get('netlist')
    _require(fmt == 'Protel2' and type(raw) is str and data.get('empty') is False)
    # String.length in the extension counts UTF-16 code units, not Python characters.
    if (len(raw) > 60000 or len(raw.encode('utf-16-le')) > 120000
            or '(truncated' in raw.lower() or raw.rstrip().endswith('…')):
        issues.append('网表已截断或超限')
        return dict(format=fmt), []
    # Only the bounded Protel2 observation is in scope. Check group framing, not connectivity.
    _require('\0' not in raw)
    nets, fields = 0, None
    for line in raw.lstrip('\ufeff').splitlines():
        line = line.strip()
        if line == '(':
            _require(fields is None)
            fields = 0
        elif line == ')':
            _require(fields is not None and fields >= 2)  # name and at least one pin
            nets += 1
            fields = None
        elif fields is not None and line and not line.startswith(('*', ';')):
            fields += 1
    _require(nets and fields is None)
    summary = dict(format=fmt, chars=len(raw), netCount=nets)
    if not issues:
        summary['sha256'] = sha256(raw.encode('utf-8')).hexdigest()
    return summary, []


def _library(action, data, issues):
    _require(data.get('scope') == 'system')
    devices = action == 'devices'
    total = data.get('total')
    if total is not None:
        total = _count(total)
    rows = _rows(data.get('devices' if devices else 'items'), _PAGE, issues, total)
    if devices:
        if total is None or _count(data.get('count')) != len(rows):
            issues.append('器件库总数未知或不符')
    elif total is None and len(rows) == _PAGE:
        issues.append('检索达到单页上限')
    items = []
    for row in rows:
        item = dict(name=_text(row.get('name')), uuid=_text(row.get('uuid'), _ID))
        if devices:
            if row.get('supplierId') is not None:
                item['supplierId'] = _text(row['supplierId'], _ID)
            for key in ('footprint', 'model3D', 'symbol'):
                link = row.get(key)
                if link is not None:
                    _require(type(link) is dict and (link.get('name') or link.get('uuid')))
                    if link.get('name') is not None:
                        item[key] = _text(link['name'])
                    if link.get('uuid') is not None:
                        item[key+'Uuid'] = _text(link['uuid'], _ID)
        items.append(item)
    if len({item['uuid'] for item in items}) != len(items):
        issues.append('器件库标识重复')
    return dict(count=len(items), total=total), items


def _stackup(data, issues):
    stack = data.get('stackup')
    layers = stack.get('layers') if type(stack) is dict else stack
    count = None
    if type(stack) is dict:
        _require(stack.get('truncated', False) is False and stack.get('warnings', []) == []
                 and 'error' not in stack and stack.get('ok', True) is True)
        if 'layerCount' in stack:
            count = _count(stack['layerCount'])
    rows = _rows(layers, 128, issues, count)
    _require(rows)
    items = []
    for row in rows:
        kind = row.get('type')
        thickness = _number(row.get('thickness'))
        _require(thickness > 0)
        items.append(dict(name=_text(row.get('name')), thickness=thickness,
                          type=_count(kind) if type(kind) is int else _text(kind),
                          material=_text(row.get('material'))))
    return dict(layerCount=len(items)), items


def normalize(action: str, data: dict) -> dict:
    """Project one tool result. complete means observation coverage, never design approval."""
    issues = []
    summary, items = {}, []
    try:
        _require(type(action) is str and action in _ACTIONS and type(data) is dict
                 and data.get('action') == _ACTIONS[action] and data.get('ok') is True
                 and type(data.get('warnings')) is list
                 and data.keys() <= _ENVELOPE | _FIELDS[_ACTIONS[action]])
        if data['warnings']:
            issues.append('扩展返回警告')
        if any(data.get(flag, False) is not False for flag in ('truncated', 'hasMore', 'partial')):
            issues.append(_SHORT)
        if action in ('pcb', 'schematic'):
            summary, items = _snapshot(action, data, issues)
        elif action in ('drc', 'erc'):
            summary, items = _check(action, data, issues)
        elif action == 'netlist':
            summary, items = _netlist(data, issues)
        elif action == 'unrouted':
            total = _count(data.get('unroutedCount'))
            _require(type(data.get('truncated')) is bool)
            rows = _rows(data.get('unrouted'), 100, issues, total)
            # The extension forwards undocumented ratline records verbatim. Only count them.
            summary = dict(unroutedCount=total, count=len(rows))
        elif action == 'stackup':
            summary, items = _stackup(data, issues)
        else:
            summary, items = _library(action, data, issues)
    except ValueError:
        issues.append(_INVALID)
    return dict(complete=not issues, issues=list(dict.fromkeys(issues)), summary=summary, items=items)
