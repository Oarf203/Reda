"""X-18/19: constrained comparison and one advisory next step, never approval."""
from .rules import number, text

STATES = ('refuted','conflict','unknown','conditional','advice')
RISKS = ('high','medium','low')
LEVELS = ('hard','conditional','objective','experience','verification','decision')


def pareto(spec, findings):
    """Only compare options with complete, equally scoped objectives (minimise)."""
    if not isinstance(spec,dict) or spec.keys()!={'objectives','options'}:
        raise ValueError('方案比较需要 objectives 和 options')
    axes, options = spec['objectives'], spec['options']
    if (not isinstance(axes,dict) or not 1<=len(axes)<=8
            or not isinstance(options,list) or not 1<=len(options)<=32):
        raise ValueError('请声明 1–8 项同口径目标和 1–32 个方案')
    for name, unit in axes.items():
        text(name)
        text(unit,24)
    by_id = {r['id']:r['status'] for r in findings}
    values, report = {}, {}
    for opt in options:
        if not isinstance(opt,dict) or opt.keys()-{'id','source','values','requires'}:
            raise ValueError('仅可填写方案编号、依据、目标数值和前置判据')
        key, data = text(opt['id']), opt.get('values',{})
        required = opt.get('requires',[])
        if (key in report or not isinstance(data,dict) or data.keys()-axes.keys()
                or not isinstance(required,list) or len(required)>64):
            raise ValueError('方案重复、目标不一致或前置条件无效')
        for value in data.values():
            number(value)
        gates = [by_id.get(text(k),'unknown') for k in required]
        missing = sorted(axes.keys()-data.keys())
        if any(s in ('refuted','conflict') for s in gates):
            state = 'blocked'
        elif missing or not opt.get('source') or any(s!='conditional' for s in gates):
            state = 'pending'
        else:
            text(opt['source'])
            values[key] = [data[k] for k in axes]
            state = 'frontier'
        report[key] = dict(state=state, missing=missing, requires=required, values=data,
                           source=opt.get('source',''), dominated_by=[])
    for key, metrics in values.items():
        better = sorted(k for k, other in values.items()
                        if metrics!=other and all(a<=b for a,b in zip(other,metrics)))
        if better:
            report[key].update(state='dominated', dominated_by=better)
    return dict(objectives=axes, options=report,
                frontier=sorted(k for k,r in report.items() if r['state']=='frontier'),
                scope='仅比较所列同口径目标的较小值，不证明可行；未列入比较的工程风险仍保留。')


def prioritize(rows, graph, max_cost):
    if type(max_cost) is not int or not 0<=max_cost<=6:
        raise ValueError('max_cost 应为 0–6 的整数，0 表示只列风险')
    changed = set(graph['impacted']) if not graph['full'] else set()
    seen = set()
    for row in rows:
        if (row['id'] in seen or row['status'] not in STATES or row['level'] not in LEVELS
                or row['risk'] not in RISKS or not isinstance(row['subjects'],list)):
            raise ValueError('预审卡编号重复或类别无效')
        seen.add(row['id'])
        cost = row.setdefault('cost',2)
        if type(cost) is not int or not 1<=cost<=6:
            raise ValueError('未知预审成本档位')
        row['impacted'] = bool(changed.intersection(row['subjects']))
        row['deferred'] = cost>max_cost
        row['blocking'] = (row['status'] in ('refuted','conflict') or
                           row['status']=='unknown' and
                           (row['level'] in ('hard','verification') or row['risk']=='high'))
    def order(r):
        # Evidence severity first; a cheap suggestion cannot take the place of
        # a mandatory investigation. No learned success rate without samples.
        return (not r['blocking'], r['status'] not in ('refuted','conflict'),
                RISKS.index(r['risk']), r['status']=='conditional',
                not r['impacted'], r['cost'], not bool(r.get('question')))
    rows.sort(key=order)
    blockers = [r['id'] for r in rows if r['blocking']]
    agenda = [r for r in rows if r['status']!='conditional' and (r['blocking'] or not blockers)]
    selected = next((r for r in agenda if not r['deferred']),None)
    questions = list(dict.fromkeys(r['question'] for r in rows if r.get('question')))
    return dict(findings=rows, questions=questions[:3], blockers=blockers,
                selected=selected['id'] if selected else None,
                stop=None if selected else 'budget_exhausted' if agenda else 'manual_review',
                summary={s:sum(r['status']==s for r in rows) for s in STATES},
                status='BLOCKED' if blockers else 'UNVERIFIED')
