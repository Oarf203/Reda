"""Desktop projections of private checkpoints. Project transcripts cannot mint buttons."""
import json
import sqlite3

from reda.core import security
from reda.core.database import session
from reda.core.digest import policy_digest
from reda.core.jsonio import parse_json
from reda.pipeline import record_changes
from . import dialogue, segments, cloud_tasks, team_consent


def _preview(row,state,project):
    """Only show arguments which the pending grant actually binds."""
    from .stage_tools import request_from
    reply = state['frame'].get('reply') or {}
    calls = reply.get('calls') or []
    call = reply.get('call') or (calls[0] if len(calls)==1 else None)
    if not call and reply.get('answer'):
        call = request_from(reply['answer'])
    if not call or call[0]!=row['resource'] or policy_digest(call[1])!=row['digest']:
        return None
    name,args = call
    if name=='pcb_build':
        return dict(path=args['board_file'],kind='pcb_build',plan_id=args['plan_id'],
                    content='在候选副本重铺、复验并导出检查资料。原板不变。')
    if name in ('publish_record','request_change'):
        from reda.pipeline.shared_drafts import targets
        primary,alternate = targets(row['agent'])
        data = dict(path=primary,alternate=alternate,record=args['key'],content=args['value'],
                    evidence=args['evidence'],kind='record')
        if name=='request_change':
            data.pop('path')
            data.pop('alternate')
            data.update(expected=args['version'],kind='proposal')
        try:
            data.update(record_changes.preview(project,row['agent'],args))
        except (ValueError,OSError,sqlite3.Error):
            data['unavailable'] = True
        return data
    if name=='draft_edit':
        return dict(path=args['path'],content=args['text'],expected=args['expected'],kind='draft')
    return None


def _policy(db,path,agent,action,resource):
    policies = security._policies(db,path,agent)
    names = {'standard':'标准','plan':'规划','auto':'自主','read':'只读','custom':'自定义'}
    global_mode = policies.get(('*','*'),(None,))[0]
    local_mode = policies.get((path,'*'),(None,))[0]
    if (action=='project' and local_mode=='auto' and global_mode
            and security._effect({('*','*'):policies['*','*']},action,True,resource)=='ask'):
        return f'项目为自主模式，全局{names[global_mode]}策略仍要求审批。'
    if action=='cloud':
        return '将向所列服务发送数据，可能产生费用。'
    return '当前策略要求先批准项目变更。' if action=='project' else '此操作需要单独授权。'


def _present(db,path,row,state,approval,project,thread):
    item = dict(id=row['id'],agent=state['stage'],turn=state['last'],expires=row['expiry'],
                route=state['route'],delegated=bool(state['dispatch']),task=state['payload']['question'][:140])
    if not approval:
        from .questions import visible, GROUP_SIZE
        if state['frame']['context'].get('_assistance')=='autonomous':
            item.update(assistance='autonomous')
        if len(state['questions'])>GROUP_SIZE:
            item.update(group=2 if state.get('group_answers') else 1,groups=2)
        return dict(item,kind='question',questions=visible(state))
    preview = _preview(row,state,project)
    item.update(kind='approval',action=row['action'],resource=row['resource'],state=row['state'],
                digest=row['digest'],preview=preview,task_allowed=cloud_tasks.matches(row,state),
                policy=_policy(db,path,row['agent'],row['action'],row['resource']))
    if team := team_consent.preview(db,project,thread,row,state):
        item['team'] = team
    return item


def _current(thread,state,approval):
    stage = state['stage']
    if segments.current(thread,stage)['number']!=state['segment']:
        return False
    if approval:
        return thread.execute('SELECT MAX(id) FROM turns WHERE stage=?',(stage,)).fetchone()[0]==state['last']
    return bool(thread.execute('SELECT 1 FROM turns WHERE stage=? AND id=?',(stage,state['last'])).fetchone())


def _readable(db,path,state):
    return all(security.verdict(db,path,actor,'read')=='allow'
               for actor in {state['stage'],*state['ancestors']})


def _same_route(thread,state):
    from .continuations import same_route
    try:
        return same_route(thread,state)
    except (ValueError,KeyError,OSError,TypeError,AttributeError):
        return False


