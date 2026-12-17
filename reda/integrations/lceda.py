"""LCEDA session lifecycle. Only close sessions confirmed against our private copy."""
from contextlib import contextmanager
from pathlib import Path


def verify_open(reply, expected):
    if isinstance(reply, dict):
        sid, path = reply.get('sessionId'), reply.get('path')
        if (isinstance(sid, str) and sid.strip() and isinstance(path, str) and path
                and Path(path).is_absolute() and Path(path).resolve() == expected):
            return sid
    raise ValueError(f'无法核实原生会话归属，编辑器未确认打开指定的临时副本，已保留 {expected}')


def close(call, sid):
    call('session', 'close', '--session', sid, '--destroy')


@contextmanager
def headless(call, path):
    sid = verify_open(call('open', '--headless', '--path', path), path)
    try:
        yield sid
    finally:
        close(call, sid)
