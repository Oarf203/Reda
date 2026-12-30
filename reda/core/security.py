"""Local application policy. Approval records live outside imported project data."""
from reda.core.contracts.operations import action_for
from reda.core.digest import policy_digest
import json
import os
import sqlite3
from reda.core.database import session as db_session
import time
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from uuid import uuid4

MODES = ('read','plan','standard','auto','custom')
LEVELS = {'read':0,'analysis':1,'dispatch':1,'note':2,'check':2,'project':2,
          'snapshot':2,'copy':3,'restore':3,'archive':4,'share':4,'cloud':4,
          'local':1,'publish':5,'unknown':5}
ACTIVE = ContextVar('security',default=None)
PROJECT_TTL = 30 * 86400
ONCE_ONLY = frozenset(('copy','restore','archive','share','publish'))


READ = {'files','view','stage_list','decision_page','deliverables','evidence','archive','thread','shared_status','jobs','library','version_files','version_preview','version_status','version_diff','lookup_record','read_input','memory_search','stage_templates','stage_audit','sim_status','sim_read','sim_models'}
WRITE = {'agent':'note','memory':'note','compress':'note','handoff':'note','library_save':'note','stage_dir':'project','add_stage':'project','edit_stage':'project','purge_stage':'archive','sim_plan':'analysis','sim_run':'project','sim_import_model':'project','sim_remove_model':'archive','create':'project','archive_item':'archive','restore_item':'restore','decide_change':'archive','version_mode':'snapshot','version_save':'snapshot','version_restore':'restore','run':'check','retry_job':'dispatch','delegate':'dispatch','delegate_background':'dispatch','publish_record':'project','cite_record':'project','request_change':'note','review_output':'check','resume_change':'check','find_lessons':'share','save_lesson':'share','ask':'analysis'}


def classify(name):
    if name=='resolve_cycle':return 'archive'
    if name in ('send_message','followup_task'):return 'dispatch'
    if name=='ask_user_question':return 'analysis'
    if name in ('review_preview','check_handoff'):return 'read'
    if name=='review_submit':return 'check'
    if name=='archify_preview':return 'analysis'
    if name=='archify_export':return 'project'
    if name in ('engineering_session','draw_draft'):return 'project'
    if name in ('engineering_apply_candidate','find_devices'):return 'copy'
    if name in ('engineering_search','verify_part_evidence'):return 'analysis'
    action = action_for(name)
    if action is not None:
        return action
    if name in ('engineering_native','schematic_apply','generate_schematic','draw_native','find_device'):return 'copy'
    if name in ('prepare_design','record_intent'):return 'project'
    if name in ('audit_native','canvas_progress'):return 'analysis'
    if name=='module_register':return 'project'
    if name=='module_list':return 'read'
    if name=='synthesis_publish':return 'copy'
    if name in ('engineering_check','schematic_plan','parts_review','synthesis_plan','module_preview'):return 'analysis'
    if name in ('canvas_connect','reuse_save','pcb_apply','pcb_export','pcb_drc','pcb_build'):return 'copy'
    if name in ('pcb_plan','pcb_compare','pcb_quality','pcb_ibom','pcb_dfm'):return 'analysis'
    if name in ('canvas_view','canvas_sync','canvas_locate','canvas_disconnect','canvas_3d',
                'canvas_sessions','design_model','reuse_plan','workbench_status'):return 'analysis'
    if name in ('workflow','workflow_plan','workflow_find'):return 'analysis'
    if name=='reference_inspect':return 'read'
    if name in ('reference_search','reference_analyze','reference_compare'):return 'analysis'
    if name=='reference_fetch':return 'copy'
    if name=='reference_select':return 'project'
    if name=='resume_checks':return 'check'
    if name in ('doctor','timeline','turn_page','turn_trace','turn_delivery'):return 'read'
    if name in ('board_query','project_index','evaluate','model_probe'):return 'analysis'
    if name in ('import_board','move_candidate','ack_edit'):return 'copy'
    if name in READ or name=='find_lessons':return 'read'
    if name.startswith('verify_'):return 'analysis'
    if name.startswith('check_'):return 'check'
    return WRITE.get(name,'unknown')


def safe_path(project, relative):
    root=Path(project).resolve()
    path=(root/relative).resolve()
    if not path.is_relative_to(root):raise ValueError('路径超出项目')
    for item in path.relative_to(root).parts:
        part=item.casefold()
        if part in ('.git','.pipeline','.reda','providers.json') or part.startswith(('.env','api-key')) or part.endswith(('.key','.pem','.sqlite3')):
            raise ValueError('受保护的项目资源')
    return path


