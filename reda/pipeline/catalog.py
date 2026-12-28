"""Stable storage keys and project-specific stage definitions."""
import json
import time
from pathlib import Path

from reda.core.database import session as db_session
from reda.core.jsonio import store
from reda.core.locks import exclusive
from reda.core.paths import linked
from reda.pipeline import templates

# These are stable storage/route keys, not the numbers shown to the user.
RESEARCH, REQUIREMENTS = 'P1', 'P0'
BUILTINS = (RESEARCH, REQUIREMENTS, *(f'P{i}' for i in range(2,13)))
NAMES = ('调研和可行性分析','需求确认','架构选型','电源树','原理图','器件封装','布局','布线','电气检查','可制造性','制造包','首件验证','复盘')


def _audit(project, action, detail):
    path = Path(project)/'.pipeline/stage-audit.jsonl'
    if not path.parent.exists():
        return
    with exclusive(path.with_suffix('.lock')):
        with path.open('a', encoding='utf8') as stream:
            stream.write(json.dumps(dict(at=int(time.time()), action=action, detail=detail),
                                    ensure_ascii=False)+'\n')


def label(key, project):
    if key == 'project': return 'P0'
    return f'P{ids(project).index(key)+1}'


def directory(project, *, cards=None):
    """Pin display numbers to existing immutable storage keys for one request."""
    if cards is None:
        cards = custom(project)
        keys = ordered(cards, overrides(project))
    else:
        keys = cards
    names = dict(zip(BUILTINS, NAMES))
    return {f'P{i}': (key, names[key] if key in names else cards[key]['name']) for i,key in enumerate(keys,1)}


def ordered(cards, overrides=None, *, include_archived=False):
    overrides = overrides or {}
    sequence = [key for key in BUILTINS if not (overrides.get(key) or {}).get('anchor')]
    moves = list(cards.items())
    moves.extend((key, overrides[key]) for key in BUILTINS
                 if key in overrides and (overrides[key] or {}).get('anchor'))
    pending = moves
    while pending:
        rest = []
        for key, card in pending:
            anchor = card.get('anchor')
            if anchor is None:
                sequence.append(key)
            elif anchor in sequence:
                index = sequence.index(anchor) + (card.get('side') == 'after')
                sequence.insert(min(index, len(sequence)), key)
            else:
                rest.append((key, card))
        if len(rest) == len(pending):
            sequence.extend(key for key, _ in rest)
            break
        pending = rest
    if include_archived:
        return tuple(sequence)
    hidden = {key for key, card in cards.items() if card.get('archived')}
    hidden.update(key for key, card in overrides.items() if (card or {}).get('archived'))
    return tuple(key for key in sequence if key not in hidden)


def _check_order(cards,overrides):
    # A temporarily hidden stage can be restored at any time.
    order = ordered(cards,overrides,include_archived=True)
    if tuple(k for k in order if k in BUILTINS[:3])!=BUILTINS[:3]:
        raise ValueError('请保持调研、需求确认、架构选型的先后顺序')


def missing_step(stage,parents):
    """Removing a built-in from the catalog must not remove the joint review."""
    required = {REQUIREMENTS:RESEARCH,'P2':REQUIREMENTS}.get(stage)
    if required and all(p['id']!=required for p in parents):
        return required


def restore_hint(key):
    return '请从回收站恢复「'+NAMES[BUILTINS.index(key)]+'」，再核对调研报告和需求规格'


def custom(project):
    path = Path(project)/'.pipeline/catalog.sqlite3'
    if not path.exists(): return {}
    with db_session(path, readonly=True) as db:
        try:
            return {f'P{n}': json.loads(card) for n, card in db.execute('SELECT number,card FROM stages ORDER BY number')}
        except Exception as exc:
            if 'no such table' in str(exc):
                return {}
            raise


def overrides(project):
    path = Path(project)/'.pipeline/catalog.sqlite3'
    if not path.exists(): return {}
    with db_session(path, readonly=True) as db:
        try:
            return {name: json.loads(card) for name, card in db.execute('SELECT name,card FROM overrides')}
        except Exception as exc:
            if 'no such table' in str(exc):
                return {}
            raise


def archived_builtins(project):
    return {key for key, card in overrides(project).items() if (card or {}).get('archived')}


def ids(project):
    return ordered(custom(project), overrides(project))


def tags(stage, project=None):
    if stage in BUILTIN_KEYS:
        template = templates.builtin_for(stage)
        return list(template['tags']) if template else []
    if project is not None:
        card = custom(project).get(stage) or {}
        template = templates.get(card.get('template') or templates.DEFAULT)
        if template:
            return list(template['tags'])
    return [templates.DEFAULT]


BUILTIN_KEYS = {key: tid for tid, spec in templates.BUILTIN_TEMPLATES.items()
                for key in [spec.get('builtin')] if key}


