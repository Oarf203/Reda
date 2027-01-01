"""Stable storage keys and project-specific stage definitions."""
import json
import sqlite3
from pathlib import Path
from uuid import uuid4

from reda.core.arguments import reject_if, require
from reda.core.database import session as db_session
from reda.core.jsonio import append_audit, read_audit
from reda.core.paths import linked
from reda.pipeline import templates

# These are stable storage/route keys, not the numbers shown to the user.
RESEARCH, REQUIREMENTS = 'P1', 'P0'
BUILTIN_KEYS = templates.BUILTIN_KEYS
BUILTINS = tuple(BUILTIN_KEYS)
NAMES = tuple(templates.BUILTIN_TEMPLATES[tid]['name'] for tid in BUILTIN_KEYS.values())


def _audit(project, action, detail):
    path = Path(project)/'.pipeline/stage-audit.jsonl'
    if path.parent.exists():
        append_audit(path,action=action,detail=detail)


def label(key, project):
    return 'P0' if key == 'project' else f'P{ids(project).index(key)+1}'


def directory(project, *, cards=None):
    """Pin display numbers to existing immutable storage keys for one request."""
    if cards is None:
        cards, moved = definitions(project)
        keys = ordered(cards,moved)
    else:
        keys = cards
    names = dict(zip(BUILTINS, NAMES))
    return {f'P{i}': (key, names[key] if key in names else cards[key]['name']) for i,key in enumerate(keys,1)}


def ordered(cards, overrides=None, *, include_archived=False):
    overrides = overrides or {}
    sequence = [key for key in BUILTINS if not (overrides.get(key) or {}).get('anchor')]
    pending = list(cards.items())
    pending.extend((key, overrides[key]) for key in BUILTINS if (overrides.get(key) or {}).get('anchor'))
    while pending:
        rest = []
        for key, card in pending:
            anchor = card.get('anchor')
            if anchor is None:
                sequence.append(key)
            elif anchor in sequence:
                index = sequence.index(anchor) + (card.get('side') == 'after')
                sequence.insert(index,key)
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
    reject_if(tuple(k for k in order if k in BUILTINS[:3])!=BUILTINS[:3], '请保持调研、需求确认、架构选型的先后顺序')


def missing_step(stage,parents):
    """Removing a built-in from the catalog must not remove the joint review."""
    required = {REQUIREMENTS:RESEARCH,'P2':REQUIREMENTS}.get(stage)
    if required and all(p['id']!=required for p in parents):
        return required


def restore_hint(key):
    return '请从回收站恢复「'+NAMES[BUILTINS.index(key)]+'」，再核对调研报告和需求规格'


_CUSTOM = "SELECT 'P'||number,card FROM stages ORDER BY number"
_OVERRIDES = 'SELECT name,card FROM overrides'


def _rows(db, query):
    try:
        return {key:json.loads(card) for key,card in db.execute(query)}
    except sqlite3.OperationalError as exc:
        if 'no such table' in str(exc):  # Older projects may have only one table.
            return {}
        raise


def definitions(project, *, only=None):
    """Read custom stages and built-in overrides from one database revision."""
    path = Path(project)/'.pipeline/catalog.sqlite3'
    if not path.exists():
        return {}, {}
    with db_session(path, readonly=True) as db:
        db.execute('BEGIN')
        return ({} if only=='overrides' else _rows(db,_CUSTOM),
                {} if only=='custom' else _rows(db,_OVERRIDES))


def custom(project):
    return definitions(project,only='custom')[0]


def overrides(project):
    return definitions(project,only='overrides')[1]


def archived_builtins(project):
    return {key for key, card in overrides(project).items() if (card or {}).get('archived')}


def ids(project):
    return ordered(*definitions(project))


def template_id(stage, cards):
    if stage=='project':
        return None
    if stage in BUILTIN_KEYS:
        return BUILTIN_KEYS[stage]
    return (cards.get(stage) or {}).get('template') or templates.DEFAULT


def tags(stage, project=None, *, cards=None):
    if cards is None:
        cards = custom(project) if project is not None and stage not in BUILTIN_KEYS else {}
    template = templates.get(template_id(stage,cards))
    return template['tags'] if template else [templates.DEFAULT]


def _ensure_tables(db):
    db.execute('CREATE TABLE IF NOT EXISTS stages(number INTEGER PRIMARY KEY,card TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS overrides(name TEXT PRIMARY KEY,card TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)')


