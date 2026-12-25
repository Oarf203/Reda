"""Turn-local execution policy. A receipt is an observation, never a new grant."""
from dataclasses import dataclass
import json
from uuid import uuid4

from reda.core import security
from reda.core.digest import sha
from reda.model import stage_tools, tool_registry
from reda.pipeline import shared


def digest(value):
    return sha(json.dumps(value,sort_keys=True).encode())


def kind(name):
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
    source: int


class TurnControl:
    def __init__(self,project,stage,steps,frame):
        self.project, self.stage, self.steps = project,stage,steps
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

    def reject(self,calls):
        """Preflight an entire native batch; never execute a prefix on a collision."""
        batch = set()
        for name,args in calls:
            signature = digest([name,args])
            prior = self.slots.get(slot(name,args))
            if prior:
                self.audit('suppress','duplicate_write',(name,args),len(self.steps)+1,prior)
                receipt = self.steps[prior-1]['result']
                message = f'第 {prior} 步已执行 {name}，本轮未重复写入。'
                if name=='request_change':
                    message += f'提案编号 {receipt["id"]}，提交时为待审批，不能视为已生效。'
                return message
            if signature in batch or (signature in self.seen and kind(name) not in ('snapshot','compute','live')):
                self.audit('stop','duplicate_call',(name,args),len(self.steps)+1,self.seen.get(signature))
                return '检测到重复调用，整批未执行：'+name
            batch.add(signature)

    def _key(self,name,args,snapshot):
        if name=='lookup_record':
            head = snapshot.record_heads.get(args['key'])
            if head is None:
                return None
            return digest([name,args['key'],args.get('version',head),head])
        if name in ('workflow_plan','shared_status'):
            revision = self.revisions.get(name)
            if revision is None:
                return None
            return digest([name,args,revision])
        if name in ('read_input','board_query','python_calc') and 'cursor' not in args:
            return digest([name,args])

    def lookup(self,name,args,snapshot):
        """Called only after activation, scope, read-only and argument checks."""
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
        source = self.cache.get(self._key(name,args,snapshot))
        if not source:
            return None
        step = self.steps[source-1]
        if step['status']!='completed' or step['tool']!=name:
            return None
        resource = name
        if self.stage!='project':
            catalog = stage_tools.catalog(self.stage,self.project)
            if name not in catalog['tools']:
                raise security.AccessDenied('此工序未启用工具')
            if name=='read_input':
                if args['file'] not in catalog['inputs']:
                    raise security.AccessDenied('文件不属于本工序的输入')
                resource = security.safe_path(self.project,args['file']).relative_to(self.project.resolve()).as_posix()
        if name=='workflow_plan' and self.stage=='project':
            resource = 'workflow.plan'
        with security.guard(self.project,self.stage,security.classify(name),resource,args):
            if name=='workflow_plan' and self.stage!='project':
                security.authorize(self.project,self.stage,'analysis','workflow.plan',args)
            return Reuse(source)

    def remember(self,name,args,step,snapshot):
        number = len(self.steps)
        signature = digest([name,args])
        previous = self.seen.setdefault(signature,number)
        target = slot(name,args)
        if target and step['status'] in ('completed','proposed'):
            self.slots[target] = number
        if step['status']!='completed' or kind(name) not in ('snapshot','compute','live'):
            return
        key = self._key(name,args,snapshot)
        if key:
            self.cache[key] = number
        if previous and previous!=number and name in ('shared_status','workflow_plan') and (
                self.steps[previous-1]['status']=='completed'):
            self.audit('refresh','inputs_changed',(name,args),number,previous)

    def reuse(self,hit,ms,parallel,position,batch,updates,call):
        from reda.engine.operations import record
        source = self.steps[hit.source-1]
        number = len(self.steps)+1
        meta = dict(ms=ms,attempts=0,reused=True,reused_from=hit.source,reuse_reason='duplicate_read')
        if parallel:
            meta['parallel'] = True
        step = {k:v for k,v in source.items() if k not in ('parallel','retry_reason')}
        step.update(meta)
        self.steps.append(step)
        record(self.project,self.stage,'tool',dict(name=step['tool'],status=step['status'],
               position=position,batch=batch,step=number,**meta))
        self.audit('reuse','duplicate_read',call,number,hit.source)
        updates.finish(number,step)
        return step
