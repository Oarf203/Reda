"""Bounded project text reads and versioned virtual drafts outside imported projects."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
from reda.core.database import session as db_session
import time

from reda.core import security
from reda.core.config import settings_path
from reda.core.digest import sha
from reda.core.expression import calculate, OPS, FUNCS
from reda.core.jsonio import parse_json
from reda.core.pagination import page
from reda.core.paths import relative, linked, EXT, PRIVATE

LIMIT = 256 * 1024


def read(project,path,snapshot=None):
    path = relative(path)
    root = project.resolve()
    file = root
    for part in path.split('/'):
        file /= part
        if linked(file):
            raise ValueError('不允许链接')
    if security.safe_path(root,path)!=file or not file.is_file() or file.stat().st_nlink!=1:
        raise ValueError('需要普通工程文件')
    with file.open('rb') as stream:
        raw = stream.read(LIMIT+1)
    if len(raw)>LIMIT or b'\0' in raw:
        raise ValueError('只允许 256 KiB 内的 UTF-8 文本')
    text = raw.decode('utf-8-sig')
    digest = sha(raw)
    if snapshot:
        snapshot.pin_input(path,digest)
    return text,digest


def search(project,query,snapshot,offset=0):
    hits = []
    count = total = skipped = 0
    deadline = time.monotonic()+3
    for root,dirs,files in os.walk(project):
        dirs[:] = sorted(d for d in dirs if not d.startswith('.') and d not in ('node_modules','target')
                         and not linked(Path(root)/d))
        for file in sorted(files):
            count += 1
            if count>1500 or total>=4*1024**2 or time.monotonic()>deadline:
                return dict(matches=hits,limited=True,skipped=skipped)
            path = (Path(root)/file).relative_to(project).as_posix()
            try:
                text,digest = read(project,path)
            except (ValueError,OSError):
                skipped += 1
                continue
            total += len(text.encode())
            for number,line in enumerate([path,*text.splitlines()]):
                if query.casefold() not in line.casefold():
                    continue
                if offset:
                    offset -= 1
                    continue
                if len(hits)>=5:
                    return dict(matches=hits,limited=True,skipped=skipped)
                snapshot.pin_input(path,digest)
                hits.append(dict(path=path,line=number,excerpt=line[:100]))
    return dict(matches=hits,limited=bool(skipped),skipped=skipped)


@contextmanager
def storage(project,actor):
    active = security.ACTIVE.get()
    task = active[3] if active else ''
    scope = sha(json.dumps([security.key(project),actor,task]).encode())
    path = settings_path().with_name('agent.sqlite3')
    path.parent.mkdir(exist_ok=True,parents=True)
    with db_session(path,timeout=5) as db:
        db.row_factory = sqlite3.Row
        db.execute('''CREATE TABLE IF NOT EXISTS drafts(
            id INTEGER PRIMARY KEY,scope TEXT,path TEXT,body TEXT,digest TEXT)''')
        db.execute('CREATE INDEX IF NOT EXISTS draft_scope ON drafts(scope,path,id)')
        db.execute('''CREATE TABLE IF NOT EXISTS evidence(scope TEXT,id TEXT,tool TEXT,body TEXT,
                    at INTEGER,PRIMARY KEY(scope,id))''')
        db.execute('CREATE TABLE IF NOT EXISTS plans(scope TEXT,id TEXT,body TEXT,PRIMARY KEY(scope,id))')
        db.execute('BEGIN IMMEDIATE')
        yield db,scope


def draft(project,actor,name,path,**args):
    path = relative(path)
    with storage(project,actor) as (db,scope):
        rows = db.execute('SELECT * FROM drafts WHERE scope=? AND path=? ORDER BY id DESC LIMIT 2',
                          (scope,path)).fetchall()
        if name in ('draft_read','draft_check'):
            if not rows:
                raise ValueError('草稿不存在')
            body,digest = rows[0]['body'],rows[0]['digest']
            if name=='draft_read':
                return page(body,digest,args.get('offset',0))
            return check(args['command'],body,digest)
        if args['expected']!=(rows[0]['digest'] if rows else 'new'):
            raise ValueError('草稿已变化，请先读取当前摘要')
        if name=='draft_repair':
            if not rows or args['command'] not in ('json','calc'):
                raise ValueError('需已有 JSON 或数值草稿')
            command = args['command']
            baseline = check(command,rows[0]['body'],rows[0]['digest'])
            if baseline['status']=='PASS':
                return dict(baseline,changed=False)
            body = args.get('candidate',rows[0]['body'])
            if command=='json' and 'candidate' not in args:
                # The parser points at the closing bracket. Never rewrite inside strings.
                for _ in range(3):
                    try:
                        parse_json(body)
                        break
                    except json.JSONDecodeError as exc:
                        prefix = body[:exc.pos].rstrip()
                        if body[exc.pos:exc.pos+1] in (']','}') and prefix.endswith(','):
                            body = prefix[:-1]+body[exc.pos:]
                        elif body[exc.pos:exc.pos+1]==',' and body[exc.pos+1:].lstrip().startswith((']', '}')):
                            body = body[:exc.pos]+body[exc.pos+1:]
                        else:
                            break
                    except ValueError:
                        break
            trial = check(command,body,sha(body.encode()))
            if trial['status']!='PASS':
                return dict(trial,changed=False,baseline=baseline,retained=rows[0]['digest'])
        elif name=='draft_restore':
            if len(rows)<2:
                raise ValueError('没有上一版')
            body = rows[1]['body']
        else:
            body = args['text']
        raw = body.encode()
        if len(raw)>LIMIT:
            raise ValueError('草稿超过上限')
        digest = sha(raw)
        security.checkpoint()
        db.execute('INSERT INTO drafts(scope,path,body,digest) VALUES(?,?,?,?)',(scope,path,body,digest))
        db.execute('''DELETE FROM drafts WHERE scope=? AND path=? AND id NOT IN
                      (SELECT id FROM drafts WHERE scope=? AND path=? ORDER BY id DESC LIMIT 8)''',
                   (scope,path,scope,path))
        saved = db.execute('SELECT body FROM drafts WHERE scope=? AND path=? ORDER BY id DESC LIMIT 1',
                           (scope,path)).fetchone()
        if sha(saved[0].encode())!=digest:
            raise ValueError('草稿回读失败')
        if name=='draft_repair':
            verified = check(command,saved[0],digest)
            if verified!=trial:
                raise ValueError('回归验证不一致，已回退')
            return dict(verified,baseline=baseline,changed=True,scope='仅草稿语法或计算')
        return dict(path=path,sha256=digest,bytes=len(raw),draft=True)


def check(command,text,digest):
    try:
        if command=='json':
            parse_json(text)
        elif command=='calc':
            return dict(status='PASS',sha256=digest,**calculate(text))
        elif command=='stats':
            return dict(lines=len(text.splitlines()),bytes=len(text.encode()),sha256=digest)
        else:
            raise ValueError('只支持 json、calc、stats')
    except ValueError as exc:
        return dict(status='FAIL',sha256=digest,reason=str(exc)[:250])
    return dict(status='PASS',sha256=digest)
