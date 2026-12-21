"""Project-local CABA sessions. Only the host may supply payloads and receipts.

A committed proposal without a receipt is a reservation, including after a crash.
Only finish() with reconciled actuals clears it. No approvals are issued or saved.
"""
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
import sqlite3
import stat

from reda.core.database import session as db_session
from reda.core.digest import encode
from reda.core.jsonio import parse_json
from .decision import RESOURCES, number, resource


_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS runs(
        run_id TEXT PRIMARY KEY, snapshot TEXT NOT NULL, payload TEXT NOT NULL,
        budget TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('running','paused')))""",
    """CREATE TABLE IF NOT EXISTS proposals(
        run_id TEXT REFERENCES runs, execution_id TEXT NOT NULL, proposal_id TEXT NOT NULL,
        cost TEXT NOT NULL, PRIMARY KEY(run_id,execution_id))""",
    """CREATE TABLE IF NOT EXISTS receipts(
        run_id TEXT NOT NULL, execution_id TEXT NOT NULL, receipt_id TEXT,
        body TEXT NOT NULL, actual_cost TEXT NOT NULL,
        PRIMARY KEY(run_id,execution_id), UNIQUE(run_id,receipt_id),
        FOREIGN KEY(run_id,execution_id) REFERENCES proposals)""",
    """CREATE TABLE IF NOT EXISTS events(
        seq INTEGER PRIMARY KEY, ts TEXT DEFAULT CURRENT_TIMESTAMP,
        run_id TEXT REFERENCES runs, kind TEXT NOT NULL, execution_id TEXT,
        UNIQUE(run_id,kind,execution_id))""",
)


def _safe(path, *, directory=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if (getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or (directory and not stat.S_ISDIR(info.st_mode))
            or (not directory and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1))):
        raise ValueError('会话账本路径无效，禁止链接或特殊文件')
    return True


@contextmanager
def _database(project, *, write=False, create=False):
    try:
        root = Path(project).resolve(strict=True)
        folder = root / '.pipeline'
        if not _safe(folder, directory=True):
            if not create:
                yield None
                return
            folder.mkdir(exist_ok=True)
            _safe(folder, directory=True)
        path = folder / 'caba.sqlite3'
        # SQLite also opens these names itself, including during crash recovery.
        for suffix in ('-journal', '-wal', '-shm'):
            _safe(folder / (path.name + suffix))
        if not _safe(path) and not create:
            yield None
            return
        with db_session(path, readonly=not write) as db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA trusted_schema=OFF')
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            if create:
                for statement in _SCHEMA:
                    db.execute(statement)
            yield db
    except sqlite3.IntegrityError as exc:
        raise ValueError('会话执行或回执编号重复，须核对原记录') from exc
    except (sqlite3.Error, OSError) as exc:
        raise ValueError('无法读写会话账本，请检查工程存储') from exc


def _identifier(value):
    if not isinstance(value, str) or not value.strip() or '\0' in value:
        raise ValueError('会话、快照、执行和提案编号须为非空字符串')
    return value


def _document(data):
    if not isinstance(data, dict):
        raise ValueError('需要 JSON 对象')
    # The host filters sensitive inputs. Reject embedded grants even on replay.
    stack = [data]
    try:
        raw = encode(data)
    except (TypeError, RecursionError) as exc:
        raise ValueError('会话数据不是有效 JSON') from exc
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            for key, value in item.items():
                if not isinstance(key, str):
                    raise ValueError('会话数据的键必须是字符串')
                if key.casefold() in ('approval', 'approvals', 'approval_id', 'approval_token',
                                      'authorization', 'approved', 'authorized') and value:
                    raise ValueError('会话账本不能保存审批')
                stack.append(value)
        elif isinstance(item, (list, tuple)):
            # PCB tool results may use tuples. encode() persists them as arrays.
            stack.extend(item)
        elif item is not None and type(item) not in (int, float, str, bool):
            raise ValueError('会话数据不是有效 JSON')
    return raw


def _cost(values, *, required=True):
    if not isinstance(values, dict) or set(values).difference(RESOURCES):
        raise ValueError('未知成本维度')
    if required and not values:
        raise ValueError('成本未知，须提供明确的成本记录')
    return {key: resource(key, value) for key, value in values.items()}


def _limits(budget):
    if not isinstance(budget, dict):
        raise ValueError('预算须为 JSON 对象')
    if set(budget).issubset(RESOURCES):
        return _cost(budget, required=False)
    if set(budget) - {'limits', 'scales', 'attempts', 'elapsed_s', 'stagnant'}:
        raise ValueError('未知预算字段')
    _cost(budget.get('scales', {}), required=False)
    for key in ('attempts', 'elapsed_s', 'stagnant'):
        if key in budget:
            number(budget[key])
    if 'attempts' in budget and type(budget['attempts']) is not int:
        raise ValueError('次数必须为整数')
    return _cost(budget.get('limits', {}), required=False)


def _check_budget(db, run_id, budget, cost):
    limits = _limits(budget)
    if 'attempts' in budget:
        attempts, = db.execute('SELECT count(*) FROM proposals WHERE run_id=?',
                               (run_id,)).fetchone()
        if attempts >= budget['attempts']:
            raise ValueError('执行次数预算已耗尽')
    scales = budget.get('scales', {})
    if not limits and not scales:
        return
    spent = _spent(db, run_id)
    for key in RESOURCES:
        total = spent.get(key, 0) + Decimal(str(cost.get(key, 0)))
        # The scheduler can price a dimension with a scale alone. Only a limit
        # caps that dimension; a scale may never override an explicit zero cap.
        if key in limits:
            if total > Decimal(str(limits[key])):
                raise ValueError('成本超过会话预算：' + key)
        elif total and not scales.get(key):
            raise ValueError('缺少对应维度的预算：' + key)


def _event(db, run_id, kind, execution_id=None):
    db.execute('INSERT INTO events(run_id,kind,execution_id) VALUES(?,?,?)',
               (run_id, kind, execution_id))


def _run(db, run_id):
    _identifier(run_id)
    row = db and db.execute('SELECT * FROM runs WHERE run_id=?', (run_id,)).fetchone()
    if not row:
        raise ValueError('会话不存在')
    return row


def _pending(db, run_id):
    row = db.execute('''SELECT execution_id,proposal_id,cost FROM proposals
        LEFT JOIN receipts USING(run_id,execution_id)
        WHERE run_id=? AND receipts.execution_id IS NULL''', (run_id,)).fetchone()
    if row:
        return dict(row, cost=_cost(parse_json(row['cost'])))


def _spent(db, run_id):
    totals = {}
    for (raw,) in db.execute('SELECT actual_cost FROM receipts WHERE run_id=?', (run_id,)):
        for key, value in _cost(parse_json(raw)).items():
            totals[key] = totals.get(key, 0) + Decimal(str(value))
    return totals


def _view(db, run_id, *, summary=False):
    row = _run(db, run_id)
    pending = _pending(db, run_id)
    spent = {k: int(v) if v == int(v) else float(v) for k, v in _spent(db, run_id).items()}
    result = dict(run_id=run_id, snapshot=row['snapshot'], status=row['status'],
                  budget=parse_json(row['budget']), spent=spent, pending=pending,
                  reserved=pending['cost'] if pending else {})
    if not summary:
        result['payload'] = parse_json(row['payload'])
        rows = db.execute('SELECT body FROM receipts WHERE run_id=? ORDER BY rowid', (run_id,))
        result['receipts'] = [parse_json(body) for (body,) in rows]
    return result


def start(project, run_id, snapshot, payload, budget=None) -> dict:
    """Create once. Replaying the same request never resets a run."""
    _identifier(run_id)
    _identifier(snapshot)
    budget = {} if budget is None else budget
    _limits(budget)
    data = (snapshot, _document(payload), encode(budget))
    with _database(project, write=True, create=True) as db:
        existing = db.execute('SELECT snapshot,payload,budget FROM runs WHERE run_id=?',
                              (run_id,)).fetchone()
        if not existing:
            db.execute("INSERT INTO runs VALUES(?,?,?,?,'running')", (run_id, *data))
            _event(db, run_id, 'start')
        elif tuple(existing) != data:
            raise ValueError('会话编号已绑定其他快照、输入或预算')
        return _view(db, run_id)


def get(project, run_id) -> dict:
    with _database(project) as db:
        return _view(db, run_id)


def recent(project) -> list:
    """Report the 20 most recently changed sessions without payloads or receipts."""
    with _database(project) as db:
        if db is None:
            return []
        rows = db.execute('''SELECT run_id, MAX(seq) AS last FROM events
                             GROUP BY run_id ORDER BY last DESC LIMIT 20''')
        return [_view(db, row['run_id'], summary=True) for row in rows]


def begin(project, run_id, execution_id, proposal_id, cost) -> dict:
    """Reserve exactly one execution before handing control to the executor."""
    _identifier(execution_id)
    _identifier(proposal_id)
    cost = _cost(cost)
    with _database(project, write=True) as db:
        row = _run(db, run_id)
        if row['status'] != 'running':
            raise ValueError('会话已暂停')
        if _pending(db, run_id):
            raise ValueError('已有待对账执行，禁止重发')
        _check_budget(db, run_id, parse_json(row['budget']), cost)
        db.execute('INSERT INTO proposals VALUES(?,?,?,?)',
                   (run_id, execution_id, proposal_id, encode(cost)))
        _event(db, run_id, 'begin', execution_id)
        return _view(db, run_id)


def finish(project, run_id, execution_id, receipt, actual_cost) -> dict:
    """Settle even while paused or over budget. Conflicting replays fail closed."""
    _identifier(execution_id)
    body = _document(receipt)
    actual = _cost(actual_cost)
    if (not receipt or receipt.get('run_id', run_id) != run_id
            or receipt.get('execution_id', execution_id) != execution_id):
        raise ValueError('回执为空或会话、执行编号不匹配')
    receipt_id = _identifier(receipt['receipt_id']) if 'receipt_id' in receipt else None
    with _database(project, write=True) as db:
        _run(db, run_id)
        old = db.execute('''SELECT body,actual_cost FROM receipts
                            WHERE run_id=? AND execution_id=?''', (run_id, execution_id)).fetchone()
        if old:
            if old['body'] != body or parse_json(old['actual_cost']) != actual:
                raise ValueError('重复结算时回执或成本不一致')
            return _view(db, run_id)
        pending = _pending(db, run_id)
        if not pending or pending['execution_id'] != execution_id:
            raise ValueError('没有匹配的待对账执行')
        if receipt.get('proposal_id', pending['proposal_id']) != pending['proposal_id']:
            raise ValueError('回执提案编号不匹配')
        if any(value and key not in actual for key, value in pending['cost'].items()):
            raise ValueError('实际成本不完整，须人工对账')
        db.execute('INSERT INTO receipts VALUES(?,?,?,?,?)',
                   (run_id, execution_id, receipt_id, body, encode(actual)))
        _event(db, run_id, 'finish', execution_id)
        return _view(db, run_id)


def pause(project, run_id) -> dict:
    with _database(project, write=True) as db:
        if _run(db, run_id)['status'] != 'paused':
            db.execute("UPDATE runs SET status='paused' WHERE run_id=?", (run_id,))
            _event(db, run_id, 'pause')
        return _view(db, run_id)


def resume(project, run_id, snapshot) -> dict:
    with _database(project, write=True) as db:
        row = _run(db, run_id)
        if row['snapshot'] != snapshot:
            raise ValueError('工程快照已变化，需重新预览')
        if _pending(db, run_id):
            raise ValueError('执行结果待人工对账，禁止继续')
        if row['status'] != 'running':
            db.execute("UPDATE runs SET status='running' WHERE run_id=?", (run_id,))
            _event(db, run_id, 'resume')
        return _view(db, run_id)


def history(project) -> list[dict]:
    """Return calibration rows in settlement order, excluding unfinished intents."""
    result = []
    with _database(project) as db:
        if db is not None:
            for (body,) in db.execute('SELECT body FROM receipts ORDER BY rowid'):
                rows = parse_json(body).get('history')
                if isinstance(rows, dict):
                    result.append(rows)
                elif isinstance(rows, list):
                    result.extend(row for row in rows if isinstance(row, dict))
    return result
