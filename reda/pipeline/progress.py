"""Read-only engineering progress. Never grant release or modify a stage record."""
from reda.core.digest import policy_digest
from reda.pipeline import stages
from reda.pipeline.evidence import (REPORT, SAMPLE_HOLD, check_evidence, read_review_body,
                                    report_digest, sample_on_hold, upstream_revision)

SIGNOFF_HINT = '文档准备好后由评审人签认，系统自动生成签认记录'


def _review_hint(project, key, file):
    from reda.core.preferences import preferences
    from reda.pipeline import shared
    try:
        raw,_ = read_review_body(project,file)
    except (OSError,ValueError):
        return f'请先核对 {file}，正文须为非空的 UTF-8 文本，最多 256 KiB。'
    if sample_on_hold(file,raw):
        return SAMPLE_HOLD
    try:
        if 'check_review' in preferences(project,key)['disabled']:
            return '请在本工序打开「技能与插件 → 能力管理 → 插件」，启用「签认核验」。'
        if shared.pending_review(project,key):
            return '请先在「共享需求与变更」核对更新，并在本工序复核受影响的内容。'
    except (OSError,ValueError,KeyError):
        return '暂时无法核对评审设置或共享输入，请刷新项目后重试。'


def _document(project, item, card):
    """The research report has no separate signature or review button."""
    if item['key']==stages.catalog.RESEARCH:
        state = ('handed_off' if item['verification']=='PASS' else 'skipped' if item['execution']=='skipped'
                 else 'missing' if REPORT in item['missing'] else 'blocked')
        doc = dict(stage=item['number'],key=item['key'],name=item['name'],file=REPORT,
                   status=state,ready=False,handoff_to=stages.catalog.REQUIREMENTS)
        if state=='blocked' and item['requires']:
            doc['hint'] = '、'.join(item['requires'])
        return doc
    if item['key'] not in stages.IDS or card['rule']['kind'] != 'review':
        return None
    if item['key'] not in stages.IDS[:4] and item['blocked_by'] and item['execution']=='pending':
        return None
    file, signoff = card['rule']['files']
    file = item['review_file']
    if item['verification']=='PASS' and item['approval']=='approved':
        state = 'signed'
    elif item['execution']=='skipped':
        state = 'skipped'
    elif file in item['missing']:
        state = 'missing'
    elif item['blocked_by']:
        state = 'blocked'
    elif item['changed'] or item['execution']=='paused':
        state = 'stale'
    else:
        state = 'unsigned'
    doc = dict(stage=item['number'], key=item['key'], name=item['name'], file=file,
               signoff=signoff, status=state, ready=item['ready'])
    if item['key']==stages.catalog.REQUIREMENTS:
        doc['joint_file'] = REPORT
    if item['ready'] and state in ('stale','unsigned'):
        if hint := _review_hint(project,item['key'],file):
            doc.update(ready=False,hint=hint)
    return doc


def _next_action(item):
    doc = item.get('document')
    if doc and doc.get('hint'):
        return dict(action='recheck',stage=item['number'],file=doc['file'],missing=[],hint=doc['hint'])
    if doc and doc.get('handoff_to'):
        return dict(action='provide_inputs',stage=item['number'],missing=[REPORT],
                    hint='根据项目想法调研并分析可行性。报告会直接交给需求确认，无需单独签认。')
    if doc and doc.get('joint_file'):
        if doc['status']=='missing':
            return dict(action='clarify_requirements',stage=item['number'],missing=[doc['file']],input=REPORT,
                        hint='先汇总调研结论，集中询问尚未确定的需求，再整理需求规格。')
        return dict(action='human_review',stage=item['number'],file=doc['file'],joint_file=REPORT,
                    signoff=doc['signoff'],hint='一次核对调研报告和需求规格，签认后进入架构选型。')
    if doc and doc['status']!='missing':
        return dict(action='human_review', stage=item['number'], file=doc['file'],
                    signoff=doc['signoff'], hint='在本工序核对文档后由评审人签认。签认记录由系统生成，不能派工补写。')
    missing = required_inputs(item)[:4]
    return dict(action='provide_inputs' if missing else 'recheck', stage=item['number'], missing=missing)


