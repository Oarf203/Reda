"""Project-scoped file navigation and bounded text previews."""
import hashlib
import json
from pathlib import Path

from reda.core.database import session as db_session
from reda.pipeline import templates
from reda.pipeline.catalog import directory
from reda.pipeline.shared_drafts import checked_path, database_path, targets


def _manifest(project):
    path = database_path(project)
    if not path.is_file():
        return {}
    with db_session(path, readonly=True) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='shared_drafts'").fetchone():
            return {}
        result = {}
        for stage, name, digest, raw in db.execute('SELECT stage,path,sha256,versions FROM shared_drafts'):
            try:
                versions = json.loads(raw)
                if (name in targets(stage) and isinstance(versions, dict) and versions
                        and all(type(n) is int and n > 0 for n in versions.values())):
                    result[stage] = (name, digest, versions)
            except (TypeError, ValueError, RecursionError):
                # Untrusted or damaged metadata cannot identify a generated draft.
                continue
        return result


def deliverable_index(project, *, states=None):
    """Index existing drafts and template outputs, without creating or approving them."""
    from reda.pipeline.progress import reviewed_states
    project = Path(project).resolve()
    manifest = _manifest(project)
    if states is None:
        states = reviewed_states(project) if (project/'.pipeline/P0.json').is_file() else []
    checks = {s['id']: s for s in states}
    names = ({s['id']:s['name'] for s in states} if states and all('name' in s for s in states)
             else dict(directory(project).values()))
    names['project'] = '项目'
    result = []
    for stage in dict.fromkeys([*names, *manifest]):
        # A stage may have been archived after generating its draft.
        try:
            primary, alternate = targets(stage)
        except ValueError:
            continue
        managed, expected, versions = manifest.get(stage, (None, None, {}))
        template = templates.builtin_for(stage)
        # Machine artifacts can be indexed when an independent tool supplied
        # them. Do not expose sign-offs as draft deliverables.
        outputs = list(template['rule']['files']) if template else []
        if stage=='P2':
            outputs.append('engineering-intent.json')
        if stage=='P4':
            outputs.extend(('design.json','native-schematic.json'))
        if stage=='P5':
            doc = checks.get(stage,{}).get('engineering',{}).get('document',{})
            if doc.get('file'):
                outputs.append(doc['file'])
        for relative in dict.fromkeys((primary, alternate, *outputs)):
            if relative.startswith('reviews/') or not (project/relative).is_file():
                continue
            try:
                file = checked_path(project, relative)
                with file.open('rb') as stream:
                    digest = hashlib.file_digest(stream, 'sha256').hexdigest()
                size = file.stat().st_size
            except (OSError, ValueError):
                continue
            status = 'manual'
            if managed == relative:
                status = 'draft' if expected == digest else 'modified'
                if stage=='P1' and relative=='refs/refs.md' and status=='modified' and (project/'refs/selected.json').is_file():
                    status = 'manual'
            row = checks.get(stage, {})
            recorded = row.get('artifacts', {}).get(relative)
            verification = 'unverified'
            if recorded and (row.get('evidence') or {}).get('status') == 'pass':
                current = row.get('engineering', {}).get('verification') == 'PASS' and recorded == digest
                verification = 'current' if current else 'stale'
            result.append(dict(stage=stage, title=names.get(stage, stage), name=file.name,
                               path=relative, bytes=size, sha256=digest, status=status, verification=verification,
                               signed=verification=='current' and row.get('engineering',{}).get('approval')=='approved',
                               alternate=relative == alternate, versions=versions if status == 'draft' else {}))
            if stage=='P1' and relative=='refs/refs.md' and verification=='current':
                result[-1].update(handed_off=True,joint_signed=bool(row.get('engineering',{}).get('document',{}).get('joint_signed')))
    if 'P4' in names:
        from reda.schematic import draft
        try:
            drawing = draft.current(project)
            if drawing:
                file = checked_path(project,drawing['file'])
                result.append(dict(stage='P4',title=drawing['level']+' 预审图',name=file.name,
                                   path=drawing['file'],bytes=file.stat().st_size,sha256=drawing['sha256'],
                                   status='draft',verification='unverified',alternate=False,versions={},preview='schematic'))
        except draft.ERRORS:
            # The schematic panel explains a stale/damaged drawing. Never offer
            # a direct image shortcut for a file without a verified source.
            pass
    return result


def visible(project, entry):
    try:
        checked_path(project, entry.relative_to(project))
        return True
    except (OSError,ValueError):
        return False


def files(project, action, stage, relative):
    project = Path(project).resolve()
    if action == 'stage_dir':
        if stage not in {key for key, _ in directory(project).values()}: raise ValueError('请选择工序')
        relative = 'stages/' + stage
    path = checked_path(project, relative)
    if action == 'stage_dir': path.mkdir(parents=True, exist_ok=True)
    if path.is_dir():
        items = sorted((p for p in path.iterdir() if visible(project,p)), key=lambda p:(not p.is_dir(), p.name.casefold()))
        return {'path':path.relative_to(project).as_posix(), 'items':[{'name':p.name,'dir':p.is_dir()} for p in items]}
    if not path.is_file(): raise ValueError('文件不存在')
    with path.open('rb') as stream: data=stream.read(32769)
    if b'\0' in data: return {'text':'二进制文件','bytes':path.stat().st_size}
    return {'text':data[:32768].decode('utf-8-sig',errors='replace'), 'truncated':len(data)>32768}
