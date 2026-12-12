"""Process-owned locks. Closing the handle releases ownership, including on crash."""
import errno
import hashlib
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path


class Busy(ValueError):
    pass


@contextmanager
def exclusive(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as handle:
        handle.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise
            raise Busy('已有任务占用，请稍后重试') from exc
        yield


def writer(project):
    root = Path(project).resolve(strict=True)
    root = root.parent if root.is_file() else root
    for folder in (root, *root.parents):
        if (folder / '.pipeline/P0.json').is_file():
            return exclusive(folder / '.pipeline/locks/write.lock')
    name = hashlib.sha256(os.fsencode(os.path.normcase(str(root)))).hexdigest()
    return exclusive(Path(tempfile.gettempdir()) / 'reda-write-locks' / name)