def _ensure_tables(db):
    db.execute('CREATE TABLE IF NOT EXISTS stages(number INTEGER PRIMARY KEY,card TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS overrides(name TEXT PRIMARY KEY,card TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)')


def _card(key, body):
    card = json.loads(body) if isinstance(body, str) else dict(body)
    if key not in BUILTINS and 'template' not in card:
        card['template'] = templates.DEFAULT
    if key not in BUILTINS and 'rule' not in card:
        card['rule'] = templates.rule_for(card.get('template') or templates.DEFAULT, key)
    return card


def _check_name(name, rows, key=None):
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
        raise ValueError('工序名称须为 1–80 字符')
    name = name.strip()
    taken = {*NAMES, '项目主代理'}
    for number, body in rows:
        row_key = f'P{number}'
        if row_key != key:
            taken.add(json.loads(body)['name'])
    if name in taken:
        raise ValueError('该项目已有同名工序')
    return name


def _next_number(db, rows):
    meta = db.execute("SELECT value FROM meta WHERE key='next'").fetchone()
    used = rows[-1][0] if rows else 13
    reserved = int(meta[0]) - 1 if meta else 13
    return max(used, reserved) + 1


def _anchor(order, anchor, side, key=None):
    if side not in ('before', 'after'):
        raise ValueError('请选择有效的参考工序和插入方向')
    if anchor is None:
        return None
    if anchor == key or anchor not in order:
        raise ValueError('请选择有效的参考工序和插入方向')
    return anchor


def add(project, name, anchor=None, side="after", template=templates.DEFAULT, rule=None):
    template = template or templates.DEFAULT
    spec = templates.get(template)
    if not spec:
        raise ValueError('未知工序模板')
    if spec.get('builtin'):
        raise ValueError('自定义工序只能选择通用或自定义模板')
    path = Path(project)/'.pipeline/catalog.sqlite3'
    with db_session(path, timeout=10) as db:
        _ensure_tables(db)
        db.execute('BEGIN IMMEDIATE')
        rows = db.execute('SELECT number,card FROM stages ORDER BY number').fetchall()
        name = _check_name(name, rows)
        cards = {f'P{n}': _card(f'P{n}', body) for n, body in rows}
        override_cards = {n: json.loads(c) for n, c in db.execute('SELECT name,card FROM overrides')}
        order = ordered(cards, override_cards)
        anchor = _anchor(order, anchor, side)
        index = len(order) if anchor is None else order.index(anchor) + (side == 'after')
        number = _next_number(db, rows)
        key = f'P{number}'
        if rule is not None:
            resolved = templates.validate_rule(rule, key, strict=True)
        else:
            resolved = templates.rule_for(template, key)
        card = dict(id=key, name=name, template=template, anchor=anchor, side=side,
                    requires=list(order[max(0, index-1):index]), rule=resolved)
        db.execute('INSERT INTO stages VALUES(?,?)', (number, json.dumps(card, ensure_ascii=False)))
    _audit(project, 'add', dict(stage=key, name=name, template=template, anchor=anchor, side=side))
    return card


