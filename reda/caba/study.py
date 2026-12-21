"""T-17. Optional rank-one cross sampling for ordering, never for certification."""
from itertools import product
from time import perf_counter_ns

from reda.core import security
from reda.core.expression import calculate
from reda.core.digest import fingerprint


def example():
    return dict(x=[20,21,22,24,26,28,30], y=[0,.25,.5,.61,.62,.75,1],
                formula='383.8 / (44 * (x - y))', limit=.45, adaptive=True,
                tolerance=.001, budget=49)


def scalar(v):
    if type(v) not in (float,int) or not -1e20 < v < 1e20:
        raise ValueError('请输入有限的模型数值')
    return float(v)


def sample(xs, ys, model, limit, tolerance, adaptive, budget, *, step_limit=None, previous=()):
    """The callable is internal only. Holdout values are unavailable during fitting."""
    grid = list(product(range(len(xs)),range(len(ys))))
    train = [p for p in grid if 0 in p]
    blind = [p for p in grid if 0 not in p and
             (p in ((len(xs)-1,len(ys)-1),(len(xs)//2,len(ys)//2)) or
              (p[0]*17+p[1]*13)%11==0)]
    values, estimates, cost = {}, {}, dict(fit=0, validation=0, direct=0, predictions=0)
    end = budget if step_limit is None else min(step_limit, len(previous)+budget)
    reason = 'disabled' if not adaptive else None
    def run(points, phase):
        for p in points:
            if len(values) >= end:
                return
            if p in values:
                continue
            if len(values) < len(previous):
                values[p] = previous[len(values)]
            else:
                security.checkpoint()
                values[p] = scalar(model(xs[p[0]],ys[p[1]]))
            cost[phase] += 1
    if adaptive:
        if len(train)+len(blind) >= min(len(grid),budget):
            reason = 'insufficient_budget'
        else:
            run(train, 'fit')
            if len(values) < len(train):
                reason = 'partial_fit'
            elif abs(values[0,0]) < 1e-12:
                reason = 'singular_pivot'
            else:
                estimates = {(i,j):values[i,0]*values[0,j]/values[0,0] for i,j in grid if i and j}
                cost['predictions'] = len(estimates)
                run(blind, 'validation')
                if cost['validation'] < len(blind):
                    reason = 'partial_validation'
                elif any(abs(estimates[p]-values[p])>tolerance for p in blind):
                    reason = 'holdout_error'
    order = [p for p in grid if p not in values]
    if not reason:
        order.sort(key=lambda p: abs(estimates[p]-limit))
    run(order, 'direct')
    def case(p):
        return [xs[p[0]], ys[p[1]]]
    unknown = [case(p) for p in grid if p not in values]
    cost.update(exact=len(values), full=len(grid))
    errors = [abs(v-estimates[p]) for p,v in values.items() if p in estimates]
    if not reason and errors and max(errors)>tolerance:
        reason = 'local_error'
    if not unknown and not reason:
        reason = 'no_net_saving'
    failures = [case(p) for p,v in values.items() if v>limit]
    return dict(status='COUNTEREXAMPLE' if failures else 'UNVERIFIED' if unknown else 'GRID_SUPPORTED',
                authorized=False, scope='仅判定精算离散点；未作区间或实物证明',
                failures=failures, unknown=unknown, cost=cost, fallback=reason,
                validation=[case(p) for p in blind if p in values and cost['validation']],
                max_observed_error=max(errors,default=None), stop='budget_exhausted' if unknown else 'complete',
                samples=[dict(point=case(p), value=v) for p,v in values.items()])


def _probe_order(xs, ys):
    grid = list(product(xs,ys))
    corners = list(product((xs[0],xs[-1]),(ys[0],ys[-1])))
    return list(dict.fromkeys(corners+[(xs[len(xs)//2],ys[len(ys)//2])]+grid))


def _until_violation(xs, ys, exact, limit, budget, *, previous=()):
    """A universal discrete threshold needs one witness to fail, all points to pass."""
    order = _probe_order(xs, ys)
    samples, failures = [], []
    for index, (x,y) in enumerate(order[:budget]):
        if index < len(previous):
            value = previous[index]
        else:
            security.checkpoint()
            value = scalar(exact(x,y))
        samples.append(dict(point=[x,y],value=value))
        if value>limit:
            failures.append([x,y])
            break
    count = len(samples)
    unknown = [list(point) for point in order[count:]]
    stop = 'counterexample' if failures and unknown else 'budget_exhausted' if unknown else 'complete'
    return dict(status='COUNTEREXAMPLE' if failures else 'UNVERIFIED' if unknown else 'GRID_SUPPORTED',
                samples=samples, failures=failures, unknown=unknown, stop=stop, authorized=False,
                cost=dict(direct=count,exact=count,full=len(order),predictions=0,fit=0,validation=0),
                scope='仅针对所列网格的全称上限；找到一个实算反例即停，未算点未知。')


def evaluate(params, *, find_violation=False, adaptive=None):
    """Legacy params.adaptive controls fitting. The keyword controls scheduling.

    Pass scheduling.resume back as params.resume with the same model and policy.
    Each call receives a fresh steps allowance. An archive is parsed R10 JSON.
    """
    start = perf_counter_ns()
    if not isinstance(params, dict):
        raise ValueError('扫参输入应为 JSON 对象')
    if adaptive is not None or 'archive' in params:
        from . import boundaries, study_schedule
        params = dict(params)
        resume = params.pop('resume', None)
        if set(params) == {'archive'}:
            result = study_schedule.replay(params['archive'], {} if adaptive is None else adaptive, resume)
            result['cost']['wall_ns'] = perf_counter_ns()-start
            return result
    if set(params)-{'x','y','formula','limit','adaptive','budget','tolerance'}:
        raise ValueError('不支持的扫参字段')
    axes = []
    for key in ('x','y'):
        values = params[key]
        if not isinstance(values,list) or not 2<=len(values)<=32:
            raise ValueError('每轴须有 2–32 个不同的值')
        axis = list(map(scalar,values))
        if len(set(axis))!=len(axis):
            raise ValueError('轴上工况不能重复')
        axes.append(axis)
    formula = params['formula']
    if not isinstance(formula,str) or not 1<=len(formula)<=512 or any(c in formula for c in '\r\n;='):
        raise ValueError('请输入单个关于 x、y 的数值表达式')
    count = len(axes[0])*len(axes[1])
    budget = params.get('budget',count)
    enabled = params.get('adaptive',False)
    tolerance = scalar(params.get('tolerance',0))
    if type(budget)!=int or not 1<=budget<=count or type(enabled)!=bool or tolerance<0:
        raise ValueError('精算次数、近似开关或误差容限无效')
    limit = scalar(params['limit'])
    snapshot = fingerprint(params)
    def exact(x,y):
        return calculate(f'x={x!r}\ny={y!r}\n{formula}')['value']
    if adaptive is not None:
        plan = study_schedule.Schedule(adaptive, snapshot, count, resume, budget)
        screen = (boundaries.screen_grid(*axes, formula, limit) if plan.end > len(plan.previous) else
                  dict(status='unknown', verdict='unknown', reason='not_run', counterexample=None))
        # A decimal enclosure cannot certify floating-point samples. Probe
        # corners, then the centre and remaining grid until a real witness.
        probes = [sorted(axis) for axis in axes]
        if plan.early:
            result = _until_violation(*probes, exact, limit, plan.end, previous=plan.previous)
        else:
            result = sample(*axes, exact, limit, tolerance, enabled, budget,
                            step_limit=plan.end, previous=plan.previous)
        result['boundary'] = screen
        plan.finish(result, limit, _probe_order(*probes))
    elif find_violation:
        result = _until_violation(*axes,exact,limit,budget)
    else:
        result = sample(*axes,exact,limit,tolerance,enabled,budget)
    result['cost']['wall_ns'] = perf_counter_ns()-start
    return dict(result, snapshot=snapshot)
