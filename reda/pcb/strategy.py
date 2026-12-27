"""Offline stack-up, placement and routing trials. Only service.run can publish a copy."""
from collections import defaultdict
from dataclasses import replace
from datetime import date
import json

from reda.core import security
from reda.core.digest import fingerprint, encode
from reda.hardware_ir.document import require

# Optional Shapely imports stay inside the PCB execution path.
_HARD=('escape','reference','outline','loops','thermal','isolation','assembly_fit')
_LIMITS=('min_width_mil','min_gap_mil','min_drill_mil','min_ring_mil','max_aspect')


def _text(value):
    return isinstance(value,str) and 0<len(value.strip())<=160


def _positive(value):
    return type(value) in (int,float) and 0<value<=1e7


def _date(value):
    try:
        return date.fromisoformat(value) if _text(value) and len(value)==10 else None
    except ValueError:
        return None


def _process_width(board,r):
    """Smallest effective search stroke, including both legs of requested pairs."""
    from .rules import net_width
    if not r.get('net_widths'):
        return r['width']
    from collections import Counter
    pads=Counter(p.net for p in board.pads() if p.net)
    wired={c.net for c in board.copper if c.kind!='pad'}
    requested=set(r['route'] or [n for n,count in pads.items() if count>1 and n not in wired])
    requested.update(r['reroute'])
    for pair in r['pairs']:
        if requested.intersection(pair):
            requested.update(pair)
    return min((net_width(r,n) for n in requested),default=r['width'])


def _limits(r,src):
    # Enforce the intersection, never relax a stricter project constraint.
    limits=dict(r.get('fab_limits',{}))
    for key in _LIMITS:
        value=src[key]
        combine=min if key=='max_aspect' else max
        limits[key]=combine(limits.get(key,value),value)
    return limits


def _screen(row,r,width):
    from .geometry import rectangle
    layers=row.get('layers')
    missing=[]
    conflicts=[]
    today=_date(r['strategy'].get('as_of'))
    if not today:missing.append('as_of')
    for key in ('fab','assembly','revision','dielectric','finish','mask','panel','impedance','currency'):
        if not _text(row.get(key)):missing.append(key)
    for key in ('copper_um','lead_days','price',*_LIMITS):
        if not _positive(row.get(key)):missing.append(key)
    for key in ('valid_from','valid_until','quote_until'):
        d=_date(row.get(key))
        if not d or not today or (today<d if key=='valid_from' else today>d):
            missing.append(key+' 缺失或不在有效期')
    for key in _HARD:
        if row.get(key) is False:conflicts.append(key+' 明确冲突')
        elif row.get(key) is not True:missing.append(key)
    roles=row.get('stack')
    if (type(layers) is not int or not 2<=layers<=16 or not isinstance(roles,str)
            or len(roles)!=layers or set(roles)-set('SGP') or 'S' not in roles):
        missing.append('layers/stack')
    checks={'min_width_mil':width,'min_gap_mil':min(r['clearance'],r.get('trace_gap',r['clearance'])),
            'min_drill_mil':r['drill'],'min_ring_mil':(r['via']-r['drill'])/2,
            'max_aspect':r['thickness_mm']/(r['drill']*.0254)}
    margins={}
    for key,value in checks.items():
        if _positive(row.get(key)):
            margin=row[key]-value if key=='max_aspect' else value-row[key]
            margins[key]=round(margin,6)
            if margin < -1e-7:conflicts.append(f'{key} 设计 {value:.5g}，工艺限值 {row[key]}')
    planes=row.get('planes',r['planes'])
    require(isinstance(planes,dict) and len(planes)<=16,'工艺参考区域无效')
    for layer,areas in planes.items():
        require(layer.isdecimal() and isinstance(areas,list) and 0<len(areas)<=100,'工艺参考层格式无效')
        for area in areas:rectangle(area)
    return dict(id=row['id'],layers=layers,stack=roles,price=row.get('price'),currency=row.get('currency'),
                lead_days=row.get('lead_days'),margins=margins,conflicts=conflicts,gaps=missing,
                status='CONFLICT' if conflicts else 'UNKNOWN' if missing else 'PENDING',
                snapshot=fingerprint(row),spent=0)


