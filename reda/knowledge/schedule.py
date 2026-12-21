"""Y-02/04: freeze the work list before spending discretionary preview steps.

A step here is one domain evaluation, not a count of risks it happens to
discover. Explicit checks, manual obligations and snapshot reads are mandatory.
Neither a user impact graph nor a cache entry changes applicability.
"""
from reda.core.digest import fingerprint
from reda.caba.adaptive import PAGE


class Plan:
    def __init__(self, params, options, scope, current, mandatory, skipped, domains):
        self.opts = options
        self.scope = scope
        self.current = current
        self.tasks = []
        self.missed = []
        self.steps = self.proposed = self.reused = self.computed = 0
        self.domains = [name for name in domains if name in params]
        self.key = fingerprint(['preflight-v1', scope, params])
        self.witness = next((r['id'] for r in mandatory if current and
                             r['id'].startswith('check.') and r['status']=='refuted'
                             and r.get('source') and 'interval' in r['bounds']), None)
        for row in mandatory:
            self.tasks.append(dict(id=row['id'], level=0, status='computed',
                                   verdict=row['status'], reason=row['reason']))
        for row in skipped:
            self.tasks.append(dict(id='check.'+row['id'], level=0, status='skipped',
                                   reason='适用条件明确不成立，保留依据。'))
        for name in self.domains:
            self.tasks.append(dict(id='domain.'+name, level=1, status='pending',
                                   inputs=fingerprint(params[name])))

    def evaluate(self, name, data, evaluator):
        if not isinstance(data, dict):
            raise ValueError(name+' 需要 JSON 对象')
        task = next(t for t in self.tasks if t['id']=='domain.'+name)
        opts = self.opts
        policy = opts['policy']
        limit = opts['budget'].get('steps', len(self.domains))
        reason = None
        if opts['focus'] and opts['focus'] != name:
            reason = '不在本次焦点，切换完整验收后复核。'
        elif self.witness and opts['goal']=='blocker' and not opts['focus']:
            reason = '已有同版范围反例 '+self.witness+'；其余领域仍待验。'
        elif self.proposed >= limit:
            reason = '领域计算预算不足，增加步数后复核。'
        if reason is None:
            self.proposed += 1
        if policy == 'shadow':
            task.update(planned='deferred' if reason else 'computed')
        if (policy == 'adaptive' and reason) or self.steps >= limit:
            task.update(status='deferred', verdict='unknown',
                        reason=reason if policy=='adaptive' else '领域计算预算不足，增加步数后复核。')
            return []
        self.steps += 1
        reuse = policy == 'adaptive' and self.current and opts['goal']!='acceptance'
        if reuse and name in ('power', 'production'):
            from .relations import incremental
            rows, stats = incremental(name, data, self.scope, complete=True)
        elif name == 'design':
            from . import design
            rows = design.evaluate(data, scope=self.scope if reuse else None, complete=True)
            hits = sum(r.pop('execution', None)=='reused' for r in rows)
            stats = dict(hits=hits, computed=len(rows)-hits)
        else:
            # Explicit control runs and acceptance rebuild every domain.
            # In particular, do not use X's whole-domain cache here.
            rows, hit = evaluator(name, data, None)
            stats = dict(hits=int(hit), computed=int(not hit))
        self.reused += stats['hits']
        self.computed += stats['computed']
        cached = stats['hits'] and not stats['computed']
        info = '纯计算复用。' if cached else '核对本次输入。'
        if stats['hits']:
            info += f"复用子项 {stats['hits']}，计算 {stats['computed']}。"
        if policy == 'shadow' and reason:
            lost = [r['id'] for r in rows if r['status'] in ('refuted','conflict')]
            self.missed.extend(lost)
            info += '影子计划拟延期：'+reason+f'可能漏掉 {len(lost)} 条反例或冲突。'
        task.update(status='reused' if cached else 'computed', reason=info,
                    checks=stats, findings=[r['id'] for r in rows])
        return rows

    def finish(self, report):
        eligible = [r for r in report['findings'] if not r['deferred'] and r['status']!='conditional']
        offset = self.opts['offset']
        if offset and offset >= len(eligible):
            raise ValueError('当前页已失效，请从第一页重新预审')
        page = eligible[offset:offset+PAGE]
        counts = {k:sum(t['status']==k for t in self.tasks)
                  for k in ('computed','deferred','skipped','reused')}
        counts['hits'] = counts.pop('reused')
        counts.update(total=len(self.tasks), subtask_hits=self.reused,
                      subtask_computed=self.computed)
        policy = self.opts['policy']
        reasons = {'full':'全量对照，不按焦点或反例提前结束。',
                   'shadow':'按同预算全量结果裁决；按需调度只记计划，不重复执行。',
                   'adaptive':'只复用同版纯计算；完整验收不使用局部早停。'}
        pending = [t['id'] for t in self.tasks if t['status']=='deferred']
        if pending:
            report.update(status='BLOCKED')
            if not report['selected']:
                report['stop'] = 'pending_review'
        report['scheduling'] = dict(
            plan_id=self.key, goal=self.opts['goal'], policy=policy, reason=reasons[policy],
            focus=self.opts['focus'],
            tasks=self.tasks, stats=counts, pending=pending, shadow_missed=self.missed,
            estimated_cost=dict(steps=len(self.domains), external_calls=0, money=0),
            actual_cost=dict(steps=self.steps, external_calls=0, money=0),
            offset=offset, page_ids=[r['id'] for r in page], eligible=len(eligible),
            previous_offset=offset-PAGE if offset else None,
            next_offset=offset+PAGE if offset+PAGE<len(eligible) else None)
        return page
