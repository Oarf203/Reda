"""One plan only. No project state, approval, native check or receipt is cached."""
from collections import defaultdict
from copy import deepcopy
from dataclasses import replace

from reda.core.digest import fingerprint
from reda.hardware_ir.document import require
from .geometry import CopperIndex


def rule_key(r):
    # Exclude only search controls and in-memory bookkeeping. Future validated
    # rules (including per-net widths) must participate without an allowlist.
    ignore={'engine','budget','_local','_origins','_unchanged','_schedule','_scope','_portfolio'}
    return fingerprint(['pcb.audit.v1','mil','binary64',{k:v for k,v in r.items() if k not in ignore}])


def jobs(board,r):
    """Prune only proven inapplicability. A plated pad can bridge signal layers."""
    pads=defaultdict(list)
    for p in board.pads():
        pads[p.net].append(p)
    wired={c.net for c in board.copper if c.kind!='pad'}
    requested=set(r['route'] or [n for n,ps in pads.items() if len(ps)>1 and n not in wired])
    requested.update(r['reroute'])
    pairs={n for pair in r['pairs'] for n in pair}
    singles=requested-pairs
    must_jump=any(len(pads[n])==2 and not set(r['signal_layers']).intersection(
                  pads[n][0].layers,pads[n][1].layers) for n in singles)
    paired_only=bool(requested) and not singles
    engines=r['engines']
    order=sorted(engines,key=lambda engine:engine!='channel')
    omitted={}
    if 'astar' in engines and 'channel' in engines and (must_jump or paired_only):
        order=['astar']
        for prefix in ('legacy_','local_'):
            omitted[prefix+'channel']='必须换层' if must_jump else '仅含差分对，共用成对搜索'
    return [(engine,local) for local in (False,True) for engine in order],omitted


def job_name(engine,local):
    return ('local_' if local else 'legacy_')+engine


def frontier(runs,engines):
    """Retain the steps and all origins of each non-dominated engine winner."""
    rows={}
    for name,run in runs.items():
        if not run['selected']:continue
        engine=engines[name]
        key=engine['candidate']
        quality=engine['quality']
        margin=engine['margin_mil']
        cost=(len(quality['unknown']),quality['vias'],quality['length_mil'],quality['hpwl'],
              len(run['steps']),-margin if margin is not None else float('inf'))
        if key not in rows:
            rows[key]=(cost,dict(candidate=key,trials=[],steps=run['steps'],quality=quality,margin_mil=margin))
        rows[key][1]['trials'].append(name)
    return [row for cost,row in rows.values()
            if not any(other!=cost and all(x<=y for x,y in zip(other,cost)) for other,_ in rows.values())]


