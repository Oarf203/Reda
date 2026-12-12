"""Bounded calls to the LCEDA Pro CLI. Each edit operates on a fresh project copy."""
import hashlib
import json
import math
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from reda.ops.parse_eprj3 import read_pcb


def call(*args, timeout=45):
    try:
        proc = subprocess.run(['lceda-pro', *map(str, args)], capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f'{args[0]} timed out; editor execution state unknown') from exc
    try:
        reply = json.loads(proc.stdout.decode('utf-8-sig'))
    except ValueError as exc:
        raise ValueError(f'invalid CLI response: {proc.stderr.decode(errors="replace")[:500]}') from exc
    if not isinstance(reply, dict) or reply.get('ok') is not True or proc.returncode or 'value' not in reply:
        raise ValueError(f'{args[0]} failed: {str(reply)[:600]}')
    return reply['value']


def doc_api(name):
    return call('doc', 'api', '--class-name', name)


def validate(path):
    result = call('format', 'validate', '--file', path, '--max-problems', '5')
    if not isinstance(result, dict) or result.get('ok') is not True:
        raise ValueError(f'format validation failed: {str(result)[:500]}')
    return result


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def move_copy(project, ref, x, y):
    from reda.core.locks import writer
    from reda.core import security
    folder = Path(project).resolve().parent
    root = next((p for p in (folder,*folder.parents) if (p/'.pipeline/P0.json').is_file()),folder)
    with writer(project), security.session(root,'project'), security.guard(
            root,'project','copy',str(Path(project).resolve().relative_to(root)),[ref,x,y]):
        return _move_copy(project, ref, x, y)


def _move_copy(project, ref, x, y):
    project = Path(project).resolve(strict=True)
    if project.suffix.lower() != '.eprj3' or not all(math.isfinite(v) for v in (x, y)):
        raise ValueError('expected .eprj3 project and finite coordinates')
    boards = list((project.parent / 'pcb').glob('*.epcb2'))
    if len(boards) != 1:
        raise ValueError('move-copy requires exactly one PCB')
    source = boards[0]
    baseline = read_pcb(source)
    before = baseline['components']
    if ref not in before or (before[ref]['x'], before[ref]['y']) == (x, y):
        raise ValueError('expected an existing designator and changed coordinates')
    original_hash = sha(source)
    from reda.engine.versions import checkpoint
    version = checkpoint(project.parent, f'Before moving {ref}')
    work = Path(tempfile.mkdtemp(prefix='reda-edit-'))
    backup = work / 'recovery' / project.stem
    dest = work / 'candidate' / project.stem
    shutil.copytree(project.parent, backup, ignore=shutil.ignore_patterns('.pipeline', '.git'))
    if sha(backup/'pcb'/source.name) != original_hash:
        raise ValueError('source changed during backup')
    shutil.copytree(backup, dest)
    try:
        result = _edit(project, ref, x, y, dest, source, baseline, original_hash)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        restored = work / 'restored' / project.stem
        shutil.copytree(backup, restored)
        if sha(restored/'pcb'/source.name) != original_hash:
            raise ValueError(f'recovery verification failed: {backup}') from exc
        raise ValueError(f'{exc}; restored copy: {restored/project.name}') from exc
    return dict(result, recovery=str(backup/project.name), snapshot=version)


def _edit(project, ref, x, y, dest, source, baseline, original_hash):
    before = baseline['components']
    changed = dest / 'pcb' / source.name
    if sha(changed) != original_hash:
        raise ValueError('source changed during copy')
    session = call('open', '--headless', '--path', dest / project.name)
    sid = session['sessionId']
    try:
        if Path(session['path']).resolve() != dest / project.name:
            raise ValueError('editor opened unexpected project')
        from reda.core.security import checkpoint as check_permission
        check_permission()
        reply = call('invoke', '--session', sid, '--code-file', Path(__file__).with_name('move.js'),
                     '--args', json.dumps(dict(ref=ref, x=x, y=y)), '--timeout', '60000', timeout=70)
        if not isinstance(reply, dict) or reply.get('saved') is not True or reply.get('count') != len(before):
            raise ValueError(f'editor save not confirmed: {reply}')
        expected = {**before, ref: {**before[ref], 'x': x, 'y': y}}
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if sha(changed) != original_hash and read_pcb(changed)['components'] == expected:
                break
            time.sleep(0.2)
        else:
            raise ValueError(f'disk readback did not match at {changed}')
    finally:
        call('session', 'close', '--session', sid)
    from reda.ops.board_diff import compare
    updated = read_pcb(changed)
    after = updated['components']
    delta = compare(baseline,updated)
    if delta['connections'] or delta['added'] or delta['removed']:
        raise ValueError('unexpected component or network change')
    if after != expected or sha(changed) == original_hash or sha(source) != original_hash:
        raise ValueError('post-close verification failed')
    return dict(status='pass', project=str(dest/project.name), ref=ref, components=len(before), changes=delta,
                before=before[ref], after=after[ref], before_sha256=original_hash, after_sha256=sha(changed))
