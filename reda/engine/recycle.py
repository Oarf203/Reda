"""Reversible removal; keep project paths and historical stage keys intact."""
import json
from reda.core.database import session as db_session
from contextlib import closing
from reda.core.jsonio import store
from reda.core.locks import writer
from reda.pipeline import catalog


def hidden(project):
    return (project/'.pipeline/archived.json').exists()


def entries(root):
    result = []
    for project in sorted(root.iterdir()) if root.is_dir() else []:
        if project.resolve().parent != root or not (project/'.pipeline/P0.json').is_file():
            continue
        if hidden(project):
            result.append(dict(project=project.name, stage='', name=project.name))
        else:
            for key, card in catalog.custom(project).items():
                if card.get('archived'):
                    result.append(dict(project=project.name,stage=key,name=card['name']))
    return result


def change(project, stage, archive):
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
            if hidden(project) or stage not in catalog.custom(project):
                raise ValueError('只能操作当前项目的自定义工序')
            with db_session(project/'.pipeline/catalog.sqlite3') as db:
                db.execute('BEGIN IMMEDIATE')
                number = int(stage[1:])
                card = json.loads(db.execute('SELECT card FROM stages WHERE number=?',(number,)).fetchone()[0])
                card['archived'] = archive
                db.execute('UPDATE stages SET card=? WHERE number=?',(json.dumps(card,ensure_ascii=False),number))
    return {'archived':archive}
