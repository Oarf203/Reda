"""Background analysis: one durable dispatch, one worker, one terminal receipt."""
import json
import os
import threading
import subprocess
import sys
import time
from contextlib import closing,contextmanager
from functools import partial
from .job_inputs import INPUTS, input_path
from tempfile import TemporaryDirectory
from pathlib import Path
from uuid import uuid4

from reda.model import continuations, scheduler, segments
from .thread_store import WAITING, RETRYABLE, connection, finish, transition
from reda import planning
from reda.core import security
from reda.core.locks import exclusive, Busy
from reda.pipeline import stages

ANALYSIS = dict(scope='analysis',authorized=False,verification='UNVERIFIED')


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
            yield files
        finally:
            INPUTS.reset(token)


def parallel(project,tasks,directory,batch=None):
    from .batches import submit
    return dict(submit(project,tasks,directory,enqueue,batch),**ANALYSIS)


def schedule_stages(project, tasks, directory, batch=None):
    """Project tool. Owns the dispatch guard, including for calls outside the agent."""
    return scheduler.submit(project, tasks, directory, batch, provider=_provider,
                            reconcile=reconcile, queue=_queue, launch=_launch)


def _root(db, identifier):
    seen = set()
    while identifier not in seen:
        seen.add(identifier)
        row = db.execute('SELECT retry_of FROM jobs WHERE id=?',(identifier,)).fetchone()
        if not row or not row[0]:
            return identifier
        identifier = row[0]
    raise ValueError('任务重试链无效')


def _latest(db, identifier):
    """Follow approval continuations, not unrelated reruns of completed work."""
    seen = set()
    while identifier not in seen:
        seen.add(identifier)
        row = db.execute('''SELECT j.id,j.state,d.target,d.result FROM jobs j
                            JOIN dispatches d USING(id) WHERE j.id=?''',(identifier,)).fetchone()
        if not row or row['state']!='resumed':
            return row
        child = db.execute('SELECT id FROM jobs WHERE retry_of=? ORDER BY rowid DESC LIMIT 1',
                           (identifier,)).fetchone()
        if not child:
            break
        identifier = child[0]
    raise ValueError('任务续跑链无效')


def result_page(project,id,offset=0):
    from reda.core.pagination import page
    from reda.core.digest import sha
    with closing(connection(project)) as db,db:
        db.execute('BEGIN IMMEDIATE')
        _sync_pauses(db,project,members=(id,))
        row = _latest(db,id)
    if not row:
        raise ValueError('任务不存在')
    raw = row['result'] or ''
    return dict(id=row['id'],target=row['target'],state=row['state'],**ANALYSIS,
                **page(raw,sha(raw.encode()),offset))


def worker_lock(project, task_id):
    if len(task_id)!=32 or any(ch not in '0123456789abcdef' for ch in task_id):
        raise ValueError('无效任务编号')
    return exclusive(project/'.pipeline/locks'/f'{task_id}.lock')


def _end_pause(db, identifier, state, message):
    receipt = dict(answer=message,status='unverified',reason=state)
    if not finish(db,identifier,state,receipt):
        # Older clients already delivered the pause to a (possibly archived)
        # segment. Preserve that receipt, update only the attempt state.
        transition(db, identifier, state)


def _attempt_filter(members):
    if members is None:
        return '', ()
    # A batch can still reference the first attempt after multiple continuations.
    params = ','.join('?' for _ in members)
    return f''' AND j.id IN (WITH RECURSIVE attempts(id) AS (
            SELECT id FROM jobs WHERE id IN ({params})
            UNION SELECT jobs.id FROM jobs JOIN attempts ON jobs.retry_of=attempts.id
        ) SELECT id FROM attempts)''', tuple(members)


