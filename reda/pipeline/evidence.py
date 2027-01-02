"""Check version-bound stage evidence without modifying the project."""
from pathlib import Path
import re
from reda.core import security
from reda.core.digest import file_sha, policy_digest, sha
from reda.core.paths import linked

REPORT = 'refs/refs.md'
SAMPLE_HOLD = '首件标为未实测。请先补齐实物测量记录和结论，再由评审人核对，不可签认演练稿。'


def sample_on_hold(name, raw):
    """An explicit rehearsal marker. Do not infer measurements from free text."""
    return name == 'first-article.md' and bool(
        re.search(rb'<!--\s*reda-first-article\s+unmeasured\b', raw, re.I))


def read_review_body(project, name):
    """Use the same file and text limits for progress hints and desktop review."""
    from reda.pipeline.shared_drafts import checked_path
    path = checked_path(project,name)
    if not path.is_file() or not 0 < path.stat().st_size <= 256*1024:
        raise ValueError(f'请先准备非空且不超过 256 KiB 的 {name}')
    with path.open('rb') as stream:
        raw = stream.read(256*1024+1)
    if len(raw)>256*1024:
        raise ValueError(f'{name} 超过 256 KiB')
    text = raw.decode('utf-8-sig')
    if not text.strip() or '\0' in text:
        raise ValueError('请提供可阅读的 UTF-8 文档')
    return raw,text


def research_state(project,template_hash):
    """A derived handoff, never a persisted approval or a technical conclusion."""
    from reda.pipeline import shared
    row = dict(id='P1',status='pending',scope='research_handoff')
    if not (project/REPORT).is_file():
        return row
    try:
        raw,body = read_review_body(project,REPORT)
        versions,pending = shared.current_inputs(project,'P1')
    except (OSError,ValueError):
        return dict(row,status='blocked',requires=['请核对调研报告、文件权限和共享输入。报告应为 256 KiB 以内的非空 UTF-8 文本。'])
    from .divider_report import verify
    try:
        result = verify(body)
    except ValueError as exc:
        return dict(row,status='blocked',requires=['独立分压未核验 · '+str(exc)[:200]])
    if result:
        row['divider_revision'] = result['revision']
    if pending:
        return dict(row,status='blocked',requires=['请先复核调研引用的共享变更：'+'、'.join(pending)])
    return dict(row,status='passed',template_sha256=template_hash,artifacts={REPORT:sha(raw)},
                input_versions=versions,evidence=dict(status='pass',handoff=True,approved=False))


def report_digest(parents):
    upstream = next((r for r in parents if r['id']=='P1'),{})
    if upstream.get('status')=='passed' and upstream.get('scope')=='research_handoff':
        return upstream.get('artifacts',{}).get(REPORT)


def check_joint_review(project,review,parents,versions):
    """Even a manually supplied requirements signature must bind both documents."""
    report = report_digest(parents)
    if (not report or review.get('research_sha256')!=report or
            review.get('upstream_revision')!=upstream_revision(parents) or
            review.get('inputs_revision')!=policy_digest(versions) or
            sha(read_review_body(project,REPORT)[0])!=report):
        raise ValueError('请在需求确认中一起核对当前调研报告和需求规格，并重新签认')
    return report


def _digest(project, name):
    relative = Path(name)
    if relative.anchor or '..' in relative.parts:
        raise ValueError('工序文件需要项目相对路径')
    # Missing template inputs are common; only resolve and hash existing files.
    if not (project/relative).is_file():
        return None
    root = project.resolve()
    path = security.safe_path(root, name)
    if path != root/name or linked(path) or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError('工序文件不在项目内或不是独立文件')
    return file_sha(path)


def upstream_revision(rows):
    return policy_digest([[row.get(k) for k in ('id', 'status', 'template_sha256', 'artifacts',
                                                  'input_versions', 'native_revision', 'scope')]
                          for row in rows])


def review_files(key,card,parents):
    """A verified P4 artifact, never a draft in the project root, owns the native BOM."""
    files = card['rule']['files']
    if key=='P5' and card['rule']['kind']=='review':
        drawing = next((r for r in parents if r['id']=='P4' and r.get('native_revision')),None)
        if drawing:
            path = (drawing.get('evidence') or {}).get('bom')
            if (isinstance(path,str) and re.fullmatch(r'engineering/G-[0-9a-f]{16}/parts\.csv',path)
                    and path in drawing.get('artifacts',{})):
                return [path,files[1]]
    return files


def check_evidence(project, row, card, cache, parents, template_hash):
    key = row['id']
    status = row['status']
    proof = row.get('evidence') or {}
    files = row.get('artifacts', {})
    required = review_files(key,card,parents)
    primary = required[0] if card['rule']['kind']=='review' else None
    if row.get('native_revision') and key in ('P4', 'P5'):
        required = ['native-schematic.json']
        if key == 'P5':
            required += ['reviews/P5.json',primary]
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
        if 'upstream_revision' in row and row['upstream_revision'] != upstream_revision(parents):
            changed.append('上游验收版本')
        if row.get('template_sha256') != template_hash:
            changed.append('工序模板')
        if not set(required) <= files.keys() or proof.get('status') != 'pass':
            missing.append('检查记录')
        if card['rule']['kind'] == 'review' and not proof.get('reviewer'):
            missing.append('签认记录')
        if key=='P0' and (not report_digest(parents) or proof.get('research_sha256')!=report_digest(parents)):
            changed.append('调研与需求联合签认')
        if key=='P11' and primary and not missing and not changed:
            # Also invalidate a pre-existing pass written by an older version.
            try:
                if sample_on_hold(primary, read_review_body(project,primary)[0]):
                    changed.append('首件仍标为未实测')
            except (ValueError,OSError):
                changed.append('首件记录不可读')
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
    if status == 'blocked' and proof.get('status') == 'pass':
        execution = 'completed'
    return dict(key=key, execution=execution, verification=verdict, evidence=validity,
                **({'review_file':primary} if primary else {}),
                approval=approval, missing=missing, changed=changed, scope=row.get('scope',card['rule']['kind']),
                requires=row.get('requires', []), revision=policy_digest(files) if files else None)
