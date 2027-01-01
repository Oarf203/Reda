"""Persisted SHA-256 formats. Whitespace and NaN policy are part of each v1 contract."""
import hashlib
import json


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_sha(path) -> str:
    """Hash the current file without retaining a board, PDF or evidence bundle in memory."""
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def encode(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def fingerprint(value) -> str:
    return sha(encode(value).encode())


def plan_digest(value) -> str:
    return sha(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                          separators=(',', ':')).encode())


def policy_digest(value) -> str:
    return sha(json.dumps(value, sort_keys=True, ensure_ascii=False).encode())