def _processes(board,r,rows,allowance,targets,*,schedule=None):
    """Keep the board's outer layer IDs. A trial cannot create a new physical stack-up."""
    from .audit import audit
    for src,row in zip(r['strategy'].get('processes',[]),rows):
        if row['status']!='PENDING':continue
        security.checkpoint()
        count=row['layers']
        if len(board.layers)==count:
            layers=board.layers
        else:
            if any(k not in (1,2) for c in board.copper if c.kind=='trace' for k in c.layers):
                row.update(status='UNKNOWN',gaps=['内层已有走线，不能映射到其他层叠'])
                continue
            layers=(1,*range(3,count+1),2)
        if any(len(c.layers)==1 and c.layers[0] not in layers for c in board.copper):
            row.update(status='UNKNOWN',gaps=['存在未映射的内层焊盘'])
            continue
        if any(c.kind=='trace' and c.width<src['min_width_mil'] for c in board.copper):
            row.update(status='CONFLICT',conflicts=['原板线宽低于工艺能力'])
            continue
        if any(c.kind=='via' for c in board.copper):
            row.update(status='UNKNOWN',gaps=['原有过孔缺少成品孔径与环宽证据'])
            continue
        work=replace(board.clone(),layers=layers)
        work.copper=[replace(c,layers=layers) if len(c.layers)>1 else c for c in work.copper]
        signals=[k for k,role in zip(layers,row['stack']) if role=='S'
                 and (k in board.routable or k not in board.layers)]
        if not signals or any(c.kind=='trace' and c.layers[0] not in signals for c in work.copper):
            row.update(status='CONFLICT',conflicts=['现有走线层与候选信号层不兼容'])
            continue
        opts=dict(r,signal_layers=signals,planes=src.get('planes',r['planes']),
                  copper=src['copper_um']/25.4,fab_limits=_limits(r,src))
        baseline=audit(work,opts)
        if schedule:
            work,opts=schedule.bind(work,opts)
        run=_trial(work,opts,targets,baseline,'astar',allowance,True)
        if r.get('_portfolio') and not run['versions'] and not run['selected']:
            row.update(status='NOT_RUN',gaps=['无试算结果，不能按空候选选工艺'])
            continue
        if schedule and run['selected']:
            _independent(work,opts,run,baseline,schedule)
        check=run['result']
        row.update(spent=run['spent'],budget=allowance,vias=check['vias'],length_mil=check['length_mil'])
        issues=[m for v in run['versions'] for m in v['issues']]
        errors=sorted({m for v in run['versions'] for m in v['failures']} or set(check['failures']))
        if not run['selected'] and (issues or errors or check['open'] or check['failures']):
            row['gaps'].extend(issues)
            if any('预算' in m for m in issues):row['status']='BUDGET_EXHAUSTED'
            elif any('参考平面缺口' in m for m in errors):row['status']='CONFLICT'
            else:row['status']='UNKNOWN'
            if row['status']=='CONFLICT':row['conflicts'].extend(errors)
            else:row['gaps'].extend(errors)
        elif check['unknown'] or not any(m['pins']>=2 for m in check['nets'].values()):
            row.update(status='UNKNOWN',gaps=check['unknown'] or ['无可试布的双端或多端网'])
        elif r['pairs']:
            row.update(status='UNKNOWN',gaps=['差分阻抗与换层过孔尚无验证，等长不能代替'])
        else:
            row['status']='CANDIDATE'
    valid=[row for row in rows if row['status']=='CANDIDATE']
    if len({row['currency'] for row in valid})>1:
        for row in valid:row['gaps'].append('币种不一致，不能直接比价')
        return None
    best=min(valid,key=lambda row:(row['price'],row['lead_days'],row['vias'],row['length_mil'],row['layers']),
             default=None)
    return best['id'] if best else None


