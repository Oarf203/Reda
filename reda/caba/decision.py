"""T-01/02. Replayable finite cells, not an interval hull or a release decision."""
from datetime import date, datetime, timezone
from graphlib import TopologicalSorter
from reda.core.digest import fingerprint

RESOURCES = ('minutes', 'money', 'delay_s', 'compute', 'tokens', 'external_calls')


def number(value, *, positive=False):
    if type(value) not in (int, float) or not 0 <= value <= 1e12 or (positive and not value):
        raise ValueError('权重和成本必须为有限非负数，判据权重须为正')
    return value


def indexed(rows):
    if not isinstance(rows, list) or len(rows) > 256:
        raise ValueError('每类最多 256 条')
    result = {}
    for row in rows:
        key = row['id']
        if not isinstance(key, str) or not key.strip() or len(key)>128 or key in result:
            raise ValueError('编号缺失或重复')
        result[key] = row
    return result


def resource(key, value):
    if key == 'external_calls' and type(value) is not int:
        raise ValueError('外部调用次数须为整数')
    return number(value)


def _cost(values):
    if not isinstance(values, dict) or set(values).difference(RESOURCES):
        raise ValueError('未知成本维度')
    return {key: resource(key, value) for key, value in values.items()}


def stop(state, budget):
    """Called before another expansion. Exhaustion never proves impossibility."""
    if set(state)-{'cancelled','tool_failed','attempts','elapsed_s','stagnant','signature','visited','spent'}:
        raise ValueError('未知的调度状态')
    if set(budget)-{'limits','scales','attempts','elapsed_s','stagnant'}:
        raise ValueError('未知的预算字段')
    if state.get('cancelled'):
        return 'cancelled'
    if state.get('tool_failed'):
        return 'tool_failed'
    for key, reason in [('attempts', 'attempt_limit'), ('elapsed_s', 'timeout'),
                        ('stagnant', 'no_gain')]:
        if key in budget and number(state.get(key, 0)) >= number(budget[key]):
            return reason
    if state.get('signature') and state['signature'] in state.get('visited', []):
        return 'repeated_state'
    spent = _cost(state.get('spent', {}))
    for key, limit in _cost(budget.get('limits', {})).items():
        if spent.get(key, 0) > limit:
            return 'budget_exhausted'
    return None


def _schedule(actions, cards, budget, state):
    limits = _cost(budget.get('limits', {}))
    reason = stop(state, budget)
    if reason:
        return dict(actions=[], gated=[], stop=reason)
    remaining = {k: v-state.get('spent', {}).get(k, 0) for k, v in limits.items()}
    if 'attempts' in budget and (type(budget['attempts'])!=int or type(state.get('attempts',0))!=int):
        raise ValueError('次数必须为整数')
    scales = _cost(budget.get('scales', limits))
    pending = {k for k, c in cards.items() if c['verdict'] in ('unknown', 'conflict')}
    pool, gated, plan = [], [], []
    for key, action in indexed(actions).items():
        if not isinstance(action['targets'],list) or not action['targets']:
            raise ValueError('动作需要非空判据列表')
        targets = set(action['targets'])
        if not targets <= cards.keys():
            raise ValueError('动作引用未知判据')
        cost = _cost(action['cost'])
        if not targets & pending:
            continue
        if (action.get('access') != 'read' or action.get('irreversible', False) is not False
                or cost.get('external_calls', 0) or cost.get('money', 0)):
            gated.append(dict(id=key, reason='approval_required'))
        elif any(v and not scales.get(k) and k not in limits for k, v in cost.items()):
            gated.append(dict(id=key, reason='missing_scale' if not limits else 'missing_budget'))
        else:
            pool.append((key, action, targets, cost))
    # Marginal coverage, recomputed after every pick. A blocked child is not a
    # substitute for resolving the parent first. Re-plan after real receipts.
    while pool and pending and ('attempts' not in budget or len(plan)<budget['attempts']-state.get('attempts',0)):
        choices = []
        for key, a, targets, cost in pool:
            cells = sorted(k for k in targets & pending if not cards[k]['blocked_by'])
            if not cells or any(v > remaining.get(k, float('inf')) for k, v in cost.items()):
                continue
            normalized = sum(v / (scales.get(k) or limits[k]) for k, v in cost.items() if v)
            gain = sum(cards[k]['mass'] for k in cells)
            risk = number(a.get('penalty', 0))
            hard = any(cards[k]['hard'] for k in cells)
            probability = a.get('probability')
            value = None
            if probability is not None:
                if number(probability) > 1 or not a.get('basis'):
                    raise ValueError('概率须在 0–1 内并给出估计依据')
                value = (probability * gain - risk) / (normalized + 1e-9)
            choices.append(dict(id=key, cells=cells, cost=cost, normalized=normalized,
                                hard=hard, gain=[0, gain], value=value, basis=a.get('basis')))
        if not choices:
            break
        tier = [c for c in choices if c['hard']] or choices
        if all(c['value'] is not None for c in tier):
            best = min(tier, key=lambda c: (-c['value'], c['normalized'], c['id']))
        else:
            best = min(tier, key=lambda c: (c['normalized'], -c['gain'][1], c['id']))
        plan.append(best)
        pending.difference_update(best['cells'])
        for k in remaining:
            remaining[k] -= best['cost'].get(k, 0)
    if not plan and pending:
        if any(c['reason']=='approval_required' for c in gated):
            reason = 'approval_required'
        elif any(any(v > remaining.get(k, float('inf')) for k, v in cost.items())
                 for _, _, _, cost in pool):
            reason = 'budget_exhausted'
        else:
            reason = 'missing_evidence'
    return dict(actions=[] if reason else plan, gated=gated, stop=reason)


