"""Turn-local execution policy. A receipt is an observation, never a new grant."""
from dataclasses import dataclass
import json
import sqlite3
import time
from uuid import uuid4

from reda.core import security
from reda.core.digest import sha
from reda.model import stage_tools, tool_registry
from .contract_errors import HINTS, repeated_calculation
from reda.pipeline import shared


def digest(value):
    return sha(json.dumps(value,sort_keys=True).encode())


def kind(name):
    if name=='ask_user_question':
        return 'live'
    if name in ('lookup_record','shared_status','read_input','board_query'):
        return 'snapshot'
    if name in ('workflow_plan','python_calc'):
        return 'compute'
    tool = tool_registry.TOOLS.get(name)
    if tool and (tool.action=='read' or name in ('engineering_progress','pcb_quality','workflow_find')):
        return 'live'
    if tool and tool.action=='dispatch':
        return 'dispatch'
    if tool and tool.action in ('project','note','restore','share','copy'):
        return 'write'
    # Checks, remote queries and unknown tools are never retried by this layer.
    return 'guarded'


def slot(name,args):
    if name=='publish_record':
        return digest([name,args.get('key')])
    if name in ('request_change','cite_record'):
        return digest([name,args.get('key'),args.get('version')])


@dataclass(frozen=True)
class Reuse:
    source: int | None
    turn: int | None = None
    brief: dict | None = None


