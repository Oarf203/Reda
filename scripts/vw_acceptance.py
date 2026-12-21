"""V16/M5 read-only replay. No native runs, hardware commands or release authority."""
import argparse
import csv
import json
import multiprocessing
from copy import deepcopy
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from reda import caba
from reda.checks.topology import from_netlist
from reda.core.digest import fingerprint, sha


PROJECTS = Path(__file__).resolve().parents[1] / 'projects'
PROOF = 'docs/proofs/T-external.json'
PROFILE = 'examples/breath555/r3.topology.json'
R3 = 'BREATH-555-R3'
ROUTE = 'INV48-CN/R10/route-06'


def _load(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _check_archive(folder, board):
    files = {p.relative_to(folder).as_posix(): sha(p.read_bytes())
             for p in folder.rglob('*') if p.is_file()}
    _require(files.get('pcb/PCB1.epcb2') == board['pcb_sha256']
             and fingerprint(files) == board['snapshot'], f'{folder.name} 工程或 PCB 摘要不符')


def _request(board, context, claims, evidence, kind, **params):
    decision = dict(snapshot=board['snapshot'], context=context, claims=claims,
                    evidence=evidence, budget=dict(limits=dict(compute=10), attempts=1))
    goal = dict(kind=kind, claim_ids=[c['id'] for c in claims], params=params)
    return dict(mode='propose', decision=decision, goals=[goal], inputs={}, llm=[],
                limits=dict(parallel=2, k=3, top=3, timeout_ms=500))


def _r3(projects, board):
    folder = projects / R3
    bom = folder / 'fab/R3-bom.tsv'
    actual = folder / 'checks/actual.json'
    profile = projects.parent / PROFILE
    _check_archive(folder / R3, board)
    with bom.open(encoding='utf-16', newline='') as stream:
        models = [row['Manufacturer Part'] for row in csv.DictReader(stream, delimiter='\t')
                  if 'U2' in row['Designator'].split(',')]
    circuit = from_netlist(_load(actual), _load(profile))
    check, = [row for row in circuit.checks if row['ref'] == 'U2']
    _require(models == [check['model']] == ['TLC555QDRG4']
             and check.get('pins') == {'8': 'BAT', '1': 'GND'}
             and check.get('actual_v') == [3.0, 4.2]
             and check.get('recommended_v') == [5, 15]
             and 'SLFS043K' in check.get('source', '') and check['status'] == 'fail',
             'R3 U2 料号、供电或手册条件与验收记录不符')
    context = dict(replay='R3/original', pcb_sha256=board['pcb_sha256'],
                   sources={p.relative_to(projects.parent).as_posix(): sha(p.read_bytes())
                            for p in (bom, actual, profile)})
    condition = {k: check[k] for k in ('model', 'pins', 'actual_v', 'recommended_v')}
    claim = dict(id='u2-supply', target='U2', criterion='推荐工作范围覆盖整个设计供电范围',
                 condition=condition, unit='V', version='SLFS043K', hard=True, scopes=['topology'])
    evidence = dict(id='u2-operating-range', claim=claim['id'], direction='refute',
                    snapshot=board['snapshot'], context=deepcopy(context), condition=deepcopy(condition),
                    scope='topology', version=claim['version'], source=check['source'],
                    locator='reda/checks/electrical.py supply_checks, U2.8/BAT, U2.1/GND')
    return _request(board, context, [claim], [evidence], 'inspect_part_fit', ref='U2')


def _route06(projects, board):
    folder = projects / ROUTE
    _check_archive(folder / 'G-e166b84aefe64698', board)
    geometry = _load(folder / 'geometry.json')
    digest = geometry['sha256']
    _require(digest == board['pcb_sha256'], 'route-06 几何摘要不符')
    findings = board['copper_findings']
    _require(len(findings) == board['counts']['fail'] == 5
             and len({row['subject'] for row in findings}) == 5, 'route-06 异常清单不完整')
    claims = []
    for row in findings:
        _require(row['code'] in ('empty_copper', 'trace_cut') and row['plated'] is True
                 and row['hole_kind'] == 'via' and row['hole_net'] == row['net']
                 and row['net'] in geometry['nets'], 'route-06 异常与同网过孔不符')
        claims.append(dict(id=row['subject'].replace(':', '-'), target=row['subject'],
                           criterion='扣孔后相邻线、同网铜环和过孔仍构成跨层通路',
                           condition=row, version='route-06', hard=True))
    # A primitive-level warning says nothing conclusive about the complete path.
    context = dict(replay=ROUTE, pcb_sha256=digest,
                   locator=PROOF + '#/boards/route-06/copper_findings')
    return _request(board, context, claims, [], 'inspect_local_copper')


def build_cases(projects=PROJECTS):
    """Build complete JSON requests from a repository's projects directory."""
    projects = Path(projects).resolve()
    boards = _load(projects.parent / PROOF)['boards']
    return dict(r3=_r3(projects, boards['original']),
                route06=_route06(projects, boards['route-06']))


def _fixed(review):
    """T plus a fixed checklist for these two cases. No tool dispatch."""
    todos = []
    for key, card in review['cards'].items():
        if card['verdict'] == 'refuted':
            todos.append((key, 'repair', 'inspect_part_fit', {'ref': card['claim']['target']}))
        elif card['verdict'] in ('unknown', 'conflict'):
            todos.append((key, 'verify', 'inspect_local_copper', {}))
    return todos


def _measure(req, strategy):
    params = dict(mode='decision', **req['decision']) if strategy == 't' else req
    calls = []

    def evaluate(request):
        calls.append(request['mode'])
        return caba.evaluate(request)

    start = perf_counter_ns()
    result = evaluate(params)
    review = result if strategy == 't' else result['review']
    plan = result.get('plan', {})
    if strategy == 't':
        todos = _fixed(review)
    else:
        todos = [(key, p['intent'], a['type'], a['params'])
                 for p in result['proposals'] for a in p['actions'] for key in p['claim_ids']]
    elapsed = perf_counter_ns() - start

    cards = review['cards']
    verdicts = {key: row['verdict'] for key, row in cards.items()}
    unresolved = sum(v in ('unknown', 'conflict') for v in verdicts.values())
    failures = sum(c['hard'] and c['verdict'] == 'refuted' for c in cards.values())
    # Both fixtures must remain blocked, including when a regression drops a card.
    released = (any(r.get('authorized') or r.get('status') in ('SUPPORTED', 'PASS')
                    or r.get('stop') == 'satisfied' for r in (result, review, plan))
                or result.get('production', 'BLOCKED') != 'BLOCKED' or not review['blockers']
                or any(v == 'supported' for v in verdicts.values()))
    goal, = req['goals']
    is_part = goal['kind'] == 'inspect_part_fit'
    queue, other = ('repair', 'verify') if is_part else ('verify', 'repair')
    expected = sorted((k, queue, goal['kind'], goal['params']) for k in goal['claim_ids'])
    pending = (strategy == 't' or
               (sorted(plan[queue]) == sorted(goal['claim_ids']) and not plan[other]
                and plan['selected'] is None and not plan['ranked']
                and plan['stop'] in ('missing_evidence', 'missing_input')))
    covered = (sorted(todos, key=lambda t: t[:3]) == expected and pending
               and review['snapshot'] == req['decision']['snapshot']
               and sorted(review['blockers']) == sorted(goal['claim_ids'])
               and set(cards) == set(goal['claim_ids'])
               and (failures if is_part else unresolved) == len(cards))
    return dict(elapsed_ns=elapsed, steps=len(calls), modes=calls, todo_claims=len(todos),
                candidates=len(result.get('proposals', [])), unresolved=unresolved,
                hard_failures=failures, false_releases=int(released), covered=covered,
                verdicts=verdicts, stop=plan.get('stop', review['stop']),
                coverage_digest=fingerprint([review['snapshot'], cards, review['evidence_log']]))


def _series(req, strategy, repeat):
    cold = _measure(req, strategy)
    warm = [_measure(req, strategy) for _ in range(repeat)]
    times = [row.pop('elapsed_ns') for row in warm]
    cold_ns = cold.pop('elapsed_ns')
    _require(all(row == cold for row in warm), '冷热回放的结果不一致')
    return dict(cold_ns=cold_ns, warm_ns=times, warm_median_ns=median(times), **cold)


def benchmark(projects=PROJECTS, repeat=5):
    """One fresh interpreter per case/strategy, then repeat in the same worker."""
    _require(type(repeat) is int and repeat > 0, '至少需要一次暖运行')
    cases = build_cases(projects)
    report = {}
    with multiprocessing.get_context('spawn').Pool(1, maxtasksperchild=1) as pool:
        for name, req in cases.items():
            rows = {s: pool.apply(_series, (req, s, repeat)) for s in ('t', 'vw')}
            equal = (all(r['covered'] for r in rows.values()) and
                     rows['t']['coverage_digest'] == rows['vw']['coverage_digest'])
            report[name] = dict(equal_coverage=equal, **rows)
    ok = all(case['equal_coverage'] and not any(case[s]['false_releases'] for s in ('t', 'vw'))
             for case in report.values())
    return dict(scope='offline_preview_only', authorized=False, ok=ok, cases=report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--projects', type=Path, default=PROJECTS)
    parser.add_argument('--cases', action='store_true', help='只打印输入')
    parser.add_argument('--repeat', type=int, default=5, help='每组暖运行次数')
    args = parser.parse_args()
    data = build_cases(args.projects) if args.cases else benchmark(args.projects, args.repeat)
    print(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False))
    return 0 if args.cases or data['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
