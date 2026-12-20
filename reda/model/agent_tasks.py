"""Durable, bounded analysis plans. Never replay dispatches or engineering writes."""
import json
import re
import time
from uuid import uuid4

from reda.core import security
from reda.core.arguments import InvalidArguments
from reda.core.digest import sha
from reda.core.locks import exclusive
from reda.model import agent_workspace as ws
from reda.core.config import settings_path

PLANNABLE = frozenset(('file_read','file_search','python_calc','draft_read','draft_check',
                       'engineering_sweep','engineering_compare','engineering_decide',
                       'workflow_plan','workflow_inverter','workflow_verify','workflow_preview',
                       'hardware_verify_design','hardware_inspect_hardware','hardware_engineering_check',
                       'hardware_pcb_plan','hardware_compare_design','hardware_analyze_modules',
                       'hardware_system_check','hardware_screen_parts','hardware_module_plan','hardware_pcb_compare'))


def remember(project,actor,name,data):
    raw = json.dumps(data,ensure_ascii=False,allow_nan=False)
    if len(raw.encode())>2*1024**2:
        return dict(truncated=True,reason='超出 2 MiB 证据上限，请缩小查询',**{
            k:data[k] for k in ('snapshot','status','revision') if k in data})
    key = sha((name+'\0'+raw).encode())
    with ws.storage(project,actor) as (db,scope):
        db.execute('INSERT OR REPLACE INTO evidence VALUES(?,?,?,?,?)',(scope,key,name,raw,int(time.time())))
        db.execute('''DELETE FROM evidence WHERE scope=? AND rowid NOT IN
            (SELECT rowid FROM evidence WHERE scope=? ORDER BY rowid DESC LIMIT 64)''',(scope,scope))
    from reda.model.receipts import summarize
    return dict(summarize(name,data),evidence_id=key)


def previous(project,actor,key,expected):
    with ws.storage(project,actor) as (db,scope):
        row = db.execute('SELECT tool,body FROM evidence WHERE scope=? AND id=?',(scope,key)).fetchone()
    if (not row or row['tool'] not in expected or
            sha((row['tool']+'\0'+row['body']).encode())!=key):
        raise InvalidArguments('找不到匹配的原始证据，请重新核对')
    return row['tool'],ws.parse_json(row['body'])


def materialize(project,actor,evidence_id):
    """Publish only fixed, reviewed JSON artifact types into a fresh directory."""
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from reda.core.jsonio import store,load_json
    from reda.core.locks import writer
    tool,data = previous(project,actor,evidence_id,{'workflow_propose','workflow_apply','workflow_verify'})
    if tool=='workflow_propose':
        docs = {k:data[k] for k in ('requirements','acceptance','execution_plan','changes','review')}
    else:
        docs = {'receipt' if tool=='workflow_apply' else 'verification':data}
    name = 'agent-'+evidence_id[:24]
    with security.guard(project,actor,'project','保存工程证据 '+name,evidence_id),writer(project):
        dest = security.safe_path(project,name)
        if dest!=project/name or dest.exists() or (project/'.pipeline').resolve()!=project/'.pipeline':
            raise InvalidArguments('输出目录已存在或路径不安全')
        with TemporaryDirectory(dir=project/'.pipeline') as tmp:
            folder = Path(tmp)/name
            folder.mkdir()
            for k,value in docs.items():
                path = folder/(k+'.json')
                store(path,value)
                if load_json(path)!=value:
                    raise ValueError('证据回读不一致')
            security.checkpoint()
            folder.rename(dest)
    return dict(folder=name,files=[name+'/'+k+'.json' for k in docs],authorized=False)


def evidence(project,actor,name,**args):
    with ws.storage(project,actor) as (db,scope):
        if name=='evidence_read':
            row = db.execute('SELECT * FROM evidence WHERE scope=? AND id=?',(scope,args['id'])).fetchone()
            if not row:
                raise ValueError('证据已过期或不属于本任务')
            return dict(tool=row['tool'],at=row['at'],historical=True,
                        **ws.page(row['body'],sha(row['body'].encode()),args.get('offset',0)))
        query = args.get('query','')
        rows = db.execute('''SELECT id,tool,at,instr(body,?) AS pos FROM evidence
            WHERE scope=? AND (instr(tool,?) OR instr(body,?)) ORDER BY rowid DESC LIMIT 6 OFFSET ?''',
            (query,scope,query,query,args.get('offset',0)))
        return dict(historical=True,hits=[dict(id=r['id'],tool=r['tool'],at=r['at'],
                    offset=max(0,r['pos']-90)) for r in rows])


def validate(steps):
    from reda.model import tool_registry
    if not isinstance(steps,list) or not 1<=len(steps)<=16:
        raise InvalidArguments('计划需要 1–16 步')
    ids = set()
    for item in steps:
        if not isinstance(item,dict) or set(item)-{'id','after','tool','args'}:
            raise InvalidArguments('计划字段不合法')
        key = item.get('id')
        tool = item.get('tool')
        deps = item.get('after',[])
        if (not isinstance(key,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,24}',key) or key in ids
                or not isinstance(tool,str) or tool not in PLANNABLE or not isinstance(deps,list)
                  or any(not isinstance(k,str) for k in deps) or len(set(deps))!=len(deps)):
            raise InvalidArguments('步骤编号、依赖或工具不合法')
        tool_registry.validate(tool,item.get('args'))
        ids.add(key)
    # Stable topological order keeps existing checkpoint prefixes intact.
    ordered, done = [], set()
    while len(ordered)<len(steps):
        ready = next((s for s in steps if s['id'] not in done and set(s.get('after',()))<=done),None)
        if ready is None:
            raise InvalidArguments('依赖缺失或成环')
        ordered.append(ready)
        done.add(ready['id'])
    return ordered