def required_inputs(item):
    """Files the user or an agent can prepare. Retain raw gaps on the evidence row."""
    doc = item.get('document')
    if doc:
        return [doc['file']] if doc['file'] in item['missing'] else []
    return item['missing']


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
        if not blocker and row['status']!='skipped':
            blocker = stages.catalog.missing_step(key,parents)
        if key==stages.catalog.REQUIREMENTS and row['status']!='skipped' and not report_digest(parents) and not blocker:
            blocker = stages.catalog.RESEARCH
        item.update(number=number,name=name,after=card['requires'],blocked_by=blocker)
        if blocker and item['verification']=='PASS':
            item.update(verification='BLOCKED',evidence='stale')
            if item['approval']=='approved':
                item['approval']='pending'
        reasons = ([stages.catalog.restore_hint(blocker)] if blocker and blocker not in numbers else
                   ['请先完成调研和可行性分析'] if blocker==stages.catalog.RESEARCH else
                   ['请先验收上游工序 '+numbers[blocker]] if blocker else [])
        reasons.extend('已变化：'+path for path in item['changed'])
        for path in dict.fromkeys(item['missing']+item['requires']):
            if key in stages.IDS and card['rule']['kind']=='review' and path==f'reviews/{key}.json':
                if not blocker:
                    reasons.append(SIGNOFF_HINT)
            elif path in numbers and path in item['requires']:
                if path!=blocker:
                    reasons.append('请先验收上游工序 '+numbers[path])
            elif path in item['missing']:
                reasons.append('缺少：'+path)
            else:
                reasons.append(path)
        if row['status']=='failed':
            reasons.append(row.get('evidence',{}).get('error') or '检查未通过')
        item['reasons'] = list(dict.fromkeys(reasons))
        skipped = item['execution']=='skipped'
        ready = not blocker and not skipped and item['execution']!='running' and item['verification']!='PASS'
        item['ready'] = ready
        document = _document(project, item, card)
        if document:
            item['document'] = document
            if document.get('hint'):
                if document['hint']==SAMPLE_HOLD:
                    item['reasons'] = [r for r in item['reasons'] if r not in (SAMPLE_HOLD,SIGNOFF_HINT)]
                item['reasons'].insert(0,document['hint'])
        if ready:
            item['upstream_revision'] = upstream_revision(parents)
        item['explore'] = mode=='research' and not skipped and key not in ('P10','P11')
        if not blocker and ((not skipped and item['verification']!='PASS') or
                            (skipped and mode=='manufacturing') or item['scope']=='logical_draft'):
            blocker = key
        items.append(item)
        parents.append(row)
    research = next((s for s in items if s['key']==stages.catalog.RESEARCH),None)
    requirements = next((s for s in items if s['key']==stages.catalog.REQUIREMENTS),None)
    if research and requirements:
        research['document'].update(confirmation_stage=requirements['number'],
                                    joint_signed=requirements['approval']=='approved')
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
    guide = _next_action(next_item) if next_item else None
    return dict(mode=mode, stages=items, revision=policy_digest([directory,cache,items,drawing]),
                current_draft=drawing, next_action=guide,
                next_check=next_item['number'] if next_item else None,
                **_reviews(items))


def reviewed_states(project, *, cards=None, through=None):
    """Suppress stale passes in the overview without changing persisted decisions."""
    cards = stages.card_snapshot(project) if cards is None else cards
    if through is not None:
        # A writer needs the prefix through its document, including all
        # reordered upstream dependencies, never a scan of downstream boards.
        keys = list(cards)
        cards = {key:cards[key] for key in keys[:keys.index(through)+1]}
    rows = [stages.read_stage(project,k,cards=cards) for k in cards]
    items, _ = _inspect(project,'engineering',rows,stages.catalog.directory(project,cards=cards),cards)
    for row,item in zip(rows,items):
        row['engineering'] = {k:item[k] for k in ('execution','verification','evidence','approval',
                                                   'blocked_by','reasons','revision')}
        if 'document' in item:
            row['engineering']['document'] = item['document']
            row['engineering']['inputs_missing'] = required_inputs(item)
        if item['ready']:
            row['engineering']['next_action'] = _next_action(item)
        if row['status']=='passed' and item['verification']!='PASS':
            row.update(status='blocked', requires=item['changed']+item['missing'] or
                       [item['blocked_by'] or '请重新核对工序输入'])
    return rows