def _neighbors(before,after,r):
    """Find the closure of changed copper over both old and new interaction graphs."""
    from .geometry import CopperIndex
    from .rules import hints
    def group(board):
        by_net=defaultdict(list)
        for c in board.copper:by_net[c.net].append(c)
        return by_net
    old,new=group(before),group(after)
    changed={n for n in old.keys()|new.keys() if old[n]!=new[n]}
    affected=set(changed)
    edges=defaultdict(set)
    groups=r['groups']+r['pairs']+hints(r['classes'])
    grounds=[n for n,k in r['classes'].items() if k=='ground']
    high=[n for n,k in r['classes'].items() if k in ('fast','clock','memory')]
    if grounds:groups=groups+[grounds+high+r.get('reference_nets',[])+[n for pair in r['pairs'] for n in pair]]
    for group_names in groups:
        for n in group_names:
            edges[group_names[0]].add(n)
            edges[n].add(group_names[0])
    # Electrical loops link every pin of the participating components. The
    # electrical evaluator itself always sees the whole reconstructed board.
    for row in r['electrical']:
        if row.get('refs'):
            nets={p.net for b in (before,after) for p in b.pads() if p.ref in row['refs'] and p.net}
            if nets:
                root=min(nets)
                edges[root].update(nets)
                for n in nets:edges[n].add(root)
    index=before._index or CopperIndex(before)
    views=((old,index.overlay(before)),(new,index.overlay(after)))
    distance=max(r['clearance'],r.get('trace_gap',0),r.get('fab_limits',{}).get('min_gap_mil',0),
                 *(b.rules.get('spacing',{}).get('max_mil',0) for b in (before,after)))
    touched=0
    queue=list(affected)
    while queue:
        n=queue.pop()
        security.checkpoint()
        for by_net,view in views:
            for c in by_net[n]:
                for d in view.near(c.shape,distance):
                    touched+=1
                    if touched>2000000:return changed,set(r['classes'])
                    if c.net!=d.net and not set(c.layers).isdisjoint(d.layers):
                        edges[n].add(d.net)
        for other in edges[n]-affected:
            affected.add(other)
            queue.append(other)
    return changed,affected


def recheck_local(before,after,r,full,*,previous_rules=None):
    """Re-audit whole affected nets. Reuse only unchanged, disconnected audit partitions."""
    from .audit import audit
    from .electrical import inspect
    from .router import hpwl
    from .strategy_trials import rank
    from .strategy_schedule import rule_key
    all_nets=set(r['classes'])
    changed,affected=_neighbors(before,after,r)
    if ((previous_rules is not None and rule_key(previous_rules)!=rule_key(r))
            or any(c.net not in all_nets or c.kind not in ('trace','pad','via')
            for c in before.copper+after.copper) or before.unknown or after.unknown
            or before.pours or after.pours or before.fills or after.fills
            or before.physical!=after.physical or before.routable!=after.routable
            or before.keepouts!=after.keepouts or before.layers!=after.layers
            or before.outline!=after.outline or before.rules!=after.rules):
        affected=all_nets
    unchanged=all_nets-affected
    if not unchanged:
        check=audit(after,r)
    else:
        def partition(board,names):
            view=replace(board,copper=[c for c in board.copper if c.net in names])
            rules=dict(r,classes={n:k for n,k in r['classes'].items() if n in names},electrical=[],
                       pairs=[p for p in r['pairs'] if p[0] in names],
                       groups=[g for g in r['groups'] if g[0] in names])
            return audit(view,rules)
        cache=r.get('_unchanged',{})
        key=(rule_key(r),tuple(sorted(unchanged)))
        if key not in cache:cache[key]=partition(before,unchanged)
        a,b=cache[key],partition(after,affected)
        merged={**a['nets'],**b['nets']}
        metrics={n:merged[n] for n in r['classes']}
        errors=set(a['failures']+b['failures'])
        notes=sorted(set(a['unknown']+b['unknown']))
        electrical=inspect(after,r,metrics,errors)
        holes=sum(v['vias'] for v in metrics.values())
        groups={(g['kind'],tuple(g['nets'])):g for g in a['groups']+b['groups']}
        check=dict(status='FAIL' if errors else 'UNVERIFIED' if notes else 'PASS',
                   failures=sorted(errors),unknown=notes,nets=metrics,electrical=electrical,
                   length_mil=round(sum(v['length_mil'] for v in metrics.values()),4),
                   vias=holes,hpwl=hpwl(after,r['classes']),
                   score=max(0,100-12*len(errors)-3*len(notes)-min(10,holes*.25)),
                   groups=[groups[(kind,tuple(group))] for kind in ('pair','length')
                           for group in r['pairs' if kind=='pair' else 'groups']],
                   open=[n for n in r['classes'] if metrics[n]['islands']>1])
    keys=('status','failures','open','unknown','nets','groups','electrical','length_mil','vias','hpwl','score')
    mismatch=[k for k in keys if check[k]!=full[k]]
    if rank(check)!=rank(full):mismatch.append('rank')
    return dict(changed=sorted(changed),affected=sorted(affected),reused=sorted(unchanged),
                mode='incremental' if unchanged else 'full',status=check['status'],
                full_status=full['status'],consistent=not mismatch,mismatch=mismatch)


def _gaps(r,check):
    gaps=list(check['unknown'])
    for pair in r['pairs']:
        gaps.append('/'.join(pair)+' 差分阻抗、换层耦合和过孔延迟未验证')
    if any(row['kind']=='timing' for row in r['electrical']):
        gaps.append('仅核对时序线长约束，实际传播延迟未验证')
    if r['mounts_mm']:gaps.append('仅保留安装孔空间，未确认钻孔实体')
    gaps.extend(['原生 DRC、DFM、装配和实测未验证','器件外形仅按焊盘包络估计'])
    return gaps