class Schedule:
    def __init__(self,config,budget):
        require(isinstance(config,dict),'adaptive 需为对象')
        self.goal=config.get('goal','compare')
        self.policy=config.get('policy','full')
        require(self.goal in ('blocker','feasible','compare','acceptance') and
                self.policy in ('full','shadow','adaptive'),'未知策略目标或模式')
        limits=config.get('budget',{})
        require(isinstance(limits,dict),'budget 需为对象')
        cap=limits.get('steps',budget)
        require(type(cap) is int and cap>=0,'搜索步数上限无效')
        self.limit=min(cap,budget)
        self.active=self.policy=='adaptive'
        self.stats=dict(limit=self.limit,spent=0,trials=0,candidate_audits=0,
                        reused=0,duplicates=0,independent_audits=0,index_builds=0,
                        incremental=0,full_rechecks=0,fallbacks=0)
        self.report=dict(goal=self.goal,policy=self.policy,reason='完整对照',stats=self.stats,
                         skipped={},differences=[])
        self.disabled=False

    def bind(self,board,r):
        # A separate scope even for process trials whose operation lists match.
        scope=AuditScope(self,board)
        if scope.index is not None:
            board=replace(board,_index=scope.index)
        return board,dict(r,_scope=scope)

    def difference(self,steps,keys,stage,r):
        self.disabled=True
        self.stats['fallbacks']+=1
        self.report['differences'].append(dict(stage=stage,fields=keys,steps=steps,rules=rule_key(r),
                                               trial=self.stats['trials']))

    def shadow(self,runs,proposed,initial,rows):
        plan=self.report['shadow']
        if self.goal=='acceptance':
            plan.update(order=list(runs),skipped={})
        elif self.goal in ('blocker','feasible'):
            done=self.goal=='blocker'
            for engine,local in proposed:
                name=job_name(engine,local)
                if done:
                    plan['skipped'][name]='仅查基板' if self.goal=='blocker' else '已有待独立复核候选'
                elif name not in runs:
                    plan['skipped'][name]='求解额度不足，未试算'
                elif runs[name]['selected'] and not runs[name]['result']['unknown']:
                    done=True
            for row in rows:
                if 'budget' in row:plan['skipped']['process:'+row['id']]='优先核查当前基板'
            if self.goal=='blocker' and initial['failures']:
                plan['counterexample']=initial['failures'][0]
        plan['order']=[k for k in plan['order'] if k not in plan['skipped']]

    def finish(self,result):
        self.stats.update(spent=result['spent'],steps=result['spent'],step_limit=self.limit,
                          remaining=self.limit-result['spent'],external_calls=0)
        self.report['deferred']=[dict(task=k,reason=v) for k,v in self.report['skipped'].items()]
        if self.disabled:
            self.report['reason']='复核存在差异，已停用复用并退回全板复核'
        elif result['strategy']['status']=='BUDGET_EXHAUSTED':
            self.report['reason']='搜索预算不足，未证明无解'
        result['scheduling']=self.report
        return result


class AuditScope:
    """A base board and its immutable process assumptions live for one trial set."""
    def __init__(self,schedule,board):
        self.schedule=schedule
        self.index=CopperIndex(board) if schedule.active and not schedule.disabled else None
        self.schedule.stats['index_builds']+=int(self.index is not None)
        self.cache={}
        self.partitions={}

    def check(self,before,after,r,steps,digest,audit,recheck):
        schedule=self.schedule
        stats=schedule.stats
        # Operation order and unrounded copper order both matter (e.g. tuning).
        # Same steps under another base board never reach this scope.
        rules=rule_key(r)
        key=(rules,digest,tuple(after.copper),tuple(after.parts.items()))
        reusable=schedule.active and not schedule.disabled and bool(steps)
        if key in self.cache:
            stats['duplicates']+=1
            if reusable:
                stats['reused']+=1
                return (*deepcopy(self.cache[key]),True)
        stats['candidate_audits']+=1
        full=audit(after,r)
        local=None
        if steps:
            if schedule.disabled:
                fresh=audit(after,r)
                stats['full_rechecks']+=1
                mismatch=[k for k in full if fresh.get(k)!=full[k]]
                local=dict(mode='full',consistent=fresh==full,reused=[],affected=sorted(r['classes']),
                           status=fresh['status'],full_status=full['status'],mismatch=mismatch,fallback=True)
                if fresh!=full:schedule.difference(steps,mismatch,'full',r)
            else:
                opts=dict(r,_unchanged=self.partitions) if reusable else r
                local=recheck(before,after,opts,full)
                stats['incremental' if local.get('mode')=='incremental' else 'full_rechecks']+=1
                if not local['consistent']:
                    schedule.difference(steps,local.get('mismatch',['unknown']),'partition',r)
                    self.cache.clear()
                    self.partitions.clear()
                    # Throw away the partition result, never its discrepancy record.
                    fresh=audit(after,r)
                    stats['full_rechecks']+=1
                    local=dict(local,fallback=True,mode='full',reused=[],affected=sorted(r['classes']),
                               fallback_consistent=schedule.active and fresh==full)
                    full=fresh
                elif not schedule.disabled:
                    self.cache[key]=deepcopy((full,local)) if reusable else None
        return full,local,False
