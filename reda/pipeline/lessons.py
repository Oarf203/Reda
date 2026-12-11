"""Reusable, stage-scoped engineering lessons sourced from closed changes."""
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from reda.pipeline import shared


def access(project, stage, action, args):
    root = Path(os.environ.get('REDA_CONFIG_HOME', Path.home()/'.reda'))
    root.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(root/'lessons.sqlite3')) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS cards(stage TEXT, source TEXT, topic TEXT, body TEXT, PRIMARY KEY(stage,source,topic))')
        if action == 'find_lessons':
            query = str(args.get('query','')).casefold()
            rows = db.execute('SELECT body FROM cards WHERE stage=? ORDER BY rowid DESC',(stage,))
            return [json.loads(body) for body, in rows if query in body.casefold()][:8]
        card = {field:shared.text(args,field) for field in ('id','topic','condition','method','exception','evidence')}
        changes = shared.operate(project, stage)['changes']
        if not any(c['id']==card['id'] and c['status']=='closed' for c in changes):
            raise ValueError('经验须引用本项目已闭环、与本工序相关的变更')
        card.update(stage=stage,project=project.name)
        db.execute('INSERT OR REPLACE INTO cards VALUES(?,?,?,?)',(stage,card['id'],card['topic'],json.dumps(card,ensure_ascii=False)))
        return card
