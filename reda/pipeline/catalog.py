"""Stable storage keys and project-specific stage definitions."""
import json
import sqlite3
from pathlib import Path
from contextlib import closing

BUILTINS = tuple(f'P{i}' for i in range(13))
NAMES = ('需求规格','参考与对标','架构选型','电源树','原理图','器件封装','布局','布线','电气检查','可制造性','制造包','首件验证','复盘')


def label(key, project):
    if key == 'project': return 'P0'
    return f'P{ids(project).index(key)+1}'


def directory(project):
    """Pin display numbers to existing immutable storage keys for one request."""
    cards = custom(project)
    names = dict(zip(BUILTINS, NAMES))
    names.update({key: card['name'] for key, card in cards.items()})
    return {f'P{i}': (key, names[key]) for i, key in enumerate(ordered(cards), 1)}


def ordered(cards):
    sequence = list(BUILTINS)
    for key, card in cards.items():
        anchor = card.get('anchor')
        index = sequence.index(anchor) + (card['side'] == 'after') if anchor else len(sequence)
        sequence.insert(index, key)
    return tuple(key for key in sequence if not cards.get(key, {}).get('archived'))


def custom(project):
    path = project / '.pipeline/catalog.sqlite3'
    if not path.exists(): return {}
    with closing(sqlite3.connect(path)) as db:
        return {f'P{n}':json.loads(card) for n,card in db.execute('SELECT number,card FROM stages ORDER BY number')}


def ids(project):
    return ordered(custom(project))


def add(project, name, anchor=None, side="after"):
    if not isinstance(name,str) or not 1 <= len(name.strip()) <= 80:
        raise ValueError('工序名称须为 1–80 字符')
    name=name.strip()
    with closing(sqlite3.connect(project/'.pipeline/catalog.sqlite3',timeout=10)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS stages(number INTEGER PRIMARY KEY,card TEXT NOT NULL)')
        db.execute('BEGIN IMMEDIATE')
        rows=db.execute('SELECT number,card FROM stages ORDER BY number').fetchall()
        if name in (*NAMES,'项目主代理',*(json.loads(card)['name'] for _,card in rows)):
            raise ValueError('该项目已有同名工序')
        order = ordered({f'P{n}':json.loads(body) for n,body in rows})
        if side not in ('before','after') or (anchor is not None and anchor not in order):
            raise ValueError('请选择有效的参考工序和插入方向')
        index = len(order) if anchor is None else order.index(anchor) + (side == 'after')
        number=rows[-1][0]+1 if rows else 14
        key=f'P{number}'
        card=dict(id=key,name=name,anchor=anchor,side=side,requires=list(order[max(0,index-1):index]),
                  rule=dict(kind='review',files=[f'stages/{key}/result.md',f'stages/{key}/review.json']))
        db.execute('INSERT INTO stages VALUES(?,?)',(number,json.dumps(card,ensure_ascii=False)))
        return card
