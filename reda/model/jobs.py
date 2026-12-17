"""Background analysis: one durable dispatch, one worker, one terminal receipt."""
import json
import os
import threading
import subprocess
import sys
import time
from contextlib import closing,contextmanager
from .job_inputs import INPUTS, input_path
from tempfile import TemporaryDirectory
from pathlib import Path
from uuid import uuid4

from reda.model import segments
from .thread_store import connection, install, finish
from reda import planning
from reda.core import security
from reda.core.locks import exclusive, Busy
from reda.pipeline import stages


@contextmanager
def workspace(project,stage):
    """Each worker gets a private input snapshot. The shared board index remains read-only."""
    from reda.model.stage_tools import catalog
    from reda.core.paths import linked
    with TemporaryDirectory(prefix='reda-job-') as tmp:
        files = {}
        total = 0
        for i,key in enumerate(catalog(stage,project)['inputs']):
            src = security.safe_path(project,key)
            if not src.exists():
                continue
            if (src!=project.resolve()/key or linked(src) or not src.is_file()
                    or src.stat().st_nlink!=1 or src.stat().st_size>32*1024**2-total):
                raise ValueError('工序输入不可隔离或超过 32 MiB')
            with src.open('rb') as f:
                raw = f.read(32*1024**2-total+1)
            total += len(raw)
            if total>32*1024**2:
                raise ValueError('工序输入超过上限')
            files[key] = Path(tmp)/str(i)
            files[key].write_bytes(raw)
        token = INPUTS.set((project.resolve(),stage,files))
        try:
            yield
        finally:
            INPUTS.reset(token)


def parallel(project,tasks,directory):
    from reda.core.preferences import preferences
    from reda.core.arguments import InvalidArguments
    if 'delegate_background' in preferences(project,'project')['disabled']:
        raise security.AccessDenied('后台派工已停用')
    if (not isinstance(tasks,dict) or not 2<=len(tasks)<=4 or stages.catalog.directory(project)!=directory
            or any(k not in directory or not isinstance(t,str) or not 0<len(t.strip())<=8000
                   for k,t in tasks.items())):
        raise InvalidArguments('需要 2 到 4 个不同工序编号和任务')
    for key,task in tasks.items():
        target = directory[key][0]
        security.authorize(project,target,'dispatch','delegate_background',dict(stage=key,task=task))
    queued = []
    for key,task in tasks.items():
        try:
            queued.append(enqueue(project,directory[key][0],task))
        except (ValueError,OSError) as exc:
            return dict(state='partial' if queued else 'blocked',jobs=queued,reason=str(exc)[:200])
    return dict(state='queued',jobs=queued)


def result_page(project,id,offset=0):
    from reda.core.pagination import page
    from reda.core.digest import sha
    with closing(connection(project)) as db:
        row = db.execute('SELECT target,state,result FROM jobs JOIN dispatches USING(id) WHERE id=?',(id,)).fetchone()
    if not row:
        raise ValueError('任务不存在')
    raw = row['result'] or ''
    return dict(target=row['target'],state=row['state'],**page(raw,sha(raw.encode()),offset))


def worker_lock(project, task_id):
    if len(task_id)!=32 or any(ch not in '0123456789abcdef' for ch in task_id):
        raise ValueError('无效任务编号')
    return exclusive(project/'.pipeline/locks'/f'{task_id}.lock')


def reconcile(db, project):
    # A worker locks before claiming its row. Queued launches get a grace period.
    rows = db.execute('''SELECT id,state,updated FROM jobs JOIN dispatches USING(id)
                         WHERE delivered IS NULL AND state IN ('queued','running')''').fetchall()
    for row in rows:
        if row['state']=='queued' and time.time()-row['updated'] < 60:
            continue
        try:
            with worker_lock(project,row['id']):
                finish(db,row['id'],'interrupted',{'answer':'未检测到任务进程，请核对后重试'})
        except Busy:
            continue


