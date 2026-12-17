"""Shared JSON readers and atomic file writes."""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'duplicate JSON key: {key}')
        result[key] = value
    return result


_unique_object = unique_object


def load_json(path):
    with Path(path).open(encoding='utf-8-sig') as stream:
        return json.load(stream, object_pairs_hook=unique_object)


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


def parse_json(raw):
    try:
        value = json.loads(raw,object_pairs_hook=unique_object)
        json.dumps(value,allow_nan=False)
        return value
    except RecursionError as exc:
        raise ValueError('JSON 嵌套过深') from exc
