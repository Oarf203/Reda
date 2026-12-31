"""Y-16 offline paired measurements. Run python -B -X utf8 -m scripts.acceptance.y_benchmark --repeat 30.

Each fresh interpreter runs one policy and goal through the same edit sequence.
Cold time includes interpreter startup, imports and building the example. Later
times cover caba.evaluate only. A separate replay measures Python allocations
so tracemalloc does not distort short timings. No release setting is changed.
"""
import argparse
import json
from math import ceil
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
import time


GOALS = ('compare', 'acceptance')
POLICIES = ('full', 'adaptive')
SCENARIOS = ('cold', 'warm_preview', 'local_edit', 'global_invalidation')
TARGETS = ('warm_preview', 'local_edit')
MIN_PAIRS = 30
MIN_SAVING_PCT = 20
MAX_REGRESSION_PCT = 5
PROJECTION = ('snapshot', 'status', 'authorized', 'production', 'findings', 'blockers',
              'selected', 'stop', 'questions', 'skipped', 'graph', 'comparison', 'proposal_request')


def _projection(result):
    # input_digest includes the policy. Execution counts and reasons vary by design.
    view = {key: result[key] for key in PROJECTION}
    schedule = result['scheduling']
    return dict(view, pending=schedule['pending'], page_ids=schedule['page_ids'])


def _receipt(sample, result, goal, policy, scenario):
    from reda.core.digest import fingerprint

    schedule = result['scheduling']
    cost, stats = schedule['actual_cost'], schedule['stats']
    sample.update(projection=fingerprint(_projection(result)),
                  verdict={key: result[key] for key in ('status', 'authorized', 'production',
                                                        'selected', 'blockers')},
                  external_calls=max(cost['external_calls'], schedule['external_calls']),
                  steps=cost['steps'], computed=stats['subtask_computed'],
                  reused=stats['subtask_hits'], pending=len(schedule['pending']),
                  candidates=len((result['comparison'] or {}).get('options', {})))
    if (result['authorized'] is not False or result['production'] != 'BLOCKED'
            or result['status'] != 'BLOCKED' or schedule['pending']):
        sample['error'] = 'unexpected release or incomplete review'
    elif sample['external_calls'] or cost['money'] or schedule['money']:
        sample['error'] = 'unexpected external cost'
    elif (schedule['goal'], schedule['policy']) != (goal, policy):
        sample['error'] = 'unexpected scheduling receipt'
    elif scenario in ('cold', 'global_invalidation') and sample['reused']:
        sample['error'] = 'unexpected reuse across a fresh scope'


def _sequence(goal, policy, started, memory):
    if memory:
        import tracemalloc
        tracemalloc.start()
    from reda import caba, knowledge

    data = knowledge.example()
    samples = {}
    for scenario in SCENARIOS:
        if scenario == 'local_edit':
            data['production']['thermal'][0]['limit_c'] += 1
        elif scenario == 'global_invalidation':
            data['snapshot'] = 'demo-r3'
        request = dict(data, mode='knowledge', adaptive=dict(goal=goal, policy=policy))
        sample = samples[scenario] = {}
        baseline = 0
        if memory and scenario != 'cold':
            baseline = tracemalloc.get_traced_memory()[0]
            tracemalloc.reset_peak()
        cpu = 0 if scenario == 'cold' else time.process_time_ns()
        wall = started if scenario == 'cold' else time.perf_counter_ns()
        try:
            try:
                result = caba.evaluate(request)
            finally:
                elapsed = time.perf_counter_ns() - wall
                used = time.process_time_ns() - cpu
                if memory:
                    sample['peak_python_bytes'] = tracemalloc.get_traced_memory()[1] - baseline
                else:
                    sample.update(wall_ms=elapsed / 1e6, cpu_ms=used / 1e6)
            _receipt(sample, result, goal, policy, scenario)
            del result
        except Exception as exc:
            # Keep failed attempts and their durations in the denominator.
            sample['error'] = f'{type(exc).__name__}: {exc}'[:240]
    if memory:
        tracemalloc.stop()
    return samples


def _worker(goal, policy, memory):
    env = dict(os.environ, PYTHONHASHSEED='0')
    root = Path(__file__).resolve().parents[2]
    cmd = [sys.executable, '-B', '-X', 'utf8', '-m', 'scripts.acceptance.y_benchmark', '--worker',
           goal, policy, 'memory' if memory else 'timing']
    try:
        # perf_counter uses the same monotonic clock across local processes.
        proc = subprocess.run([*cmd, str(time.perf_counter_ns())], cwd=root,
                              env=env, capture_output=True, timeout=60, check=True)
        return json.loads(proc.stdout)
    except subprocess.CalledProcessError as exc:
        error = exc.stderr.decode('utf-8', errors='replace').strip() or str(exc)
        return {s: dict(error=error[-240:]) for s in SCENARIOS}
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        return {s: dict(error=str(exc)[:240]) for s in SCENARIOS}


def _distribution(values):
    if not values:
        return dict(median=None, p95=None)
    return dict(median=median(values), p95=sorted(values)[ceil(.95 * len(values)) - 1])