def checkpoint():
    active=ACTIVE.get()
    if active:ensure(active[2])



def key(project):
    return os.path.normcase(str(Path(project).resolve()))


@contextmanager
def database():
    root=Path(os.environ.get('REDA_CONFIG_HOME') or Path.home()/'.reda')
    root.mkdir(parents=True,exist_ok=True)
    with db_session(root/'security.sqlite3',timeout=5) as db:
        db.row_factory=sqlite3.Row
        db.executescript('''CREATE TABLE IF NOT EXISTS control(id INTEGER PRIMARY KEY,epoch INTEGER,stopped INTEGER);
        INSERT OR IGNORE INTO control VALUES(1,0,0);
        CREATE TABLE IF NOT EXISTS policy(project TEXT,agent TEXT,mode TEXT,rules TEXT,PRIMARY KEY(project,agent));
        CREATE TABLE IF NOT EXISTS policy_changes(epoch INTEGER PRIMARY KEY,project TEXT,agent TEXT);
        CREATE TABLE IF NOT EXISTS approvals(id TEXT PRIMARY KEY,project TEXT,agent TEXT,action TEXT,resource TEXT,
            digest TEXT,task TEXT,state TEXT,expires INTEGER,epoch INTEGER);
        CREATE TABLE IF NOT EXISTS approval_agents(approval TEXT,agent TEXT,PRIMARY KEY(approval,agent));
        CREATE TABLE IF NOT EXISTS approval_links(approval TEXT PRIMARY KEY,grant_id TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS approval_delegates(
            approval TEXT NOT NULL,agent TEXT NOT NULL,label TEXT NOT NULL,profile TEXT NOT NULL,
            PRIMARY KEY(approval,agent));
        CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,at INTEGER,project TEXT,agent TEXT,action TEXT,resource TEXT,outcome TEXT);''')
        db.execute('BEGIN IMMEDIATE')
        yield db


def log(db,project,agent,action,resource,outcome):
    db.execute('INSERT INTO audit(at,project,agent,action,resource,outcome) VALUES(?,?,?,?,?,?)',
               (int(time.time()),project,agent,action,resource[:240],outcome))


def retire_project(project):
    """A new project reusing this path must not inherit grants. Keep audit history."""
    path = key(project)
    with database() as db:
        for table in ('question_frames','question_answers'):
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
                db.execute('DELETE FROM '+table+' WHERE project=?',(path,))
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='inference_frames'").fetchone():
            db.execute('DELETE FROM inference_frames WHERE project=?',(path,))
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='plan_observations'").fetchone():
            db.execute('DELETE FROM plan_observations WHERE project=?',(path,))
        db.execute("""UPDATE approvals SET state='invalidated' WHERE project=?
                      AND state IN ('pending','once','task','project')""", (path,))
        db.execute('DELETE FROM policy WHERE project=?', (path,))


def control():
    with database() as db:
        return tuple(db.execute('SELECT epoch,stopped FROM control').fetchone())


def _current(db, epoch, current, project=None, agent=None):
    """Only intervening policy saves outside the caller's scope are harmless.

    An epoch without a policy_changes entry is a hard boundary (stop,
    resume, revocation or an older client). Unscoped checks stay strict.
    """
    if epoch == current:
        return True
    active = ACTIVE.get()
    if not isinstance(epoch,int) or not 0 <= epoch < current:
        return False
    if not active and (project is None or agent is None):
        return False
    paths,agents = {project},{agent}
    if active:
        paths.add(key(active[0]))
        agents.update((*active[4],active[1]))
    changes = db.execute('SELECT project,agent FROM policy_changes WHERE epoch>? AND epoch<=?',
                         (epoch,current)).fetchall()
    return len(changes)==current-epoch and not any(
        path=='*' or (path in paths and (who=='*' or who in agents)) for path,who in changes)


def ensure(epoch):
    with database() as db:
        current,stopped=db.execute('SELECT epoch,stopped FROM control').fetchone()
        if stopped or not _current(db,epoch,current):
            raise ValueError('已停止或权限已变更，请重新发起任务')


