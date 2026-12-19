"""Reversible removal; keep project paths and historical stage keys intact."""
import json
from contextlib import closing

from reda.core.database import session as db_session
from reda.core.jsonio import store
from reda.core.locks import writer
from reda.pipeline import catalog


def hidden(project):
    return (project/'.pipeline/archived.json').exists()


def _evidence(project, key):
    output = project/'stages'/key
    state = project/'.pipeline'/f'{key}.json'
    if output.exists() and any(output.rglob('*')):
        return True
    if state.exists():
        try:
            data = json.loads(state.read_text(encoding='utf8'))
        except (OSError, ValueError):
            return True
        if data.get('status') not in (None, 'pending') or data.get('artifacts'):
            return True
    return False


def entries(root):
    result = []
    for project in sorted(root.iterdir()) if root.is_dir() else []:
        if project.resolve().parent != root or not (project/'.pipeline/P0.json').is_file():
            continue
        if hidden(project):
            result.append(dict(project=project.name, stage='', name=project.name, kind='project'))
        else:
            for key, card in catalog.custom(project).items():
                if card.get('archived'):
                    result.append(dict(project=project.name, stage=key, name=card['name'],
                                       kind='custom', template=card.get('template', 'review'),
                                       evidence=_evidence(project, key)))
            for key, card in catalog.overrides(project).items():
                if key in catalog.BUILTINS and card.get('archived'):
                    result.append(dict(project=project.name, stage=key,
                                       name=catalog.NAMES[catalog.BUILTINS.index(key)],
                                       kind='builtin', evidence=_evidence(project, key)))
    return result


def change(project, stage, archive, confirm=False):
    if not (project/'.pipeline/P0.json').is_file():
        raise ValueError('项目不存在')
    with writer(project):
        if archive and (project/'.pipeline/conversations.sqlite3').exists():
            from reda.model.thread_store import connection
            with closing(connection(project)) as db:
                if db.execute('SELECT 1 FROM dispatches WHERE delivered IS NULL LIMIT 1').fetchone():
                    raise ValueError('请先处理未完成的派单')
        if not stage:
            marker = project/'.pipeline/archived.json'
            if archive:
                store(marker, {'archived': True})
            elif marker.is_file():
                marker.unlink()
        else:
            if hidden(project):
                raise ValueError('项目已移入回收站')
            if stage in catalog.BUILTINS:
                if archive and not confirm:
                    raise ValueError('停用内置工序需要确认')
                if not archive and stage not in catalog.archived_builtins(project):
                    raise ValueError('该内置工序未停用')
                path = project/'.pipeline/catalog.sqlite3'
                with db_session(path, timeout=10) as db:
                    db.execute('CREATE TABLE IF NOT EXISTS overrides(name TEXT PRIMARY KEY,card TEXT NOT NULL)')
                    db.execute('BEGIN IMMEDIATE')
                    row = db.execute('SELECT card FROM overrides WHERE name=?', (stage,)).fetchone()
                    card = json.loads(row[0]) if row else {}
                    card['archived'] = archive
                    if not archive:
                        card.pop('archived', None)
                    db.execute('INSERT INTO overrides(name,card) VALUES(?,?) '
                               'ON CONFLICT(name) DO UPDATE SET card=excluded.card',
                               (stage, json.dumps(card, ensure_ascii=False)))
                catalog._audit(project, 'restore' if not archive else 'archive',
                               dict(stage=stage, kind='builtin'))
                return {'archived': archive}
            cards = catalog.custom(project)
            if stage not in cards:
                raise ValueError('只能操作当前项目的工序')
            with db_session(project/'.pipeline/catalog.sqlite3') as db:
                db.execute('BEGIN IMMEDIATE')
                number = int(stage[1:])
                card = json.loads(db.execute('SELECT card FROM stages WHERE number=?', (number,)).fetchone()[0])
                card['archived'] = archive
                db.execute('UPDATE stages SET card=? WHERE number=?', (json.dumps(card, ensure_ascii=False), number))
            catalog._audit(project, 'restore' if not archive else 'archive',
                           dict(stage=stage, kind='custom', name=card['name']))
    return {'archived': archive}
