"""Short-lived, user-initiated continuations. Never trust a project to mint one."""
from contextlib import ExitStack, closing
import json
import sqlite3
import time

from reda.core import security
from reda.core.database import session as db_session
from reda.core.digest import policy_digest
from reda.core.preferences import preferences
from reda.pipeline import stages, shared
from . import providers, segments, dialogue, questions, cloud_tasks
from .thread_store import RETRYABLE, connection


class ExpiredContinuation(ValueError):
    """An approved retry must not fall back to a fresh model call."""


def available(db, identifier):
    # A long-lived grant may still be valid when its short checkpoint expired.
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='continuations'").fetchone()
                and db.execute('SELECT 1 FROM continuations WHERE id=? AND expires>?',
                               (identifier,int(time.time()))).fetchone())


def _install(db):
    db.execute("""CREATE TABLE IF NOT EXISTS inference_frames(
        project TEXT,stage TEXT,last INTEGER,epoch INTEGER,expires INTEGER,body TEXT NOT NULL,
        PRIMARY KEY(project,stage))""")
    db.execute('DELETE FROM inference_frames WHERE expires<=?',(int(time.time()),))
    db.execute("""CREATE TABLE IF NOT EXISTS continuations(
        id TEXT PRIMARY KEY, expires INTEGER NOT NULL, body TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS retry_frames(
        original TEXT PRIMARY KEY,id TEXT NOT NULL,expires INTEGER NOT NULL,body TEXT NOT NULL)""")
    db.execute("DELETE FROM retry_frames WHERE expires<=?",(int(time.time()),))
    db.execute("""DELETE FROM continuations WHERE expires<=? OR NOT EXISTS
        (SELECT 1 FROM approvals a JOIN control c ON a.epoch=c.epoch
         WHERE a.id=continuations.id AND a.expires>? AND a.state IN ('pending','once','project','task'))""",
               (int(time.time()),int(time.time())))


def _inputs(project, stage):
    from .batches import signature
    files = signature(project,stage) if stage!='project' else stages.catalog.directory(project)
    return policy_digest([files,shared.operate(project,'project'),preferences(project,stage)])


def _route_digest(route,config=None):
    if config is None:
        config = providers.settings()
    profile = config.get('profiles',{}).get(route)
    fallback = (profile or {}).get('fallback')
    return policy_digest([route,profile,config.get('profiles',{}).get(fallback)])


def same_route(thread,state):
    """A profile may still exist after the project or agent switched to another one."""
    from .profiles import assignment
    config = providers.settings()
    if _route_digest(state['route'],config)!=state['model_digest']:
        return False
    if state['job']:
        return True  # The queue pins and verifies its own provider.
    refs = dict(thread.execute("SELECT scope,profile FROM agents WHERE scope IN ('project',?)",(state['stage'],)))
    _,effective,missing = assignment(config,refs,state['stage'])
    payload = state['payload']
    return ((not missing or 'once' in payload) and payload.get('provider',effective)==effective
            and payload.get('once',effective)==state['route'])