def recover(project):
    if not (project/'.pipeline/conversations.sqlite3').is_file():
        return
    with closing(connection(project)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        reconcile(db,project)


def stop_all(project):
    with closing(connection(project)) as db,db:
        db.execute('BEGIN IMMEDIATE')
        pending=db.execute('SELECT id FROM jobs JOIN dispatches USING(id) WHERE delivered IS NULL').fetchall()
        for row in pending:
            finish(db,row['id'],'cancelled',{'answer':'用户已全局停止'})


def enqueue_plan(project, folder, task_id):
    active = security.ACTIVE.get()
    if active and (security.key(active[0])!=security.key(project) or active[1]!='project'):
        raise security.AccessDenied('只能由本项目主代理派工')
    with security.guard(project,'project','dispatch','plan_task',[folder,task_id]):
        item,digest = planning.ready_task(project,folder,task_id)
        task = json.dumps(item,ensure_ascii=False)
        return enqueue(project,item['owner']['stage_key'],task,binding=(folder,task_id,digest))


def _check_binding(project,target,binding):
    folder,task_id,digest = binding
    item,current = planning.ready_task(project,folder,task_id)
    if current!=digest or item['owner']['stage_key']!=target:
        raise ValueError('派工计划已变化，需重新规划')


def enqueue(project, target, task, retry_of=None, *, binding=None):
    from reda.model.conversations import handle
    if not isinstance(task,str) or not 0 < len(task.strip()) <= 8000:
        raise ValueError('任务描述无效')
    from reda.core import security
    security.checkpoint()
    epoch=security.control()[0]
    security.ensure(epoch)
    if stages.read_stage(project,target)['status']=='skipped':
        raise ValueError('已跳过的工序不能接单')
    provider = handle(project,target,'thread',{})['agent']['effective']
    if not provider:
        raise ValueError('请先选择工序模型')
    task_id = uuid4().hex
    with closing(connection(project)) as db, db:
        install(db)
        db.execute('BEGIN IMMEDIATE')
        reconcile(db,project)
        if retry_of:
            binding = db.execute('SELECT folder,plan_task,plan_sha256 FROM job_plans WHERE id=?',(retry_of,)).fetchone()
        if binding:
            _check_binding(project,target,binding)
            db.execute('INSERT INTO job_plans VALUES(?,?,?,?)',(task_id,*binding))
        busy=db.execute('''SELECT target FROM dispatches JOIN jobs USING(id)
                           WHERE delivered IS NULL''').fetchall()
        if any(r['target']==target for r in busy) or len(busy)>=4:
            raise ValueError('该工序已有任务或项目达到四个并发任务上限')
        origin=segments.current(db,'project')['number']
        db.execute("INSERT INTO dispatches VALUES(?,'project',?,?,?,NULL,NULL)",
                   (task_id,origin,target,task))
        db.execute("INSERT INTO jobs VALUES(?,'queued',?,?,?)",(task_id,time.time(),retry_of,provider))
        db.execute('CREATE TABLE IF NOT EXISTS job_epochs(id TEXT PRIMARY KEY, epoch INTEGER)')
        db.execute('INSERT INTO job_epochs VALUES(?,?)',(task_id,epoch))
        security.ensure(epoch)
        db.commit()
        try:
            child = subprocess.Popen([sys.executable,'-B','-m','reda.model.jobs',str(project),task_id],
                             cwd=stages.CARDS.parent, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),
                             env={k:v for k,v in os.environ.items() if k!='REDA_STREAM_SCOPE'})
            threading.Thread(target=child.wait, daemon=True).start()
        except OSError as exc:
            db.execute('BEGIN IMMEDIATE')
            finish(db, task_id, 'failed', {'answer':str(exc)})
            db.commit()
            raise
    return {'id':task_id,'state':'queued','target':target}


def run(project, task_id):
    try:
        with worker_lock(project,task_id):
            _run(project,task_id)
    except Busy:
        return


def _run(project, task_id):
    from reda.model.conversations import handle
    with closing(connection(project)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        if not db.execute("UPDATE jobs SET state='running',updated=? WHERE id=? AND state='queued'",
                          (time.time(),task_id)).rowcount:
            return
        row=db.execute('SELECT target,task,provider FROM jobs JOIN dispatches USING(id) WHERE id=?',(task_id,)).fetchone()
        db.commit()
        try:
            from reda.core import security
            epoch=db.execute('SELECT epoch FROM job_epochs WHERE id=?',(task_id,)).fetchone()
            if not epoch:raise ValueError('旧任务需要重新派发')
            root_id=task_id
            seen=set()
            while root_id not in seen:
                seen.add(root_id)
                parent=db.execute('SELECT retry_of FROM jobs WHERE id=?',(root_id,)).fetchone()
                if not parent or not parent[0]:break
                root_id=parent[0]
            with security.session(project,'project',root_id):
                security.ensure(epoch[0])
                install(db)
                binding = db.execute('SELECT folder,plan_task,plan_sha256 FROM job_plans WHERE id=?',(task_id,)).fetchone()
                if binding:
                    _check_binding(project,row['target'],binding)
                with workspace(project,row['target']):
                    handle(project,row['target'],'ask',{'question':row['task'],'provider':row['provider']},job_id=task_id)
        except Exception as exc:
            db.execute('BEGIN IMMEDIATE')
            finish(db,task_id,'failed',{'answer':str(exc)[:500]})


def manage(project, action, task_id=''):
    with closing(connection(project)) as db, db:
        install(db)
        db.execute('BEGIN IMMEDIATE')
        reconcile(db,project)
        if action=='jobs':
            return [dict(r) for r in db.execute('''SELECT id,state,origin,target,task,result,delivered,retry_of,provider,
                    plan_task,plan_sha256 FROM dispatches JOIN jobs USING(id) LEFT JOIN job_plans USING(id)
                    ORDER BY jobs.rowid DESC LIMIT 50''')]
        row=db.execute('SELECT * FROM jobs JOIN dispatches USING(id) WHERE id=?',(task_id,)).fetchone()
        if not row: raise ValueError('未知任务')
        if action=='cancel_job':
            return {'cancelled':finish(db,task_id,'cancelled',{'answer':'已取消'})}
        if action!='retry_job' or row['state'] not in ('failed','cancelled','interrupted'):
            raise ValueError('该任务不能重试')
    return enqueue(project,row['target'],row['task'],task_id)


if __name__=='__main__':
    run(Path(sys.argv[1]),sys.argv[2])
