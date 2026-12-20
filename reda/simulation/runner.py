"""Unified ngspice batch runner. Runs only inside an isolated working directory."""
import hashlib
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

from reda.integrations.ngspice import SimulationError, locate

ERROR_LINE = re.compile(r'(?i)(\berror\b|\bfatal\b|aborted|timestep too small|singular matrix|could not find|no such file)')


def version(executable=None):
    try:
        exe = locate(executable)
    except SimulationError:
        return None
    try:
        result = subprocess.run([str(exe), '-v'], capture_output=True, timeout=10, stdin=subprocess.DEVNULL)
        text = (result.stdout + result.stderr).decode('utf-8', 'replace')
        match = re.search(r'ngspice[^\d]*([0-9][0-9A-Za-z.\-]*)', text, re.I)
        return dict(executable=exe.name, version=match.group(1) if match else text.strip().splitlines()[0][:80])
    except (OSError, subprocess.SubprocessError, IndexError):
        return dict(executable=exe.name, version='unknown')


def _safe_name(name):
    if not isinstance(name, str) or not name or name.startswith(('/', '\\')) or '..' in name.split('/'):
        raise SimulationError('仿真文件名无效')
    if '\\' in name or ':' in name:
        raise SimulationError('仿真文件名无效')
    return name


def run_in_dir(executable, work, *, deck='netlist.cir', timeout=120):
    """Run one deck in an existing directory and collect log and output files."""
    work = Path(work)
    exe = locate(executable)
    before = {p.name for p in work.iterdir()}
    started = time.monotonic()
    try:
        proc = subprocess.run([str(exe), '-n', '-b', deck, '-o', 'run.log'], cwd=work,
                              timeout=timeout, capture_output=True, stdin=subprocess.DEVNULL)
        timed_out = False
    except subprocess.TimeoutExpired:
        proc = None
        timed_out = True
    elapsed = int((time.monotonic() - started) * 1000)
    log_path = work/'run.log'
    log = log_path.read_text('utf-8', 'replace') if log_path.is_file() else ''
    if timed_out:
        return dict(status='UNVERIFIED', reason='仿真超时', log=log[-8000:], returncode=None,
                    elapsed_ms=elapsed, output_files=[], warnings=[])
    errors = [line.strip() for line in log.splitlines() if ERROR_LINE.search(line)]
    output = sorted(p.name for p in work.iterdir() if p.is_file() and p.name not in before)
    if proc.returncode:
        return dict(status='FAILED', reason=(errors[0] if errors else f'ngspice 退出码 {proc.returncode}')[:300],
                    log=log[-8000:], returncode=proc.returncode, elapsed_ms=elapsed,
                    output_files=output, warnings=errors[:20])
    if not log_path.is_file():
        return dict(status='FAILED', reason='ngspice 未生成运行日志', log='', returncode=0,
                    elapsed_ms=elapsed, output_files=output, warnings=[])
    if errors:
        return dict(status='UNVERIFIED', reason=errors[0][:300], log=log[-8000:], returncode=0,
                    elapsed_ms=elapsed, output_files=output, warnings=errors[:20])
    return dict(status='MEASURED', reason=None, log=log[-8000:], returncode=0,
                elapsed_ms=elapsed, output_files=output, warnings=[])


def run(deck, files=None, *, ngspice=None, timeout=120, deck_name='netlist.cir'):
    """Run a generated deck and embedded model files in a temporary directory."""
    if isinstance(deck, str):
        deck = deck.encode('utf-8')
    try:
        exe = locate(ngspice)
    except SimulationError as exc:
        return dict(status='UNVERIFIED', reason=str(exc), log='', returncode=None,
                    elapsed_ms=0, output_files=[], warnings=[], engine=version(ngspice),
                    netlist_sha256=hashlib.sha256(deck).hexdigest())
    deck_name = _safe_name(deck_name)
    files = files or {}
    with tempfile.TemporaryDirectory(prefix='reda-sim-') as temp:
        work = Path(temp)
        for name, data in files.items():
            target = work/_safe_name(name)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data.encode('utf-8') if isinstance(data, str) else bytes(data))
        (work/deck_name).write_bytes(deck)
        try:
            result = run_in_dir(exe, work, deck=deck_name, timeout=timeout)
        except SimulationError as exc:
            result = dict(status='UNVERIFIED', reason=str(exc), log='', returncode=None,
                          elapsed_ms=0, output_files=[], warnings=[])
        result['netlist_sha256'] = hashlib.sha256(deck).hexdigest()
        result['engine'] = version(ngspice)
        result['files'] = sorted(files)
        return result