@contextmanager
def session(project,agent,task=''):
    parent=ACTIVE.get()
    epoch=parent[2] if parent else control()[0]
    token=ACTIVE.set((project,agent,epoch,task or (parent[3] if parent else ''),(*parent[4],parent[1]) if parent else ()))
    try:
        ensure(epoch)
        yield epoch
    finally:
        ACTIVE.reset(token)


def _policies(db,project,agent):
    return {(path,who):(mode,json.loads(rules)) for path,who,mode,rules in db.execute(
        "SELECT * FROM policy WHERE (project='*' AND agent='*') OR (project=? AND agent IN ('*',?))",
        (project,agent))}


def _effect(policies,action,active,resource=''):
    if action not in LEVELS or action in ('unknown','publish'): return 'deny'
    effects=['ask' if action in ('cloud','share') else 'allow']
    modes=policies.values()
    if action=='project' and active and not any(mode=='auto' for mode,_ in modes):
        effects.append('ask')
    # hardware.apply is private to H5 in the agent API. It already consumes
    # the revision approval and checks project permission. VW is desktop-only.
    reviewed_copy = action=='copy' and resource=='hardware.apply'
    if policies and active and action in ONCE_ONLY and not reviewed_copy:
        effects.append('ask')
    for mode,rules in modes:
        if mode=='read' and LEVELS[action]>=2 and action!='cloud':return 'deny'
        if mode=='plan' and action in ('copy','restore','archive','check','snapshot','share'):return 'deny'
        if mode=='custom':effects.append(rules.get(action,'ask'))
        if mode in ('standard','plan') and action=='project' and active:effects.append('ask')
    return 'deny' if 'deny' in effects else 'ask' if 'ask' in effects else 'allow'


def verdict(db,project,agent,action,resource=''):
    return _effect(_policies(db,project,agent),action,ACTIVE.get() is not None,resource)


def _once_only(action,resource):
    return action in ONCE_ONLY or (action=='project' and resource.startswith('hardware.'))


def denied_actions(project,agent,actions,*,include_approval=False):
    # Preview policy only: listing tools must not issue or consume approvals.
    if not actions:
        return set()
    active = ACTIVE.get()
    agents = {agent}
    if active:
        agents.update((*active[4],active[1]))
    path = key(project)
    with database() as db:
        epoch,stopped = db.execute('SELECT epoch,stopped FROM control').fetchone()
        if stopped or (active and not _current(db,active[2],epoch,path,agent)):
            return set(actions)
        blocked = ('deny','ask') if include_approval else ('deny',)
        return {action for action in actions if any(verdict(db,path,a,action) in blocked for a in agents)}


class ApprovalRequired(ValueError):
    def __init__(self, message, *, approval_id=None):
        super().__init__(message)
        self.approval_id = approval_id


class AccessDenied(ValueError):
    pass


def approve_copy_once(project, actor, resource: str, digest: str, epoch: int) -> str:
    """A general policy grant cannot replace review of a specific revision."""
    path = key(project)
    with database() as db:
        now = int(time.time())
        current, stopped = db.execute('SELECT epoch,stopped FROM control').fetchone()
        if stopped or not _current(db,epoch,current,path,actor):
            raise AccessDenied('权限已变化或停止')
        active = ACTIVE.get()
        agents = {actor}
        if active:
            agents.update((*active[4],active[1]))
        if any(verdict(db,path,who,a)=='deny' for who in agents for a in ('copy','project')):
            raise AccessDenied('策略禁止写入副本')
        epoch = current
        row = db.execute('''SELECT id,state FROM approvals WHERE project=? AND agent=? AND action='copy'
            AND resource=? AND digest=? AND epoch=? AND expires>? AND state IN ('pending','once','rejected')
            ORDER BY rowid DESC LIMIT 1''',(path,actor,resource,digest,epoch,now)).fetchone()
        if not row:
            approval_id = uuid4().hex
            db.execute('INSERT INTO approvals VALUES(?,?,?,?,?,?,?,?,?,?)',
                       (approval_id,path,actor,'copy',resource,digest,'','pending',now+1800,epoch))
        elif row['state']=='once':
            db.execute("UPDATE approvals SET state='used' WHERE id=?",(row['id'],))
            log(db,path,actor,'copy',resource,'allow')
            return row['id']
        elif row['state']=='rejected':
            raise AccessDenied('本次技能执行已被拒绝')
        else:
            approval_id = row['id']
        log(db,path,actor,'copy',resource,'ask')
    raise ApprovalRequired('请核对预览和许可，在安全中心仅批准一次：'+digest, approval_id=approval_id)


