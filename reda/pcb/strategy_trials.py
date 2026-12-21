"""Shared bounded PCB trials for project plans and offline strategy comparisons."""
from reda.core import security
from reda.core.digest import fingerprint
from reda.hardware_ir.edit import require
from .audit import audit
from .geometry import rectangle
from .router import placement,route,tune


def rank(report):
    # A shorter route cannot buy its way past an electrical failure.
    return (len(report['failures']),len(report['open']),len(report['unknown']),
            report['vias'],report['length_mil'],report['hpwl'])


def summary(report):
    return {k:report[k] for k in ('status','score','failures','unknown','open','vias','length_mil','hpwl')}


def optimize(board,r,targets,baseline,*,recheck_local=None):
    """Run bounded trials. Strategy callers must supply their incremental cross-check."""
    require(r.get('strategy') is None or callable(recheck_local),'策略候选必须执行增量复核')
    trials=[]
    best=baseline
    selected=0
    steps=[]
    verification=None
    seen=set()
    budget=[r['budget']]
    for trial in range(r['iterations']):
        security.checkpoint()
        copy=board.clone()
        clear=[]
        for net in r['reroute']:
            require(net not in board.locked_nets,'网络存在锁定铜线')
            require(any(c.net==net and c.kind!='pad' for c in board.copper),'网络没有可拆走线')
            copy.copper=[c for c in copy.copper if c.net!=net or c.kind=='pad']
            clear.append(dict(op='remove_routes',net=net))
        keepouts=copy.keepouts
        if r.get('strategy') and 'region' in r['strategy']:
            region=rectangle(r['strategy']['region'])
            copy.keepouts=[*keepouts,copy.outline.difference(region)]
        moves=placement(copy,r,trial,targets)
        routes,misses=route(copy,r,trial,budget)
        tune(copy,routes,r)
        copy.keepouts=keepouts
        candidate=clear+moves+routes
        digest=fingerprint(candidate)
        if digest in seen:
            if trial>=2 or not candidate:break
            continue
        seen.add(digest)
        scope=r.get('_scope')
        recheck=None
        if scope is not None:
            check,recheck,reused=scope.check(board,copy,r,candidate,digest,audit,recheck_local)
        else:
            check=audit(copy,r)
            if recheck_local is not None and candidate:
                recheck=recheck_local(board,copy,r,check)
        eligible=(0<len(candidate)<=64 and not check['failures'] and not check['open'] and not misses)
        if recheck is not None and not (recheck['consistent'] or recheck.get('fallback_consistent')):
            misses.append('增量复核与全板结果不一致，拒绝候选')
            eligible=False
        trials.append(dict(version=trial+1,engine=r['engine'],operations=len(candidate),issues=misses,eligible=eligible,
                           **summary(check)))
        if recheck:
            trials[-1]['recheck']=recheck
        if scope is not None:
            trials[-1].update(audit_reused=reused,attempt=fingerprint(candidate))
        if eligible and (rank(check)<rank(best) or ((targets or clear or r['zones']) and not selected)):
            selected=trial+1
            best,steps=check,candidate
            verification=recheck
        if not candidate or budget[0]<=0:break
    return dict(versions=trials,selected=selected,steps=steps,result=best,spent=r['budget']-budget[0],recheck=verification)