def _sync_pauses(db, project, *, members=None):
    """Reconcile against local decisions only. Never issue or consume a grant here."""
    if members is not None and not members:
        return
    scope, args = _attempt_filter(members)
    rows = db.execute("""SELECT j.id,j.state,d.target,p.approval,
        CASE WHEN j.state='failed' THEN d.result END AS result
        FROM jobs j JOIN dispatches d USING(id) LEFT JOIN job_pauses p USING(id)
        WHERE (j.state IN ('approval_required','ready_to_resume')
        OR (j.state='failed' AND instr(d.result,'approval_required')>0))""" + scope, args).fetchall()
    if not rows:
        return
    path = security.key(project)
    with security.database() as local:
        epoch,stopped = local.execute('SELECT epoch,stopped FROM control').fetchone()
        for row in rows:
            identifier = row['id']
            if row['state']=='failed':
                try:
                    result = json.loads(row['result'])
                except (TypeError,ValueError):
                    continue
                if not isinstance(result,dict) or result.get('reason')!='approval_required':
                    continue
                # Older workers reported an approval pause as a terminal failure.
                child = db.execute('SELECT 1 FROM jobs WHERE retry_of=?',(identifier,)).fetchone()
                db.execute("UPDATE jobs SET state=?,updated=? WHERE id=? AND state='failed'",
                           ('resumed' if child else 'approval_required', time.time(), identifier))
                if child:
                    continue
            root = _root(db,identifier)
            decision = local.execute("""SELECT id,state,epoch,expires FROM approvals
                WHERE project=? AND agent=? AND task=? AND (? IS NULL OR id=?)
                ORDER BY rowid DESC LIMIT 1""",
                (path,row['target'],root,row['approval'],row['approval'])).fetchone()
            if stopped:
                _end_pause(db,identifier,'cancelled','用户已全局停止')
            elif decision and decision['state']=='rejected':
                _end_pause(db,identifier,'rejected','审批已拒绝，未继续分析')
            elif (not decision or decision['epoch']!=epoch or decision['expires']<=time.time()
                  or decision['state'] not in ('pending','once','project','task')):
                _end_pause(db,identifier,'expired','审批已过期或失效，请核对后重新派工')
            elif decision['state']!='pending' and not continuations.available(local,decision['id']):
                _end_pause(db,identifier,'expired','审批已通过，但续跑断点不可用，请核对后重新派工')
            else:
                if not row['approval']:
                    db.execute('INSERT OR REPLACE INTO job_pauses VALUES(?,?)',(identifier,decision['id']))
                state = 'approval_required' if decision['state']=='pending' else 'ready_to_resume'
                if row['state']!=state:
                    transition(db, identifier, state)


def reconcile(db, project, *, members=None):
    if members is not None and not members:
        return
    _sync_pauses(db,project,members=members)
    scope, args = _attempt_filter(members)
    # A worker locks before claiming its row. Queued launches get a grace period.
    rows = db.execute('''SELECT j.id FROM jobs j JOIN dispatches USING(id)
                         WHERE delivered IS NULL AND (state='running' OR (state='queued' AND updated<=?))'''
                      + scope, (time.time()-60,*args)).fetchall()
    for row in rows:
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
        _sync_pauses(db,project)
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


def _provider(project, target):
    from reda.model.conversations import handle
    if stages.read_stage(project,target)['status']=='skipped':
        raise ValueError('已跳过的工序不能接单')
    provider = handle(project,target,'thread',{})['agent']['effective']
    if not provider:
        raise ValueError('请先选择工序模型')
    return provider


def _require_retry(row, resume):
    if resume:
        if row['state']!='ready_to_resume' or row['approval']!=resume[0]:
            raise ValueError('续跑任务已取消、失效或审批不匹配')
    elif row['state'] not in RETRYABLE:
        raise ValueError('该任务不能直接重试，请核对审批与续跑')