def used_copy(project, actor, approval: str, digest: str) -> bool:
    """Historical evidence only. Expired grants cannot authorize a new write."""
    with database() as db:
        return bool(db.execute("""SELECT 1 FROM approvals WHERE id=? AND project=? AND agent=?
            AND action='copy' AND digest=? AND state='used'""",(approval,key(project),actor,digest)).fetchone())


def _delegated(db,project,agent,resource,task,delegation,epoch,now):
    """Only the model transport supplies a direct foreground parent's grant."""
    active = ACTIVE.get()
    if (not delegation or not active or active[1]!=agent or active[3] or agent=='project'
            or key(active[0])!=project or 'project' not in active[4] or not task.startswith('chat:')):
        return False
    parent,profile = delegation
    if not parent.startswith('chat:') or parent==task:
        return False
    return db.execute("""SELECT 1 FROM approvals a JOIN approval_delegates d ON d.approval=a.id
        WHERE a.project=? AND a.agent='project' AND a.action='cloud' AND a.resource=?
          AND a.epoch=? AND a.expires>? AND a.state='task' AND a.task=?
          AND d.agent=? AND d.profile=?""",(project,resource,epoch,now,parent,agent,profile)).fetchone()


def authorize(project,agent,action,resource='',payload=None,task='',epoch=None,*,delegation=None):
    return _authorize(project,agent,[(action,resource,payload)],task,epoch,delegation)


def _authorize(project,agent,checks,task='',epoch=None,delegation=None):
    """Consume single-use decisions only when all checks pass in the same transaction."""
    project=key(project)
    active=ACTIVE.get()
    if active:
        epoch=active[2];task=task or active[3]
    consume=[]
    with database() as db:
        now=int(time.time())
        current, stopped=db.execute('SELECT epoch,stopped FROM control').fetchone()
        for action,resource,payload in checks:
            digest=policy_digest(payload)
            effect=verdict(db,project,agent,action,resource)
            if (stopped or (epoch is not None and not _current(db,epoch,current,project,agent))) and action!='read':effect='deny'
            if active:
                for ancestor in (*active[4],active[1]):
                    if ancestor==agent:continue
                    inherited=verdict(db,project,ancestor,action,resource)
                    if inherited=='deny': effect='deny'
                    if inherited=='ask' and effect=='allow': effect='ask'
            if effect=='ask':
                row=db.execute('''SELECT id,state FROM approvals WHERE project=? AND action=? AND resource=?
                    AND epoch=? AND expires>? AND ((agent=? AND agent!='*') OR
                        (agent='*' AND state='project' AND EXISTS (
                            SELECT 1 FROM approval_agents WHERE approval=approvals.id AND agent=?)))
                    AND ((? AND (state='project' OR (state='task' AND task=? AND task!='')))
                    OR (state IN ('once','pending','rejected') AND digest=? AND task=?))
                    ORDER BY state='rejected' DESC,state='once' DESC,state='project' DESC,state='task' DESC,rowid DESC LIMIT 1''',
                    (project,action,resource,current,now,agent,agent,not _once_only(action,resource),task,digest,task)).fetchone()
                if not row and action=='cloud' and _delegated(db,project,agent,resource,task,delegation,current,now):
                    effect='allow'
                elif not row:
                    approval_id = uuid4().hex
                    db.execute('INSERT INTO approvals VALUES(?,?,?,?,?,?,?,?,?,?)',
                               (approval_id,project,agent,action,resource,digest,task,'pending',now+1800,current))
                elif row['state']=='pending':approval_id=row['id']
                elif row['state']=='rejected':effect='deny'
                else:
                    if row['state']=='once':consume.append(row['id'])
                    effect='allow'
            if effect!='allow':
                log(db,project,agent,action,resource,effect)
                break
        else:
            for identifier in consume:
                db.execute("UPDATE approvals SET state='used' WHERE id=?",(identifier,))
            for action,resource,_ in checks:log(db,project,agent,action,resource,'allow')
            return current
    if effect=='ask':
        raise ApprovalRequired(f'待审批：{action} · {resource}', approval_id=approval_id)
    raise AccessDenied(f'策略拒绝或已停止：{action} · {resource}')