def save(project, stage, paused, snapshot, route, payload, history, segment, last, job_id, dispatch_id=None,
         *, identity=None):
    if not paused:
        return False
    active = security.ACTIVE.get()
    if not active or active[1]!=stage or security.key(active[0])!=security.key(project):
        return False
    frame = paused['frame']
    asking = bool(paused.get('questions'))
    inference = paused['id'] is None and not asking
    if asking and (job_id or not identity or not frame.get('receipts')):
        return False
    if inference and (job_id or dispatch_id or not identity or active[3] or any(a!=stage for a in active[4])
                      or frame.get('reply') or not frame.get('receipts')):
        return False
    snapshot.validate()
    extra = {}
    if inference:
        from reda.planning import plan_revision
        extra = dict(identity=identity,plan=plan_revision(project),inference=True)
    inputs = _inputs(project,stage)
    model_digest = _route_digest(route)
    if asking:
        if frame['context'].get('_question_model')!=model_digest:
            return False
        extra = dict(identity=identity,questions=paused['questions'],turn_question=paused['turn_question'],
                     previous_answers=paused.get('previous_answers',[]),
                     question_revision=dialogue.revision(project,stage,segment,inputs,model_digest))
    cloud_task = cloud_tasks.CURRENT.get()
    body = json.dumps(dict(stage=stage,ancestors=active[4],task=active[3],cloud_task=cloud_task,route=route,
                      model_digest=model_digest,inputs=inputs,
                      sources=snapshot.sources,record_heads=snapshot.record_heads,dependencies=snapshot.dependencies,
                      boards=sorted(snapshot.files) if snapshot.all_boards else None,
                      board_selections=snapshot.selections,
                      payload={k:payload[k] for k in ('question','provider','once','drawing') if k in payload},
                      segment=segment,last=last,history=history,frame=frame,job=job_id,dispatch=dispatch_id,**extra),
                      ensure_ascii=False,allow_nan=False)
    if len(body.encode())>2*1024**2:
        # A large optional detail cache must not prevent continuing a small task.
        reduced = json.loads(body)
        reduced['frame'].pop('queries',None)
        body = json.dumps(reduced,ensure_ascii=False,allow_nan=False)
        if len(body.encode())>2*1024**2:
            return False
    with security.database() as db:
        _install(db)
        if asking:
            return dialogue.store(db,project,stage,active[2],body)
        if inference:
            epoch, stopped = db.execute('SELECT epoch,stopped FROM control').fetchone()
            if stopped or epoch!=active[2]:
                return False
            db.execute('INSERT OR REPLACE INTO inference_frames VALUES(?,?,?,?,?,?)',
                       (security.key(project),stage,last,epoch,int(time.time())+1800,body))
            return True
        row = db.execute("""SELECT a.* FROM approvals a JOIN control c ON c.epoch=a.epoch
                      WHERE a.id=? AND project=? AND agent=? AND stopped=0 AND state='pending'
                      AND (task=? OR (action='cloud' AND task=? AND task!=''))""",
                      (paused['id'],security.key(project),stage,active[3],cloud_task)).fetchone()
        if (not row or row['resource'].startswith(('H5 ','VW ')) or
                row['action'] in ('share','publish','archive','restore')):
            return False
        # The continuation is short-lived even if the approval is for 30 days.
        db.execute('INSERT OR REPLACE INTO continuations VALUES(?,?,?)',(row['id'],row['expires'],body))
    return True


def _pending(db, project, stage):
    _install(db)
    return db.execute("""SELECT last,body FROM inference_frames JOIN control USING(epoch)
                         WHERE project=? AND stage=? AND stopped=0""",(security.key(project),stage)).fetchone()


def resumable(project, stage, last):
    with security.database() as db:
        row = _pending(db,project,stage)
        return bool(row and row['last']==last)


def interrupted(project,stage,request):
    """Only an explicit foreground retry can select the latest trusted local frame."""
    with security.database() as db:
        row = _pending(db,project,stage)
    if not row or request.get('retry_turn',row['last'])!=row['last']:
        raise ExpiredContinuation('没有匹配的中断断点，可能已过期或已使用。请先核对执行回执。')
    state = json.loads(row['body'])
    if ('drawing' in request or request.get('once',state['route'])!=state['route']
            or _route_digest(state['route'])!=state['model_digest']):
        raise ExpiredContinuation('模型或引用已变化，请先核对执行回执。')
    state['_raw'] = row['body']
    return state


def claim_interrupted(project,stage,state,identity):
    from reda.planning import plan_revision
    if (identity!=state['identity'] or _inputs(project,stage)!=state['inputs']
            or plan_revision(project)!=state['plan'] or _route_digest(state['route'])!=state['model_digest']):
        raise ExpiredContinuation('会话、模型或工程输入已变化，无法沿用中断断点。')
    security.checkpoint()
    with security.database() as db:
        row = _pending(db,project,stage)
        if not row or row['body']!=state.pop('_raw'):
            raise ExpiredContinuation('中断断点已变化或已使用。')
        db.execute('DELETE FROM inference_frames WHERE project=? AND stage=?',(security.key(project),stage))
        security.log(db,security.key(project),stage,'resume_inference',str(state['last']),'claimed')


def _get(db, project, stage, identifier):
    _install(db)
    row = db.execute("""SELECT body FROM continuations JOIN approvals USING(id)
                        WHERE id=? AND project=? AND agent=? AND state IN ('once','task','project')""",
                     (identifier,security.key(project),stage)).fetchone()
    if not row:
        raise ValueError('没有可继续的已批准任务，可能已过期、拒绝、撤销或续跑过')
    return row[0]