def _queue(db, task_id, target, task, provider, epoch, retry_of=None, *, project, resume=None):
    """The caller holds BEGIN IMMEDIATE across the claim and capacity check."""
    if resume and not retry_of:
        raise ValueError('续跑缺少原任务')
    if retry_of:
        if db.execute('SELECT 1 FROM jobs WHERE retry_of=?',(retry_of,)).fetchone():
            raise ValueError('该任务已有后续尝试，请核对最新任务')
        prior = db.execute('''SELECT state,target,task,approval FROM jobs JOIN dispatches USING(id)
                              LEFT JOIN job_pauses USING(id) WHERE id=?''',(retry_of,)).fetchone()
        if not prior or (prior['target'],prior['task'])!=(target,task):
            raise ValueError('重试任务不匹配')
        _require_retry(prior, resume)
    busy = db.execute("""SELECT id,target,state FROM dispatches JOIN jobs USING(id)
                         WHERE state IN ('queued','running','approval_required','ready_to_resume')""").fetchall()
    if any(r['target']==target and r['id']!=retry_of for r in busy) or sum(
            r['state'] in ('queued','running') for r in busy)>=4:
        raise Busy('该工序已有任务或项目达到四个并发任务上限')
    from reda.core.locks import agent_lock
    # A concurrent foreground turn cannot start until it rechecks this transaction.
    with agent_lock(project,target):
        pass
    origin = segments.current(db,'project')['number']
    db.execute("INSERT INTO dispatches VALUES(?,'project',?,?,?,NULL,NULL)",
               (task_id,origin,target,task))
    from . import team_budget
    team_budget.bind(db,task_id,retry_of)
    db.execute("INSERT INTO jobs VALUES(?,'queued',?,?,?)",(task_id,time.time(),retry_of,provider))
    db.execute('CREATE TABLE IF NOT EXISTS job_epochs(id TEXT PRIMARY KEY, epoch INTEGER)')
    db.execute('INSERT INTO job_epochs VALUES(?,?)',(task_id,epoch))
    security.ensure(epoch)
    if resume:
        # Segment numbers start at 1. Zero retires an undelivered pause
        # without placing a spurious terminal receipt in the parent thread.
        db.execute('UPDATE dispatches SET delivered=0 WHERE id=? AND delivered IS NULL',(retry_of,))
        if not transition(db, retry_of, 'resumed'):
            raise ValueError('续跑状态已变化')
        resume[1]()  # Claim only after dependency, capacity and epoch checks.
    return dict(id=task_id,state='queued',target=target,**ANALYSIS)


def _launch(db, project, task_id):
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