@contextmanager
def pcb_candidate_guard(project,agent,resource,args,params):
    """A model's PCB candidate requires both the copy and project decisions."""
    scope='hardware.pcb_apply'
    checks=[('copy',resource,args),('project',scope,params)]
    epoch=_authorize(project,agent,checks)
    outcome='error'
    try:
        ensure(epoch)
        yield epoch
        outcome='completed'
    finally:
        with database() as db:log(db,key(project),agent,'copy',resource,outcome)


@contextmanager
def guard(project,agent,action,resource='',payload=None,*,task='',delegation=None):
    epoch=authorize(project,agent,action,resource,payload,task=task,delegation=delegation)
    outcome='error'
    try:
        if action!='read':ensure(epoch)
        yield epoch
        outcome='completed'
    finally:
        with database() as db:log(db,key(project),agent,action,resource,outcome)


def _policy(mode,rules):
    if (mode not in MODES or not isinstance(rules,dict)
            or any(k not in LEVELS or v not in ('allow','ask','deny') for k,v in rules.items())):
        raise ValueError('策略无效')
    # Unspecified custom actions ask. The UI may send explicit defaults in any order.
    return mode,{k:v for k,v in rules.items() if mode=='custom' and v!='ask'
                 and k not in ('unknown','publish') and not (k in ('share','cloud') and v=='allow')}


def _affected(db,scope,policy,epoch,now):
    """Compare the effective rules for each live actor, including inherited rules."""
    path,agent=scope
    rows=db.execute("""SELECT a.id,a.project,a.action,a.resource,a.agent,a.state,a.task,g.agent AS member
        FROM approvals a LEFT JOIN approval_agents g ON a.id=g.approval
        WHERE a.epoch=? AND a.expires>? AND a.state IN ('pending','once','task','project')
        AND (?='*' OR a.project=?) AND (?='*' OR COALESCE(g.agent,a.agent)=? OR
            (a.state='task' AND EXISTS (SELECT 1 FROM approval_delegates d
                                        WHERE d.approval=a.id AND d.agent=?)))""",
        (epoch,now,path,path,agent,agent,agent))
    by_actor={}
    for row in rows:
        if row['state']=='task' and row['action']=='cloud' and row['task'].startswith('chat:'):
            # Preview and apply the same invalidations, even when both rules ask.
            yield row['id'],row['member']
            continue
        actor=row['project'],row['member'] or row['agent']
        if actor not in by_actor:
            old=_policies(db,*actor)
            by_actor[actor]=old,{**old,scope:policy}
        old,updated=by_actor[actor]
        actions=[row['action']]
        # Revision approvals also require permission to write the project.
        if row['action']=='copy' and row['resource'].startswith(('H5 ','VW ')):
            actions.append('project')
        if any(_effect(old,a,active,row['resource'])!=_effect(updated,a,active,row['resource'])
               for a in actions for active in (False,True)):
            yield row['id'],row['member']


def _save_policy(db,path,agent,args,epoch,now,preview):
    scope=args.get('scope','agent')
    if scope=='global':path,agent='*','*'
    elif scope=='project':agent='*'
    elif scope!='agent' or not agent or agent=='*':raise ValueError('策略范围无效')
    policy=_policy(args.get('mode'),args.get('rules',{}))
    previous=_policies(db,path,agent).get((path,agent))
    # The editor shows standard for an unset scope. Saving that initial value
    # must not install a new restriction unless it overrides an existing auto.
    implicit = not previous and policy[0]=='standard' and not db.execute(
        """SELECT 1 FROM policy WHERE mode='auto' AND (project='*' OR ?='*' OR project=?)
           AND (agent='*' OR ?='*' OR agent=?) LIMIT 1""",(path,path,agent,agent)).fetchone()
    if implicit or (previous and _policy(*previous)==policy):
        return dict(ok=True,changed=False,affected=0)
    affected=list(_affected(db,(path,agent),policy,epoch,now))
    result=dict(ok=True,changed=True,affected=len(affected))
    if preview:
        return result
    mode,rules=policy
    db.execute('INSERT OR REPLACE INTO policy VALUES(?,?,?,?)',(path,agent,mode,json.dumps(rules,sort_keys=True)))
    db.execute('INSERT INTO policy_changes VALUES(?,?,?)',(epoch+1,path,agent))
    # A project-wide creation grant can lose one stage without losing the others.
    db.executemany('DELETE FROM approval_agents WHERE approval=? AND agent=?',
                   ((ident,member) for ident,member in affected if member))
    db.executemany("""UPDATE approvals SET state='invalidated' WHERE id=? AND NOT EXISTS
                   (SELECT 1 FROM approval_agents WHERE approval=approvals.id)""",
                   ((ident,) for ident in {ident for ident,_ in affected}))
    _advance(db,epoch,now,path)
    log(db,path,agent,'security_policy',scope,mode)
    return result


