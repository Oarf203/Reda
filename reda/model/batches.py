"""Project-local, replayable read-only dispatches. Queue rows and claims commit together."""
import re
from contextlib import closing
from uuid import uuid4

from reda.core import security
from reda.core.arguments import InvalidArguments
from reda.core.digest import policy_digest, sha
from reda.model.thread_store import connection
from reda.pipeline import stages


def signature(project, key, files=None):
    from reda.model.stage_tools import catalog
    from reda.core.paths import linked
    inputs = {}
    remaining = 32 * 1024 ** 2
    for name in catalog(key,project)['inputs']:
        path = files.get(name) if files is not None else security.safe_path(project, name)
        if path is None or not path.exists():
            inputs[name] = None
            continue
        if ((files is None and path != project.resolve()/name) or linked(path)
                or not path.is_file() or path.stat().st_nlink != 1):
            raise ValueError('工序输入不可隔离')
        with path.open('rb') as stream:
            data = stream.read(remaining+1)
        remaining -= len(data)
        if remaining < 0:
            raise ValueError('工序输入超过 32 MiB')
        inputs[name] = sha(data)
    return policy_digest([stages.catalog.directory(project),stages.card_for(project,key),inputs])


def install(db):
    db.execute('''CREATE TABLE IF NOT EXISTS job_batches(
        batch TEXT PRIMARY KEY, digest TEXT NOT NULL)''')
    db.execute('''CREATE TABLE IF NOT EXISTS batch_members(
        batch TEXT NOT NULL, target TEXT NOT NULL, id TEXT UNIQUE NOT NULL,
        inputs TEXT NOT NULL, PRIMARY KEY(batch,target))''')


def batch_name(batch):
    if batch is None:
        return uuid4().hex
    if not isinstance(batch,str) or not re.fullmatch('[A-Za-z0-9_-]{1,64}',batch):
        raise InvalidArguments('批次名限 1–64 位字母、数字、下划线和短横线')
    return batch


def reserve(db, batch, digest):
    db.execute('INSERT OR IGNORE INTO job_batches VALUES(?,?)',(batch,digest))
    if db.execute('SELECT digest FROM job_batches WHERE batch=?',(batch,)).fetchone()[0]!=digest:
        raise ValueError('同批次目录、任务或输入已变化，请使用新批次')


def check_inputs(db, job_id, project, target, files):
    install(db)
    row = db.execute('SELECT inputs FROM batch_members WHERE id=?',(job_id,)).fetchone()
    if row and row[0] != signature(project,target,files):
        raise ValueError('派工目录或输入已变化，需重新评估后使用新批次')


def submit(project, tasks, directory, enqueue, batch=None):
    from reda.core.preferences import preferences
    if 'delegate_background' in preferences(project,'project')['disabled']:
        raise security.AccessDenied('后台派工已停用')
    if (not isinstance(tasks,dict) or not 2<=len(tasks)<=4 or stages.catalog.directory(project)!=directory
            or any(k not in directory or not isinstance(t,str) or not 0<len(t.strip())<=8000
                   for k,t in tasks.items())):
        raise InvalidArguments('需要 2 到 4 个不同工序编号和任务')
    from .review_status import validate_assignment
    for task in tasks.values():
        validate_assignment(task,directory)
    batch = batch_name(batch)
    items = []
    for number, task in tasks.items():
        key = directory[number][0]
        security.authorize(project,key,'dispatch','delegate_background',dict(stage=number,task=task))
        items.append(dict(number=number,target=key,status='not_attempted'))
    versions = {row['target']:signature(project,row['target']) for row in items}
    digest = policy_digest([directory,tasks,versions])
    with closing(connection(project)) as db, db:
        install(db)
        db.execute('BEGIN IMMEDIATE')
        reserve(db,batch,digest)
    jobs = []
    for item in items:
        key = item['target']
        try:
            if stages.catalog.directory(project)!=directory or signature(project,key)!=versions[key]:
                raise ValueError('工序目录或输入已变化')
            job = enqueue(project,key,tasks[item['number']],claim=(batch,versions[key]))
        except (ValueError,OSError) as exc:
            item.update(status='failed',reason=str(exc)[:200])
            return dict(state='partial' if jobs else 'blocked',jobs=jobs,batch=batch,items=items,
                        reason=item['reason'])
        jobs.append(job)
        item.update(status='existing' if job.get('reused') else 'queued',id=job['id'],state=job['state'])
    return dict(state='queued' if any(r['status']=='queued' for r in items) else 'existing',
                batch=batch,items=items,jobs=jobs)