def evaluate(params):
    if set(params)-{'claims','snapshot','state','budget','actions','evidence','withdrawn','context','baseline'}:
        raise ValueError('未识别的命题参数')
    snapshot = params['snapshot']
    cells = indexed(params['claims'])
    if not cells or not isinstance(snapshot, str) or not snapshot.strip():
        raise ValueError('需要非空快照和判据')
    graph, seen = {}, set()
    for key, cell in cells.items():
        if (not all(isinstance(cell.get(k),str) and cell[k].strip() for k in ('target','criterion'))
                or cell.get('condition') in (None,'') or not isinstance(cell.get('requires',[]),list)
                or not isinstance(cell.get('scopes',[]),list)):
            raise ValueError('需明确命题对象、判据、工况和依赖列表')
        identity = fingerprint([cell['target'], cell['criterion'], cell['condition'],
                                cell.get('unit'), cell.get('assumptions')])
        if identity in seen:
            raise ValueError('请合并相同对象、判据与工况，勿按候选重复计权')
        seen.add(identity)
        graph[key] = tuple(dict.fromkeys(cell.get('requires', [])))
        if set(graph[key]).difference(cells):
            raise ValueError('依赖判据不存在')
        if type(cell.get('hard', True)) is not bool:
            raise ValueError('hard 需要布尔值')
    evidence = indexed(params.get('evidence', []))
    withdrawn = set(params.get('withdrawn', []))
    if not withdrawn <= evidence.keys():
        raise ValueError('撤回记录不存在')
    # If the original is retracted its mirrors no longer count as independent
    # support. Removing only a mirror must not retract the original.
    retracted = {(e['claim'],e['source'],e.get('version')) for key,e in evidence.items()
                 if key in withdrawn and not e.get('upstream')}
    today = datetime.now(timezone.utc).date()
    active = {k: {} for k in cells}
    log = []
    for eid, e in evidence.items():
        key = e['claim']
        cell = cells[key]
        if e['direction'] not in ('support', 'refute'):
            raise ValueError('证据方向必须为 support 或 refute')
        reason = None
        if eid in withdrawn or (key,e.get('upstream'),e.get('version')) in retracted:
            reason = 'withdrawn'
        elif (e.get('snapshot') != snapshot or e.get('version') != cell.get('version')
              or e.get('context') != params.get('context')):
            reason = 'stale'
        elif e.get('condition') != cell['condition'] or e.get('assumptions') != cell.get('assumptions'):
            reason = 'outside_scope'
        elif e.get('expires') and date.fromisoformat(e['expires']) < today:
            reason = 'expired'
        elif not all(isinstance(e.get(k), str) and e[k].strip()
                     for k in ('source', 'locator', 'scope')):
            reason = 'missing_provenance'
        elif e['scope'] in ('approval','签认','审批','prediction','预测'):
            reason = 'not_physical_evidence'
        elif cell.get('scopes') and e['scope'] not in cell['scopes']:
            reason = 'scope_mismatch'
        else:
            # One upstream can contradict itself across revisions. Never take a vote.
            source = e.get('upstream') or e['source']
            signs = active[key].setdefault(source, set())
            if e['direction'] in signs:
                reason = 'duplicate'
            signs.add(e['direction'])
        log.append(dict(id=eid, claim=key, reason=reason or 'current', evidence=e))
    cards, roots, total, unresolved = {}, {}, 0, 0
    by_cell = {k:[] for k in cells}
    for entry in log:
        by_cell[entry['claim']].append(entry)
    for key in TopologicalSorter(graph).static_order():
        cell = cells[key]
        parents = [k for k in graph[key] if cards[k]['verdict'] != 'supported']
        signs = set().union(*active[key].values())
        result = ('unknown' if parents or not signs else 'conflict' if len(signs)>1 else
                  'refuted' if 'refute' in signs else 'supported')
        weight = number(cell.get('risk', 1), positive=True)*number(cell.get('weight', 1), positive=True)
        total += weight
        if result in ('unknown', 'conflict'):
            unresolved += weight
        revision = fingerprint([snapshot,params.get('context'),cell,by_cell[key],
                                [cards[p]['revision'] for p in graph[key]]])
        cards[key] = dict(claim=cell, verdict=result, hard=cell.get('hard', True),
                          sources=len(active[key]), blocked_by=parents, mass=weight,
                          revision=revision, evidence=[entry['id'] for entry in by_cell[key]])
        roots[key] = set().union(*(roots[p] for p in parents)) if parents else {key}
    blockers = [k for k, c in cards.items() if c['hard'] and c['verdict'] != 'supported']
    impacts = {k: [p for p in blockers if k in roots[p]] for k in sorted(set().union(*(roots[p] for p in blockers)))}
    schedule = _schedule(params.get('actions', []), cards, params.get('budget', {}), params.get('state', {}))
    lower = [k for k, c in cards.items() if c['verdict']=='supported']
    upper = [k for k, c in cards.items() if c['verdict']!='refuted']
    status = ('CONFLICT' if any(c['verdict'] in ('refuted','conflict') for c in cards.values())
              else 'UNVERIFIED' if unresolved else 'SUPPORTED')
    baseline = params.get('baseline',{})
    if not isinstance(baseline,dict):
        raise ValueError('baseline 需要上次判据版本映射')
    revisions = {key: card['revision'] for key,card in cards.items()}
    changed = sorted(k for k in baseline.keys()|revisions.keys() if revisions.get(k)!=baseline.get(k))
    removed = sorted(baseline.keys()-revisions.keys())
    if removed:
        status = 'BASELINE_CHANGED'
    if removed and not schedule['actions']:
        schedule['stop'] = 'criteria_removed'
    if not schedule['stop'] and not schedule['actions']:
        schedule['stop'] = 'satisfied' if status=='SUPPORTED' else 'counterexample'
    return dict(status=status, snapshot=snapshot, cards=cards, evidence_log=log, blockers=blockers,
                revisions=revisions, changed=changed, removed=removed, as_of=today.isoformat(),
                root_causes=sorted(impacts, key=lambda k: -len(impacts[k])), impacts=impacts,
                coverage=dict(scope='discrete_claims_only', lower=lower, upper=upper,
                              unresolved=unresolved, total=total, criteria=fingerprint(params['claims'])),
                authorized=False, **schedule)


def example():
    return dict(snapshot='demo-1', claims=[
        dict(id='pitch', target='U3', condition='封装 B', criterion='脚距相符', unit='mm', risk=6),
        dict(id='fit', target='U3', condition='封装 B', criterion='装配无干涉', requires=['pitch']),
        dict(id='ref', target='LED', condition='模块', criterion='参考可复现', risk=2, hard=False)],
        evidence=[dict(id='m1', claim='ref', source='样例手册', locator='图 1', scope='文档',
                       snapshot='demo-0', condition='模块', direction='support')],
        budget=dict(limits=dict(minutes=8), attempts=100),
        actions=[dict(id='核对缓存封装图', targets=['pitch'], cost=dict(minutes=1), access='read'),
                 dict(id='扩搜参考', targets=['ref'], cost=dict(minutes=4), access='read'),
                 dict(id='改板', targets=['fit'], cost=dict(minutes=3), access='copy')])
