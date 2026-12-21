"""Interpret trusted T receipts. No execution, authorization or plugin verdicts.

Only the host supplies raw results and receipt locators. A check is scoped to
the tool's model. An incomplete check is never evidence of impossibility.
"""
from copy import deepcopy
from math import isfinite
import re

from reda.core.digest import fingerprint
from reda.verification.candidate_contracts import build


def _text(x):
    return isinstance(x, str) and bool(x.strip())


def _digest(x):
    return isinstance(x, str) and re.fullmatch('[0-9a-f]{64}', x) is not None


def _number(x):
    return type(x) in (int, float) and isfinite(x)


def _pair(x):
    return isinstance(x, list) and len(x) == 2 and all(map(_number, x))


def _report(c, summary, passed=(), failures=(), **detail):
    required = c['required']
    missing = [k for k in required if k not in passed and k not in failures]
    outcome = 'refuted' if failures else 'unknown' if missing else 'supported'
    return dict(outcome=outcome, summary=summary, contract=c, missing=missing,
                passed=[k for k in required if k in passed], failures=list(failures), **detail)


def study_claim(params, claim_id='grid'):
    """Use the exact mode-free study input as the decision condition."""
    if not _text(claim_id) or not isinstance(params, dict) or 'mode' in params:
        raise ValueError('请提供判据编号和不含 mode 的 study 参数')
    return dict(id=claim_id, target='study', criterion='study_grid_within_limit',
                condition=deepcopy(params), scopes=['study'])


def _study(r, c):
    # T-17's snapshot identifies the entire model input, not the PCB revision.
    def point(p):
        if not _pair(p):
            raise ValueError('无效网格点')
        return tuple(map(float, p))

    samples, unknown, failures = r['samples'], r['unknown'], r['failures']
    if (not _digest(r['snapshot']) or not all(isinstance(v, list) for v in
            (samples, unknown, failures)) or not 0 < len(samples) <= 1024):
        return _report(c, '缺少模型摘要或精算样本')
    values = {point(s['point']): s['value'] for s in samples}
    bad = set(map(point, failures))
    rest = set(map(point, unknown))
    points = values.keys() | rest
    axes = [sorted(set(axis)) for axis in zip(*points)]
    cost = r['cost']
    status = 'COUNTEREXAMPLE' if bad else 'UNVERIFIED' if rest else 'GRID_SUPPORTED'
    expected_stop = 'budget_exhausted' if rest else 'complete'
    if c['params'].get('choice')=='first_counterexample' and bad and rest:
        expected_stop = 'counterexample'
    if (not all(map(_number, values.values())) or len(values) != len(samples)
            or len(rest) != len(unknown) or rest & values.keys()
            or len(bad) != len(failures) or not bad <= values.keys()
            or not all(2 <= len(axis) <= 32 for axis in axes)
            or len(points) != len(axes[0])*len(axes[1])
            or cost['exact'] != len(samples) or cost['full'] != len(points)
            or r['status'] != status or r['stop'] != expected_stop):
        return _report(c, '精算计数、点集或反例记录不一致')
    passed = ['model_inputs', 'exact_samples']
    if not rest:
        passed.append('grid_coverage')
        if not bad:
            passed.append('grid_limit')
    summary = f'离散精算 {len(values)}/{len(points)} 点，{len(bad)} 点超限，{len(rest)} 点未算。仅限此模型网格。'
    return _report(c, summary, passed, ['grid_limit'] if bad else [],
                   model_digest=r['snapshot'], axes=axes,
                   max_pass=max((values[p] for p in values.keys()-bad), default=None),
                   min_fail=min((values[p] for p in bad), default=None),
                   counterexample=next((s for s in samples if point(s['point']) in bad), None))


