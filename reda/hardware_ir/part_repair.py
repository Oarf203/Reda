"""W-09. Read-only supply counterexamples for the installed part, scoped to one T revision."""
from pathlib import Path

from reda.checks import datasheet, topology
from reda.core import security
from reda.core.digest import fingerprint, sha
from reda.core.jsonio import load_json
from reda.ops.parse_eprj3 import read_pcb
from . import checked, parts, read, read_scope, selection


_INVALID = (ValueError, KeyError, TypeError, IndexError, AttributeError, ArithmeticError,
            OSError, ImportError, RecursionError)


def _require(condition, reason):
    if not condition:
        raise ValueError(reason)


def _context(root, ir):
    # T stops before constructing its selection context on ANY baseline failure.
    # Keep that failure intact. Bind only the files needed for a supply review.
    def bound(name):
        path = checked(root, (Path(ir['source']).parent / name).as_posix())
        _require(sha(path.read_bytes()) == ir['files'][name], '工程文件已变更')
        return path

    enet = topology.from_netlist(load_json(bound(ir['enet'])))
    return dict(ir=ir, bound=bound, reports={}, names=enet.parts)


def _load_screen_inputs(ctx, root):
    """T's native pad reader needs the footprint library, even on a blocked baseline."""
    library = {}
    pads = None

    def collect(head, body, number):
        nonlocal pads
        if head['type'] == 'DOCHEAD':
            pads = library.setdefault(body['uuid'], {}) if body['docType'] == 'FOOTPRINT' else None
        elif pads is not None and head['type'] == 'PAD':
            _require(head['id'] not in pads, '重复封装焊盘')
            pads[head['id']] = body

    read_pcb(ctx['bound'](ctx['ir']['pcb']), collect=collect)
    table, digest = parts.catalog(root)
    ctx.update(library=library, table=table, digest=digest)


def _counterexample(ctx, line, cards, check, as_of):
    ref, model = line['ref'], line['current']
    ir = ctx['ir']
    part, exported = ir['components'][ref], ctx['names'][ref]
    choices = [key for key in line['candidates'] if cards[key]['identity']['mpn'] == model]
    _require(len(choices) == 1 and part.get('mpn') == exported['mpn'] == model
             and check['model'] == model.upper(), '需唯一的在板完整料号及同版 PCB、ENET 一致记录')
    key = choices[0]
    card = cards[key]
    identity = {k: card['identity'][k] for k in selection.IDENTITY}
    _require(part.get('manufacturer') == identity['manufacturer'], '在板制造商缺失或不一致')
    proof = ir['manual_evidence'].get(check['model'])
    _require(proof, '缺少本版已复核的原厂 PDF、供电脚与推荐范围表格')
    doc = card['manual']
    row = doc['limits']['supply_v']
    # The last check in T's IC manual validator can reject declared conditions.
    # Never substitute a passing test voltage or use that rejection as evidence.
    manual = selection._check(selection._manual, card, line, selection._date(as_of))
    _require(manual['status'] == 'PASS' or manual.get('code') == 'operating_range',
             '手册身份、工况或时效未通过复核')
    limits = check['recommended_v']
    scale = selection._number(datasheet.UNITS[row['unit']][1])
    _require(tuple(v * scale for v in selection._vector(row['range'])) == selection._vector(limits)
             and proof['file'] == doc['file'] and proof['sha256'] == doc['sha256']
             and proof['reviewer'] == doc['reviewer'] and proof['rows']['range'] == row['row'],
             '卡片与工程手册、表格行或推荐范围不一致')
    field = dict(page=row['page'], row=row['row'], headers=row['headers'], unit='V', limits=limits)
    selection._project_manual(ctx, card, dict(evidence=dict(supply_v=field)))
    pins, actual = check['pins'], check['actual_v']
    _require(len(pins) == 2 and len(set(pins.values())) == 2 and all(
        net and part['pins'][pin] == ir['intent']['pins'][ref+'.'+pin] == net
        for pin, net in pins.items()), '供电脚未与独立网表对应')
    _require(actual[0] < limits[0] or actual[1] > limits[1], '未复现推荐范围越界')
    return dict(ref=ref, part=key, identity=identity, model=model, pins=pins, actual_v=actual,
                recommended_v=limits, unit='V', as_of=as_of, source=ir['source'], snapshot=ir['snapshot'],
                criterion='part_supply_within_recommended', reason=check['reason'],
                manual=dict(proof, revision=doc['revision'], valid_until=doc['valid_until']),
                evidence={k: ir['evidence'][k] for k in ('pcb', 'enet', 'profile')})