def _check_name(name, cards, key=None):
    require(isinstance(name, str) and 1 <= len(name.strip()) <= 80, '工序名称须为 1–80 字符')
    name = name.strip()
    taken = {*NAMES, '项目主代理', *(c['name'] for k,c in cards.items() if k!=key)}
    reject_if(name in taken, '该项目已有同名工序')
    return name


def _editable(db):
    _ensure_tables(db)
    db.execute('BEGIN IMMEDIATE')
    cards = _rows(db,_CUSTOM)
    for key,card in cards.items():
        card.setdefault('template',templates.DEFAULT)
        if 'rule' not in card:
            card['rule'] = templates.rule_for(card['template'] or templates.DEFAULT,key)
    moved = _rows(db,_OVERRIDES)
    return cards, moved, ordered(cards,moved)


def _anchor(order, anchor, side, key=None):
    require(side in ('before', 'after'), '请选择有效的参考工序和插入方向')
    if anchor is None:
        return None
    reject_if(anchor == key or anchor not in order, '请选择有效的参考工序和插入方向')
    return anchor


def _position(card,key,order,changes):
    if 'anchor' in changes:
        card['side'] = changes.get('side',card.get('side','after'))
        card['anchor'] = _anchor(order,changes['anchor'],card['side'],key)
    elif 'side' in changes:
        card['side'] = changes['side']
        if key not in BUILTINS or card.get('anchor') is not None:
            _anchor(order,card.get('anchor'),card['side'],key)


def add(project, name, anchor=None, side="after", template=templates.DEFAULT, rule=None):
    template = template or templates.DEFAULT
    spec = templates.get(template)
    require(spec, '未知工序模板')
    reject_if(spec.get('builtin'), '自定义工序只能选择通用或自定义模板')
    path = Path(project)/'.pipeline/catalog.sqlite3'
    with db_session(path, timeout=10) as db:
        cards,_,order = _editable(db)
        name = _check_name(name,cards)
        anchor = _anchor(order, anchor, side)
        index = len(order) if anchor is None else order.index(anchor) + (side == 'after')
        meta = db.execute("SELECT value FROM meta WHERE key='next'").fetchone()
        used = max((int(k[1:]) for k in cards),default=13)
        number = max(used+1, int(meta[0]) if meta else 14)
        key = f'P{number}'
        resolved = templates.rule_for(template,key) if rule is None else templates.validate_rule(rule,key,strict=True)
        card = dict(id=key, name=name, template=template, anchor=anchor, side=side,
                    requires=list(order[max(0, index-1):index]), rule=resolved)
        db.execute('INSERT INTO stages VALUES(?,?)', (number, json.dumps(card, ensure_ascii=False)))
    _audit(project, 'add', dict(stage=key, name=name, template=template, anchor=anchor, side=side))
    return card


def _save_card(db, key, card):
    payload = json.dumps(card, ensure_ascii=False)
    if key in BUILTINS:
        db.execute('INSERT INTO overrides(name,card) VALUES(?,?) '
                   'ON CONFLICT(name) DO UPDATE SET card=excluded.card', (key, payload))
    else:
        db.execute('UPDATE stages SET card=? WHERE number=?', (payload, int(key[1:])))


def update(project, key, **changes):
    require(isinstance(key, str) and key, '请选择工序')
    reject_if(changes.keys()-{'name','template','anchor','side','rule'}, '工序编辑包含未知字段')
    path = Path(project)/'.pipeline/catalog.sqlite3'
    with db_session(path, timeout=10) as db:
        cards,override_cards,order = _editable(db)
        if key in BUILTINS:
            reject_if(set(changes) - {'anchor', 'side'}, '内置工序只能调整位置或停用')
            require(key in order, '工序已停用，请先从回收站恢复')
            card = override_cards[key] = dict(override_cards.get(key) or {})
        else:
            require(key in cards, '只能编辑当前项目的自定义工序')
            require(key in order, '工序已归档，请先从回收站恢复')
            card = cards[key]
            if 'name' in changes:
                card['name'] = _check_name(changes['name'], cards, key)
            if 'template' in changes:
                template = changes['template'] or templates.DEFAULT
                spec = templates.get(template)
                reject_if(not spec or spec.get('builtin'), '自定义工序只能选择通用或自定义模板')
                card['template'] = template
                if 'rule' not in changes:
                    card['rule'] = templates.rule_for(template, key)
            if 'rule' in changes:
                card['rule'] = templates.validate_rule(changes['rule'], key, strict=True)
        _position(card,key,order,changes)
        _check_order(cards,override_cards)
        _save_card(db, key, card)
        if key in BUILTINS:
            _audit(project, 'move', dict(stage=key, anchor=card.get('anchor'), side=card.get('side')))
            return dict(card, id=key)
        _audit(project, 'edit', dict(stage=key, fields=sorted(changes)))
        return card