def _copper(r, c):
    net = c['params'].get('net')
    findings, gaps = r['findings'], r['unknown']
    fragments = [row for row in findings if row['code'] in ('trace_cut', 'empty_copper')]
    notes = dict(fragments=fragments, gaps=gaps, snapshot=r.get('snapshot'),
                 input_digest=r.get('input_digest'), source=r.get('source'))
    if r['status'] == 'BLOCKED':
        return _report(c, '铜检查输入或工程回读无效', **notes)
    counts = r['counts']
    networks = [n for n in r['networks'] if n['pad_groups'] and (not net or n['net'] == net)]
    notes['networks'] = networks
    complete = (r['schema'] == 'reda.pcb.copper.v1' and r['units'] == 'mil'
                and r['truncated'] is False and not gaps and counts['unknown'] == 0
                and counts['fail'] == len(findings) and counts['planes'] > 0
                and counts['pads'] >= 2 and r['status'] == ('FAIL' if findings else 'PASS'))
    if r['source'] != 'json':
        complete = complete and _digest(r['pcb_sha256']) and _text(r['snapshot'])
    passed = []
    if complete:
        passed.append('copper_geometry')
    if networks and all(_text(n['net']) and _text(n['domain']) for n in networks):
        passed.append('net_domain')
    else:
        complete = False
    # T-13 reports 'open' in unknown when the fill is unavailable. Pad-group
    # counts by themselves, cut traces and holes are not a connectivity test.
    opens = {(f['subject'], f['domain']) for f in findings if f['code'] == 'open'
             and len(f.get('objects', [])) >= 2}
    broken = [n for n in networks if (n['net'], n['domain']) in opens
              and n['components'] >= n['pad_groups'] > 1]
    if complete and broken:
        notes['disconnected'] = broken
        return _report(c, '同网同域焊盘分成多个连通组，几何检查确认开路。'
                       '不能据此逐一判定异常线段断路。', passed, ['pad_connectivity'], **notes)
    if complete and not findings and all(n['pad_groups'] == 1 for n in networks):
        # The receipt has only a global pad count. Avoid claiming continuity
        # between multiple pads on a net that may contain just one.
        if sum(bool(n['pad_groups']) for n in r['networks']) == 1:
            return _report(c, '回读铜几何中，同网同域焊盘为一个连通组。仅限几何预检。',
                           c['required'], **notes)
    return _report(c, f'发现 {len(fragments)} 处线段或铜图元异常，{len(gaps)} 项缺证。'
                   '需核对铜环、相邻线、同网过孔及层间路径，尚不能判定通断。',
                   passed, **notes)


def _supply(manual, project):
    row = manual.get('evidence', {}).get('supply_v')
    if not row or project.get('source') != 'screen':
        return None
    actual, limits, declared = project.get('actual_v'), row.get('limits'), row.get('actual')
    rows = project.get('rows', {})
    if (not all(map(_pair, (actual, limits, declared))) or row.get('unit') != 'V'
            or not all(_text(rows.get(k)) for k in ('positive', 'negative', 'range'))
            or rows['range'] != row.get('row') or not _text(project.get('file'))
            or not 0 < limits[0] <= declared[0] <= actual[0] <= actual[1] <= declared[1] <= limits[1]
            or limits[0] == limits[1]):
        return None
    return dict(actual_v=actual, limits=limits, rows=rows, file=project['file'])