def update(project, key, **changes):
    if not isinstance(key, str) or not key:
        raise ValueError('请选择工序')
    allowed = {'name', 'template', 'anchor', 'side', 'rule'}
    unknown = set(changes) - allowed
    if unknown:
        raise ValueError('工序编辑包含未知字段')
    path = Path(project)/'.pipeline/catalog.sqlite3'
    with db_session(path, timeout=10) as db:
        _ensure_tables(db)
        db.execute('BEGIN IMMEDIATE')
        rows = db.execute('SELECT number,card FROM stages ORDER BY number').fetchall()
        cards = {f'P{n}': _card(f'P{n}', body) for n, body in rows}
        override_cards = {n: json.loads(c) for n, c in db.execute('SELECT name,card FROM overrides')}
        order = ordered(cards, override_cards)
        if key in BUILTINS:
            if set(changes) - {'anchor', 'side'}:
                raise ValueError('内置工序只能调整位置或停用')
            if key not in order:
                raise ValueError('工序已停用，请先从回收站恢复')
            card = dict(override_cards.get(key) or {})
            if 'anchor' in changes:
                anchor = changes['anchor']
                side = changes.get('side', card.get('side', 'after'))
                card['anchor'] = _anchor(order, anchor, side, key)
                card['side'] = side
            elif 'side' in changes:
                card['side'] = changes['side']
                if card.get('anchor') is not None:
                    _anchor(order, card['anchor'], card['side'], key)
            _check_order(cards,{**override_cards,key:card})
            db.execute('INSERT INTO overrides(name,card) VALUES(?,?) '
                       'ON CONFLICT(name) DO UPDATE SET card=excluded.card',
                       (key, json.dumps(card, ensure_ascii=False)))
            result = dict(card, id=key)
            _audit(project, 'move', dict(stage=key, **{k: card.get(k) for k in ('anchor', 'side')}))
            return result
        number = int(key[1:])
        row = next((body for n, body in rows if n == number), None)
        if row is None:
            raise ValueError('只能编辑当前项目的自定义工序')
        if key not in order:
            raise ValueError('工序已归档，请先从回收站恢复')
        card = _card(key, row)
        if 'name' in changes:
            card['name'] = _check_name(changes['name'], rows, key)
        if 'template' in changes:
            template = changes['template'] or templates.DEFAULT
            spec = templates.get(template)
            if not spec or spec.get('builtin'):
                raise ValueError('自定义工序只能选择通用或自定义模板')
            card['template'] = template
            if 'rule' not in changes:
                card['rule'] = templates.rule_for(template, key)
        if 'rule' in changes:
            card['rule'] = templates.validate_rule(changes['rule'], key, strict=True)
        others = [k for k in order if k != key]
        if 'anchor' in changes:
            anchor = changes['anchor']
            side = changes.get('side', card.get('side', 'after'))
            card['anchor'] = _anchor(others, anchor, side, key)
            card['side'] = side
        elif 'side' in changes:
            side = changes['side']
            if side not in ('before', 'after'):
                raise ValueError('请选择有效的参考工序和插入方向')
            card['side'] = side
            if card.get('anchor') is not None:
                _anchor(others, card['anchor'], side, key)
        _check_order({**cards,key:card},override_cards)
        db.execute('UPDATE stages SET card=? WHERE number=?', (json.dumps(card, ensure_ascii=False), number))
        _audit(project, 'edit', dict(stage=key, fields=sorted(changes)))
        return card


def check_purge(project, key):
    """Use the same retention rules for the recycle preview and deletion."""
    if key in BUILTINS:
        raise ValueError('内置工序只能停用，不能彻底删除')
    if not isinstance(key, str) or not key.startswith('P'):
        raise ValueError('只能彻底删除自定义工序')
    meta = Path(project)/'.pipeline'
    for path in (meta, meta/'catalog.sqlite3', meta/'stage-audit.jsonl', meta/'stage-audit.lock'):
        if path.is_symlink() or (path.exists() and (linked(path) or (path.is_file() and path.stat().st_nlink > 1))):
            raise ValueError('工序记录存在外部链接，不能彻底删除')
    cards = custom(project)
    if key not in cards:
        raise ValueError('只能彻底删除自定义工序')
    if not cards[key].get('archived'):
        raise ValueError('请先将工序移入回收站')
    output = Path(project)/'stages'/key
    if output.exists() and any(output.rglob('*')):
        raise ValueError('工序存在输出文件，不能彻底删除')
    state = Path(project)/'.pipeline'/f'{key}.json'
    if state.exists():
        try:
            data = json.loads(state.read_text(encoding='utf8'))
        except (OSError, ValueError) as exc:
            raise ValueError('无法核实工序检查记录') from exc
        if not isinstance(data, dict) or data.get('status') not in (None, 'pending') or data.get('artifacts'):
            raise ValueError('工序存在检查记录，不能彻底删除')
    conversations = Path(project)/'.pipeline/conversations.sqlite3'
    if conversations.exists():
        with db_session(conversations, readonly=True) as db:
            if db.execute('SELECT 1 FROM dispatches WHERE target=? LIMIT 1', (key,)).fetchone():
                raise ValueError('工序存在派工记录，不能彻底删除')
    return cards[key]


def purge(project, key):
    card = check_purge(project, key)
    path = Path(project)/'.pipeline/catalog.sqlite3'
    number = int(key[1:])
    with db_session(path, timeout=10) as db:
        _ensure_tables(db)
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT card FROM stages WHERE number=?', (number,)).fetchone()
        if not row or json.loads(row[0]) != card:
            raise ValueError('工序已变化，请重新确认')
        db.execute('DELETE FROM stages WHERE number=?', (number,))
        meta = db.execute("SELECT value FROM meta WHERE key='next'").fetchone()
        nxt = max(int(meta[0]) if meta else 14, number + 1)
        db.execute("INSERT INTO meta(key,value) VALUES('next',?) "
                   "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(nxt),))
    _audit(project, 'purge', dict(stage=key, name=card['name']))
    return dict(id=key, purged=True)


def audit(project, limit=100):
    path = Path(project)/'.pipeline/stage-audit.jsonl'
    if not path.exists():
        return []
    lines = path.read_text(encoding='utf8').splitlines()[-max(1, min(int(limit), 500)):]
    result = []
    for line in lines:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            result.append(item)
    return list(reversed(result))
