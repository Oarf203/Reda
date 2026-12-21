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


READ = {'files','view','evidence','archive','thread','shared_status','jobs','library','version_files','version_preview','version_status','version_diff','lookup_record','read_input','memory_search','stage_templates','stage_audit','sim_status','sim_read','sim_models'}
WRITE = {'agent':'note','memory':'note','compress':'note','handoff':'note','library_save':'note','stage_dir':'project','add_stage':'project','edit_stage':'project','purge_stage':'archive','sim_plan':'analysis','sim_run':'project','sim_import_model':'project','sim_remove_model':'archive','create':'project','archive_item':'archive','restore_item':'restore','decide_change':'archive','version_mode':'snapshot','version_save':'snapshot','version_restore':'restore','run':'check','retry_job':'dispatch','delegate':'dispatch','delegate_background':'dispatch','publish_record':'project','cite_record':'project','request_change':'note','review_output':'check','resume_change':'check','find_lessons':'share','save_lesson':'share','ask':'analysis'}


def classify(name):
    if name=='engineering_session':return 'project'
    if name=='engineering_apply_candidate':return 'copy'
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
    if name in ('canvas_connect','reuse_save','pcb_apply','pcb_export','pcb_drc'):return 'copy'
    if name in ('pcb_plan','pcb_compare','pcb_quality','pcb_ibom','pcb_dfm'):return 'analysis'
    if name in ('canvas_view','canvas_sync','canvas_locate','canvas_disconnect','canvas_3d',
                'canvas_sessions','design_model','reuse_plan','workbench_status'):return 'analysis'
    if name in ('workflow','workflow_plan','workflow_find'):return 'analysis'
    if name=='reference_inspect':return 'read'
    if name in ('reference_search','reference_analyze','reference_compare'):return 'analysis'
    if name=='reference_fetch':return 'copy'
    if name=='reference_select':return 'project'
    if name=='resume_checks':return 'check'
    if name in ('doctor','timeline'):return 'read'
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
        CREATE TABLE IF NOT EXISTS approvals(id TEXT PRIMARY KEY,project TEXT,agent TEXT,action TEXT,resource TEXT,
            digest TEXT,task TEXT,state TEXT,expires INTEGER,epoch INTEGER);
        CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,at INTEGER,project TEXT,agent TEXT,action TEXT,resource TEXT,outcome TEXT);''')
        db.execute('BEGIN IMMEDIATE')
        yield db


def log(db,project,agent,action,resource,outcome):
    db.execute('INSERT INTO audit(at,project,agent,action,resource,outcome) VALUES(?,?,?,?,?,?)',
               (int(time.time()),project,agent,action,resource[:240],outcome))


def control():
    with database() as db:
        return tuple(db.execute('SELECT epoch,stopped FROM control').fetchone())


def ensure(epoch):
    current,stopped=control()
    if stopped or epoch!=current:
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


def verdict(db,project,agent,action):
    if action not in LEVELS or action in ('unknown','publish'): return 'deny'
    modes=list(db.execute('SELECT mode,rules FROM policy WHERE (project=? AND agent=?) OR (project=? AND agent IN (?,?))',
                         ('*','*',project,'*',agent)))
    effects=['ask' if action in ('cloud','share') else 'allow']
    if action=='project' and ACTIVE.get() and not any(mode=='auto' for mode,_ in modes):
        effects.append('ask')
    for mode,rules in modes:
        if mode=='read' and LEVELS[action]>=2 and action!='cloud':return 'deny'
        if mode=='plan' and action in ('copy','restore','archive','check','snapshot','share'):return 'deny'
        if mode=='custom':effects.append(json.loads(rules).get(action,'ask'))
        if mode=='standard' and action in ('restore','project') and ACTIVE.get():effects.append('ask')
    return 'deny' if 'deny' in effects else 'ask' if 'ask' in effects else 'allow'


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
        if stopped or (active and active[2]!=epoch):
            return set(actions)
        blocked = ('deny','ask') if include_approval else ('deny',)
        return {action for action in actions if any(verdict(db,path,a,action) in blocked for a in agents)}


class ApprovalRequired(ValueError):
    pass


class AccessDenied(ValueError):
    pass


def approve_copy_once(project, actor, resource: str, digest: str, epoch: int) -> str:
    """A general policy grant cannot replace review of a specific revision."""
    path = key(project)
    with database() as db:
        now = int(time.time())
        current, stopped = db.execute('SELECT epoch,stopped FROM control').fetchone()
        if stopped or current != epoch:
            raise AccessDenied('权限已变化或停止')
        row = db.execute('''SELECT id,state FROM approvals WHERE project=? AND agent=? AND action='copy'
            AND resource=? AND digest=? AND epoch=? AND expires>? AND state IN ('pending','once','rejected')
            ORDER BY rowid DESC LIMIT 1''',(path,actor,resource,digest,epoch,now)).fetchone()
        if not row:
            db.execute('INSERT INTO approvals VALUES(?,?,?,?,?,?,?,?,?,?)',
                       (uuid4().hex,path,actor,'copy',resource,digest,'','pending',now+1800,epoch))
        elif row['state']=='once':
            db.execute("UPDATE approvals SET state='used' WHERE id=?",(row['id'],))
            log(db,path,actor,'copy',resource,'allow')
            return row['id']
        elif row['state']=='rejected':
            raise AccessDenied('本次技能执行已被拒绝')
        log(db,path,actor,'copy',resource,'ask')
    raise ApprovalRequired('请核对预览和许可，在安全中心仅批准一次：'+digest)


def used_copy(project, actor, approval: str, digest: str) -> bool:
    """Historical evidence only. Expired grants cannot authorize a new write."""
    with database() as db:
        return bool(db.execute("""SELECT 1 FROM approvals WHERE id=? AND project=? AND agent=?
            AND action='copy' AND digest=? AND state='used'""",(approval,key(project),actor,digest)).fetchone())


def authorize(project,agent,action,resource='',payload=None,task='',epoch=None):
    project=key(project)
    active=ACTIVE.get()
    if active:
        epoch=active[2];task=task or active[3]
    digest=policy_digest(payload)
    now=int(time.time())
    with database() as db:
        current, stopped=db.execute('SELECT epoch,stopped FROM control').fetchone()
        effect=verdict(db,project,agent,action)
        if (stopped or epoch not in (None,current)) and action!='read':effect='deny'
        if active:
            for ancestor in (*active[4],active[1]):
                if ancestor==agent:continue
                inherited=verdict(db,project,ancestor,action)
                if inherited=='deny': effect='deny'
                if inherited=='ask' and effect=='allow': effect='ask'
        if effect=='ask':
            row=db.execute('''SELECT id,state FROM approvals WHERE project=? AND agent=? AND action=? AND resource=?
                AND epoch=? AND expires>? AND (state='project' OR (state='task' AND task=? AND task!='')
                OR (state IN ('once','pending','rejected') AND digest=? AND task=?)) ORDER BY state='project' DESC,state='task' DESC,rowid DESC LIMIT 1''',
                (project,agent,action,resource,current,now,task,digest,task)).fetchone()
            if not row:
                db.execute('INSERT INTO approvals VALUES(?,?,?,?,?,?,?,?,?,?)',
                           (uuid4().hex,project,agent,action,resource,digest,task,'pending',now+1800,current))
            elif row['state']=='rejected':effect='deny'
            elif row['state']!='pending':
                if row['state']=='once':db.execute("UPDATE approvals SET state='used' WHERE id=?",(row['id'],))
                effect='allow'
        log(db,project,agent,action,resource,effect)
    if effect!='allow':
        reason='待审批，请在安全中心处理后重试' if effect=='ask' else '策略拒绝或已停止'
        failure = ApprovalRequired if effect=='ask' else AccessDenied
        raise failure(f'{reason}：{action} · {resource}')
    return current


@contextmanager
def guard(project,agent,action,resource='',payload=None):
    epoch=authorize(project,agent,action,resource,payload)
    outcome='error'
    try:
        if action!='read':ensure(epoch)
        yield epoch
        outcome='completed'
    finally:
        with database() as db:log(db,key(project),agent,action,resource,outcome)


def manage(project,agent,command,args):
    path=key(project); now=int(time.time())
    with database() as db:
        epoch,stopped=db.execute('SELECT epoch,stopped FROM control').fetchone()
        if command=='security_view':
            def rows(sql,params):return [dict(r) for r in db.execute(sql,params)]
            return dict(stopped=bool(stopped),levels=LEVELS,
                policies=rows('SELECT * FROM policy WHERE project IN (?,?)',('*',path)),
                approvals=rows("SELECT * FROM approvals WHERE project=? AND expires>? AND epoch=? AND state IN ('pending','once','task','project') ORDER BY rowid DESC",(path,now,epoch)),
                audit=rows('SELECT * FROM audit WHERE project IN (?,?) ORDER BY id DESC LIMIT 100',(path,'*')))
        if command=='security_policy':
            mode=args['mode'];rules=args.get('rules',{})
            if mode not in MODES or not isinstance(rules,dict) or any(k not in LEVELS or v not in ('allow','ask','deny') for k,v in rules.items()):
                raise ValueError('策略无效')
            if args.get('scope')=='global':path,agent='*','*'
            elif args.get('scope')=='project':agent='*'
            db.execute('INSERT OR REPLACE INTO policy VALUES(?,?,?,?)',(path,agent,mode,json.dumps(rules)))
            db.execute('UPDATE control SET epoch=epoch+1')
            if path!='*':
                db.execute('UPDATE approvals SET epoch=epoch+1 WHERE epoch=? AND project<>?',(epoch,path))
            outcome=mode
        elif command=='security_decide':
            row=db.execute('SELECT * FROM approvals WHERE id=? AND project=? AND epoch=? AND expires>?',(args['id'],path,epoch,now)).fetchone()
            choice=args['choice']
            if not row or choice not in ('once','task','project','rejected','revoked'):raise ValueError('审批已过期或无效')
            if choice!='revoked' and (row['state']!='pending' or stopped):raise ValueError('审批已处理或已停止')
            if choice=='task' and not row['task']:raise ValueError('没有关联任务')
            if choice in ('task','project') and row['action']=='copy' and row['resource'].startswith(('H5 ', 'VW ')):
                raise ValueError('技能执行或候选副本仅限单次授权')
            if choice in ('task','project') and row['action'] in ('archive','share','publish'):raise ValueError('此操作仅限单次授权')
            db.execute('UPDATE approvals SET state=?,expires=? WHERE id=?',(choice,now+(2592000 if choice=='project' else 1800),row['id']))
            if choice=='revoked':
                db.execute('UPDATE control SET epoch=epoch+1')
                db.execute('UPDATE approvals SET epoch=epoch+1 WHERE epoch=? AND id<>?',(epoch,row['id']))
            outcome=choice
        elif command in ('security_stop','security_resume'):
            db.execute('UPDATE control SET epoch=epoch+1,stopped=?',(command=='security_stop',))
            path='*';outcome=command
        else:raise ValueError('未知安全操作')
        log(db,path,agent,command,args.get('id',args.get('scope','')),outcome)
    return {'ok':True}
