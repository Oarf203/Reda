"""T-17. Independent R10 reference and exact vs adaptive offline audit."""
from importlib import import_module
from itertools import product
import json
from pathlib import Path
from time import perf_counter_ns

from reda.caba.study import sample
from reda.core.digest import sha

ROOT = Path(__file__).resolve().parents[1]


def reference_replay():
    """Frozen keyword labels, not evidence of manufacturing suitability."""
    from reda.references import analysis, service
    from reda.references.catalog import Candidate
    from reda.caba.wish import rank
    raw = (ROOT/'tests/reference_cases.json').read_bytes()
    data = json.loads(raw)
    missed = []
    for query,voltage,expected in data['queries']:
        hits = []
        for name,title,tags,limits in data['candidates']:
            candidate = Candidate(title,'local',name,name,[dict(path='board.epcb2',kind='pcb')],tags=tags).record()
            if not analysis.matches(query,candidate)[0]:
                continue
            report = dict(facts=dict(input_v=limits))
            result = analysis.evaluate(candidate,report,query,service.parse_voltage(voltage))
            hits.append(dict(result,id=name,scope='research_only',upstream=name,measured=False,cached=False))
        top = [row['id'] for row in rank(hits) if not row['conflicts']][:5]
        if expected not in top:
            missed.append(dict(query=query,expected=expected,top=top))
    return dict(snapshot=sha(raw),queries=len(data['queries']),pool=len(data['candidates']),
                hits=len(data['queries'])-len(missed),missed=missed,scope='固定关键词重排，不是人工盲测')


def paired(model, xs, ys):
    runs = []
    for enabled in (False, True):
        start = perf_counter_ns()
        run = sample(xs,ys,model,.45,.001,enabled,len(xs)*len(ys))
        elapsed = perf_counter_ns()-start
        runs.append(dict(run, elapsed_ns=elapsed))
    direct, cross = runs
    def exact(run):
        return {tuple(s['point']):s['value'] for s in run['samples']}
    if exact(direct)!=exact(cross) or direct['unknown'] or cross['unknown']:
        raise ValueError('自适应与全量精算不一致')
    return dict(counterexamples=len(direct['failures']), equivalent=True,
                direct=dict(**direct['cost'],elapsed_ns=direct['elapsed_ns']),
                cross=dict(**cross['cost'],elapsed_ns=cross['elapsed_ns']),
                fallback=cross['fallback'], max_error=cross['max_observed_error'])


def grouped_duty(system, rows):
    """Reuse only the leg duty in proven CCM, never a whole waveform or loss.

    In R10, ripple/2 is load-independent. Group by input and drop only
    above the conduction transition. Re-run every DCM or borderline point.
    The reference rows are used after evaluation and never to choose groups.
    """
    inputs = json.loads((ROOT/'projects/INV48-CN/R9/link.json').read_bytes())['nominal']
    calls, cache, outputs = 0, {}, []
    started = perf_counter_ns()
    for item, drop in product(inputs,(0,.25,.5,1.)):
        vin, load = item['vin'], item['mean']['front']/system.BUS
        applied = (vin-drop)*system.N
        bus = system.BUS+system.DROP
        transition = (applied-bus)/system.L*(bus/applied)*system.T/2
        safe = applied>bus and load > transition+1e-10
        key = (vin,drop)
        if not safe or key not in cache:
            exact = system.wave(vin,load,drop)
            calls += 1
            if safe:
                if exact['mode']!='CCM':
                    raise ValueError('导通模式切换，禁止共享')
                cache[key] = exact['duty_leg']
            duty = exact['duty_leg']
        else:
            duty = cache[key]
        outputs.append((vin,item['target'],item['bulk'],drop,duty))
    elapsed = perf_counter_ns()-started
    expected = [(r['vin'],r['load_w'],r['bulk_uf'],r['drop_v'],r['duty_leg']) for r in rows]
    if outputs != expected:
        raise ValueError('共享计算与逐点占空比不一致')
    return dict(mode_checks=len(outputs),ccm_keys=len(cache),exact=calls,reused=len(outputs)-calls,
                equivalent=True,elapsed_ns=elapsed,scope='仅占空比，不共享损耗和瞬态结果')


def replay():
    system = import_module('projects.INV48-CN.R10.system')
    artifact = (ROOT/'projects/INV48-CN/R10/system.json').read_bytes()
    original = json.loads(artifact)
    rows = system.evaluate()['grid']
    bad = [r for r in rows if r['duty_leg']>.45]
    low = [r for r in rows if r['vin']==20 and r['drop_v']==.5]
    rated = [r for r in bad if r['load_w']==48]
    if (rows!=original['grid'] or len(rows)!=180 or len(bad)!=15 or
            not all(r['vin']==20 and r['drop_v']==1 for r in bad) or
            len(low)!=15 or not all(r['duty_budget_ok'] for r in low) or
            len(rated)!=3 or not all(r['remaining_loss_w']>0 for r in rated)):
        raise ValueError('R10 回放与冻结预期不同，停止试验')
    boundary = 20-383.8/(44*.45)
    loads = [.001,.002,.003,.005,.01,.02,.05,.1,.15]
    drops = [0,.25,.50,boundary-.001,boundary+.001,.7,.8,.9,1.]
    # Separate transformer ratios. Do not derive training inputs from the saved grid.
    def model(load, drop, ratio=22):
        vin = drop+(20-drop)*ratio/system.N
        return system.wave(vin,load,drop)
    cases = {}
    for ratio in (21,22,23):
        cases[str(ratio)] = paired(lambda x,y:model(x,y,ratio)['duty_leg'],loads,drops)
    def anomaly(x,y):
        return model(x,y)['duty_leg'] + (.25 if (x,y)==(.003,.25) else 0)
    cases['localized'] = paired(anomaly,loads,drops)
    if cases['localized']['counterexamples']<=cases['22']['counterexamples']:
        raise ValueError('未发现局部异常')
    return dict(snapshot=sha(artifact), points=len(rows), failures=len(bad),
                low_drop_checked=len(low), rated_positive_headroom_failures=len(rated),
                conditional_ccm_boundary_v=boundary, modes=sorted({r['mode'] for r in rows}),
                grouped=grouped_duty(system,rows), trials=cases, references=reference_replay(), adaptive_default=False,
                authorized=False, hardware='UNVERIFIED',
                release='BLOCKED', scope='R10 稳态条件模型；不含磁芯、寄生、瞬态和实机效率')


if __name__=='__main__':
    print(json.dumps(replay(),ensure_ascii=False,indent=2))
