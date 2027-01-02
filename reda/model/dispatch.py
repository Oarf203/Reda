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
        disabled = preferences(project,stage)['disabled']
        security.deny_if(name in disabled, '此代理已停用该插件')
        security.deny_if(readonly and name not in allowed, '后台分析只允许读取')
        if name=='publish_record' and (target:=context.get('_revision')):
            raise contracts.InvalidArguments(
                f"新增会让两份正文并存。请改用 request_change 修订 {target['key']} v{target['version']}。")
        security.deny_if(name not in allowed or not contracts.in_scope(name,scope), '当前代理或外发范围不允许使用此工具')
        if name=='ask_user_question':
            from . import dialogue, continuations, questions
            offered = questions.reviewed(args,context,control.steps if control else ())
            result = dialogue.propose(project,stage,offered['questions'],context,scope,continuations._inputs)
            return dict(result,_offered=offered)
        args = contracts.validate(name,args,contracts.parameters(name,spec.get('inputs')))
        if master and name in ('delegate','followup_task','delegate_background'):
            from .review_status import validate_assignment
            validate_assignment(args['task'],directory)
        if control is not None:
            hit = control.lookup(name,args,snapshot)
            if hit is not None:
                return hit
        if name=='activate_tools':
            from .activation import activate
            return activate(project,stage,args,context)
        if name=='query_detail':
            with security.guard(project,stage,'read',name,args):
                from .part_queries import detail
                from .turn_control import Reuse
                row,source = detail(pages,control.steps if control else [],args,allowed)
                return Reuse(source,brief=row) if source else row
        if contracts.TOOLS[name].group=='search':
            from reda.references import hub
            if name=='engineering_search':
                from reda.core.jsonio import parse_json
                request = parse_json(args['params'])
                if readonly and (not isinstance(request,dict) or {'external','public_query'} & request.keys()):
                    raise security.AccessDenied('后台检索仅允许本地来源')
                if 'module_query' in request:
                    security.deny_if('module_preview' not in allowed or 'module_preview' in disabled,
                                     '当前代理未启用模块组合预览')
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
            if name=='engineering_progress' and control:
                prior = control.progress(data)
                if prior:
                    return prior
            if name.startswith('evidence_') or readonly:
                return data
            return agent_tasks.remember(project,stage,name,data)
        if name=='send_message':
            from .mailbox import send
            return send(project,stage,args,directory)
        if master or name=='memory_search':
            security.authorize(project,stage,security.classify(name),name,args)
        if name == 'memory_search':
            from reda.model.recall import retrieve
            return retrieve(project, stage, args)
        if name == 'lookup_record':
            record = (stage_tools.shared.operate(project,stage,name,args) if master else
                      stage_tools.execute(project,stage,name,args))
            snapshot.pin_record(record['key'],record['current_version'])
            if control and 'offset' not in args:
                from .receipts import rendered_record
                if covered := rendered_record(record,control,snapshot,stage,allowed):
                    return covered
            from .pages import record_page
            page = record_page(record,args.get('offset',0))
            pages.note_record(snapshot,stage,page)
            return page
        if master:
            number, task = args.get('stage'), args.get('task')
            if name not in ('delegate','delegate_background','followup_task') or not isinstance(number, str) or number not in directory or not isinstance(task,str) or not 0 < len(task.strip()) <= 8000:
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
            from . import assertions, coordination, team_budget
            from .thread_store import writer
            security.deny_if(name=='followup_task' and 'delegate' not in allowed, '同步派工未启用')
            with writer(project) as db:
                active = coordination.active_job(db,target,reconcile_project=project)
                if not active and name=='delegate':
                    prior = team_budget.previous_job(db,target,task)
                    if prior:
                        return tool_errors.Failure('duplicate_task',f'{number} 本轮已有相同分析任务，未重复执行',
                                                   stage=number,id=prior['id'],state=prior['state'])
            if name=='followup_task' and (args.get('id') or args.get('revision')):
                if not active or active['id']!=args.get('id'):
                    raise contracts.InvalidArguments('任务已结束或编号不匹配，未发起新任务')
            if active and name=='followup_task':
                from .mailbox import send
                return send(project,stage,dict(stage=number,message=task),directory,active['id'],args.get('revision'))
            if active:
                return tool_errors.Failure('busy',f'{number} 已有后台任务，未重复派工',stage=number,
                                           id=active['id'],state=active['state'])
            if name=='followup_task':
                from reda.core.locks import agent_lock, Busy
                try:
                    with agent_lock(project,target):
                        pass
                except Busy:
                    from .mailbox import send
                    return send(project,stage,dict(stage=number,message=task),directory)
                for agent in (stage,target):
                    security.authorize(project,agent,'dispatch','delegate',args)
            worker = wake(target,task)
            steps = worker.get('steps',[])
            evidence = dict(dispatch_id=worker.get('dispatch_id'),delivery=coordination.delivery(project,target),
                            observed=sorted(assertions.observed(steps)),
                            operation_targets={k:assertions.targets(steps,k) for k in ('读取','保存')},
                            check_results=assertions.check_results(steps))
            from reda.model.recall import brief
            context['shared'] = brief(stage_tools.shared.operate(project,stage),task,snapshot=snapshot)
            if worker.get('status')=='unverified':
                reason = worker.get('reason')
                code = reason if reason in tool_errors.STOP or reason=='busy' else 'dispatch_failed'
                if code in ('approval_required','input_required'):
                    last = (worker.get('steps') or [{}])[-1]
                    operation = last.get('tool') if last.get('code')==code else None
                    label = '等待你答复' if code=='input_required' else '等待审批'
                    detail = ' · '+operation if operation else ''
                    return tool_errors.Failure(code,f'{number} {title}{detail} {label}',stage=number,
                                               operation=operation,stage_key=target,**evidence)
                saved = evidence['operation_targets']['保存']
                detail = '，已保存 '+ '、'.join(saved)[:240]+'，请保留现有文件' if saved else ''
                failure = tool_errors.Failure(code,f'{number} {title} 未完成'+detail,stage=number,
                                              cause=reason,stage_key=target,**evidence)
                if code=='dispatch_failed':
                    from .turn_diagnostics import dispatch_detail
                    hint = dispatch_detail(reason,steps,evidence)
                    if hint:
                        failure['hint'] = hint
                return failure
            # Preserve a bounded finding for the parent chat without nesting the
            # worker's raw transcript (including code fences) in its answer.
            drc = next((s for s in reversed(steps) if s['tool']=='check_drc'),None)
            details = {}
            if drc and drc['status']=='failed':
                proof = drc['result'].get('evidence') or {}
                if proof.get('check')=='P8-drc' and proof.get('status')=='fail':
                    details['drc'] = dict(total=proof['totalCount'],
                                          examples=[v['errorType'][:80] for v in proof['violations'][:3]])
            return {'stage':number,'name':title,'stage_key':target,'provider':worker['provider'],
                    **evidence, **details,
                    'answer':worker['answer'].split('\n\n执行回执\n')[0][:900]}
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
        if name=='prepare_design' and 'query_detail' in allowed:
            return stage_tools.execute(project,stage,name,args,pages=pages)
        if name in ('board_query','read_input','pcb_quality'):
            return stage_tools.execute(project,stage,name,args,snapshot=snapshot,pages=pages)
        if name in ('move_candidate','pcb_build'):
            return stage_tools.execute(project,stage,name,args,snapshot=snapshot)
        if name in ('publish_record','request_change'):
            from .advice import check_args
            check_args('\n'.join(args.get(k,'') for k in ('value','evidence','reason')),
                       context,control.steps if control else ())
        if name=='publish_record':
            # Only use locators already disclosed to this stage. The database
            # still checks uniqueness inside the write transaction.
            visible = context.get('shared',{})
            key = args['key']
            if (any(row['key']==key for row in visible.get('records',[])) or
                    any(row[0]==key for row in visible.get('record_index',{}).get('heads',[]))):
                raise stage_tools.shared.RecordExists(f'本轮已有记录 {key}，未重复发布')
        if name=='request_change' and (target:=context.get('_revision')):
            if args['key']!=target['key'] or args['version']!=target['version']:
                raise contracts.InvalidArguments(f"本轮修订对象是 {target['key']} v{target['version']}，未提交其他变更")
        shared_write = name in contracts.SHARED and name not in ('lookup_record','shared_status')
        if shared_write:
            turn_id = control.turn_id if name=='request_change' and control is not None else None
            receipt = stage_tools.execute(project,stage,name,args,snapshot=snapshot,turn_id=turn_id,
                                          revision=context.get('_revision'))
        elif name=='verify_fabrication':
            receipt = stage_tools.execute(project,stage,name,args,snapshot=snapshot)
        else:
            receipt = stage_tools.execute(project,stage,name,args)
        if name.startswith('check_'):
            for field in ('status','requires','evidence'):
                context.pop(field,None)
            context.update(receipt)
        elif shared_write:
            from reda.model.recall import brief
            view = stage_tools.shared.operate(project,stage)
            context['shared'] = brief(view, str(args.get('key') or args.get('id') or ''),snapshot=snapshot)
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
