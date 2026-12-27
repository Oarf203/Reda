"""Local cooldowns and observed native capabilities shared across processes."""
import hashlib
import json
import math
import sqlite3
from contextvars import ContextVar
from email.utils import parsedate_to_datetime
from time import time

from reda.core.config import settings_path
from reda.core.database import session as db_session
from .profiles import profile_fields


THRESHOLD = 3
COOLDOWN = 60
MAX_RETRY_AFTER = 600
LEASE = 90
NATIVE_TTL = 24 * 60 * 60
_leases = ContextVar('model_probe_leases', default={})


def _health_path():
    return settings_path().with_name('model-health.sqlite3')


def _fingerprint(profile):
    fields = ('base_url', 'model', 'protocol', 'key_env', 'tool_mode')
    values = [profile[k] for k in fields]
    return hashlib.sha256(json.dumps(values).encode()).digest()


def _probe_key(raw):
    # Use the public profile snapshot, never look up a credential or read settings.
    # A binding survives renames but changes on deletion and recreation.
    try:
        profile = profile_fields(raw)
        binding = raw.get('binding', '')
        if not isinstance(binding, str):
            return None
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return None
    # Changing the tool mode does not change the endpoint's capability.
    fields = ('base_url', 'model', 'protocol', 'key_source', 'key_env', 'stream')
    values = [binding, *(profile[k] for k in fields)]
    return hashlib.sha256(json.dumps(values).encode()).digest()


def record_probe(profile, native):
    """Replace the last observation. Only positive evidence needs a row."""
    key = _probe_key(profile)
    if key is None:
        return
    try:
        path = _health_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with db_session(path, timeout=1) as db:
            db.execute('''CREATE TABLE IF NOT EXISTS native_probes(
                fingerprint BLOB PRIMARY KEY, observed REAL NOT NULL)''')
            now = time()
            db.execute('DELETE FROM native_probes WHERE fingerprint=? OR observed<=?', (key, now - NATIVE_TTL))
            if native is True:
                db.execute('INSERT INTO native_probes VALUES(?,?)', (key, now))
    except (sqlite3.Error, OSError):
        # Never hide a billed response or turn it into another request.
        pass


def prefers_native(profile):
    """True only for auto with a recent, matching native probe on this machine."""
    if not isinstance(profile, dict) or profile.get('tool_mode') != 'auto':
        return False
    if profile.get('data_scope') == 'question':
        return False
    key = _probe_key(profile)
    if key is None:
        return False
    try:
        with db_session(_health_path(), timeout=1, readonly=True) as db:
            row = db.execute('SELECT observed FROM native_probes WHERE fingerprint=?', (key,)).fetchone()
        return row is not None and isinstance(row[0], (int, float)) and 0 <= time() - row[0] < NATIVE_TTL
    except (sqlite3.Error, OSError):
        return False


def _retry_delay(value, now):
    value = str(value or '').strip()
    if not value or len(value) > 128:
        return 0
    try:
        if value.isascii() and value.isdecimal():
            delay = int(value)
        else:
            date = parsedate_to_datetime(value)
            if date.tzinfo is None:
                return 0
            delay = math.ceil(date.timestamp() - now)
        return max(0, min(MAX_RETRY_AFTER, delay))
    except (ValueError, TypeError, OverflowError, OSError):
        return 0


def _update(profile, action, retry_after=None):
    key = _fingerprint(profile)
    leases = dict(_leases.get())
    if action == 'release' and key not in leases:
        return
    path = _health_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with db_session(path, timeout=1) as db:
            db.execute('''CREATE TABLE IF NOT EXISTS health(
                fingerprint BLOB PRIMARY KEY, failures INTEGER, until REAL, lease REAL)''')
            # Read and reserve the half-open slot atomically across dashboard processes.
            if action != 'status':
                db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT failures,until,lease FROM health WHERE fingerprint=?', (key,)).fetchone()
            failures, until, lease = row or (0, 0, 0)
            now = time()
            remaining = max(0, math.ceil(max(until, lease) - now))
            if action == 'status':
                return dict(failures=failures, retry_in=remaining)
            if action == 'allow':
                if remaining:
                    return False
                if until:
                    leases[key] = now + LEASE
                    db.execute('UPDATE health SET lease=? WHERE fingerprint=?', (leases[key], key))
                    _leases.set(leases)
                return True
            owned = leases.pop(key, None)
            _leases.set(leases)
            if action == 'release':
                db.execute('UPDATE health SET lease=0 WHERE fingerprint=? AND lease=?', (key, owned))
            elif action == 'success':
                db.execute('DELETE FROM health WHERE fingerprint=?', (key,))
            elif action == 'failure':
                failures += 1
                delay = _retry_delay(retry_after, now)
                if failures >= THRESHOLD or lease:
                    delay = max(COOLDOWN, delay)
                if delay:
                    until = max(until, now + delay)
                db.execute('INSERT OR REPLACE INTO health VALUES(?,?,?,0)', (key, failures, until))
    except (sqlite3.Error, OSError):
        # Health persistence must never turn a completed request into a retry.
        if action == 'status':
            return dict(failures=0, retry_in=0)
        if action == 'allow':
            return True


def allow(profile):
    return _update(profile, 'allow')


def success(profile):
    _update(profile, 'success')


def failure(profile, retry_after=None):
    _update(profile, 'failure', retry_after)


def release(profile):
    _update(profile, 'release')


def status(profile):
    return _update(profile, 'status')