def set_archived(project, key, archive, confirm):
    """The workspace and project locks belong to the caller. Keep legacy card fields intact."""
    builtin = key in BUILTINS
    reject_if(builtin and archive and not confirm, '停用内置工序需要确认')
    detail = dict(stage=key, kind='builtin' if builtin else 'custom')
    path = project/'.pipeline/catalog.sqlite3'
    if not path.exists() and not (builtin and archive):
        raise ValueError('该内置工序未停用' if builtin else '只能操作当前项目的工序')
    with db_session(path, timeout=10) as db:
        db.execute('BEGIN IMMEDIATE')
        if builtin:
            db.execute('CREATE TABLE IF NOT EXISTS overrides(name TEXT PRIMARY KEY,card TEXT NOT NULL)')
            row = db.execute('SELECT card FROM overrides WHERE name=?',(key,)).fetchone()
            card = json.loads(row[0]) if row else {}
            require(archive or card.get('archived'), '该内置工序未停用')
        else:
            cards = _rows(db,_CUSTOM)
            require(key in cards, '只能操作当前项目的工序')
            card = cards[key]
            detail['name'] = card['name']
        card['archived'] = archive
        if builtin and not archive:
            card.pop('archived')
        elif not builtin and archive:
            card['archive_id'] = uuid4().hex
        elif not builtin:
            card.pop('archive_id',None)
        _save_card(db, key, card)
    _audit(project, 'archive' if archive else 'restore', detail)


def retention(project, key):
    """Unverifiable evidence must remain visible in the trash and block permanent deletion."""
    output = project/'stages'/key
    if output.exists() and any(output.rglob('*')):
        return '工序存在输出文件，不能彻底删除'
    state = project/'.pipeline'/f'{key}.json'
    if state.exists():
        try:
            data = json.loads(state.read_text(encoding='utf8'))
        except (OSError, ValueError):
            return '无法核实工序检查记录'
        if not isinstance(data, dict) or data.get('status') not in (None, 'pending') or data.get('artifacts'):
            return '工序存在检查记录，不能彻底删除'
    return ''


def check_purge(project, key, *, cards=None):
    """Use the same retention rules for the recycle preview and deletion."""
    reject_if(key in BUILTINS, '内置工序只能停用，不能彻底删除')
    require(isinstance(key, str) and key.startswith('P'), '只能彻底删除自定义工序')
    meta = Path(project)/'.pipeline'
    for path in (meta, meta/'catalog.sqlite3', meta/'stage-audit.jsonl', meta/'stage-audit.lock'):
        if path.is_symlink() or (path.exists() and (linked(path) or (path.is_file() and path.stat().st_nlink > 1))):
            raise ValueError('工序记录存在外部链接，不能彻底删除')
    if cards is None:
        cards = custom(project)
    require(key in cards, '只能彻底删除自定义工序')
    require(cards[key].get('archived'), '请先将工序移入回收站')
    if reason := retention(Path(project),key):
        raise ValueError(reason)
    conversations = meta/'conversations.sqlite3'
    if conversations.exists():
        with db_session(conversations, readonly=True) as db:
            if db.execute('SELECT 1 FROM dispatches WHERE target=? LIMIT 1', (key,)).fetchone():
                raise ValueError('工序存在派工记录，不能彻底删除')
    return cards[key]


def purge(project, key, *, archive_id=None):
    card = check_purge(project, key)
    reject_if(archive_id is not None and archive_id!=card.get('archive_id',''), '工序已变化，请重新确认')
    path = Path(project)/'.pipeline/catalog.sqlite3'
    number = int(key[1:])
    with db_session(path, timeout=10) as db:
        _ensure_tables(db)
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT card FROM stages WHERE number=?', (number,)).fetchone()
        reject_if(not row or json.loads(row[0]) != card, '工序已变化，请重新确认')
        db.execute('DELETE FROM stages WHERE number=?', (number,))
        meta = db.execute("SELECT value FROM meta WHERE key='next'").fetchone()
        nxt = max(int(meta[0]) if meta else 14, number + 1)
        db.execute("INSERT INTO meta(key,value) VALUES('next',?) "
                   "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(nxt),))
    _audit(project, 'purge', dict(stage=key, name=card['name']))
    return dict(id=key, purged=True)


def audit(project, limit=100):
    return read_audit(Path(project)/'.pipeline/stage-audit.jsonl',limit)
