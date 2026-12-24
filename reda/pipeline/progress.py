"""Read-only engineering progress. Never grant release or modify a stage record."""
from reda.core.digest import policy_digest
from reda.pipeline import stages
from reda.pipeline.evidence import check_evidence, upstream_revision


def _reviews(items):
    """A display reorder or hidden stage must not remove a manufacturing gate."""
    order = [s['key'] for s in items]
    gaps = [s['number'] for s in items if s['verification']!='PASS' or s['scope']=='logical_draft']
    disabled = [name for key,name in zip(stages.IDS, stages.catalog.NAMES) if key not in order]
    sample = 'UNVERIFIED'
    trial_ready = False
    warnings = ['停用工序：'+name for name in disabled]
    if 'P11' in order:
        index = order.index('P11')
        sample = items[index]['verification']
        before = items[:index]
        required = stages.IDS[:stages.IDS.index('P11')]
        if any(key in required for key in order[index+1:]):
            warnings.append('首件验证排在试制必需工序之前')
        trial_ready = (set(required).issubset(order[:index])
                       and not any(s['number'] in gaps for s in before))
    return dict(gaps=gaps, review_warnings=warnings, sample=sample,
                trial_review='PENDING_REVIEW' if trial_ready else 'BLOCKED',
                production='PENDING_REVIEW' if trial_ready and not gaps and not disabled else 'BLOCKED',
                authorized=False)


def _inspect(project, mode, rows, directory, cards):
    if [row['id'] for row in rows] != [k for k,_ in directory.values()]:
        raise ValueError('工序目录已变化，请刷新')
    numbers = {key:number for number,(key,_) in directory.items()}
    cache, items, parents = {}, [], []
    blocker = None
    for (number,(key,name)), row in zip(directory.items(),rows):
        card = cards[key]
        digest = stages.card_hash(project,key,stages.CARDS,card=card) if row['status']=='passed' else None
        item = check_evidence(project,row,card,cache,parents,digest)
        item.update(number=number,name=name,after=card['requires'],blocked_by=blocker)
        if blocker and item['verification']=='PASS':
            item.update(verification='BLOCKED',evidence='stale')
            if item['approval']=='approved':
                item['approval']='pending'
        reasons = ['请先验收上游工序 '+numbers[blocker]] if blocker else []
        reasons.extend('已变化：'+path for path in item['changed'])
        reasons.extend('缺少：'+path for path in item['missing'])
        reasons.extend(item['requires'])
        if row['status']=='failed':
            reasons.append(row.get('evidence',{}).get('error') or '检查未通过')
        item['reasons'] = list(dict.fromkeys(reasons))
        skipped = item['execution']=='skipped'
        ready = not blocker and not skipped and item['execution']!='running' and item['verification']!='PASS'
        item['ready'] = ready
        if ready:
            item['upstream_revision'] = upstream_revision(parents)
        item['explore'] = mode=='research' and not skipped and key not in ('P10','P11')
        if not blocker and ((not skipped and item['verification']!='PASS') or
                            (skipped and mode=='manufacturing') or item['scope']=='logical_draft'):
            blocker = key
        items.append(item)
        parents.append(row)
    return items, cache


def report(project, mode='engineering', states=None, snapshot=None, *, cards=None):
    if mode not in ('research', 'engineering', 'manufacturing'):
        raise ValueError('未知工程模式')
    cards = stages.card_snapshot(project) if cards is None else cards
    directory = stages.catalog.directory(project,cards=cards)
    rows = states if states is not None else [stages.read_stage(project,k,cards=cards) for k,_ in directory.values()]
    items, cache = _inspect(project,mode,rows,directory,cards)
    if snapshot is not None:
        for name,digest in cache.items():
            if digest:
                snapshot.pin_input(name,digest)
    from reda.schematic.draft import head
    drawing = head(project) if 'P4' in [s['key'] for s in items] else None
    next_item = next((s for s in items if s['ready']),None)
    guide = None
    if next_item:
        stage = next_item['key']
        card = cards[stage]
        files = card['rule']['files']
        if stage in stages.IDS[:4] and files[0] not in next_item['missing']:
            guide = dict(action='human_review', stage=next_item['number'], file=files[0],
                         signoff=files[1], hint='进入工序 → 人工评审，核对全文后由评审人签认当前版本并运行检查。代理不能代签。')
        else:
            guide = dict(action='provide_inputs' if next_item['missing'] else 'recheck',
                         stage=next_item['number'], missing=next_item['missing'][:4])
    return dict(mode=mode, stages=items, revision=policy_digest([directory,cache,items,drawing]),
                current_draft=drawing, next_action=guide,
                next_check=next_item['number'] if next_item else None,
                **_reviews(items))


def reviewed_states(project, *, cards=None):
    """Suppress stale passes in the overview without changing persisted decisions."""
    cards = stages.card_snapshot(project) if cards is None else cards
    rows = [stages.read_stage(project,k,cards=cards) for k in cards]
    items, _ = _inspect(project,'engineering',rows,stages.catalog.directory(project,cards=cards),cards)
    for row,item in zip(rows,items):
        row['engineering'] = {k:item[k] for k in ('execution','verification','evidence','approval',
                                                   'blocked_by','reasons','revision')}
        if row['status']=='passed' and item['verification']!='PASS':
            row.update(status='blocked', requires=item['changed']+item['missing'] or
                       [item['blocked_by'] or '请重新核对工序输入'])
    return rows
