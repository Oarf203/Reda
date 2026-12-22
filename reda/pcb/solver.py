"""AA: per-preview PCB solver contract. No model, plugin path or authorizations in JSON."""
from time import monotonic

from reda.core.digest import fingerprint, encode
from reda.hardware_ir.document import require


# Registry is closed at the application boundary: JSON cannot name import paths.
PROFILES = {'light': (3, 1), 'standard': (8, 3), 'full': (16, 5)}
OBJECTIVES = ('balanced', 'length', 'vias', 'changes')
FIELDS = {'mode', 'candidates', 'rounds', 'time_ms', 'objective', 'groups', 'near',
          'exchangeable', 'constraints', 'cases', 'proposals', 'experiments',
          'placement', 'negotiation', 'symmetry', 'adapter'}


def validate_request(cfg, parts):
    require(type(cfg) is dict and not cfg.keys()-FIELDS and len(encode(cfg)) <= 200000,
            '求解选项未知或过大')
    require(cfg.get('mode', 'auto') in ('auto', *PROFILES)
            and cfg.get('objective', 'balanced') in OBJECTIVES, '求解模式或目标无效')
    if 'adapter' in cfg:
        from .solver_registry import resolve
        resolve(cfg['adapter'])
    for k, n in (('candidates', 16), ('rounds', 5), ('time_ms', 60000), ('experiments', 100)):
        require(k not in cfg or type(cfg[k]) is int and (0 if k=='experiments' else 1)<=cfg[k]<=n,
                k+' 超出求解预算')
    for key in ('placement','negotiation','symmetry'):
        require(type(cfg.get(key, True)) is bool, key+' 需要布尔值')
    for key in ('groups','near','exchangeable'):
        rows=cfg.get(key,[])
        require(type(rows) is list and len(rows)<=64, '关系数量无效')
        used=set()
        for row in rows:
            require(type(row) is list and 2<=len(row)<=(2 if key=='near' else 64)
                    and all(type(x) is str and x in parts for x in row)
                    and len(set(row))==len(row), key+' 含未知或重复器件')
            if key=='exchangeable':
                require(not used.intersection(row),'交换组不得重叠')
                used.update(row)
    require(type(cfg.get('cases',[])) is list and len(cfg.get('cases',[]))<=32
            and type(cfg.get('constraints',{})) is dict, '请提供本机拓扑案例和条件')
    require(type(cfg.get('proposals',[])) is list and len(cfg.get('proposals',[]))<=32,
            '语义提案超限')


def _complexity(board,r):
    pads=board.pads()
    signals=sum(k in ('fast','clock','memory') for k in r['classes'].values())
    density=sum(p.shape.area for p in pads)/max(board.outline.area,1) if board.outline else 1
    factors=dict(pads=len(pads), movable=len(r['movable']), nets=len(r['classes']),
                 critical=signals, pairs=len(r['pairs']), layers=len(board.layers),
                 occupancy=round(density,4), constraints=len(r['electrical'])+len(board.keepouts))
    score=sum((len(pads)>80, len(pads)>300, signals>=2, bool(r['pairs']),
               density>.2, len(board.layers)>2, len(r['movable'])>8, factors['constraints']>6))
    return factors, score, ('light' if score==0 else 'standard' if score<4 else 'full')


def _references(board,r,cfg):
    from reda.references.topology import retrieve
    parts={ref:dict(role=r['strategy'].get('roles',{}).get(ref,'component'), pins={})
           for ref in board.parts}
    conditions=cfg.get('constraints',{})
    if 'layers' in conditions:
        require(type(conditions['layers']) is int and conditions['layers']==len(board.layers),
                '参考检索层数与原板冲突')
    try:
        for pad in board.pads():
            pins=parts[pad.ref]['pins']
            if pins.setdefault(pad.pin,pad.net)!=pad.net:
                raise ValueError('pin_conflict')
        return retrieve(dict(parts=parts,constraints=conditions),cfg.get('cases',[]))
    except ValueError as exc:
        if 'constraints' in cfg or cfg.get('cases'):
            raise
        return dict(matches=[], rejected=[], groups=[], near=[], unavailable=str(exc),authorized=False)


