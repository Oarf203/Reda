"""Read-only engineering progress. Never grant release or modify a stage record."""
from hashlib import sha256
from reda.core import security
from reda.core.digest import policy_digest
from reda.core.paths import linked
from reda.pipeline import stages


def _digest(project, name):
    root = project.resolve()
    path = security.safe_path(root, name)
    if path != root/name or linked(path) or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError('工序文件不在项目内或不是独立文件')
    h = sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def _check(project, row, card, cache):
    key = row['id']
    status = row['status']
    proof = row.get('evidence') or {}
    files = row.get('artifacts', {})
    required = card['rule']['files']
    if row.get('native_revision') and key in ('P4', 'P5'):
        required = ['native-schematic.json']
        if key == 'P5':
            required += ['reviews/P5.json', next((p for p in files if p.endswith('/parts.csv')), 'parts.csv')]
    missing, changed = [], []
    for path in dict.fromkeys([*required, *files]):
        if path not in cache:
            try:
                cache[path] = _digest(project, path)
            except (ValueError, OSError):
                cache[path] = None
        if cache[path] is None:
            missing.append(path)
        elif path in files and cache[path] != files[path]:
            changed.append(path)
    if status == 'passed':
        if row.get('template_sha256') != stages.card_hash(project, key, stages.CARDS):
            changed.append('工序模板')
        if not set(required) <= files.keys() or proof.get('status') != 'pass':
            missing.append('检查记录')
        if card['rule']['kind'] == 'review' and not proof.get('reviewer'):
            missing.append('签认记录')
    if status == 'skipped':
        validity, verdict = 'not_checked', 'UNVERIFIED'
    elif status == 'blocked' or changed or (status == 'passed' and missing):
        validity, verdict = ('missing' if missing else 'stale'), 'BLOCKED'
    elif status == 'passed':
        validity, verdict = 'current', 'PASS'
    else:
        validity = 'missing' if missing else 'not_checked'
        verdict = 'FAIL' if status == 'failed' and proof.get('status') == 'fail' else 'UNVERIFIED'
    approval = 'not_required'
    if card['rule']['kind'] == 'review':
        approval = 'approved' if verdict == 'PASS' else 'pending'
    execution = {'pending':'pending', 'checking':'running', 'passed':'completed',
                 'blocked':'paused'}.get(status, status)
    return dict(key=key, execution=execution, verification=verdict, evidence=validity,
                approval=approval, missing=missing, changed=changed, scope=row.get('scope',card['rule']['kind']),
                requires=row.get('requires', []), revision=policy_digest(files) if files else None)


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


def report(project, mode='engineering', states=None, snapshot=None):
    if mode not in ('research', 'engineering', 'manufacturing'):
        raise ValueError('未知工程模式')
    directory = stages.catalog.directory(project)
    rows = states if states is not None else [stages.read_stage(project,k) for k,_ in directory.values()]
    if [row['id'] for row in rows] != [k for k,_ in directory.values()]:
        raise ValueError('工序目录已变化，请刷新')
    cache, items = {}, []
    blocker = None
    for (number,(key,name)), row in zip(directory.items(),rows):
        card = stages.card_for(project,key)
        item = _check(project,row,card,cache)
        item.update(number=number,name=name,after=card['requires'],blocked_by=blocker)
        if blocker and item['verification']=='PASS':
            item.update(verification='BLOCKED',evidence='stale')
            if item['approval']=='approved':
                item['approval']='pending'
        skipped = item['execution']=='skipped'
        ready = not blocker and not skipped and item['execution']!='running' and item['verification']!='PASS'
        item['ready'] = ready
        item['explore'] = mode=='research' and not skipped and key not in ('P10','P11')
        if not blocker and ((not skipped and item['verification']!='PASS') or
                            (skipped and mode=='manufacturing') or item['scope']=='logical_draft'):
            blocker = key
        items.append(item)
    if snapshot is not None:
        for name,digest in cache.items():
            if digest:
                snapshot.pin_input(name,digest)
    return dict(mode=mode, stages=items, revision=policy_digest([directory,cache,items]),
                next_check=next((s['number'] for s in items if s['ready']),None),
                **_reviews(items))


def reviewed_states(project):
    """Suppress stale passes in the overview without changing persisted decisions."""
    rows = [stages.read_stage(project,k) for k in stages.catalog.ids(project)]
    if any(r['status']=='passed' for r in rows):
        for row,item in zip(rows,report(project,states=rows)['stages']):
            if row['status']=='passed' and item['verification']!='PASS':
                row.update(status='blocked', requires=item['changed']+item['missing'] or
                           [item['blocked_by'] or '请重新核对工序输入'])
    return rows