def _advance(db,epoch,now,path):
    """Carry live decisions and other projects' unexpired dialogue across this change."""
    # Delegated questions can inherit any actor's policy in the same project.
    # A revoke is still a hard boundary in _current for in-flight operations.
    # Never extend an expiry, revive a stale row or carry across a global stop.
    if path!='*':
        for table in ('question_frames','question_answers'):
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
                db.execute('UPDATE '+table+' SET epoch=epoch+1 WHERE epoch=? AND project<>? AND expires>?',
                           (epoch,path,now))
    db.execute('UPDATE control SET epoch=epoch+1')
    db.execute("""UPDATE approvals SET epoch=epoch+1 WHERE epoch=? AND expires>?
               AND state IN ('pending','once','task','project','rejected')""",(epoch,now))


def manage(project,agent,command,args):
    path=key(project)
    with database() as db:
        now=int(time.time())
        epoch,stopped=db.execute('SELECT epoch,stopped FROM control').fetchone()
        if command=='security_view':
            def rows(sql,params):return [dict(r) for r in db.execute(sql,params)]
            approvals=rows("""SELECT a.*,l.grant_id AS covered_by FROM approvals a
                LEFT JOIN approval_links l ON l.approval=a.id
                WHERE a.project=? AND a.expires>? AND a.epoch=? AND a.state IN ('pending','once','task','project')
                ORDER BY a.rowid DESC""",(path,now,epoch))
            for item in approvals:
                item['once_only']=_once_only(item['action'],item['resource'])
                if item['agent']=='*':
                    item['agents']=[r[0] for r in db.execute('SELECT agent FROM approval_agents WHERE approval=?',(item['id'],))]
                elif item['state']=='task' and item['agent']=='project' and item['action']=='cloud':
                    delegates=rows('SELECT agent,label FROM approval_delegates WHERE approval=? ORDER BY rowid',(item['id'],))
                    if delegates:
                        item['delegates']=delegates
            return dict(stopped=bool(stopped),levels=LEVELS,
                policies=rows('SELECT * FROM policy WHERE project IN (?,?)',('*',path)),
                approvals=approvals,
                audit=rows('SELECT * FROM audit WHERE project IN (?,?) ORDER BY id DESC LIMIT 100',(path,'*')))
        if command in ('security_policy','security_policy_preview'):
            return _save_policy(db,path,agent,args,epoch,now,command=='security_policy_preview')
        elif command=='security_decide':
            row=db.execute('SELECT * FROM approvals WHERE id=? AND project=? AND epoch=? AND expires>?',(args['id'],path,epoch,now)).fetchone()
            choice=args['choice']
            if not row or choice not in ('once','task','project','rejected','revoked'):raise ValueError('审批已过期或无效')
            if choice!='revoked' and (row['state']!='pending' or stopped):raise ValueError('审批已处理或已停止')
            if choice=='task' and not row['task']:raise ValueError('没有关联任务')
            if choice in ('task','project') and _once_only(row['action'],row['resource']):raise ValueError('此操作仅限单次授权')
            if choice=='revoked' and row['state'] not in ('once','task','project'):
                raise ValueError('仅可撤销生效中的授权')
            expires=now+(PROJECT_TTL if choice=='project' else 1800)
            if choice in ('once','task') and row['action']=='cloud' and row['task'].startswith('chat:'):
                # Waiting to approve a foreground request cannot restart the clock.
                expires=min(expires,row['expires'])
            db.execute('UPDATE approvals SET state=?,expires=? WHERE id=?',(choice,expires,row['id']))
            if choice=='revoked':
                # An approved continuation must never outlive its project grant.
                db.execute("""UPDATE approvals SET state='revoked' WHERE state='once' AND id IN (
                              SELECT approval FROM approval_links WHERE grant_id=?)""",(row['id'],))
                _advance(db,epoch,now,path)
            outcome=choice
        elif command in ('security_stop','security_resume'):
            db.execute('UPDATE control SET epoch=epoch+1,stopped=?',(command=='security_stop',))
            path='*';outcome=command
        else:raise ValueError('未知安全操作')
        log(db,path,agent,command,args.get('id',args.get('scope','')),outcome)
    return {'ok':True}
