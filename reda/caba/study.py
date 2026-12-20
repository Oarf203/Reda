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


def sample(xs, ys, model, limit, tolerance, adaptive, budget):
    """The callable is internal only. Holdout values are unavailable during fitting."""
    grid = list(product(range(len(xs)),range(len(ys))))
    train = [p for p in grid if 0 in p]
    blind = [p for p in grid if 0 not in p and
             (p in ((len(xs)-1,len(ys)-1),(len(xs)//2,len(ys)//2)) or
              (p[0]*17+p[1]*13)%11==0)]
    values, estimates, cost = {}, {}, dict(fit=0, validation=0, direct=0, predictions=0)
    reason = 'disabled' if not adaptive else None
    def run(points, phase):
        for p in points:
            if len(values)>=budget:
                return
            if p in values:
                continue
            security.checkpoint()
            values[p] = scalar(model(xs[p[0]],ys[p[1]]))
            cost[phase] += 1
    if adaptive:
        if len(train)+len(blind) >= min(len(grid),budget):
            reason = 'insufficient_budget'
        else:
            run(train, 'fit')
            if abs(values[0,0]) < 1e-12:
                reason = 'singular_pivot'
            else:
                estimates = {(i,j):values[i,0]*values[0,j]/values[0,0] for i,j in grid if i and j}
                cost['predictions'] = len(estimates)
                run(blind, 'validation')
                if any(abs(estimates[p]-values[p])>tolerance for p in blind):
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
                validation=[case(p) for p in blind if cost['validation']],
                max_observed_error=max(errors,default=None), stop='budget_exhausted' if unknown else 'complete',
                samples=[dict(point=case(p), value=v) for p,v in values.items()])


def evaluate(params):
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
    def exact(x,y):
        return calculate(f'x={x!r}\ny={y!r}\n{formula}')['value']
    start = perf_counter_ns()
    result = sample(*axes,exact,scalar(params['limit']),tolerance,enabled,budget)
    result['cost']['wall_ns'] = perf_counter_ns()-start
    return dict(result, snapshot=fingerprint(params))
