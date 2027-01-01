"""Shared bounded PCB trials for project plans and offline strategy comparisons."""
from reda.core import security
from reda.core.digest import fingerprint
from reda.core.arguments import require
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
    portfolio=r.get('_portfolio')
    failed=set()
    equivalent=set()
    budget=[r['budget']]
    for trial in range(r['iterations']):
        security.checkpoint()
        if portfolio and not portfolio.admit():break
        copy=board.clone()
        clear=[dict(op='remove_routes',net=net) for net in r['reroute']]
        if clear:
            routed={c.net for c in board.copper if c.kind!='pad'}
            for net in r['reroute']:
                require(net not in board.locked_nets,'网络存在锁定铜线')
                require(net in routed,'网络没有可拆走线')
            remove=set(r['reroute'])
            copy.copper=[c for c in copy.copper if c.net not in remove or c.kind=='pad']
        keepouts=copy.keepouts
        if r.get('strategy') and 'region' in r['strategy']:
            region=rectangle(r['strategy']['region'])
            copy.keepouts=[*keepouts,copy.outline.difference(region)]
        if portfolio:
            moves,routes,misses,log=portfolio.trial(copy,r,trial,targets,budget,failed,equivalent)
            if log.get('pruned'):continue
            failed.update(log['routing'].get('failed_nets',()))
            if misses and not log['routing'].get('failed_nets'):
                failed.update(n for n in r['classes'] if any(n in m.split(' ')[0].split('/') for m in misses))
        else:
            moves=placement(copy,r,trial,targets)
            routes,misses=route(copy,r,trial,budget)
        tune(copy,routes,r)
        copy.keepouts=keepouts
        candidate=clear+moves+routes
        orbit=None
        if portfolio and 'equivalence' in log and not misses:
            # Once routing has run, the router's traversal order cannot
            # matter any more. Only merge identical, net-labelled route
            # sequences on certified equivalent placements within this job.
            orbit=(log['equivalence']['key'],fingerprint(routes))
            if orbit in equivalent:
                portfolio.pruned+=1
                continue
        digest=fingerprint(candidate)
        if digest in seen:
            if portfolio and misses and budget[0]>0:continue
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
        if portfolio:
            trials[-1]['solver']=log
            failed.update(check['open'])
            if eligible and orbit is not None:
                equivalent.add(orbit)
                if not routes and 'adapter' not in portfolio.cfg:
                    equivalent.add(log['equivalence']['order_key'])
        if scope is not None:
            trials[-1].update(audit_reused=reused,attempt=digest)
        better=(portfolio.rank(check,len(candidate))<portfolio.rank(best,len(steps))
                if portfolio else rank(check)<rank(best))
        if eligible and (better or ((targets or clear or r['zones']) and not selected)):
            selected=trial+1
            best,steps=check,candidate
            verification=recheck
        if budget[0]<=0 or (not candidate and not (portfolio and misses and r['movable'])):break
    return dict(versions=trials,selected=selected,steps=steps,result=best,spent=r['budget']-budget[0],recheck=verification)