def _parts(r, c):
    ref, choice = c['params'].get('ref'), c['params'].get('choice')
    repair = r.get('part_repair', {})
    if r.get('status')=='FAIL' and repair.get('authorized') is False and _digest(repair.get('snapshot')):
        rows = []
        for row in repair.get('refutations', []):
            if ref and ref!=row['ref'] or choice and choice not in (row['part'],row['model']):
                continue
            actual, limits = row['actual_v'], row['recommended_v']
            if (row['criterion']=='part_supply_within_recommended' and row['unit']=='V'
                    and row['snapshot']==repair['snapshot'] and row['source']==repair['source']
                    and row['as_of']==repair['as_of'] and row['model']==row['identity']['mpn']
                    and _digest(row['manual']['sha256']) and _text(row['manual']['revision'])
                    and _pair(actual) and _pair(limits) and actual[0]<=actual[1] and limits[0]<limits[1]
                    and (actual[0]<limits[0] or actual[1]>limits[1])):
                rows.append(row)
        if rows:
            return _report(c,'已复核供电超出当前完整料号推荐范围；替代件须另行筛选。',
                           ['full_mpn','manual','project_binding'],['supply'],
                           snapshot=repair['snapshot'],refutations=rows)
    bound = (r.get('evidence_mode') == 'project' and _text(r.get('snapshot'))
             and _text(r.get('source')) and _digest(r.get('catalog')))
    checks, reviews = set(c['required']), []
    for name, candidates in r['checks'].items():
        if ref and ref != name:
            continue
        for key, stages in candidates.items():
            manual, geometry = stages['manual'], stages['geometry']
            identity = manual.get('identity', {})
            if choice and choice not in (key, identity.get('mpn')):
                continue
            passed = set()
            if (manual['status'] == 'PASS' and all(_text(identity.get(k)) for k in
                    ('manufacturer', 'mpn', 'package_code')) and isinstance(identity.get('suffix'), str)
                    and identity['mpn'].endswith(identity['suffix'])):
                passed.add('full_mpn')
                if (_digest(manual.get('sha256')) and _text(manual.get('revision'))
                        and manual.get('evidence') and _text(manual.get('reviewer'))):
                    passed.add('manual')
            project = stages.get('project', {})
            supply = None
            if (bound and project.get('status') == 'PASS' and project.get('ref') == name
                    and 'manual' in passed):
                passed.add('project_binding')
                supply = _supply(manual, project)
                if supply:
                    passed.add('supply')
            drawing = geometry.get('drawing', {})
            if (bound and geometry['status'] == 'PASS' and geometry.get('source') == 'epcb2'
                    and drawing.get('identity') == identity and drawing.get('confirmed') is True
                    and drawing.get('sha256') == manual.get('sha256') and geometry['pads'] > 0):
                passed.add('footprint')
            processes = [stages[k] for k in ('hand', 'small_batch', 'production') if k in stages]
            if processes and all(p['status'] == 'PASS' and _text(p.get('source')) for p in processes):
                passed.add('assembly_process')
            checks.intersection_update(passed)
            reviews.append(dict(ref=name, part=key, identity=identity, supply=supply,
                                missing=[k for k in c['required'] if k not in passed],
                                issues=[dict(stage=k, code=v.get('code'), reason=v.get('reason'))
                                        for k, v in stages.items() if v['status'] != 'PASS']))
    if not reviews:
        return _report(c, '未找到对应位号和料号的复核记录', gaps=r.get('issues', [])[:8])
    summary = ('完整料号、手册、工程供电、封装与工艺已复核。仅限指定候选。'
               if checks == set(c['required']) else
               '料号复核未齐。需绑定完整料号、推荐工作范围、工程供电及实际封装和工艺。')
    return _report(c, summary, checks, parts=reviews, snapshot=r.get('snapshot'),
                   as_of=r['as_of'], project_unknown=r.get('project_unknown', []))


def _assembly(r, c):
    issues, coverage = r['issues'], r['coverage']
    if (r['scope'] != 'assembly_screening' or r['unit'] != 'mm'
            or not _text(r['snapshot']) or not _digest(r['input_sha256'])
            or any(i['code'] == 'STALE_SNAPSHOT' for i in issues)):
        return _report(c, '装配版本或模型输入不匹配')
    full = (coverage['total'] > 0 and coverage['real'] == coverage['total']
            and len(set(coverage['real_refs'])) == coverage['real']
            and not coverage['placeholders'] and coverage['ratio'] == 1)
    notes = dict(issues=issues, coverage=coverage, snapshot=r['snapshot'])
    if full and r['status'] == 'SCREENED' and not issues:
        return _report(c, '实体模型通过指定装配筛查，仍需实物复核。', c['required'], **notes)
    collisions = [i for i in issues if i['code'] == 'SOLID_COLLISION'
                  and i['severity'] == 'risk' and i['ref'] in coverage['real_refs']
                  and i['other'] in coverage['real_refs'] and i['volume_mm3'] > 0]
    if r['status'] == 'BLOCKED' and collisions:
        return _report(c, '实体模型存在干涉。', ['model_coverage'] if full else [],
                       ['assembly_clearance'], **notes)
    return _report(c, '装配筛查仍有风险或缺证，包络与占位模型不能确认实体干涉。',
                   ['model_coverage'] if full else [], **notes)