def _protection(board,r,targets):
    from .rules import FIXED_ROLES
    from .geometry import rectangle
    cfg=r['strategy']
    fixed=set(board.locked)|set(r['fixed'])|{ref for ref,v in cfg.get('roles',{}).items() if v in FIXED_ROLES}
    routed={c.net for c in board.copper if c.kind!='pad'} | board.locked_nets
    fixed.update(p.ref for p in board.pads() if p.net in routed or len(p.layers)>1)
    blocked=[ref+' 已固定、通孔或已布线，禁止直接移动' for ref in sorted(fixed&(set(r['movable'])|set(targets)))]
    blocked.extend(n+' 锁定铜线禁止拆除' for n in sorted(board.locked_nets&set(r['reroute'])))
    from .mechanical import MM
    for x,y,d in r['mounts_mm']:
        area=rectangle([(x-d/2)/MM,(y-d/2)/MM,(x+d/2)/MM,(y+d/2)/MM])
        if board.outline is None or not board.outline.covers(area):
            blocked.append(f'安装孔预留越界 [{x}, {y}] mm')
    if 'region' in cfg:
        region=rectangle(cfg['region'])
        if board.outline is None or not board.outline.covers(region):blocked.append('局部区域超出板框或包含开槽')
        outside={c.net for c in board.copper if c.kind!='pad' and not region.covers(c.shape)}
        blocked.extend(n+' 拆线将越过局部区域' for n in sorted(outside&set(r['reroute'])))
        boxes=board.bounds()
        blocked.extend(ref+' 原位置在局部区域外' for ref in sorted(set(r['movable'])|set(targets))
                       if ref not in boxes or not region.covers(boxes[ref]))
    return sorted(fixed),blocked


def _trial(board,r,targets,initial,engine,budget,local):
    from .strategy_trials import optimize,summary
    opts=dict(r,engine=engine,budget=budget,_local=local,_unchanged={},_origins=board.parts)
    if '_scope' in r:
        schedule=r['_scope'].schedule
        schedule.stats['trials']+=1
        if schedule.disabled:
            board=replace(board,_index=None)
    try:
        return optimize(board,opts,targets,initial,recheck_local=recheck_local)
    except ValueError as exc:
        # A bad placement or escape is a trial failure. Never absorb access/cancel errors.
        if type(exc) is not ValueError or not str(exc).endswith(
                ('没有满足板框和避让要求的位置','扇出路径受阻','扇出需要单面信号焊盘','单条布线路径超过 256 点')):
            raise
        return dict(selected=0,steps=[],spent=budget,result=initial,recheck=None,
                    versions=[dict(engine=engine,version=1,eligible=False,issues=[str(exc)],
                                   operations=0,**summary(initial))])


def _margin(board,steps,r):
    """Conservative free space at changed envelopes and traces, relative to the clearance rule."""
    from shapely.ops import unary_union
    work=_replay(board,steps)
    moved={s['ref'] for s in steps if s['op']=='place_components'}
    routed={s['net'] for s in steps if 'net' in s}
    limits=[]
    fixed=unary_union([work.outline.boundary,*work.keepouts])
    boxes=work.bounds()
    for ref in moved:
        shape=boxes[ref]
        limits.append(shape.distance(fixed))
        limits.extend(shape.distance(other) for key,other in boxes.items() if key!=ref)
    for c in work.copper:
        if c.net in routed and c.kind!='pad':
            limits.append(c.shape.distance(fixed))
    return round(min(limits)-r['clearance'],5) if limits else None


def _independent(board,r,run,initial,schedule):
    """Replay from the input, without sharing copper indices or audit results."""
    from .audit import audit
    security.checkpoint()
    clean=replace(board,_index=None)
    fresh=audit(_replay(clean,run['steps']),{k:v for k,v in r.items() if k!='_scope'})
    schedule.stats['independent_audits']+=1
    if fresh!=run['result']:
        fields=sorted(k for k in fresh.keys()|run['result'].keys() if fresh.get(k)!=run['result'].get(k))
        schedule.difference(run['steps'],fields,'replay',r)
        for v in run['versions']:
            if v['version']==run['selected']:
                v['eligible']=False
                v['issues'].append('独立回放与全板审计不一致，拒绝候选')
        run.update(selected=0,steps=[],result=initial,recheck=None)
        return False
    run['result']=fresh
    return True