def save(project,state):
    with ws.storage(project,'project') as (db,scope):
        db.execute('INSERT OR REPLACE INTO plans VALUES(?,?,?)',
                   (scope,state['id'],json.dumps(state,ensure_ascii=False)))


def load(project,key):
    with ws.storage(project,'project') as (db,scope):
        row = db.execute('SELECT body FROM plans WHERE scope=? AND id=?',(scope,key)).fetchone()
        if not row:
            raise ValueError('找不到本任务检查点')
        return json.loads(row[0])


def summary(state):
    pending = [s for s in state['steps'] if s['id'] not in state['done']]
    ready = [s['id'] for s in pending if set(s.get('after',()))<=set(state['done'])]
    resumable = bool(ready and state['state'] in ('running','paused') and state['attempts']<24)
    return dict(id=state['id'],state=state['state'],attempts=state['attempts'],done=state['done'],
                next=ready,next_step=ready[0] if resumable else None,resumable=resumable,
                waiting={s['id']:[d for d in s.get('after',[]) if d not in state['done']]
                         for s in pending if s['id'] not in ready},
                pause_reason=state.get('pause_reason'),last=state.get('last'),
                results=state['results'],scope='任务执行记录，不能作为工程签核')


def run(project,name,args,invoke,snapshot,deadline,remaining):
    if name=='task_status' and 'id' not in args:
        with ws.storage(project,'project') as (db,scope):
            rows = db.execute('SELECT body FROM plans WHERE scope=? ORDER BY rowid DESC LIMIT 10',(scope,))
            plans = [json.loads(row[0]) for row in rows]
            return dict(plans=[{k:s[k] for k in ('id','state','attempts')} for s in plans])
    key = args.get('id') or uuid4().hex
    if not re.fullmatch('[a-f0-9]{32}',key):
        raise InvalidArguments('任务编号无效')
    if name=='task_status':
        return summary(load(project,key))
    with exclusive(settings_path().parent/'agent-locks'/(key+'.lock')):
        if name=='task_plan':
            steps = validate(ws.parse_json(args['steps']))
            state = dict(id=key,steps=steps,state='paused',done=[],attempts=0,results={},sources={},drafts={})
            if 'id' in args:
                old = load(project,key)
                # Completed work is immutable. Only pending work may be replanned.
                if steps[:len(old['done'])]!=old['steps'][:len(old['done'])]:
                    raise InvalidArguments('重规划须保留已完成前缀')
                state = dict(old,steps=steps,state='paused',pause_reason=None)
        else:
            state = load(project,key)
            state['steps'] = validate(state['steps'])
            if state['state'] in ('completed','blocked'):
                return summary(state)
        for path,digest in state['sources'].items():
            snapshot.pin_input(path,digest)
        snapshot.validate()
        for path,digest in state['drafts'].items():
            if ws.draft(project,'project','draft_read',path)['sha256']!=digest:
                raise ValueError('草稿已变化，需重新规划')
        # A crash leaves at most one in-flight, idempotent analysis.
        if len(state['done'])==len(state['steps']):
            state['pause_reason']=None
        for row in state['steps'][len(state['done']):]:
            security.checkpoint()
            if state['attempts']>=24 or remaining<=0 or time.monotonic()>=deadline:
                state['state'] = 'blocked' if state['attempts']>=24 else 'paused'
                state['pause_reason'] = ('attempt_limit' if state['attempts']>=24 else
                                         'tool_budget' if remaining<=0 else 'deadline')
                break
            state.update(state='running',attempts=state['attempts']+1,pause_reason=None)
            save(project,state)
            remaining -= 1
            data = invoke(row['tool'],row['args'])
            snapshot.validate()
            state['last'] = dict(step=row['id'],**{k:data[k] for k in
                ('status','error','code','hint','reason','value','sha256','evidence_id') if k in data})
            if ('error' in data or str(data.get('status','')).upper() in ('FAIL','FAILED','BLOCKED','UNVERIFIED')
                    or (row['tool']=='engineering_decide' and
                        data.get('status') not in ('PASS','SUPPORTED','GRID_SUPPORTED','SCREENED'))
                    or data.get('truncated') and not data.get('evidence_id')):
                state['state'] = 'blocked'
                state['pause_reason'] = 'step_failed'
                save(project,state)
                from reda.model import tool_errors
                if isinstance(data,tool_errors.Failure):
                    data['task_id'] = key
                    return data
                break
            state['sources'].update(snapshot.sources)
            if row['tool'].startswith('draft_') and data.get('sha256'):
                state['drafts'][row['args']['path']] = data['sha256']
            state['done'].append(row['id'])
            state['results'][row['id']] = data.get('evidence_id')
            save(project,state)
        else:
            state['state'] = 'completed'
        save(project,state)
        return summary(state)