def _approvals(db,path):
    return db.execute("""SELECT a.*,c.body,min(c.expires,a.expires) AS expiry
        FROM continuations c JOIN approvals a USING(id) JOIN control ON control.epoch=a.epoch
        WHERE project=? AND stopped=0 ORDER BY expiry""",(path,))


def annotate(project,approvals):
    """Only expose a quick action for a current, readable foreground checkpoint."""
    from .continuations import _install
    if not approvals:
        return
    by_id = {item['id']:item for item in approvals}
    path = security.key(project)
    with security.database() as db:
        _install(db)
        rows = _approvals(db,path).fetchall()
        if not rows:
            return
        try:
            with session(project/'.pipeline/conversations.sqlite3',readonly=True,timeout=1) as thread:
                thread.row_factory = sqlite3.Row
                for row in rows:
                    item = by_id.get(row['id'])
                    if not item or item['state']!=row['state']:
                        continue
                    state = json.loads(row['body'])
                    if not _readable(db,path,state):
                        continue
                    if not _current(thread,state,True) or not _same_route(thread,state):
                        item['superseded'] = True
                        continue
                    item['resumable'] = True
                    if row['state']=='pending' and not state['job']:
                        card = _present(db,path,row,state,True,project,thread)
                        if card['task_allowed'] or card['preview']:
                            item['inline'] = card
        except sqlite3.Error:
            # Even if the project is unavailable, revocation must still work.
            return


def pending(project,stage,thread):
    from .continuations import _install
    path = security.key(project)
    result = []
    with security.database() as db:
        _install(db)
        dialogue.install(db)
        questions = db.execute("""SELECT question_frames.id,body,expires AS expiry FROM question_frames JOIN control USING(epoch)
                WHERE project=? AND stopped=0 ORDER BY expires""",(path,))
        approvals = _approvals(db,path)
        for rows,approval in ((questions,False),(approvals,True)):
            for row in rows:
                state = json.loads(row['body'])
                owner = state['stage']
                if state['job'] or (owner!=stage and not (stage=='project' and state['dispatch'])):
                    continue
                if (not _readable(db,path,state) or not _current(thread,state,approval)
                        or (approval and not _same_route(thread,state))):
                    continue
                result.append(_present(db,path,row,state,approval,project,thread))
    return sorted(result,key=lambda item:item['turn'],reverse=True)


def respond(project,stage,artifact,*,retry,handle):
    from .continuations import resume, pending_approval
    security.deny_if(security.ACTIVE.get(), '仅允许桌面用户处理对话待办')
    data = parse_json(artifact)
    if not isinstance(data,dict) or not isinstance(data.get('id'),str) or not data['id']:
        raise ValueError('请选择有效待办')
    identifier = data['id']
    if set(data)=={'id','answers'} and isinstance(data['answers'],dict):
        return resume(project,stage,identifier,retry=retry,handle=handle,answers=data['answers'])
    if set(data)=={'id','choice'} and data['choice']=='dismiss':
        with security.database() as db:
            state = json.loads(dialogue.get(db,project,stage,identifier))
            cloud_tasks.finish(db,project,stage,state)
            db.execute('DELETE FROM question_frames WHERE id=?',(identifier,))
            security.log(db,security.key(project),stage,'answer_question',identifier,'dismissed')
        return dict(dismissed=True)
    if (set(data)=={'id','digest','choice','team'} and data['choice']=='team'
            and isinstance(data['digest'],str) and data['digest'] and isinstance(data['team'],dict)):
        return resume(project,stage,identifier,retry=retry,handle=handle,decision=data['digest'],
                      choice='task',team=data['team'])
    if (set(data)!={'id','digest','choice'} or not isinstance(data['digest'],str)
            or not data['digest'] or data['choice'] not in ('once','task','rejected')):
        raise ValueError('请核对审批范围或答复内容')
    if data['choice']=='rejected':
        with security.database() as db:
            state = json.loads(pending_approval(db,project,stage,identifier,data['digest']))
            cloud_tasks.finish(db,project,stage,state)
            db.execute("UPDATE approvals SET state='rejected' WHERE id=?",(identifier,))
            db.execute('DELETE FROM continuations WHERE id=?',(identifier,))
            security.log(db,security.key(project),stage,'security_decide',identifier,'rejected')
        return dict(rejected=True)
    return resume(project,stage,identifier,retry=retry,handle=handle,decision=data['digest'],choice=data['choice'])
