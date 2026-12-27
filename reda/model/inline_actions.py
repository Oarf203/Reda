"""Desktop projections of private checkpoints. Project transcripts cannot mint buttons."""
import json

from reda.core import security
from reda.core.digest import policy_digest
from reda.core.jsonio import parse_json
from reda.pipeline import shared_drafts
from . import dialogue, segments, cloud_tasks


def _preview(row,state):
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
    if name=='publish_record':
        primary,alternate = shared_drafts.targets(row['agent'])
        return dict(path=primary,alternate=alternate,record=args['key'],content=args['value'],
                    evidence=args['evidence'],kind='record')
    if name=='draft_edit':
        return dict(path=args['path'],content=args['text'],expected=args['expected'],kind='draft')
    if name=='request_change':
        return dict(record=args['key'],content=args['value'],evidence=args['evidence'],
                    expected=args['version'],kind='proposal')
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
    if action=='project':
        return '当前策略要求先批准项目变更。'
    return '此操作需要单独授权。'


def _present(db,path,row,state,approval):
    item = dict(id=row['id'],agent=state['stage'],turn=state['last'],expires=row['expiry'],
                route=state['route'],delegated=bool(state['dispatch']),task=state['payload']['question'][:140])
    if not approval:
        return dict(item,kind='question',questions=state['questions'])
    preview = _preview(row,state)
    return dict(item,kind='approval',action=row['action'],resource=row['resource'],state=row['state'],
                digest=row['digest'],preview=preview,task_allowed=cloud_tasks.matches(row,state),
                policy=_policy(db,path,row['agent'],row['action'],row['resource']))


def pending(project,stage,thread):
    from .continuations import _install
    path = security.key(project)
    result = []
    with security.database() as db:
        _install(db)
        dialogue.install(db)
        questions = db.execute("""SELECT question_frames.id,body,expires AS expiry FROM question_frames JOIN control USING(epoch)
                WHERE project=? AND stopped=0 ORDER BY expires""",(path,))
        approvals = db.execute("""SELECT a.*,c.body,min(c.expires,a.expires) AS expiry
                FROM continuations c JOIN approvals a USING(id) JOIN control ON control.epoch=a.epoch
                WHERE project=? AND stopped=0 ORDER BY expiry""",(path,))
        for rows,approval in ((questions,False),(approvals,True)):
            for row in rows:
                state = json.loads(row['body'])
                owner = state['stage']
                if state['job'] or (owner!=stage and not (stage=='project' and state['dispatch'])):
                    continue
                if security.verdict(db,path,owner,'read')!='allow':
                    continue
                if segments.current(thread,owner)['number']!=state['segment']:
                    continue
                original = thread.execute('SELECT id FROM turns WHERE stage=? AND id=?',(owner,state['last'])).fetchone()
                if not original:
                    continue
                if approval:
                    last = thread.execute('SELECT MAX(id) FROM turns WHERE stage=?',(owner,)).fetchone()[0]
                    if last!=state['last']:
                        continue
                result.append(_present(db,path,row,state,approval))
    return sorted(result,key=lambda item:item['turn'],reverse=True)


def respond(project,stage,artifact,*,retry,handle):
    from .continuations import resume, pending_approval
    if security.ACTIVE.get():
        raise security.AccessDenied('仅允许桌面用户处理对话待办')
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