def pending_approval(db,project,stage,identifier,digest,*,choice='once'):
    row = db.execute("""SELECT c.body,a.action,a.task FROM continuations c JOIN approvals a USING(id)
            JOIN control ON control.epoch=a.epoch WHERE a.id=? AND a.project=? AND a.agent=?
            AND a.state='pending' AND a.digest=? AND c.expires>? AND a.expires>? AND stopped=0""",
            (identifier,security.key(project),stage,digest,int(time.time()),int(time.time()))).fetchone()
    if not row or json.loads(row[0])['job']:
        raise ValueError('待审操作已变化或过期，请重新核对')
    if choice=='task' and not cloud_tasks.matches(row,json.loads(row[0])):
        raise ValueError('只有当前任务的云端模型请求可按任务批准')
    return row[0]


def resume(project,stage,identifier,*,retry,handle,answers=None,decision=None,choice='once',team=None):
    if (choice not in ('once','task') or (choice=='task' and not decision)
            or (team is not None and (stage!='project' or choice!='task' or answers is not None))):
        raise ValueError('审批范围无效')
    from reda.ops.workspace import EngineeringSnapshot
    if security.ACTIVE.get() is not None and (answers is not None or decision):
        raise security.AccessDenied('仅限桌面用户处理询问')
    if not isinstance(identifier,str) or not identifier:
        raise ValueError('需要待办编号')
    def load(db):
        if answers is not None:
            return dialogue.get(db,project,stage,identifier)
        if decision:
            return pending_approval(db,project,stage,identifier,decision,choice=choice)
        return _get(db,project,stage,identifier)
    with security.database() as db:
        raw = load(db)
    state = json.loads(raw)
    if answers is not None:
        proposals = state['frame']['context'].get('_assistance')=='autonomous'
        rows = questions.answers(questions.visible(state),answers,allow_proposal=proposals)
        state.update(answers=rows,answer_id=identifier,_raw=raw)
    with ExitStack() as stack:
        for parent in state['ancestors']:
            stack.enter_context(security.session(project,parent,state['task']))
        stack.enter_context(security.session(project,stage,state['task']))
        if security.control()[1] or state['stage']!=stage:
            raise security.AccessDenied('已停止或工序不匹配')
        with closing(connection(project)) as db:
            last = db.execute('SELECT MAX(id) FROM turns WHERE stage=?',(stage,)).fetchone()[0]
            if (segments.current(db,stage)['number']!=state['segment'] or
                    (answers is None and last!=state['last'])):
                raise ValueError('对话已有新消息或换段，请先核对已执行步骤')
            if not same_route(db,state):
                raise ValueError('工序输入或模型已变化，不能沿用旧断点续跑')
        if _inputs(project,stage)!=state['inputs']:
            raise ValueError('工序输入或模型已变化，不能沿用旧断点续跑')
        if not state['job'] and stage in ('project','P4','P5') and 'current_draft' in state['frame']['context']:
            from reda.schematic import draft
            if state['frame']['context']['current_draft']!=draft.head(project):
                raise ValueError('草图已变化，不能沿用旧审批续跑')
        snapshot = EngineeringSnapshot(project)
        snapshot.dependencies.update({s:(v,p) for s,(v,p) in state.get('dependencies',{}).items()})
        for key,version in state.get('record_heads',{}).items():
            snapshot.pin_record(key,version)
        for file,digest in state['sources'].items():
            snapshot.pin_input(file,digest)
        for target,version in state.get('board_selections',{}).items():
            snapshot.pin_selection(target,version)
        if state['boards'] is not None:
            if sorted(snapshot.board_files())!=state['boards']:
                raise ValueError('板文件清单已变化，请重新核对')
            snapshot.all_boards = True
        snapshot.validate()
        if state['job']:
            security.authorize(project,'project','dispatch','retry_job',['',state['job']])
        security.checkpoint()
        # Claim before any side effects; never automatically unlock after an
        # ambiguous failure. The original gate still consumes the actual grant.
        def claim():
            with ExitStack() as claim_stack:
                if not state['job']:
                    # The agent lease has now been acquired. Another turn could
                    # have committed after the first checks and before the lease.
                    thread = claim_stack.enter_context(db_session(
                        project/'.pipeline/conversations.sqlite3',readonly=True,timeout=1))
                    thread.row_factory = sqlite3.Row
                    last = thread.execute('SELECT MAX(id) FROM turns WHERE stage=?',(stage,)).fetchone()[0]
                    if (last!=state['last'] or segments.current(thread,stage)['number']!=state['segment']
                            or not same_route(thread,state)):
                        raise ValueError('对话或模型已变化，请重新核对')
                db = claim_stack.enter_context(security.database())
                if raw!=load(db):
                    raise ValueError('任务已变化')
                if decision:
                    if team is not None:
                        from .team_consent import issue
                        issue(db,project,thread,identifier,state,team)
                    db.execute("UPDATE approvals SET state=? WHERE id=? AND state='pending'",(choice,identifier))
                    security.log(db,security.key(project),stage,'security_decide',identifier,choice)
                if state['job']:
                    db.execute("""INSERT OR REPLACE INTO retry_frames SELECT ?,id,expires,body
                                  FROM continuations WHERE id=?""",(state['job'],identifier))
                db.execute('DELETE FROM continuations WHERE id=?',(identifier,))
                security.log(db,security.key(project),stage,'continue_run',identifier,'claimed')
        if state['job']:
            # The queue owns the project write transaction. A busy queue or
            # stale dependency must not consume the one available checkpoint.
            return retry(project,'retry_job',state['job'],resume=(identifier,claim))
        if answers is None:
            # A busy agent must not consume a one-time approval.
            state['_claim'] = claim
        with security.guard(project,stage,'analysis','ask',[stage,identifier]):
            return handle(project,stage,'ask',state['payload'],snapshot_task=snapshot,
                          continuation=state)