def _summary(samples, memory):
    failures = [s['error'] for s in samples if 'error' in s]
    errors = [s['error'] for s in memory if 'error' in s]
    peaks = [s['peak_python_bytes'] for s in memory if 'peak_python_bytes' in s]
    summary = dict(attempts=len(samples), failures=len(failures), failure_rate=len(failures)/len(samples),
                   memory_failures=len(errors), first_error=next(iter(failures or errors), None),
                   peak_python_bytes=max(peaks, default=None),
                   wall_ms=_distribution([s['wall_ms'] for s in samples if 'wall_ms' in s]),
                   cpu_ms=_distribution([s['cpu_ms'] for s in samples if 'cpu_ms' in s]))
    for key in ('external_calls', 'steps', 'computed', 'reused', 'pending', 'candidates'):
        summary[key] = sum(s[key] for s in samples if key in s)
    return summary


def _compare(goal, scenario, timing, memory):
    n = len(timing['full'])
    sides = {p: _summary(timing[p], memory[p]) for p in POLICIES}
    baseline = next((row for row in timing['full'] if 'projection' in row), {})
    reference = baseline.get('projection')
    differences, gains = [], []
    for i, (full, adaptive) in enumerate(zip(timing['full'], timing['adaptive'])):
        pair = (full, adaptive, memory['full'][i], memory['adaptive'][i])
        if not reference or any(s.get('projection') != reference for s in pair):
            differences.append(i + 1)
        if 'wall_ms' in full and 'wall_ms' in adaptive:
            gains.append(full['wall_ms'] - adaptive['wall_ms'])
    correct = not differences and all(not s['failures'] and not s['memory_failures']
                                      for s in sides.values())
    base, new = (sides[p]['wall_ms'] for p in POLICIES)
    target = goal == 'compare' and scenario in TARGETS
    gain = median(gains) if gains else None
    mad = median(abs(d - gain) for d in gains) if gains else None
    clear = bool(gains) and gain > max(mad, 2e3 * time.get_clock_info('perf_counter').resolution)
    delta = median_pct = p95_pct = None
    if len(gains) == n and base['median'] and base['p95']:
        delta = base['median'] - new['median']
        median_pct = 100 * delta / base['median']
        p95_pct = 100 * (new['p95'] - base['p95']) / base['p95']
    meets = median_pct is not None and (median_pct >= MIN_SAVING_PCT and clear if target
                                        else p95_pct <= MAX_REGRESSION_PCT)
    return dict(**sides, pairs=n, correct=correct, projection_sha256=reference,
                full_verdict=baseline.get('verdict'),
                mismatched_pairs=differences, median_saved_ms=delta, median_saved_pct=median_pct,
                p95_regression_pct=p95_pct, paired_median_saved_ms=gain, paired_mad_ms=mad,
                target=target, noise_clear=clear, gate_passed=correct and n >= MIN_PAIRS and meets)


def run(repeat=MIN_PAIRS):
    if type(repeat) is not int or repeat < 1:
        raise ValueError('repeat must be a positive integer')
    goals = {}
    for goal in GOALS:
        passes = []
        for memory in (False, True):
            rows = {s: {p: [] for p in POLICIES} for s in SCENARIOS}
            for i in range(repeat):
                for policy in (POLICIES if i % 2 == 0 else POLICIES[::-1]):
                    samples = _worker(goal, policy, memory)
                    for scenario in SCENARIOS:
                        rows[scenario][policy].append(samples[scenario])
            passes.append(rows)
        goals[goal] = {s: _compare(goal, s, passes[0][s], passes[1][s]) for s in SCENARIOS}
    cases = [case for group in goals.values() for case in group.values()]
    return dict(ok=all(c['correct'] for c in cases), gate_passed=all(c['gate_passed'] for c in cases),
                repeat=repeat, goals=goals, projection_fields=[*PROJECTION, 'pending', 'page_ids'],
                thresholds=dict(min_pairs=MIN_PAIRS, target_median_saved_pct=MIN_SAVING_PCT,
                                other_max_p95_regression_pct=MAX_REGRESSION_PCT,
                                noise='paired median saving > max(paired MAD, two clock ticks)'),
                method=dict(input='knowledge.example(): unchanged, Q1 limit_c +1, snapshot demo-r3',
                            order='full/adaptive then adaptive/full, fresh process per sequence',
                            cold='process start through first result', other='caba.evaluate only',
                            p95='nearest rank', counts='timing totals, excluding memory replays',
                            memory='max incremental traced Python bytes in separate matched replays',
                            python=sys.version.split()[0], platform=sys.platform,
                            cpu_clock_resolution_ms=1e3*time.get_clock_info('process_time').resolution),
                scope='Offline synthetic preflight only. No release or default policy change.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repeat', type=int, default=MIN_PAIRS)
    parser.add_argument('--worker', nargs=4, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        goal, policy, mode, start = args.worker
        report = _sequence(goal, policy, int(start), mode == 'memory')
    else:
        if args.repeat < 1:
            parser.error('--repeat must be positive')
        report = run(args.repeat)
    print(json.dumps(report, ensure_ascii=False, allow_nan=False))
    return 0 if args.worker or report['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