def _screen(ctx, root, line, params, report):
    """Shortlist only declared options passing T's exact local IC screen."""
    ref = line['ref']
    candidates = []
    native = None
    processes = [scene['process'] for scene in params['scenarios']]
    for key in line['candidates']:
        card = params['cards'][key]
        model = card['identity']['mpn']
        if model.upper() == line['current'].upper():
            continue
        security.checkpoint()
        try:
            if 'library' not in ctx:
                _load_screen_inputs(ctx, root)
            if native is None:
                native = selection._native(ctx, line)
            manual = selection._manual(card, line, selection._date(params['as_of']))
            binding = selection._binding(ctx, card, line, manual)
            selection._geometry(card, line, native)
            for process in processes:
                selection._assembly(card, process)
        except _INVALID:
            report['missing'].append(f'{ref}/{key} 未通过手册、引脚、封装、工艺、库存或供电初筛')
            continue
        candidates.append(dict(choice=key, mpn=model, actual_v=binding['actual_v'],
                               recommended_v=manual['evidence']['supply_v']['limits']))
    if not candidates:
        report['missing'].append(ref+' 无可列出的替代料，请补充完整料号、手册和本地物料表后筛选')
        return
    report['suggestions'].append(dict(kind='inspect_part_fit', params=dict(ref=ref),
        candidates=candidates, catalog=ctx['digest'], authorized=False,
        processes=processes, scope='仅供复核，仍需验证功能、整单可用性及换料后回归，原供电阻断保留'))


def _review(params, result, project, report):
    selection._input(params)
    _require(project is not None and params.get('source') and params.get('snapshot'),
             '需宿主工程根目录、同版 PCB、独立网表和已复核手册')
    _require(result.get('authorized') is False, '缺少只读 T parts 回执')
    if result.get('status') != 'FAIL':
        if (result.get('status') != 'PASS' or result.get('evidence_mode') != 'project'
                or result.get('snapshot') != params['snapshot'] or result.get('source') != params['source']):
            report['missing'].append('未取得同版工程供电反例，请核对快照、网表、手册及工况')
        return

    # Accept both selection.evaluate and its CABA envelope. No text parsing,
    # declared status, or client-provided project binding can establish a failure.
    root = Path(project).resolve()
    fresh = selection.evaluate(params, project=root)
    _require(fresh['status'] == 'FAIL' and fresh['issues'][0]['code'] == 'project',
             '未能复现 T parts 工程阻断')
    if 'mode' in result:
        fresh.update(mode='parts', input_digest=fingerprint(dict(params, mode='parts')))
    _require(fingerprint(fresh) == fingerprint(result), 'T parts 回执与当前输入或工程不符')
    ir = read(root, params['source'])
    _require(ir['snapshot'] == params['snapshot'] and ir['intent']['independent'], '工程版本或网表不符')
    failures = [c for c in ir['constraints'] if c['status'] == 'fail' and 'actual_v' in c]
    _require(failures and ir['baseline']['failures'] == [c['ref']+' '+c['reason'] for c in failures],
             '存在其他工程冲突或缺少可复核供电区间')
    lines = {line['ref']: line for line in params['bom']}
    _require(lines.keys() == ir['bom'].keys() and all(line['per_board'] == 1 for line in lines.values()),
             '请核对工程 BOM 覆盖范围及用量')
    ctx = _context(root, ir)
    for check in failures:
        security.checkpoint()
        ref = check['ref']
        try:
            line = lines[ref]
            _require(line['kind'] == 'ic', '缺少芯片供电模板')
            counter = _counterexample(ctx, line, params['cards'], check, params['as_of'])
        except _INVALID as exc:
            report['missing'].append(f'{ref} 待查 {str(exc)[:120]}')
            continue
        report['refutations'].append(counter)
        _screen(ctx, root, line, params, report)
    security.checkpoint()
    _require(read(root, params['source'])['snapshot'] == ir['snapshot'], '复核期间工程变更')
    if report['suggestions'] and parts.catalog(root)[1] != ctx['digest']:
        report['suggestions'].clear()
        report['missing'].append('复核期间物料表变更，请重新筛选')
    report.update(source=ir['source'], snapshot=ir['snapshot'], as_of=params['as_of'])


def review(params, result, *, project=None):
    """Review unwrapped T parts input and a host receipt without authorizing a change."""
    report = dict(refutations=[], suggestions=[], missing=[], authorized=False)
    try:
        with read_scope():
            _review(params, result, project, report)
    except _INVALID as exc:
        return dict(refutations=[], suggestions=[], missing=['待查 '+str(exc)[:160]], authorized=False)
    return report