def cancel_background(project,stage,root_id,identifier):
    """Discard only the exact local pause. Never revoke a wider project grant."""
    with security.database() as db:
        _install(db)
        rows = db.execute("""SELECT c.id,c.body FROM continuations c JOIN approvals a USING(id)
                           WHERE a.project=? AND a.agent=? AND a.task=?""",
                          (security.key(project),stage,root_id)).fetchall()
        for row in rows:
            if json.loads(row['body']).get('job')!=identifier:
                continue
            db.execute('DELETE FROM continuations WHERE id=?',(row['id'],))
            db.execute("UPDATE approvals SET state='cancelled' WHERE id=? AND state IN ('pending','once')",(row['id'],))
            security.log(db,security.key(project),stage,'cancel_job',row['id'],'cancelled')


def background(project,identifier,stage,root_id):
    """A retry receives at most one trusted frame for its exact parent."""
    if root_id==identifier:
        return None
    with closing(connection(project)) as db:
        job = db.execute("""SELECT j.retry_of,d.task,j.provider,parent.state AS previous,p.approval
                            FROM jobs j JOIN dispatches d USING(id) LEFT JOIN jobs parent ON parent.id=j.retry_of
                            LEFT JOIN job_pauses p ON p.id=parent.id
                            WHERE j.id=? AND j.state='running' AND d.target=?""",(identifier,stage)).fetchone()
    if not job:
        raise ValueError('重试任务已取消或不匹配')
    if job['previous']!='resumed':
        if job['previous'] not in RETRYABLE:
            raise ExpiredContinuation('原任务不可重试')
        return None
    with security.database() as db:
        _install(db)
        row = db.execute("""SELECT r.body,a.state,a.epoch,a.expires FROM retry_frames r
                           JOIN approvals a ON a.id=r.id WHERE r.original=? AND a.project=?
                           AND a.agent=? AND a.task=? AND r.id=?""",
                         (job['retry_of'],security.key(project),stage,root_id,job['approval'])).fetchone()
        if not row:
            raise ExpiredContinuation('续跑断点已失效，不能从头重复执行')
        if row['state'] not in ('once','task','project') or row['expires']<=time.time():
            raise ExpiredContinuation('续跑授权已失效')
        state = json.loads(row['body'])
        db.execute("DELETE FROM retry_frames WHERE original=?",(job['retry_of'],))
    security.ensure(row['epoch'])
    if (state['job']!=job['retry_of'] or state['task']!=root_id or state['stage']!=stage
            or state['payload']['question']!=job['task'] or job['provider']!=state['route']
            or _inputs(project,stage)!=state['inputs'] or _route_digest(state['route'])!=state['model_digest']):
        raise ValueError('任务、输入或模型已变化，需重新调度')
    return state