class Portfolio:
    """Mutable only for the lifetime of one plan. Each process has separate trials."""
    def __init__(self,board,r,targets,adaptive):
        from reda.generation.catalog import design_advice
        self.cfg=cfg=r['solver']
        factors,score,mode=_complexity(board,r)
        if cfg.get('mode','auto')!='auto':
            mode=cfg['mode']
        cap,rounds=PROFILES[mode]
        self.limit=min(cap,cfg.get('candidates',cap))
        self.rounds=min(rounds,cfg.get('rounds',rounds))
        self.mode=mode
        self.started=monotonic()
        self.count=0
        self.expired=False
        self.pruned=0
        self.objective=cfg.get('objective','balanced')
        self.references=_references(board,r,cfg) if cfg.get('cases') or cfg.get('constraints') or mode!='light' else {}
        self.advice=[design_advice(x,board.parts,r['classes']) for x in cfg.get('proposals',[])]
        self.relations=dict(mode=mode,exchangeable=cfg.get('exchangeable',[]))
        for k in ('groups','near'):
            hints=[row['refs'] for row in self.advice if row['effect']==k]
            self.relations[k]=cfg.get(k,[])+self.references.get(k,[])+hints
        self.priority=[n for row in self.advice if row['effect']=='priority' for n in row['nets']]
        self.negotiate=cfg.get('negotiation',mode!='light' or bool(self.priority))
        self.contract=dict(schema='reda.solver.v1',problem='pcb_placement_routing',mode=mode,
            objective=self.objective,complexity=dict(score=score,factors=factors),
            scope=dict(movable=r['movable'],targets=sorted(targets),route=r['route'],reroute=r['reroute']),
            engines=r['engines'],adapter=cfg.get('adapter'),requested=cfg.get('mode','auto'),
            rules_digest=fingerprint({k:v for k,v in r.items() if not k.startswith('_')}),
            budget=dict(candidates=self.limit,rounds=self.rounds,time_ms=cfg.get('time_ms'),
                        steps=min(r['budget'],(adaptive or {}).get('budget',{}).get('steps',r['budget']))),
            checkers=['full_geometry','independent_replay','protected_objects','native_readback_on_copy'],
            rollback='discard_copy',proof_level='heuristic_solver',release=False,authorized=False)

    def timeout(self):
        if 'time_ms' in self.cfg and (monotonic()-self.started)*1000>=self.cfg['time_ms']:
            self.expired=True
        return self.expired

    def admit(self):
        if self.count>=self.limit or self.timeout():
            return False
        self.count+=1
        return True

    def rank(self,check,size):
        before=(len(check['failures']),len(check['open']),len(check['unknown']))
        vias,length=check['vias'],check['length_mil']
        cost={'length':(length,vias,size), 'vias':(vias,length,size),
              'changes':(size,vias,length),'balanced':(vias,length,check['hpwl'],size)}
        return before+cost[self.objective]

    def trial(self,board,r,variant,targets,budget,failed,seen):
        from . import router
        local=r.get('_local')
        log={}
        aa=dict(self.relations,failed_nets=sorted(failed))
        # No runtime handles are included in signatures or passed to search engines.
        opts={k:v for k,v in r.items() if k not in ('_portfolio','solver','_scope')}
        opts.update(_aa=aa,_aa_log={})
        placer=router.placement
        if local and self.cfg.get('placement',True):
            from .hierarchical import placement
            placer=placement
        log['placer']=placer.__module__.split('.')[-1]
        moves=placer(board,opts,variant,targets)
        log['placement']=opts['_aa_log']
        if self.timeout():
            log['routing']={}
            return moves,[],['布局后时间预算耗尽'],log
        if self.cfg.get('symmetry',True) and (aa['exchangeable'] or self.mode=='full') and local:
            from .equivalence import signature
            info=signature(board,opts,targets,moves)
            log['equivalence']=info
            # A failed or budget-limited search is never an equivalence witness.
            # Only skip an identical router input, not a different path ordering.
            if info['order_key'] in seen:
                self.pruned+=1
                log['pruned']=True
                return moves,[],[],log
        opts.update(_aa=dict(aa,rounds=self.rounds,priority=self.priority),_aa_log={})
        engine=router.route
        if local and 'adapter' in self.cfg:
            from .solver_registry import resolve
            engine=resolve(self.cfg['adapter'])
        elif local and self.negotiate:
            from .negotiation import route
            engine=route
        log['router']=engine.__module__.split('.')[-1]
        routes,misses=engine(board,opts,variant,budget)
        log['routing']=opts['_aa_log']
        if self.timeout():
            misses=[*misses,'试布后时间预算耗尽']
        return moves,routes,misses,log

    def finish(self,board,r,result,baseline,replay):
        from .assurance import verify
        from .solver_evidence import report
        selected=result['selected']
        readback=replay(board,result['steps'])
        evidence=verify(board,readback,r,result['steps'])
        same=evidence.pop('audit')==result['result']
        evidence['replay_matches']=same
        if selected and (evidence['status']=='FAIL' or not same):
            evidence['rejected_candidate']=fingerprint(result['steps'])
            engine=result['selected_engine']
            for v in result['versions']:
                if v.get('trial')==engine and v['version']==selected:
                    v.update(eligible=False)
                    v['issues'].append('独立保护或全板回放失败')
            result['engines'][engine].update(selected=0,candidate=None,operations=0)
            result.update(selected=0,steps=[],selected_engine=None,result=baseline)
            detail=result['strategy']
            detail.update(status='BLOCKED',recheck=None,tradeoffs=['独立复核不符，丢弃试算副本'])
            detail['gaps'].extend(evidence['failures'] or ['独立全板复核不一致'])
            result.get('scheduling',{}).pop('frontier',None)
        result['solver']=report(self,board,r,result,evidence,baseline)
        return result