def plan(board,r,targets,initial,blockers,*,adaptive=None):
    """Shared offline and project entry. Caller supplies validated scheduling options."""
    from .strategy_schedule import Schedule
    schedule=Schedule(adaptive,r['budget']) if adaptive is not None else None
    trial_rules=r
    if 'solver' in r:
        from .solver import Portfolio
        portfolio=Portfolio(board,r,targets,adaptive)
        trial_rules=dict(r,_portfolio=portfolio)
    result=_plan(board,trial_rules,targets,initial,blockers,schedule)
    if schedule:
        result=schedule.finish(result)
    if 'solver' in r:
        return portfolio.finish(board,r,result,initial,_replay)
    return result


def _plan(board,r,targets,initial,blockers,schedule):
    """Plan on independent clones. No operation from a hypothetical stack is publishable."""
    from .router import priority
    from .strategy_trials import rank,summary
    from .strategy_schedule import jobs,job_name,frontier
    cfg=r['strategy']
    fixed,blocked=_protection(board,r,targets)
    if not cfg.get('restore'):blockers.extend(blocked)
    width=_process_width(board,r)
    rows=[_screen(row,r,width) for row in cfg.get('processes',[])]
    result=dict(selected=0,steps=[],result=initial,spent=0,versions=[],engines={},selected_engine=None)
    detail=dict(status='UNVERIFIED',authorized=False,processes=rows,preferred_process=None,
                fixed=fixed,locked_nets=sorted(n for n in board.locked_nets if n),
                priority=priority(board,r),recheck=None,restored=cfg.get('restore',False),
                rollback=dict(restore=True),gaps=[],tradeoffs=[])
    result['strategy']=detail
    if not rows:detail['gaps'].append('缺少板厂与装配厂能力快照及报价')
    if not cfg.get('as_of') and rows:detail['gaps'].append('缺少评估日期 as_of')
    pending=sum(row['status']=='PENDING' for row in rows)
    queue=[(engine,local) for engine in r['engines'] for local in (False,True)]
    limit=schedule.limit if schedule else r['budget']
    active=schedule and schedule.active
    feasible=active and schedule.goal=='feasible'
    if schedule:
        report=schedule.report
        proposed,omitted=jobs(board,r)
        if schedule.policy=='shadow':
            report['shadow']=dict(order=[job_name(*job) for job in proposed],skipped=omitted)
            report['reason']='影子调度，仅记录建议，全量对照裁决'
        if active and schedule.goal in ('feasible','compare'):
            queue=proposed
            report['skipped'].update(omitted)
            report['reason']='按剩余搜索步动态分配，保留对照结果'
    portfolio=r.get('_portfolio')
    if portfolio:
        # Reserve a real trial for the actual stack before hypothetical stacks.
        queue.sort(key=lambda job:not job[1])
        for row in rows:
            if row['status']=='PENDING' and pending>=portfolio.limit:
                row.update(status='NOT_RUN',gaps=['候选额度优先保留给实际基板'])
                pending-=1
    count=(min(len(queue),portfolio.limit-pending) if portfolio else len(queue))+pending
    allowance=limit//count
    if active and schedule.goal in ('feasible','compare') and limit:
        allowance=max(1,allowance)
    detail['budget_per_trial']=allowance
    inspect_only=active and schedule.goal=='blocker'
    if blockers or cfg.get('restore') or inspect_only or not allowance:
        if blockers:detail.update(status='BLOCKED',gaps=detail['gaps']+blockers)
        elif inspect_only and not cfg.get('restore'):
            if initial['failures']:
                detail.update(status='BLOCKED')
                detail['gaps'].extend(initial['failures'])
                report['counterexample']=initial['failures'][0]
        elif not cfg.get('restore'):
            detail['status']='BUDGET_EXHAUSTED'
            detail['gaps'].append('预算不足以等分给所有对照和工艺试布')
        for row in rows:
            if row['status']=='PENDING':row['status']='NOT_RUN'
        if schedule:
            reason=('保护条件阻断' if blockers else '恢复原板' if cfg.get('restore') else
                    '仅核查基板阻断，未搜索修复' if inspect_only else '搜索预算不足')
            report['reason']=reason
            report['skipped'].update({job_name(*job):reason for job in queue})
            report['skipped'].update({'process:'+row['id']:reason for row in rows if row['status']=='NOT_RUN'})
        detail['gaps'].extend(_gaps(r,initial))
        detail['tradeoffs'].append('保留原板，未生成写入操作')
        return result
    if pending and (feasible or limit<count):
        for row in rows:
            if row['status']=='PENDING':
                row['status']='NOT_RUN'
                reason='优先试布当前基板' if feasible else '搜索预算不足'
                row['gaps'].append(reason)
                report['skipped']['process:'+row['id']]=reason
    elif pending:
        process_rules=dict(r,iterations=1) if portfolio else r
        detail['preferred_process']=_processes(board,process_rules,rows,allowance,targets,schedule=schedule)
        result['spent']=sum(row['spent'] for row in rows)
    for row in rows:
        detail['gaps'].extend(row['id']+' · '+s for s in row['gaps']+row['conflicts'])
        detail['tradeoffs'].append(f"{row['id']} · {row['layers']} 层 · {row['status']} · "
                                   f"报价 {row['price']} {row['currency']} · 交期 {row['lead_days']} 天")
    if rows and not detail['preferred_process']:
        detail['gaps'].append('无证据充分且报价可比的优选工艺')
    runs={}
    if schedule:
        board,r=schedule.bind(board,r)
    verified=False
    for i,(engine,local) in enumerate(queue):
        name=job_name(engine,local)
        if active and schedule.goal in ('feasible','compare'):
            remaining=limit-result['spent']
            if not remaining or (feasible and verified):
                report['skipped'][name]='已独立复核可行候选' if verified else '搜索预算耗尽'
                continue
            allowance=max(1,remaining//(len(queue)-i))
        security.checkpoint()
        trial_rules=r
        if portfolio:
            available=portfolio.limit-portfolio.count
            if available<=0 or portfolio.expired:
                if schedule:report['skipped'][name]='求解额度耗尽'
                continue
            quota=max(1,available//(len(queue)-i))
            trial_rules=dict(r,iterations=min(r['iterations'],quota))
        run=_trial(board,trial_rules,targets,initial,engine,allowance,local)
        if feasible and run['selected'] and _independent(board,r,run,initial,schedule):
            if not run['result']['unknown']:
                verified=True
                report['reason']='候选已独立复核，停止可行性搜索'
        runs[name]=run
        result['spent']+=run['spent']
        for version in run['versions']:
            result['versions'].append(dict(version,trial=name))
        issues=sorted({m for v in run['versions'] for m in v['issues']})
        result['engines'][name]=dict(selected=run['selected'],budget=allowance,spent=run['spent'],
                                      issues=issues,operations=len(run['steps']),
                                      margin_mil=_margin(board,run['steps'],r) if run['selected'] else None,
                                      candidate=fingerprint(run['steps']) if run['selected'] else None,
                                      quality=summary(run['result']),native_drc='UNVERIFIED')
    valid=[name for name,run in runs.items() if run['selected']]
    def order(k):
        if portfolio:
            return (portfolio.rank(runs[k]['result'],len(runs[k]['steps'])),
                    -(result['engines'][k]['margin_mil'] or 0))
        return (rank(runs[k]['result']),len(runs[k]['steps']),-(result['engines'][k]['margin_mil'] or 0))
    if schedule:
        if schedule.policy=='shadow':
            schedule.shadow(runs,proposed,initial,rows)
        if schedule.goal=='compare':
            report['frontier']=frontier(runs,result['engines'])
        # Preserve the original tie order even if a cheap engine ran first.
        valid.sort(key=lambda k:(r['engines'].index(k.split('_',1)[1]),k.startswith('local_')))
    if valid:
        # Compare only independently audited, complete variants. Retain old engine on ties.
        winner=min(valid,key=order)
        best=runs[winner]
        if schedule and not feasible and not _independent(board,r,best,initial,schedule):
            suspect=result['engines'][winner]['candidate']
            for name,engine in result['engines'].items():
                if engine['candidate']!=suspect:continue
                engine.update(selected=0,candidate=None,operations=0,quality=summary(initial),margin_mil=None)
                engine['issues'].append('独立回放不一致，拒绝候选')
                for version in result['versions']:
                    if version['trial']==name and version.get('attempt')==suspect:
                        version['eligible']=False
            detail.update(status='BLOCKED')
            detail['gaps'].extend(['独立回放不一致，保留原板',*_gaps(r,initial)])
            report.pop('frontier',None)
            return result
        result.update(selected=best['selected'],steps=best['steps'],result=best['result'],selected_engine=winner)
        detail['recheck']=best['recheck']
        chosen=best['result']
        detail['tradeoffs'].append(f"{winner} · {len(best['steps'])} 项改动 · "
                                       f"{chosen['vias']} 孔 · {chosen['length_mil']} mil")
    else:
        issues=sorted({s for row in result['versions'] for s in row['issues']+row['failures']})
        detail['gaps'].extend(issues or initial['failures'])
        if any('预算' in issue for issue in issues):detail['status']='BUDGET_EXHAUSTED'
        elif issues or initial['failures']:detail['status']='BLOCKED'
    detail['gaps'].extend(_gaps(r,result['result']))
    return result


def _replay(board,steps):
    from .geometry import track,via
    work=board.clone()
    for step in steps:
        op=step['op']
        if op=='place_components':
            work.move(step['ref'],step['x'],step['y'])
        elif op=='remove_routes':
            work.copper=[c for c in work.copper if c.kind=='pad' or c.net!=step['net']]
        elif op=='add_via':
            work.copper.append(via(step['net'],(step['x'],step['y']),step['diameter'],board.layers,step.get('drill')))
        else:
            require(op=='route_pcb','未知候选操作')
            pts=step['points']
            work.copper.extend(track(step['net'],step['layer'],a,b,step['width']) for a,b in zip(pts,pts[1:]))
    return work

def _board(data,options):
    from .geometry import Board,Copper,rectangle,point,track,via
    from .mechanical import accept
    from .rules import validate
    require(isinstance(data,dict) and not set(data)-{'outline','parts','pads','traces','vias','locked',
            'locked_nets','layers','keepouts','cutouts'},'需要矩形板框、位号和焊盘数据')
    parts=data.get('parts')
    require(isinstance(parts,dict) and 0<len(parts)<=128 and all(map(_text,parts)),'需要 1–128 个器件中心')
    layers=data.get('layers',[1,2])
    require(isinstance(layers,list) and 2<=len(layers)<=16 and layers[0]==1 and layers[-1]==2
            and all(type(k) is int and 1<=k<=256 for k in layers) and len(set(layers))==len(layers),
            '铜层须从 1 到 2，按物理顺序列出')
    board=Board(outline=rectangle(data.get('outline')),layers=tuple(layers),routable=tuple(layers),
                parts={k:point(p) for k,p in parts.items()})
    for key in ('pads','traces','vias','locked','locked_nets','keepouts','cutouts'):
        require(isinstance(data.get(key,[]),list) and len(data.get(key,[]))<=512,key+' 数量无效')
    for cut in data.get('cutouts',[]):
        shape=rectangle(cut)
        require(board.outline.contains_properly(shape),'开槽越界或重叠')
        board.outline=board.outline.difference(shape)
    board.keepouts=[rectangle(k) for k in data.get('keepouts',[])]
    nets=defaultdict(list)
    pins=set()
    for p in data.get('pads',[]):
        require(isinstance(p,dict) and set(p)=={'ref','pin','net','center','size','layers'},'焊盘字段不完整')
        ref,pin,n=p['ref'],p['pin'],p['net']
        require(ref in parts and _text(pin) and _text(n) and (ref,pin) not in pins,'焊盘网络、位号或引脚无效')
        pins.add((ref,pin))
        nets[n].append((ref,pin))
        x,y=point(p['center'])
        w,h=point(p['size'])
        ls=p['layers']
        require(isinstance(ls,list) and all(type(k) is int for k in ls)
                and (ls==layers or (len(ls)==1 and ls[0] in layers)),'焊盘层无效')
        shape=rectangle([x-w/2,y-h/2,x+w/2,y+h/2])
        board.copper.append(Copper('pad',n,tuple(ls),shape,ref,pin,(x,y)))
    require(set(parts)=={p.ref for p in board.pads()},'有器件缺少焊盘几何')
    for t in data.get('traces',[]):
        pts=t['points']
        require(t['net'] in nets and type(t['layer']) is int and t['layer'] in layers
                and isinstance(pts,list) and 2<=len(pts)<=256 and len(board.copper)+len(pts)<=2048,'走线或层无效')
        board.copper.extend(track(t['net'],t['layer'],a,b,t['width']) for a,b in zip(pts,pts[1:]))
    for v in data.get('vias',[]):
        require(v['net'] in nets,'过孔网络无效')
        board.copper.append(via(v['net'],v['center'],v['diameter'],board.layers,v.get('drill')))
    board.locked=set(data.get('locked',[]))
    board.locked_nets=set(data.get('locked_nets',[]))
    require(board.locked<=parts.keys() and board.locked_nets<=nets.keys(),'未知锁定位号或网络')
    require('mechanical' not in options,'纯数据入口不接受工程机械回执')
    r=validate(options,dict(nets=nets,components=parts))
    require(set(r['signal_layers'])<=set(layers) and all(int(k) in layers for k in r['planes']),'信号或参考层无效')
    r['signal_layers']=r['signal_layers'] or [1,2]
    board.keepouts.extend(rectangle(k) for k in r['keepouts'])
    board.keepouts.extend(rectangle(k['area']) for k in r['electrical'] if k['kind']=='isolation')
    accept(board,r,None)
    return board,r


def evaluate(params:dict,*,adaptive=None)->dict:
    """Accept JSON only. No paths, project access, authorization or native EDA execution."""
    base=dict(schema='reda.pcb.strategy.v1',status='UNVERIFIED',authorized=False,unit='mil',
              native_drc='UNVERIFIED',tradeoffs=[],gaps=[])
    if isinstance(adaptive,dict):
        base['scheduling']=dict(goal=adaptive.get('goal','compare'),policy=adaptive.get('policy','full'),
                                reason='输入或工具检查失败，未执行搜索',stats=dict(steps=0,spent=0))
    try:
        from .audit import audit
        require(isinstance(params,dict) and not set(params)-{'board','options'} and
                isinstance(params.get('options',{}),dict) and len(encode(params))<=500000,'需要 board 和可选 options')
        options=dict(params.get('options',{}))
        options.setdefault('strategy',{})
        require(isinstance(options['strategy'],dict),'strategy 需为对象')
        board,r=_board(params.get('board'),options)
        baseline=audit(board,r)
        blockers=[]
        if len(r['movable'])>64:blockers.append('超过单轮布局容量')
        result=plan(board,r,{},baseline,blockers,adaptive=adaptive)
        after=_replay(board,result['steps'])
        detail=result.pop('strategy')
        report=dict(base,**detail,**result,baseline=baseline,baseline_id=fingerprint(params['board']),
                    placement=dict(before=board.parts,after=after.parts,
                                   violations=[row for row in baseline['electrical'] if row['status']=='FAIL']),
                    blockers=blockers)
        return json.loads(encode(report))
    except ImportError as exc:
        return dict(base,status='TOOL_ERROR',gaps=['PCB 几何依赖不可用 · '+str(exc)])
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,OverflowError,RecursionError) as exc:
        if isinstance(exc,(security.AccessDenied,security.ApprovalRequired)) or security.ACTIVE.get():raise
        return dict(base,status='BLOCKED',gaps=['输入或几何检查失败 · '+str(exc)])


def example()->dict:
    """Synthetic fixture only. Its dates, prices and fabrication values are not vendor data."""
    parts={'J1':[40,90],'C1':[340,90],'J2':[40,190],'J3':[340,190]}
    pads=[dict(ref=k,pin='1',net='ADC' if k in ('J1','C1') else 'HOLD',center=v[:],
               size=[10,10],layers=[1]) for k,v in parts.items()]
    board=dict(outline=[0,0,400,240],parts=parts,pads=pads,locked=['J1'],locked_nets=['HOLD'],
               traces=[dict(net='HOLD',layer=1,width=6,points=[[40,190],[340,190]])])
    process=dict(fab='示例板厂',assembly='示例装配厂',revision='synthetic-v1',
                 valid_from='2026-01-01',valid_until='2026-12-31',quote_until='2026-12-31',
                 currency='CNY',lead_days=5,dielectric='示例介质',copper_um=35,finish='示例表面处理',
                 panel='示例单板',mask='示例阻焊',impedance='无受控阻抗需求',
                 min_width_mil=5,min_gap_mil=5,min_drill_mil=10,min_ring_mil=5,max_aspect=8,
                 **{k:True for k in _HARD})
    cfg=dict(as_of='2026-06-01',roles={'J1':'connector','C1':'bypass'},region=[10,20,385,160],
             processes=[dict(process,id='A',layers=2,stack='SG',price=11),
                        dict(process,id='B',layers=4,stack='SGGS',price=30),
                        dict(process,id='C',layers=2,stack='SG',price=7,reference=False)])
    return dict(board=board,options=dict(strategy=cfg,movable=['C1'],route=['ADC'],iterations=1,budget=1200,
                mounts_mm=[[2.54,2.286,.508]],electrical=[
                    dict(kind='bypass',refs=['J1','C1'],max_mil=75,source='合成旁路约束'),
                    dict(kind='sense',net='ADC',max_mil=100,source='合成采样约束'),
                    dict(kind='isolation',area=[150,25,180,150],source='合成隔离带')]))