def _board(r, c):
    if r.get('schema') == 'reda.pcb.plan.v1':
        return _report(c, '仅有规划预览，须经授权生成副本、回读并独立复验。')
    if (r.get('write_status') != 'PASS' or not _digest(r.get('plan'))
            or not _digest(r.get('recovery')) or r['snapshot'] != r['after']
            or r['before'] == r['after'] or not _digest(r['before']) or not _digest(r['after'])
            or not r['source'].startswith('candidates/')):
        return _report(c, '缺少有效的副本写入和回读记录')
    q, invalidated = r['quality'], r['invalidated']
    passed, failures = ['readback'], []
    if isinstance(invalidated, list) and {'ERC', 'DRC', '仿真', '实测'} <= set(invalidated):
        passed.append('invalidated')
    if q['status'] == 'FAIL' or q['failures'] or q['open']:
        failures.append('quality')
    elif q['status'] == r['status'] == 'PASS' and not q['unknown']:
        passed.append('quality')
    notes = dict(snapshot=r['after'], invalidated=invalidated, native_drc=r.get('native_drc'),
                 issues=q['failures'] + q['open'] + q['unknown'])
    compare = r.get('compare')
    fields = ('status', 'score', 'failures', 'unknown', 'open', 'vias', 'length_mil', 'hpwl')
    if (not compare or compare.get('comparable') is not True
            or compare.get('delta') != r['delta']
            or compare.get('after') != {k: q[k] for k in fields}):
        return _report(c, '副本需用相同规则重新比较，核对变更与回读。', passed, failures, **notes)
    # A different copy can have the same geometric score and even the same
    # delta. Rebuild the copy's inventory digest from pcb_compare's inputs.
    prefix = r['source'].rsplit('/', 1)[0] + '/'
    files = {path[len(prefix):]: digest for path, digest in compare['inputs'].items()
             if path.startswith(prefix)}
    if r['source'] not in compare['inputs'] or fingerprint(files) != r['after']:
        return _report(c, '比较回执与当前副本快照不符，需重新比较。', passed, failures, **notes)
    change = compare['changes']
    if (change['schema'] != 'reda.pcb.diff.v1' or change['truncated'] or change['limits']
            or change['identical'] is not False):
        return _report(c, '差异为空、截断或不完整，待复核。', passed, failures, **notes)
    passed.append('compare')
    parts, metal = change['components'], change['copper']
    params = c['params']
    target, ref = params.get('target'), params.get('reference')
    moved = {row['ref'] for row in parts['moved']}
    changed_nets = {row['net'] for rows in metal.values() for row in rows}
    if (change['outline']['changed'] or any(change['connections'].values())
            or any(parts[k] for k in ('added', 'removed', 'rotated', 'flipped', 'changed'))
            or any(r['delta'][k] for k in ('bom', 'nets', 'rails'))
            or moved - ({target} if c['kind'] == 'place_near' else set())):
        failures.append('locked_unchanged')
    else:
        passed.append('locked_unchanged')
    if c['kind'] == 'place_near':
        related = {net for part in r['delta']['components'] if part['key'] == target
                   for net in part['before']['pins'].values()}
        if metal['traces_removed'] or metal['vias_removed'] or changed_nets - related:
            failures.append('placement_scope')
        elif target in moved:
            passed.append('placement_scope')
        # The UI's spacing goal binds the complete options in the host. Its ID
        # is independent of the designer's source text on the bypass rule.
        rule_id = params.get('constraint_ref')
        rules = [row for row in q['electrical'] if row['kind'] == 'bypass'
                 and len(row['refs']) == 2 and set(row['refs']) == {target, ref}
                 and _text(row.get('source')) and rule_id in ('spacing', row['source'])]
        if len(rules) == 1 and target in moved and target != ref:
            rule = rules[0]
            if (rule['status'] == 'PASS' and _number(rule['distance_mil'])
                    and _number(rule['max_mil']) and 0 <= rule['distance_mil'] <= rule['max_mil']):
                passed.append('distance')
            else:
                failures.append('distance')
    else:
        net = params.get('net')
        if net and changed_nets:
            (passed if changed_nets == {net} else failures).append('route_scope')
        if net and net in q['nets'] and q['nets'][net]['pins'] >= 2:
            (passed if q['nets'][net]['islands'] == 1 and net not in q['open']
             else failures).append('connectivity')
    # The normal pcb_apply receipt always invalidates DRC. Only a fresh
    # pcb_compare report for the after side can supply it.
    drc = compare.get('drc_reports', {}).get('after', {})
    if (re.fullmatch(r'pcb-reports/[a-f0-9]{64}\.json', drc.get('file', ''))
            and _digest(compare['inputs'].get(drc['file'])) and drc.get('status') in ('PASS', 'FAIL')):
        (passed if drc['status'] == 'PASS' and drc['count'] == 0 else failures).append('native_drc')
    if failures:
        summary = '副本复核发现失败，请保留基线并核查差异。'
    elif set(passed) == set(c['required']):
        summary = '副本通过指定检查，未授予制造或其他操作权限。'
    else:
        summary = '副本已生成，待复验。原板的 DRC、仿真及实测不能沿用。'
    return _report(c, summary, passed, failures, **notes)


_ADAPTERS = dict(study=_study, parts=_parts, copper=_copper, assembly=_assembly, pcb_apply=_board)
_INVALID = (AttributeError, KeyError, IndexError, TypeError, ValueError, ArithmeticError, RecursionError)


def _canonical(kind, contract):
    return build(dict(actions=[dict(type=kind, params=contract['params'])],
                      claim_ids=contract['claim_ids']))


