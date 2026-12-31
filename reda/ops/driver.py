"""Bounded calls to the LCEDA Pro CLI. Each edit operates on a fresh project copy."""
import hashlib
import json
import math
import os
from reda.integrations import lceda
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from reda.ops.parse_eprj3 import read_pcb


class RequestTimeout(ValueError):
    """The editor may still be processing a CLI request. Never assume it finished."""


def cli_path():
    path = shutil.which('lceda-pro')
    if path or not sys.platform.startswith('win'):
        return path
    # The launcher may have inherited PATH before the editor was installed.
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r'SYSTEM\CurrentControlSet\Control\Session Manager\Environment') as key:
            system_path = winreg.QueryValueEx(key, 'Path')[0]
        return shutil.which('lceda-pro.exe', path=winreg.ExpandEnvironmentStrings(system_path))
    except OSError:
        return None


def call(*args, timeout=45):
    executable = cli_path()
    if not executable:
        raise ValueError('未找到 lceda-pro，请安装嘉立创 EDA 专业版并检查 PATH')
    try:
        env = os.environ.copy()
        env.pop('REDA_GATEWAY_TOKEN', None)
        proc = subprocess.run([executable, *map(str, args)], capture_output=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f'{args[0]} timed out; editor execution state unknown') from exc
    try:
        reply = json.loads(proc.stdout.decode('utf-8-sig'))
    except ValueError as exc:
        raise ValueError(f'invalid CLI response: {proc.stderr.decode(errors="replace")[:500]}') from exc
    if not isinstance(reply, dict) or reply.get('ok') is not True or proc.returncode or 'value' not in reply:
        if (args[0]=='invoke' and isinstance(reply,dict) and reply.get('ok') is False
                and isinstance(reply.get('error'),dict) and reply['error'].get('code')=='REQUEST_TIMEOUT'):
            raise RequestTimeout('编辑器请求超时，执行结果尚未确认')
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
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def move_copy(project, ref, x, y, *, publish=None):
    from reda.core.locks import writer
    from reda.core import security
    folder = Path(project).resolve().parent
    root = next((p for p in (folder,*folder.parents) if (p/'.pipeline/P0.json').is_file()),folder)
    with writer(project), security.session(root,'project'), security.guard(
            root,'project','copy',str(Path(project).resolve().relative_to(root)),[ref,x,y]):
        intent = None
        if (root/'.pipeline/P0.json').is_file():
            from reda.ops.edit_journal import EditIntent, PendingEdit
            intent = EditIntent(root, Path(project).resolve(), 'P6' if publish else 'project', ref, x, y)
        try:
            result = _move_copy(project, ref, x, y, intent)
            # Keep the intent pending until publication has also succeeded.
            result = publish(result) if publish else result
            if intent:
                intent.finish('completed')
            return result
        except (OSError, ValueError, KeyError, TypeError) as exc:
            if intent and intent.active:
                raise PendingEdit(intent.id, str(exc)) from exc
            raise


def _move_copy(project, ref, x, y, intent):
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
        result = _edit(project, ref, x, y, dest, source, baseline, original_hash, intent, backup)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        pending = ''
        if intent and intent.active:
            if intent.uncertain:
                pending = f'；副本操作待核对，禁止重发：{intent.id}'
            else:
                intent.finish('rejected')
        restored = work / 'restored' / project.stem
        shutil.copytree(backup, restored)
        if sha(restored/'pcb'/source.name) != original_hash:
            raise ValueError(f'recovery verification failed: {backup}') from exc
        raise ValueError(f'{exc}{pending}; restored copy: {restored/project.name}') from exc
    return dict(result, recovery=str(backup/project.name), snapshot=version)


def _edit(project, ref, x, y, dest, source, baseline, original_hash, intent, backup):
    before = baseline['components']
    changed = dest / 'pcb' / source.name
    if sha(changed) != original_hash:
        raise ValueError('source changed during copy')
    with lceda.headless(call, dest / project.name) as sid:
        from reda.core.security import checkpoint as check_permission
        check_permission()
        if intent:
            intent.begin(dest/project.name, backup/project.name, original_hash, sid)
        reply = call('invoke', '--session', sid, '--code-file', Path(__file__).with_name('move.js'),
                     '--args', json.dumps(dict(ref=ref, x=x, y=y)), '--timeout', '60000', timeout=70)
        if intent and isinstance(reply, dict) and reply.get('saved') is False:
            intent.uncertain = False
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
