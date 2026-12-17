"""SQLite lifetime policy. Schema and transaction boundaries stay with each repository."""
from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3


def connect(path, *, timeout=5, readonly=False):
    """Return an owned connection. Do not pool across projects, threads or actors."""
    target = Path(path)
    if readonly:
        return sqlite3.connect(target.absolute().as_uri() + '?mode=ro', uri=True, timeout=timeout)
    return sqlite3.connect(target, timeout=timeout)


@contextmanager
def session(path, *, timeout=5, readonly=False):
    """Commit on success, roll back on failure, always close."""
    with closing(connect(path, timeout=timeout, readonly=readonly)) as db, db:
        yield db
