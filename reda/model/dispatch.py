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
            directory, wake, budget, context, control=None):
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
        args = contracts.validate(name,args,contracts.parameters(name,spec.get('inputs')))
        if control is not None:
            hit = control.lookup(name,args,snapshot)
            if hit is not None:
                return hit
        if name=='activate_tools':
            from .activation import activate
            return activate(project,stage,args,context)
        if name=='query_detail':
            with security.guard(project,stage,'read',name,args):
                return pages.detail(**args)
        if contracts.TOOLS[name].group=='search':
            from reda.references import hub
            if readonly and name=='engineering_search':
                from reda.core.jsonio import parse_json
                request = parse_json(args['params'])
                if not isinstance(request,dict) or {'external','public_query'} & request.keys():
                    raise security.AccessDenied('后台检索仅允许本地来源')
            with security.guard(project,stage,security.classify(name),name,args):
                data = hub.execute(project,stage,name,args['params'])
                for path,digest in data.get('inputs',{}).items():
                    snapshot.pin_input(path,digest)
                return pages.cache(name,data)
        if master and (contracts.TOOLS[name].handler in ('agent','skill') or
                       name in ('workflow_plan','workflow_find')):
            from reda.model import agent_tasks
            if name.startswith('task_'):
                def invoke(tool, params):
                    budget.consume(reserved=1)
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
        if name == 'lookup_record':
            record = (stage_tools.shared.operate(project,stage,name,args) if master else
                      stage_tools.execute(project,stage,name,args))
            snapshot.pin_record(record['key'],record['current_version'])
            return record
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
                return dict(queued,stage=number,name=title)
            worker = wake(target,task)
            from reda.model.recall import brief
            context['shared'] = brief(stage_tools.shared.operate(project,stage),task)
            if worker.get('status')=='unverified':
                reason = worker.get('reason')
                code = reason if reason in tool_errors.STOP else 'dispatch_failed'
                return tool_errors.Failure(code,f'{number} {title} 未完成',stage=number)
            from . import assertions
            steps = worker.get('steps',[])
            # Preserve a bounded finding for the parent chat without nesting the
            # worker's raw transcript (including code fences) in its answer.
            drc = next((s for s in reversed(steps) if s['tool']=='check_drc'),None)
            details = {}
            if drc and drc['status']=='failed':
                evidence = drc['result'].get('evidence') or {}
                if evidence.get('check')=='P8-drc' and evidence.get('status')=='fail':
                    details['drc'] = dict(total=evidence['totalCount'],
                                          examples=[v['errorType'][:80] for v in evidence['violations'][:3]])
            return {'stage':number,'name':title,'stage_key':target,'provider':worker['provider'],
                    'observed':sorted(assertions.observed(steps)),
                    'operation_targets':{k:assertions.targets(steps,k) for k in ('读取','保存')},
                    'check_results':assertions.check_results(steps), **details,
                    'answer':worker['answer'].split('\n\n执行回执\n')[0][:1200]}
        if name in ('find_device','find_devices'):
            if run.deadline-time.monotonic()<1:
                raise TimeoutError('本轮已无查料时间')
            if name=='find_devices':
                from .part_queries import lookup
                def search(params):
                    return stage_tools.execute(project,stage,name,params,deadline=run.deadline)
                history = pages.device_history() if ('query_detail' in allowed and
                          'query_detail' not in preferences(project,stage)['disabled']) else {}
                return pages.cache(name,lookup(project,stage,args,history,search))
            return pages.cache(name,stage_tools.execute(project,stage,name,args,deadline=run.deadline))
        if name in ('board_query','read_input','pcb_quality'):
            return stage_tools.execute(project,stage,name,args,snapshot=snapshot,pages=pages)
        if name=='move_candidate':
            return stage_tools.execute(project,stage,name,args,snapshot=snapshot)
        if name=='request_change' and control is not None:
            receipt = stage_tools.execute(project,stage,name,args,turn_id=control.turn_id)
        else:
            receipt = stage_tools.execute(project,stage,name,args)
        if name.startswith('check_'):
            for field in ('status','requires','evidence'):
                context.pop(field,None)
            context.update(receipt)
        elif name in contracts.SHARED and name not in ('lookup_record','shared_status'):
            from reda.model.recall import brief
            view = stage_tools.shared.operate(project,stage)
            snapshot.dependencies[stage] = stage_tools.shared.input_versions(view,stage)
            context['shared'] = brief(view, str(args.get('key') or args.get('id') or ''))
        return receipt
    except sqlite3.Error:
        return tool_errors.classify(name,OSError('本地记录不可用'))
    except (OSError,ValueError) as error:
        return tool_errors.classify(name,error)


def retry_read(outcome, budget, reserved, current, updates, number, attempt, name, args):
    receipt,elapsed = outcome
    attempts = 1
    budget.consume(reserved=reserved)
    if (isinstance(receipt,tool_errors.Failure) and receipt['code']=='transient_read'
            and budget.remaining > reserved and time.monotonic()<budget.deadline):
        security.checkpoint()
        if not current():
            return None
        retry_start = time.monotonic()
        if retry_start<budget.deadline:
            budget.consume(reserved=reserved)
            attempts += 1
            updates.emit(number,'retrying',attempts=attempts)
            receipt = attempt(name,args)
            elapsed += round((time.monotonic()-retry_start)*1000)
    security.checkpoint()
    return receipt, elapsed, attempts
