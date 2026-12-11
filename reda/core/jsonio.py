"""Shared JSON readers and atomic file writes."""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'duplicate JSON key: {key}')
        result[key] = value
    return result


def load_json(path):
    with Path(path).open(encoding='utf-8-sig') as stream:
        return json.load(stream, object_pairs_hook=_unique_object)


def mapping(value, label):
    if not isinstance(value, dict) or not value:
        raise ValueError(f'{label}: expected a nonempty object')
    return value


def store(path, data):
    with NamedTemporaryFile(dir=path.parent, mode='w', encoding='utf8', delete=False) as file:
        json.dump(data, file, ensure_ascii=False, indent=2)
        file.write('\n')
    os.replace(file.name, path)
