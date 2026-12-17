"""Bounded tool dispatch. Preserve stage identity, security context and read order."""
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
import sqlite3
import time

from reda.core import security
from reda.core.contracts import ExecutionContext
from reda.core.preferences import preferences
from reda.model import stage_tools, tool_errors, tool_registry as contracts
from reda.pipeline import stages


def _dispatch(calls, execute, project, stage, inputs, deadline, progress, base):
    from reda.core import security

    def run(index):
        security.checkpoint()
        started = time.monotonic()
        if started >= deadline:
            return None
        number = base + index + 1
        progress.start(number,calls[index],parallel,inputs)
        receipt = execute(*calls[index])
        elapsed = round((time.monotonic()-started)*1000)
        if parallel:
            progress.emit(number,'returned',ms=elapsed)
        return receipt, elapsed

    i = 0
    while i < len(calls):
        pair = calls[i:i+2]
        parallel = (len(pair)==2 and contracts.independent_reads(*pair,inputs)
                    and not security.denied_actions(project,stage,{security.classify(n) for n,_ in pair},
                                                    include_approval=True))
        if parallel:
            # The caller and one worker each own a context. Join before validating or retrying.
            with ThreadPoolExecutor(max_workers=1,thread_name_prefix='reda-read') as pool:
                second = pool.submit(copy_context().run,run,i+1)
                results = [run(i),second.result()]
        else:
            results = [run(i)]
        for outcome in results:
            yield i,outcome,parallel
            i += 1


def execute(run: ExecutionContext, name, args, scope, *, allowed, spec, snapshot, pages,
            directory, wake, budget, context):
    project, stage = run.project, run.stage
    master = stage == 'project'
    readonly = run.readonly
    try:
        if name in preferences(project,stage)['disabled']:
            raise security.AccessDenied('此代理已停用该插件')
        if readonly and name not in allowed:
            raise security.AccessDenied('后台分析只允许读取')
        if name not in allowed or not contracts.in_scope(name,scope):
            raise security.AccessDenied('当前代理或外发范围不允许使用此工具')
        contracts.validate(name,args,contracts.parameters(name,spec.get('inputs')))
        if master and (contracts.TOOLS[name].handler in ('agent','skill') or
                       name in ('workflow_plan','workflow_find')):
            from reda.model import agent_tasks
            if name.startswith('task_'):
                def invoke(tool, params):
                    budget.attempts += 1
                    return execute(run, tool, params, scope, allowed=allowed, spec=spec,
                                   snapshot=snapshot, pages=pages, directory=directory,
                                   wake=wake, budget=budget, context=context)
                with security.guard(project,stage,security.classify(name),name,args):
                    return agent_tasks.run(project,name,args,invoke,snapshot,run.deadline,budget.remaining-1)
            data = contracts.agent_tools.execute(project,stage,name,args,snapshot,directory)
            if name.startswith('evidence_') or readonly:
                return data
            return agent_tasks.remember(project,stage,name,data)
        if master or name=='memory_search':
            security.authorize(project,stage,security.classify(name),name,args)
        if name == 'memory_search':
            from reda.model.recall import retrieve
            return retrieve(project, stage, args)
        if name == 'lookup_record' and master:
            from reda.pipeline.shared import operate
            return operate(project, stage, name, args)
        if master:
            number, task = args.get('stage'), args.get('task')
            if name not in ('delegate','delegate_background') or not isinstance(number, str) or number not in directory or not isinstance(task,str) or not 0 < len(task.strip()) <= 8000:
                raise ValueError('无效的工序派单')
            if directory != stages.catalog.directory(project):
                raise ValueError('工序顺序已变化，请刷新后重新派单')
            target, title = directory[number]
            if stages.read_stage(project,target)['status'] == 'skipped':
                raise ValueError(f'{number} {title} 已跳过')
            security.authorize(project,target,'dispatch',name,args)
            if name=='delegate_background':
                from reda.model.jobs import enqueue
                queued=enqueue(project,target,task)
                return {'stage':number,'name':title,'id':queued['id'],'state':'queued'}
            worker = wake(target,task)
            if worker.get('status')=='unverified':
                reason = worker.get('reason')
                code = reason if reason in tool_errors.STOP else 'dispatch_failed'
                return tool_errors.Failure(code,f'{number} {title} 未完成',stage=number)
            return {'stage':number,'name':title,'stage_key':target,'provider':worker['provider'],'answer':worker['answer'][:2000]}
        if name in ('board_query','read_input','pcb_quality'):
            return stage_tools.execute(project,stage,name,args,snapshot=snapshot,pages=pages)
        if name=='move_candidate':
            return stage_tools.execute(project,stage,name,args,snapshot=snapshot)
        receipt = stage_tools.execute(project,stage,name,args)
        if name.startswith('check_'):
            for field in ('status','requires','evidence'):
                context.pop(field,None)
            context.update(receipt)
        elif name in contracts.SHARED and name not in ('lookup_record','shared_status'):
            from reda.model.recall import brief
            view = stage_tools.shared.operate(project,stage)
            context['shared'] = brief(view, str(args.get('key') or args.get('id') or ''))
        return receipt
    except sqlite3.Error:
        return tool_errors.classify(name,OSError('本地记录不可用'))
    except (OSError,ValueError) as error:
        return tool_errors.classify(name,error)


def retry_read(outcome, budget, reserved, deadline, current, updates, number, attempt, name, args):
    receipt,elapsed = outcome
    attempts = 1
    budget.attempts += 1
    # Reserve one attempt for every remaining call in this batch.
    if (isinstance(receipt,tool_errors.Failure) and receipt['code']=='transient_read'
            and budget.limit-budget.attempts > reserved and time.monotonic()<deadline):
        security.checkpoint()
        if not current():
            return None
        retry_start = time.monotonic()
        if retry_start<deadline:
            budget.attempts += 1
            attempts += 1
            updates.emit(number,'retrying',attempts=attempts)
            receipt = attempt(name,args)
            elapsed += round((time.monotonic()-retry_start)*1000)
    security.checkpoint()
    return receipt, elapsed, attempts
