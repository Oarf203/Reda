"""X engineering preflight. Input data are declarations, never trusted receipts."""
from reda.core.digest import fingerprint
from . import priorities, relations, rules


def example():
    """Independent synthetic engineering slices, not a signed hardware project."""
    from . import design, power, production
    return dict(snapshot='demo-r2', design=design.example(), power=power.example(),
                production=production.example(), changed=['Q1'], graph=relations.example(),
                experience=dict(blocks={'power':['U1','U2'],'thermal':['Q1']}),
                facts={'enclosure':True},
                checks=[dict(id='space', subject='Q1', rule=11, when={'enclosure':True},
                             allowed=[0,2.3], unit='mm', source='示例机壳图 R2',
                             measurement=dict(snapshot='demo-r2', interval=[2.1,2.4],
                                              unit='mm', source='示例高度包络 R2'))],
                comparison=dict(objectives={'cost':'CNY','lead':'day'}, options=[
                    dict(id='A',values={'cost':80,'lead':7},source='示例 A'),
                    dict(id='B',values={'cost':90,'lead':3},source='示例 B'),
                    dict(id='C',values={'cost':70,'lead':2},source='示例 C',requires=['check.space'])]))


def _draft(report, params, revision, page=None):
    """Bridge only obligations. No X status, arbitrary actions, PCB writes or approvals."""
    if not report['selected']:
        return None
    claims, by_kind, inputs = [], {}, {}
    raw = params.get('design',{}).get('text')
    for row in report['findings'] if page is None else page:
        if row['deferred'] or row['status']=='conditional':
            continue
        if len(claims)>=12:
            break
        key = 'x-'+fingerprint(row['id'])[:16]
        claims.append(dict(id=key, target='、'.join(row['subjects'][:3])[:128] or '工程评审',
                           hard=row['blocking'], criterion=row['title'],
                           condition=dict(topic=row['id'], rules=row['rules'], next=row['next']),
                           risk={'high':3,'medium':2,'low':1}[row['risk']]))
        kind = row.get('action')
        if row.get('question'):
            kind = 'ask_requirement'
        if kind not in ('ask_requirement','derive_constraints','search_reference','inspect_part_fit',
                        'select_topology','plan_schematic','choose_process','inspect_local_copper',
                        'check_assembly','run_study','repair_claim'):
            continue
        if kind in ('ask_requirement','derive_constraints','search_reference') and isinstance(raw,str) and raw.strip():
            inputs['wish'] = dict(text=raw,local=False)
        if kind=='plan_schematic' and 'board' in params:
            inputs['schematic'] = dict(params['board'])
        by_kind.setdefault(kind,[]).append(key)
    if not by_kind:
        return None
    decision = dict(snapshot=revision,claims=claims,context={'preflight':fingerprint(params)})
    goals = [dict(kind=kind,claim_ids=ids,params={}) for kind,ids in by_kind.items()]
    return dict(mode='propose',decision=decision,goals=goals,inputs=inputs,
                limits=dict(top=len(goals),parallel=2,k=1))


def _domain(name, data, scope):
    if not isinstance(data,dict):
        raise ValueError(name+' 需要 JSON 对象')
    if name=='design':
        from . import design
        return design.evaluate(data),False
    if name=='experience':
        from . import experience
        return experience.evaluate(data,complete=scope is None),False
    if name=='power':
        from . import power as module
    else:
        from . import production as module
    if scope is None:
        return (module.evaluate(data,complete=True) if name=='production' else module.evaluate(data)),False
    # Reuse only bounded geometry/thermal computations on identical data.
    # No cached file reads, requests for approval, questions or verifier output.
    return relations.checked(name+':'+scope,data,module.evaluate)


def evaluate(params, *, project=None, snapshot=None, adaptive=None):
    domains = ('design','power','production','experience')
    fields = {*domains,'board','snapshot','graph','changed','checks','facts','review','comparison','max_cost'}
    if not isinstance(params,dict) or params.keys()-fields:
        raise ValueError('预审仅接受分领域数据、工程版本、规则、依赖及预算')
    if not any(k in params for k in (*domains,'board','comparison','graph','checks','review')):
        raise ValueError('请提供预审资料，或载入示例')
    rows, info, inferred, hits = [], None, {}, 0
    if 'board' in params:
        from .board import inspect
        rows,info,inferred = inspect(project,params['board'],snapshot)
    current = params.get('snapshot')
    if current is not None:
        rules.text(current)
    if info:
        if current is not None and current!=info['snapshot']:
            raise ValueError('工程与预审快照不一致')
        current = info['snapshot']
    graph = params.get('graph',inferred)
    if (not isinstance(graph,dict) or graph.keys()-{'edges','complete'}
            or not isinstance(graph.get('edges',[]),list) or len(graph.get('edges',[]))>1024):
        raise ValueError('工程关系图限 1024 条有向边')
    changes = params.get('changed',[])
    if not isinstance(changes,list) or len(changes)>256:
        raise ValueError('请按节点列表指定变更，最多 256 个')
    impact = relations.analyze(graph,changes)
    checked,skipped = rules.compare(params.get('checks',[]),params.get('facts',{}),current)
    rows.extend(checked)
    rows.extend(rules.manual(params.get('review',[])))
    scope = fingerprint([str(project) if project else None,current])
    plan = None
    if adaptive is not None:
        from .schedule import Plan
        plan = Plan(params, adaptive, scope, current, rows, skipped, domains)
    for name in domains:
        if name not in params:
            continue
        data = params[name]
        if name=='experience' and current and isinstance(data,dict):
            if data.get('snapshot',current)!=current:
                raise ValueError('案例复核与当前工程快照不一致')
            data = dict(data,snapshot=current)
        if plan:
            rows.extend(plan.evaluate(name,data,_domain))
            continue
        extra, hit = _domain(name,data,scope)
        rows.extend(extra)
        hits += int(hit)
    report = priorities.prioritize(rows,impact,params.get('max_cost',6))
    page = plan.finish(report) if plan else None
    if plan:
        hits = plan.reused
    comparison = None
    if 'comparison' in params:
        comparison = priorities.pareto(params['comparison'],rows)
    linked = sorted({n for r in rows for n in r['rules']})
    revision = current or fingerprint(params)
    report.update(snapshot=revision, graph=impact, board=info, skipped=skipped,
                  topics=[rules.topic(n).copy() for n in linked], comparison=comparison,
                  stats=dict(active=len(rows), cache_hits=hits, topics=len(linked),
                             skipped=len(skipped), deferred=sum(r['deferred'] for r in rows)),
                  proposal_request=_draft(report,params,revision,page),
                  authorized=False, production='BLOCKED',
                  scope='只读预审，仅限本次资料与模型；关联清单不等于全部检查。未认证来源，不替代原生、实测或制造验收。')
    return report