def enqueue(project, target, task, retry_of=None, *, binding=None, claim=None, resume=None):
    if not isinstance(task,str) or not 0 < len(task.strip()) <= 8000:
        raise ValueError('任务描述无效')
    security.checkpoint()
    epoch=security.control()[0]
    security.ensure(epoch)
    provider = _provider(project,target)
    task_id = uuid4().hex
    with closing(connection(project)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        reconcile(db,project)
        if claim:
            prior = db.execute('''SELECT id,state FROM batch_members JOIN jobs USING(id)
                                  WHERE batch=? AND target=?''',(claim[0],target)).fetchone()
            if prior:
                prior = _latest(db,prior['id'])
                return dict(id=prior['id'],target=target,state=prior['state'],reused=True,**ANALYSIS)
            db.execute('INSERT INTO batch_members VALUES(?,?,?,?)',(claim[0],target,task_id,claim[1]))
        if retry_of:
            binding = db.execute('SELECT folder,plan_task,plan_sha256 FROM job_plans WHERE id=?',(retry_of,)).fetchone()
        if binding:
            _check_binding(project,target,binding)
            db.execute('INSERT INTO job_plans VALUES(?,?,?,?)',(task_id,*binding))
        if not (claim or binding or retry_of):
            prior = db.execute("""SELECT id,state FROM jobs JOIN dispatches USING(id)
                WHERE target=? AND task=? AND provider=? AND state IN
                ('queued','running','approval_required','ready_to_resume')""",(target,task,provider)).fetchone()
            if prior:
                return dict(id=prior['id'],state=prior['state'],target=target,reused=True,**ANALYSIS)
        job = _queue(db,task_id,target,task,provider,epoch,retry_of,project=project,resume=resume)
        db.commit()
        _launch(db,project,task_id)
    return job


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
        if not transition(db, task_id, 'running'):
            return
        row=db.execute('SELECT target,task,provider FROM jobs JOIN dispatches USING(id) WHERE id=?',(task_id,)).fetchone()
        db.commit()
        try:
            epoch=db.execute('SELECT epoch FROM job_epochs WHERE id=?',(task_id,)).fetchone()
            if not epoch:raise ValueError('旧任务需要重新派发')
            root_id=_root(db,task_id)
            with security.session(project,'project',root_id):
                security.ensure(epoch[0])
                binding = db.execute('SELECT folder,plan_task,plan_sha256 FROM job_plans WHERE id=?',(task_id,)).fetchone()
                if binding:
                    _check_binding(project,row['target'],binding)
                from .batches import check_inputs
                scheduled = scheduler.scheduled(db,task_id)
                with workspace(project,row['target']) as files:
                    snapshot = None
                    if scheduled:
                        snapshot = scheduler.snapshot(db,project,task_id,row,files)
                    else:
                        check_inputs(db,root_id,project,row['target'],files)
                    opt = continuations.background(project,task_id,row['target'],root_id)
                    handle(project,row['target'],'ask',{'question':row['task'],'provider':row['provider']},
                           job_id=task_id,snapshot_task=snapshot,continuation=opt)
        except Exception as exc:
            db.execute('BEGIN IMMEDIATE')
            failure = {'answer':str(exc)[:500]}
            if isinstance(exc,security.ApprovalRequired):
                failure.update(status='unverified',reason='approval_required')
                finish(db,task_id,'approval_required',failure,approval_id=exc.approval_id)
            elif isinstance(exc,continuations.ExpiredContinuation):
                finish(db,task_id,'expired',dict(failure,status='unverified',reason='expired'))
            else:
                finish(db,task_id,'failed',failure)
            return
        if scheduled:
            try:
                scheduler.advance(db,project,task_id,_queue,_launch)
            except (ValueError,OSError):
                # An input or policy change pauses the graph. Never rewrite the
                # worker's terminal receipt or refresh its inputs automatically.
                return


def manage(project, action, task_id='', *, resume=None):
    with closing(connection(project)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        reconcile(db,project,members=(task_id,) if action=='cancel_job' else None)
        if action=='jobs':
            return [dict(r,**ANALYSIS) for r in db.execute('''SELECT id,state,updated,origin,target,task,result,delivered,retry_of,provider,
                    plan_task,plan_sha256 FROM dispatches JOIN jobs USING(id) LEFT JOIN job_plans USING(id)
                    WHERE state!='resumed' ORDER BY jobs.rowid DESC LIMIT 50''')]
        row=db.execute('''SELECT * FROM jobs JOIN dispatches USING(id)
                          LEFT JOIN job_pauses USING(id) WHERE id=?''',(task_id,)).fetchone()
        if not row: raise ValueError('未知任务')
        if action=='cancel_job':
            if row['state'] in WAITING:
                continuations.cancel_background(project,row['target'],_root(db,task_id),task_id)
                _end_pause(db,task_id,'cancelled','用户已取消等待审批的分析')
                return {'cancelled':True}
            return {'cancelled':finish(db,task_id,'cancelled',{'answer':'已取消'})}
        if action!='retry_job':
            raise ValueError('该任务不能重试')
        _require_retry(row, resume)
        if scheduler.scheduled(db,task_id):
            return scheduler.retry(db,project,row,partial(_queue,resume=resume),_launch)
    return enqueue(project,row['target'],row['task'],task_id,resume=resume)


if __name__=='__main__':
    run(Path(sys.argv[1]),sys.argv[2])
