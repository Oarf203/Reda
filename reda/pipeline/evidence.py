"""Check version-bound stage evidence without modifying the project."""
from hashlib import sha256
from pathlib import Path
from reda.core import security
from reda.core.digest import policy_digest
from reda.core.paths import linked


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
    h = sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def upstream_revision(rows):
    return policy_digest([[row.get(k) for k in ('id', 'status', 'template_sha256', 'artifacts',
                                                  'input_versions', 'native_revision', 'scope')]
                          for row in rows])


def check_evidence(project, row, card, cache, parents, template_hash):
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
        if 'upstream_revision' in row and row['upstream_revision'] != upstream_revision(parents):
            changed.append('上游验收版本')
        if row.get('template_sha256') != template_hash:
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
    if status == 'blocked' and proof.get('status') == 'pass':
        execution = 'completed'
    return dict(key=key, execution=execution, verification=verdict, evidence=validity,
                approval=approval, missing=missing, changed=changed, scope=row.get('scope',card['rule']['kind']),
                requires=row.get('requires', []), revision=policy_digest(files) if files else None)
