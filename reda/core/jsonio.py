"""Shared JSON readers and atomic file writes."""
from contextlib import contextmanager
import json
import math
import os
import sys
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

from reda.core.digest import sha
from reda.core.locks import exclusive


def unique_object(pairs, *, error=ValueError, message=None):
    result = {}
    for key, value in pairs:
        if key in result:
            raise error(message or f'duplicate JSON key: {key}')
        result[key] = value
    return result


_unique_object = unique_object


def load_json(path):
    with Path(path).open(encoding='utf-8-sig') as stream:
        return json.load(stream, object_pairs_hook=unique_object)


def json_snapshot(path):
    """Bind the decoded object to its exact source bytes, including BOM and line endings."""
    raw = path.read_bytes()
    text = raw.decode('utf-8-sig').replace('\r\n','\n').replace('\r','\n')
    return json.loads(text,object_pairs_hook=unique_object), sha(raw)


def optional_settings(path):
    """Only for optional local dictionaries that treat missing or damaged files as empty."""
    try:
        data = load_json(path)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data,dict) else {}


def mapping(value, label):
    if not isinstance(value, dict) or not value:
        raise ValueError(f'{label}: expected a nonempty object')
    return value


def store(path, data):
    temp = NamedTemporaryFile(dir=path.parent, mode='w', encoding='utf8', delete=False)
    try:
        with temp as file:
            json.dump(data, file, ensure_ascii=False, indent=2)
            file.write('\n')
        os.replace(temp.name, path)
    except BaseException:
        try:
            os.unlink(temp.name)
        except OSError:
            pass
        raise


@contextmanager
def edit(path, *, load=None):
    """Keep the read, modification and atomic replacement under a single file lock."""
    with exclusive(path.with_suffix('.lock')):
        data = load() if load else (load_json(path) if path.exists() else {})
        yield data
        store(path,data)


def parse_json(raw):
    """Validate on input, without producing a second JSON copy on every successful read."""
    nonfinite = False

    def number(text):
        nonlocal nonfinite
        value = float(text)
        nonfinite |= not math.isfinite(value)
        return value

    try:
        value = json.loads(raw,object_pairs_hook=unique_object,parse_float=number,parse_constant=number)
        if nonfinite:
            # Keep the original exception and the priority of duplicate keys and syntax errors.
            json.dumps(value,allow_nan=False)
        return value
    except RecursionError as exc:
        raise ValueError('JSON 嵌套过深') from exc


def pretty_json(value, *, sort_keys=False, allow_nan=False):
    """CLI and exported artifacts use UTF-8 with a final newline."""
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=sort_keys, allow_nan=allow_nan)+'\n'


def new_files(out, files, *, parents=False):
    """The caller supplies fixed report names and checks project permissions before writing."""
    out.mkdir(parents=parents)
    for name, text in files.items():
        path = out/name
        if path.parent != out:
            path.parent.mkdir(exist_ok=True)
        with path.open('x', encoding='utf8', newline='\n') as stream:
            stream.write(text)


def emit_report(out, name, payload, markdown, summary, *, document=None):
    if out:
        new_files(out, {name+'.json':payload, document or name+'.md':markdown})
        print(f'{summary} · {out}')
    else:
        sys.stdout.buffer.write(payload.encode('utf8'))


def append_audit(path, **fields):
    with exclusive(path.with_suffix('.lock')), path.open('a', encoding='utf8') as stream:
        stream.write(json.dumps(dict(at=int(time.time()), **fields), ensure_ascii=False)+'\n')


def read_audit(path, limit=100):
    """Preserve the physical row limit, ignoring damaged entries within that window."""
    if not path.exists():
        return []
    lines = path.read_text(encoding='utf8').splitlines()[-max(1,min(int(limit),500)):]
    result = []
    for line in reversed(lines):
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item,dict):
            result.append(item)
    return result
