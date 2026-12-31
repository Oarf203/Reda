"""Private, expiring user questions, scoped to a local thread and engineering inputs."""
import json
import time
from uuid import uuid4

from reda.core import security
from reda.core.digest import policy_digest
from reda.planning import plan_revision
from . import questions

TTL = 24*3600


def install(db):
    db.execute("""CREATE TABLE IF NOT EXISTS question_frames(
        id TEXT PRIMARY KEY,project TEXT,stage TEXT,epoch INTEGER,expires INTEGER,body TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS question_answers(
        project TEXT,stage TEXT,epoch INTEGER,expires INTEGER,binding TEXT,answer TEXT,
        PRIMARY KEY(project,stage,binding))""")
    for table in ('question_frames','question_answers'):
        db.execute('DELETE FROM '+table+' WHERE expires<=? OR epoch<>(SELECT epoch FROM control)',
                   (int(time.time()),))


def revision(project,stage,segment,inputs,model_digest):
    return policy_digest([plan_revision(project),stage,segment,inputs,model_digest])


def _key(version,item):
    return policy_digest([version,questions.key(item)])


def lookup(project,stage,version,items):
    """Only use explicit answers for an identical item. Never inherit from project files."""
    with security.database() as db:
        install(db)
        result = {}
        for q in items:
            row = db.execute("""SELECT answer FROM question_answers JOIN control USING(epoch)
                  WHERE project=? AND stage=? AND binding=? AND stopped=0""",
                  (security.key(project),stage,_key(version,q))).fetchone()
            if row:
                result[questions.key(q)] = json.loads(row[0])
        return result


def propose(project,stage,items,context,scope,inputs):
    with security.guard(project,stage,'analysis',questions.NAME,items):
        version = revision(project,stage,context.get('_segment'),inputs(project,stage),context.get('_question_model'))
        # More restrictive profiles must not inherit earlier conversations.
        cached = lookup(project,stage,version,items) if scope=='full' else {}
        answered = [cached[questions.key(q)] for q in items if questions.key(q) in cached]
        pending = [q for q in items if questions.key(q) not in cached]
        if not pending:
            return dict(status='completed',answers=answered,source='previous_answer')
        return dict(status='input_required',items=questions.bind(pending),previous=answered)


def store(db,project,stage,epoch,body):
    install(db)
    current,stopped = db.execute('SELECT epoch,stopped FROM control').fetchone()
    if stopped or not security._current(db,epoch,current,security.key(project),stage):
        return False
    db.execute('INSERT INTO question_frames VALUES(?,?,?,?,?,?)',
               (uuid4().hex,security.key(project),stage,current,int(time.time())+TTL,body))
    return True


def get(db,project,stage,identifier):
    install(db)
    row = db.execute("""SELECT body FROM question_frames JOIN control USING(epoch)
        WHERE question_frames.id=? AND project=? AND stage=? AND stopped=0""",
        (identifier,security.key(project),stage)).fetchone()
    if not row:
        raise ValueError('问题已处理、已过期或当前项目不匹配，请刷新对话')
    return row[0]


def claim(project,stage,state,identity,inputs,model_digest):
    version = revision(project,stage,state['segment'],inputs,model_digest)
    if (identity!=state['identity'] or version!=state['question_revision']
            or model_digest!=state['model_digest']):
        raise ValueError('模型、会话或工程输入已变化，请重新核对问题')
    identifier = state['answer_id']
    rows = state.get('group_answers',[])+state['answers']
    security.checkpoint()
    with security.database() as db:
        state_raw = state.pop('_raw')
        if get(db,project,stage,identifier)!=state_raw:
            raise ValueError('问题已变化，请重新核对')
        path = security.key(project)
        epoch = db.execute('SELECT epoch FROM control').fetchone()[0]
        if len(rows)<len(state['questions']):
            # Keep the same expiry/bindings. Nothing is eligible for answer reuse
            # or inference until the second group has been explicitly submitted.
            pending = json.loads(state_raw)
            pending['group_answers'] = rows
            body = json.dumps(pending,ensure_ascii=False,allow_nan=False)
            if len(body.encode())>2*1024**2:
                raise ValueError('问题断点过大，请取消并分次提问')
            db.execute('UPDATE question_frames SET id=?,body=? WHERE id=?',(uuid4().hex,body,identifier))
            security.log(db,path,stage,'answer_question',identifier,'pending')
            return False
        for item,answer in zip(state['questions'],rows,strict=True):
            if answer['status']=='user_draft':
                db.execute('INSERT OR REPLACE INTO question_answers VALUES(?,?,?,?,?,?)',
                           (path,stage,epoch,int(time.time())+TTL,_key(version,item),json.dumps(answer)))
        db.execute('DELETE FROM question_frames WHERE id=?',(identifier,))
        security.log(db,path,stage,'answer_question',identifier,'answered')
    frame = state['frame']
    state['answers'] = rows
    questions.apply(frame,state['previous_answers']+rows)
    return True
