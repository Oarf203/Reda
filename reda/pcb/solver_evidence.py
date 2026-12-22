"""Scoped solver receipts; solver success does not establish physical readiness."""
from reda.caba.horizon import schedule
from reda.core.digest import fingerprint


def _bounds(board, r, baseline, audit, checked):
    # Within the editable model, unchanged copper cannot be removed. Use
    # the audit's per-net rounding on each immutable net, not weighted HPWL.
    locked={c.net for c in board.copper if c.kind!='pad'}-set(r['reroute'])
    fixed=[baseline['nets'][n] for n in sorted(locked) if n in baseline['nets']]
    metrics={}
    for metric in ('length_mil','vias'):
        floor=round(sum(row[metric] for row in fixed),4)
        metrics[metric]=dict(lower=floor,lower_basis='retained_copper',
                             upper=audit[metric] if checked else None,
                             upper_basis='replayed_geometry' if checked else 'unknown')
    return dict(scope='同一叠层及冻结规则下，保留原铜的离线模型；各指标单独最小化',
                metrics=metrics,global_optimal=False,unresolved=['return_path','thermal','EMC','assembly'])


def _next(evidence,snapshot,budget):
    claims=[]
    experiments=[]
    for key,dim in evidence['dimensions'].items():
        claims.append(dict(id=key,hard=True,mass=4 if key in ('pin_nets','rules','copper') else 2,
                           status={'PASS':'supported','FAIL':'refuted','UNVERIFIED':'unknown'}[dim['status']]))
        action='repair_' if dim['status']=='FAIL' else 'inspect_'
        experiments.append(dict(id=action+key,claim_ids=[key],cost=1))
    # Satisfying one branch is not evidence for another. Measurements
    # remain a new experiment even if every local check passed.
    for name,needs,cost in (
        ('ERC',['pin_nets'],2), ('DRC',['rules','audit','pad_geometry','copper'],2),
        ('DFM',['DRC'],3), ('return_path',['DRC'],3), ('assembly',['mechanical'],3),
        ('simulation',['ERC'],5), ('thermal',['simulation'],5),
        ('bench',['thermal','assembly','DFM','return_path'],15)):
        claims.append(dict(id=name,hard=True,requires=needs,status='unknown'))
        experiments.append(dict(id='verify_'+name,claim_ids=[name],cost=cost))
    return schedule(claims,experiments,budget,snapshot=snapshot)


def report(portfolio,board,r,result,evidence,baseline):
    detail=result['strategy']
    selected=bool(result['selected'])
    audit=result['result']
    admissible=(selected and evidence['replay_matches'] and not evidence['failures']
                and not audit['failures'] and not audit['open'])
    checked=admissible and evidence['status']=='PASS' and audit['status']=='PASS'
    if not evidence['replay_matches'] or (selected and evidence['failures']) or evidence.get('rejected_candidate'):
        state='CHECK_FAILED'
    elif checked:
        state='FEASIBLE'
    elif portfolio.expired:
        state='TIMEOUT'
    else:
        state='UNKNOWN'
    stopped=('restored' if detail['restored'] else 'timeout' if portfolio.expired else
             'candidate_limit' if portfolio.count>=portfolio.limit else
             'step_limit' if detail['status']=='BUDGET_EXHAUSTED' else 'finished')
    digest=fingerprint([portfolio.contract,board.parts,result['steps'],audit,board.rules,
                        [area.wkb_hex for area in board.keepouts],board.outline.wkb_hex if board.outline else None,
                        [(c.net,c.layers,c.shape.wkb_hex,c.ref,c.pin) for c in board.copper]])
    return dict(portfolio.contract,status=state,stop=stopped,candidates=portfolio.count,
                pruned=portfolio.pruned,spent=result['spent'],candidate=selected,
                scope_digest=digest,advice=portfolio.advice,references=portfolio.references,
                bounds=_bounds(board,r,baseline,audit,checked),assurance=evidence,
                next=_next(evidence,digest,portfolio.cfg.get('experiments',6)),
                external_calls=0,scope_note='仅验证所述离线模型；无原生复验、实测或放行权限')