def _plan_observation(project,stage,key,result,*,save=False):
    """A project can supply a prior result but cannot certify its own JSON."""
    if not key or not isinstance(result,dict):
        return False
    try:
        with security.database() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS plan_observations(
                project TEXT,stage TEXT,epoch INTEGER,expires INTEGER,digest TEXT,
                PRIMARY KEY(project,stage))""")
            epoch, stopped = security.control(db)
            if stopped:
                return False
            now = int(time.time())
            row = (security.key(project),stage,epoch,now,digest([key,result]))
            if save:
                db.execute('INSERT OR REPLACE INTO plan_observations VALUES(?,?,?,?+1800,?)',row)
                return True
            return bool(db.execute("""SELECT 1 FROM plan_observations WHERE project=? AND stage=?
                                      AND epoch=? AND expires>? AND digest=?""",row).fetchone())
    except (OSError,sqlite3.Error):
        return False


class TurnControl:
    def __init__(self,project,stage,steps,frame,previous=None):
        self.project, self.stage, self.steps = project,stage,steps
        self.inherited = len(steps)
        state = frame.get('control',{})
        self.turn_id = state.get('turn_id') or uuid4().hex
        self.cache = dict(state.get('cache',{}))
        self.slots = dict(state.get('slots',{}))
        self.seen = dict(state.get('seen',{}))
        # Upgrade old approval frames without replaying an earlier write.
        for raw in frame.get('seen',[]):
            self.seen[sha(raw.encode())] = 0
        for index,step in enumerate(steps,1):
            name = step['tool']
            if step.get('targets') and step['status'] in ('completed','proposed'):
                target = slot(name,dict(key=step['targets'][0],version=step.get('base',step['result'].get('version'))))
                if target:
                    self.slots.setdefault(target,index)
        self.revisions = {}
        self.previous = previous
        self.absent = {}

    def checkpoint(self):
        # Page cursors and board indexes are not serialized by Pages.checkpoint.
        cache = {}
        for key,n in self.cache.items():
            step = self.steps[n-1]
            if step['tool']!='board_query' and not step['result'].get('next'):
                cache[key] = n
        return dict(turn_id=self.turn_id,cache=cache,slots=dict(self.slots),seen=dict(self.seen))

    def audit(self,action,reason,call,number,source=None,**metrics):
        from reda.engine.operations import record
        name,args = call
        detail = dict(action=action,reason=reason,tool=name,step=number,
                      signature=digest([name,args])[:16],kind=kind(name),**metrics)
        if source:
            detail['source'] = source
        record(self.project,self.stage,'turn_control',detail)

    def _review_source(self,name,args):
        # Only the plain project report has a complete revision check.
        # No wish, board/DRC, explicit revision, failed check or partial receipt.
        if (self.stage!='project' or name!='engineering_decide' or
                args not in ({'params':'{"mode":"project"}'},{'params':'{}'})):
            return None
        source = self.seen.get(digest([name,args]))
        if source:
            step = self.steps[source-1]
            data = step['result']
            if (step['tool']==name and step['status'] in ('BLOCKED','PENDING_REVIEW')
                    and not step.get('truncated') and data.get('mode')=='project' and data.get('revision')):
                return source

    def reject(self,calls):
        """Preflight an entire native batch; never execute a prefix on a collision."""
        batch = set()
        for name,args in calls:
            signature = digest([name,args])
            if name=='python_calc' and (source:=self.seen.get(signature)) and source>=len(self.steps)-1:
                if (code:=repeated_calculation(self.steps)) and self.steps[-1]['tool']==name:
                    self.audit('stop','duplicate_call',(name,args),len(self.steps)+1,source)
                    return f'第 {source} 步同一计算已失败，本次未重算。'+HINTS[code]
            if name=='read_input' and signature in self.absent:
                status = stage_tools.input_status(self.project,self.stage,[args['file']])
                if args['file'] in status.get('missing_inputs',()):
                    source = self.absent[signature]
                    self.audit('stop','missing_input',(name,args),len(self.steps)+1,source)
                    return f'第 {source} 步所需的输入仍缺失，已停止重复读取。请先核对上游记录或准备本工序文件。'
            prior = self.slots.get(slot(name,args))
            if prior:
                self.audit('suppress','duplicate_write',(name,args),len(self.steps)+1,prior)
                receipt = self.steps[prior-1]['result']
                message = f'第 {prior} 步已执行 {name}，本轮未重复写入。'
                if name=='request_change':
                    message += f'提案编号 {receipt["id"]}，提交时为待审批，不能视为已生效。'
                return message
            if signature in batch or (signature in self.seen and kind(name) not in ('snapshot','compute','live')
                                      and not self._review_source(name,args)):
                source = self.seen.get(signature)
                self.audit('stop','duplicate_call',(name,args),len(self.steps)+1,source)
                if source and len(calls)==1:
                    return f'{name} 与第 {source} 步的请求相同，已拦截本次重复操作。请核对第 {source} 步的回执。'
                return '检测到重复调用，整批未执行：'+name
            batch.add(signature)

    def _key(self,name,args,snapshot):
        if name=='lookup_record':
            head = snapshot.record_heads.get(args['key'])
            if head is None:
                return None
            return digest([name,args['key'],args.get('version',head),head,args.get('offset',0)])
        if name in ('workflow_plan','shared_status'):
            revision = self.revisions.get(name)
            return None if revision is None else digest([name,args,revision])
        if name in ('read_input','board_query','python_calc') and 'cursor' not in args:
            return digest([name,args])

    def lookup(self,name,args,snapshot):
        """Called only after activation, scope, read-only and argument checks."""
        source = self._review_source(name,args)
        if source:
            from reda.caba.project import current_revision
            # A policy requiring approval must go through the normal executor.
            if security.denied_actions(self.project,self.stage,{'analysis'},include_approval=True):
                return None
            with security.guard(self.project,self.stage,'analysis',name,args):
                if current_revision(self.project,snapshot)==self.steps[source-1]['result']['revision']:
                    return Reuse(source)
            return None
        if kind(name) not in ('snapshot','compute'):
            return None
        if name in ('shared_status','workflow_plan'):
            # Never open the shared database or stage files to validate a cache
            # entry ahead of a required approval. Let the normal executor ask.
            self.revisions.pop(name,None)
            if security.denied_actions(self.project,self.stage,{security.classify(name)},include_approval=True):
                return None
            if name=='shared_status':
                self.revisions[name] = shared.status_revision(self.project)
            else:
                from reda.planning import plan_revision
                self.revisions[name] = plan_revision(self.project)
        key = self._key(name,args,snapshot)
        source = self.cache.get(key)
        turn = None
        if source:
            step = self.steps[source-1]
        elif name=='workflow_plan' and self.previous:
            step = self.previous[1]
            if not _plan_observation(self.project,self.stage,key,step['result']):
                return None
            turn = self.previous[0]
        else:
            return None
        if step['status']!='completed' or step['tool']!=name:
            return None
        resource = name
        if self.stage!='project':
            catalog = stage_tools.catalog(self.stage,self.project)
            security.deny_if(name not in catalog['tools'], '此工序未启用工具')
            if name=='read_input':
                security.deny_if(args['file'] not in catalog['inputs'], '文件不属于本工序的输入')
                resource = security.safe_path(self.project,args['file']).relative_to(self.project.resolve()).as_posix()
        if name=='workflow_plan' and self.stage=='project':
            resource = 'workflow.plan'
        with security.guard(self.project,self.stage,security.classify(name),resource,args):
            if name=='workflow_plan' and self.stage!='project':
                security.authorize(self.project,self.stage,'analysis','workflow.plan',args)
            return Reuse(source,turn)

    def shared_listed(self):
        """Hide the redundant menu entry only while the observed list is still current."""
        if not any(s['tool']=='shared_status' and s['status']=='completed' for s in self.steps):
            return False
        if security.denied_actions(self.project,self.stage,{'read'},include_approval=True):
            return False
        revision = shared.status_revision(self.project)
        return revision is not None and digest(['shared_status',{},revision]) in self.cache

    def progress(self,report):
        # The caller has checked permissions and recomputed the actual file hashes.
        # A missing file may appear at any time. Never key progress by args alone.
        for n in range(len(self.steps),0,-1):
            step = self.steps[n-1]
            if step['tool']!='engineering_progress':
                if kind(step['tool']) in ('write','dispatch','guarded'):
                    break
                continue
            prior = step['result']
            if (step['status']=='completed' and not step.get('truncated') and
                    prior.get('revision') and prior['revision']==report.get('revision') and
                    prior.get('mode')==report.get('mode')):
                return Reuse(step.get('reused_from',n))
            break

    def remember(self,name,args,step,snapshot):
        number = len(self.steps)
        signature = digest([name,args])
        previous = self.seen.setdefault(signature,number)
        if name=='python_calc' and step.get('code'):
            self.seen[signature] = number
        if name=='read_input' and set(args)=={'file'}:
            if step.get('code')=='missing_input':
                self.absent[signature] = number
            else:
                self.absent.pop(signature,None)
        if name=='engineering_decide' and step['result'].get('mode')=='project':
            self.seen[signature] = number
        target = slot(name,args)
        if target and step['status'] in ('completed','proposed'):
            self.slots[target] = number
        if step['status']!='completed' or kind(name) not in ('snapshot','compute','live'):
            return
        if name=='lookup_record' and step['result'].get('body_source_steps'):
            return  # A rendered view is not a raw record page or an access grant.
        key = self._key(name,args,snapshot)
        if key:
            self.cache[key] = number
            if (name=='workflow_plan' and self.stage=='project' and isinstance(step['result'],dict)
                    and not step.get('truncated') and not step['result'].get('next')):
                _plan_observation(self.project,self.stage,key,step['result'],save=True)
        if previous and previous!=number and name in ('shared_status','workflow_plan') and (
                self.steps[previous-1]['status']=='completed'):
            self.audit('refresh','inputs_changed',(name,args),number,previous)

    def reuse(self,hit,ms,parallel,position,batch,updates,call):
        from reda.engine.operations import record
        source = self.steps[hit.source-1] if hit.source else self.previous[1]
        number = len(self.steps)+1
        meta = dict(ms=ms,attempts=0,reused=True)
        if hit.turn:
            meta.update(reused_from_turn=hit.turn,reuse_reason='previous_plan')
            self.cache[self._key(*call,None)] = number
        else:
            meta.update(reused_from=hit.source,reuse_reason='duplicate_read')
        if parallel:
            meta['parallel'] = True
        step = {k:v for k,v in source.items() if k not in ('parallel','retry_reason','reused_from_turn')}
        if hit.brief is not None:
            step['result'] = hit.brief
        step.update(meta)
        self.steps.append(step)
        record(self.project,self.stage,'tool',dict(name=step['tool'],status=step['status'],
               position=position,batch=batch,step=number,**meta))
        self.audit('reuse',meta['reuse_reason'],call,number,hit.source)
        updates.finish(number,step)
        return step