def assess(kind, result, contract):
    """Rebuild the policy before interpreting a host tool response."""
    try:
        c = _canonical(kind, contract)
        if c != contract:
            return _report(c, '验证契约版本或强制检查不匹配')
    except _INVALID:
        return dict(outcome='unknown', passed=[], missing=['contract'], failures=[],
                    summary='缺少有效的动作验证契约')
    if c['tool'] is None:
        return _report(c, '当前动作尚无可信的验证回执')
    try:
        if (not isinstance(result, dict) or result.get('authorized') is not False
                or result.get('mode', c['tool']) != c['tool']
                or result.get('error') or result.get('timed_out')
                or result.get('status') in ('ERROR', 'INVALID', 'TIMEOUT', 'EXAMPLE', 'CANCELLED',
                                           'TOOL_ERROR', 'MISSING_CONTEXT', 'STALE')):
            return _report(c, '未取得对应工具的有效回执')
        return deepcopy(_ADAPTERS[c['tool']](result, c))
    except _INVALID:
        return _report(c, '回执结构不完整或数据无效，需重新检查')


def _study_matches(condition, a):
    if (not isinstance(condition, dict) or fingerprint(condition) != a['model_digest']
            or not {'x', 'y', 'formula', 'limit'} <= condition.keys()
            or not _text(condition['formula']) or not _number(condition['limit'])):
        return False
    if [sorted(map(float, condition[k])) for k in ('x', 'y')] != a['axes']:
        return False
    limit = condition['limit']
    return ((a['max_pass'] is None or a['max_pass'] <= limit)
            and (a['min_fail'] is None or a['min_fail'] > limit)
            and (a['min_fail'] is not None) == (a['outcome'] == 'refuted'))


def _matches(claim, snapshot, a):
    target, criterion, condition = claim['target'], claim['criterion'], claim['condition']
    unit = claim.get('unit')
    tool = a['contract']['tool']
    if tool == 'study':
        return (target == 'study' and criterion == 'study_grid_within_limit' and unit is None
                and snapshot == a['model_digest'] and _study_matches(condition, a))
    if snapshot != a['snapshot']:
        return False
    if tool == 'copper' and criterion == 'copper_pad_connectivity' and unit is None:
        rows = a['disconnected'] if a['outcome'] == 'refuted' else a['networks']
        return (a['source'] != 'json' and _digest(a['input_digest']) and any(
            target == n['net'] and condition == dict(domain=n['domain'], input_digest=a['input_digest'])
            for n in rows))
    if tool == 'parts' and criterion == 'part_supply_within_recommended' and unit == 'V':
        if a['outcome']=='refuted':
            return any(target==row['ref'] and condition==dict(identity=row['identity'],
                       actual_v=row['actual_v'],as_of=row['as_of']) for row in a['refutations'])
        return a['outcome'] == 'supported' and any(
            target == row['ref'] and not row['missing'] and row['supply']
            and condition == dict(identity=row['identity'], actual_v=row['supply']['actual_v'],
                                  as_of=a['as_of']) for row in a['parts'])
    return False


def evidence(claim, snapshot, context, assessment, locator):
    """Map only exact, versioned T predicates. The host owns locator and context."""
    try:
        a, c = assessment, assessment['contract']
        scope = c['tool']
        if (not _text(snapshot) or not _text(locator) or not _text(claim['id'])
                or c != _canonical(c['kind'], c) or claim['id'] not in c['claim_ids']
                or claim.get('assumptions') not in (None, [])
                or claim.get('scopes') and scope not in claim['scopes']
                or a['outcome'] not in ('supported', 'refuted')
                or a['outcome'] == 'supported' and (a['missing'] or a['failures']
                                                   or a['passed'] != c['required'])
                or a['outcome'] == 'refuted' and a['failures'] != {
                    'study': ['grid_limit'], 'copper': ['pad_connectivity'], 'parts': ['supply']}.get(scope)
                or not _matches(claim, snapshot, a)):
            return None
        direction = 'support' if a['outcome'] == 'supported' else 'refute'
        source = 'reda.' + scope + '.' + fingerprint([snapshot, claim['condition'], c['version']])
        return deepcopy(dict(id=fingerprint([locator, claim['id'], snapshot, context, source]),
                             claim=claim['id'], snapshot=snapshot, context=context,
                             condition=claim['condition'], assumptions=claim.get('assumptions'),
                             version=claim.get('version'), scope=scope, source=source,
                             locator=locator, direction=direction))
    except _INVALID:
        return None
