"""Short-lived, user-initiated continuations. Never trust a project to mint one."""
from contextlib import ExitStack, closing
import json
import time

from reda.core import security
from reda.core.digest import policy_digest
from reda.core.preferences import preferences
from reda.pipeline import stages, shared
from . import providers, segments
from .thread_store import connection


def _install(db):
    db.execute("""CREATE TABLE IF NOT EXISTS continuations(
        id TEXT PRIMARY KEY, expires INTEGER NOT NULL, body TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS retry_frames(
        original TEXT PRIMARY KEY,id TEXT NOT NULL,expires INTEGER NOT NULL,body TEXT NOT NULL)""")
    db.execute("DELETE FROM retry_frames WHERE expires<=?",(int(time.time()),))
    db.execute("""DELETE FROM continuations WHERE expires<=? OR NOT EXISTS
        (SELECT 1 FROM approvals a JOIN control c ON a.epoch=c.epoch
         WHERE a.id=continuations.id AND a.expires>? AND a.state IN ('pending','once','project','task'))""",
               (int(time.time()),int(time.time())))


def annotate(project, approvals):
    if not approvals:
        return
    with security.database() as db:
        _install(db)
        ids = {r[0] for r in db.execute("""SELECT id FROM continuations JOIN approvals USING(id)
                    WHERE project=?""",(security.key(project),))}
    for item in approvals:
        if item['id'] in ids:
            item['resumable'] = True


def _inputs(project, stage):
    from .batches import signature
    files = signature(project,stage) if stage!='project' else stages.catalog.directory(project)
    return policy_digest([files,shared.operate(project,'project'),preferences(project,stage)])


def _route_digest(route):
    config = providers.settings()
    profile = config.get('profiles',{}).get(route)
    fallback = (profile or {}).get('fallback')
    return policy_digest([route,profile,config.get('profiles',{}).get(fallback)])


def save(project, stage, paused, snapshot, route, payload, history, segment, last, job_id, dispatch_id=None):
    if not paused:
        return False
    active = security.ACTIVE.get()
    if not active or active[1]!=stage or security.key(active[0])!=security.key(project):
        return False
    frame = paused['frame']
    snapshot.validate()
    body = json.dumps(dict(stage=stage,ancestors=active[4],task=active[3],route=route,
                      model_digest=_route_digest(route),inputs=_inputs(project,stage),
                      sources=snapshot.sources,boards=sorted(snapshot.files) if snapshot.all_boards else None,
                      payload={k:payload[k] for k in ('question','provider','once','drawing') if k in payload},
                      segment=segment,last=last,history=history,frame=frame,job=job_id,dispatch=dispatch_id),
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
        row = db.execute("""SELECT a.* FROM approvals a JOIN control c ON c.epoch=a.epoch
                      WHERE a.id=? AND project=? AND agent=? AND task=? AND stopped=0 AND state='pending'""",
                      (paused['id'],security.key(project),stage,active[3])).fetchone()
        if (not row or row['resource'].startswith(('H5 ','VW ')) or
                row['action'] in ('share','publish','archive','restore')):
            return False
        # The continuation is short-lived even if the approval is for 30 days.
        db.execute('INSERT OR REPLACE INTO continuations VALUES(?,?,?)',(row['id'],row['expires'],body))
    return True


def _get(db, project, stage, identifier):
    _install(db)
    row = db.execute("""SELECT body FROM continuations JOIN approvals USING(id)
                        WHERE id=? AND project=? AND agent=? AND state IN ('once','task','project')""",
                     (identifier,security.key(project),stage)).fetchone()
    if not row:
        raise ValueError('没有可继续的已批准任务，可能已过期、拒绝、撤销或续跑过')
    return row[0]


def resume(project,stage,identifier,*,retry,handle):
    from reda.ops.workspace import EngineeringSnapshot
    if not isinstance(identifier,str) or not identifier:
        raise ValueError('需要审批编号')
    with security.database() as db:
        raw = _get(db,project,stage,identifier)
    state = json.loads(raw)
    with ExitStack() as stack:
        for parent in state['ancestors']:
            stack.enter_context(security.session(project,parent,state['task']))
        stack.enter_context(security.session(project,stage,state['task']))
        if security.control()[1] or state['stage']!=stage:
            raise security.AccessDenied('已停止或工序不匹配')
        with closing(connection(project)) as db:
            last = db.execute('SELECT MAX(id) FROM turns WHERE stage=?',(stage,)).fetchone()[0]
            if (segments.current(db,stage)['number']!=state['segment'] or last!=state['last']):
                raise ValueError('对话已有新消息或换段，请先核对已执行步骤')
        if _inputs(project,stage)!=state['inputs'] or _route_digest(state['route'])!=state['model_digest']:
            raise ValueError('工序输入或模型已变化，不能沿用旧审批续跑')
        snapshot = EngineeringSnapshot(project)
        for file,digest in state['sources'].items():
            snapshot.pin_input(file,digest)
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
        with security.database() as db:
            if raw!=_get(db,project,stage,identifier):
                raise ValueError('任务已变化')
            if state['job']:
                db.execute("""INSERT OR REPLACE INTO retry_frames SELECT ?,id,expires,body
                              FROM continuations WHERE id=?""",(state['job'],identifier))
            db.execute('DELETE FROM continuations WHERE id=?',(identifier,))
            security.log(db,security.key(project),stage,'continue_run',identifier,'claimed')
        if state['job']:
            return retry(project,'retry_job',state['job'])
        with security.guard(project,stage,'analysis','ask',[stage,identifier]):
            return handle(project,stage,'ask',state['payload'],snapshot_task=snapshot,
                          continuation=state)


def background(project,identifier,stage,root_id):
    """A retry receives at most one trusted frame for its exact parent."""
    if root_id==identifier:
        return None
    with closing(connection(project)) as db:
        job = db.execute("""SELECT retry_of,task,provider FROM jobs JOIN dispatches USING(id)
                            WHERE id=? AND state='running' AND target=?""",(identifier,stage)).fetchone()
    if not job:
        raise ValueError('重试任务已取消或不匹配')
    with security.database() as db:
        _install(db)
        row = db.execute("""SELECT r.body,a.state,a.epoch,a.expires FROM retry_frames r
                           JOIN approvals a ON a.id=r.id WHERE r.original=? AND a.project=?
                           AND a.agent=? AND a.task=?""",
                         (job['retry_of'],security.key(project),stage,root_id)).fetchone()
        if not row:
            return None
        if row['state'] not in ('once','task','project') or row['expires']<=time.time():
            raise ValueError('续跑授权已失效')
        state = json.loads(row['body'])
        db.execute("DELETE FROM retry_frames WHERE original=?",(job['retry_of'],))
    security.ensure(row['epoch'])
    if (state['job']!=job['retry_of'] or state['task']!=root_id or state['stage']!=stage
            or state['payload']['question']!=job['task'] or job['provider']!=state['route']
            or _inputs(project,stage)!=state['inputs'] or _route_digest(state['route'])!=state['model_digest']):
        raise ValueError('任务、输入或模型已变化，需重新调度')
    return state
