"""Conversation schema and terminal job receipts shared by workers and foreground turns."""
import json
import sqlite3
import time

from reda.core.database import connect
from . import segments


def connection(project):
    db = connect(project / '.pipeline' / 'conversations.sqlite3', timeout=5)
    try:
        initialize(db)
    except BaseException:
        db.close()
        raise
    return db


def initialize(db):
    db.executescript('''CREATE TABLE IF NOT EXISTS turns (
        id INTEGER PRIMARY KEY, stage TEXT NOT NULL, question TEXT NOT NULL,
        answer TEXT NOT NULL, provider TEXT NOT NULL, model TEXT NOT NULL, created TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS turns_stage ON turns(stage,id);
        CREATE TABLE IF NOT EXISTS notes(stage TEXT PRIMARY KEY, body TEXT NOT NULL, version INTEGER NOT NULL);''')
    db.execute('CREATE TABLE IF NOT EXISTS agents(scope TEXT PRIMARY KEY, profile TEXT NOT NULL, role TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS turn_usage(turn_id INTEGER PRIMARY KEY, data TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS turn_tools(turn_id INTEGER PRIMARY KEY, data TEXT NOT NULL)')
    db.row_factory = sqlite3.Row
    segments.install(db)
    install(db)


def install(db):
    db.execute('''CREATE TABLE IF NOT EXISTS jobs(
        id TEXT PRIMARY KEY, state TEXT NOT NULL, updated REAL NOT NULL,
        retry_of TEXT, provider TEXT NOT NULL)''')
    db.execute('''CREATE TABLE IF NOT EXISTS job_plans(
        id TEXT PRIMARY KEY, folder TEXT, plan_task TEXT, plan_sha256 TEXT)''')


def finish(db, task_id, status, result):
    destination = segments.current(db, 'project')['number']
    changed = db.execute('UPDATE dispatches SET delivered=?,result=? WHERE id=? AND delivered IS NULL',
                         (destination, json.dumps(result, ensure_ascii=False), task_id))
    if changed.rowcount:
        db.execute('UPDATE jobs SET state=?,updated=? WHERE id=?', (status,time.time(),task_id))
    return bool(changed.rowcount)
