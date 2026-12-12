"""Bounded, synchronous dispatch through each stage's own conversation."""
import json

from reda.model import stage_tools
from reda.pipeline import stages


def respond(project, stage, context, infer, wake, *, readonly=False):
    master = stage == 'project'
    if master:
        directory = stages.catalog.directory(project)
        context['stages'] = {number: stage_tools.catalog(key, project)['plugin']
                             for number, (key, _) in directory.items()}
        context['stage_directory'] = {number: title for number, (_, title) in directory.items()}
        progress = context.get('progress', {})
        context['progress'] = {number: progress.get(key) for number, (key, _) in directory.items()}
        guide = '按 stage_directory 当前显示编号派工，P0 是主代理。需要派工时仅返回 {"tool":"delegate","args":{"stage":"P9","task":"具体任务"}}。按回执继续或向用户汇总。'
        guide += ' 用户要求后台只读分析时，用 delegate_background 替代 delegate，参数相同。入队不代表完成。'
    else:
        context['capabilities'] = stage_tools.catalog(stage,project)
        if readonly:
            allowed = ('read_input','lookup_record','shared_status','find_lessons','memory_search')
            allowed += tuple(t for t in context['capabilities']['tools'] if t.startswith('verify_'))
            context['capabilities']['tools'] = list(allowed)
            context['capabilities']['arguments'] = {k:v for k,v in context['capabilities']['arguments'].items() if k in allowed}
        guide = '需要读取输入或执行检查时，仅返回 {"tool":"工具名","args":{}}。read_input 参数为 file。只使用 capabilities 中的工具。'
    guide += ' 需查细节可用 memory_search，args 为 kind(records/changes/notes/turns), query, offset(默认0)。记录原文可用 lookup_record，args 为 key 和可选 version。'
    guide += ' 历史问答按消息编号查询：memory_search 的 kind=turns，id 为整数，offset 为字符偏移。以当前生效版本为准，历史摘录仅作追溯。'
    receipts = []
    for index in range(4):
        final = index == 3
        result = infer(context, '请根据已有回执给出最终文字答复。' if final else guide)
        call = stage_tools.request_from(result['answer'])
        if call is None:
            break
        if final:
            result['answer'] = '本轮工具调用额度已用完。'
            break
        name, args = call
        try:
            if name == 'memory_search':
                from reda.model.recall import retrieve
                receipt = retrieve(project, stage, args)
            elif name == 'lookup_record' and master:
                from reda.pipeline.shared import operate
                receipt = operate(project, stage, name, args)
            elif master:
                number, task = args.get('stage'), args.get('task')
                if name not in ('delegate','delegate_background') or not isinstance(number, str) or number not in directory or not isinstance(task,str) or not 0 < len(task.strip()) <= 8000:
                    raise ValueError('无效的工序派单')
                if directory != stages.catalog.directory(project):
                    raise ValueError('工序顺序已变化，请刷新后重新派单')
                target, title = directory[number]
                if stages.read_stage(project,target)['status'] == 'skipped':
                    raise ValueError(f'{number} {title} 已跳过')
                if name=='delegate_background':
                    from reda.model.jobs import enqueue
                    queued=enqueue(project,target,task)
                    receipt={'stage':number,'name':title,'id':queued['id'],'state':'queued'}
                else:
                    worker = wake(target,task)
                    receipt = {'stage':number,'name':title,'stage_key':target,'provider':worker['provider'],'answer':worker['answer'][:2000]}
            else:
                if readonly and name not in allowed:
                    raise ValueError('后台分析只允许读取')
                receipt = stage_tools.execute(project,stage,name,args)
                if name.startswith('check_'):
                    context = {k:v for k,v in context.items() if k not in ('status','requires','evidence')}
                    context.update(receipt)
                elif name in stage_tools.shared.TOOLS and name not in ('lookup_record','shared_status'):
                    from reda.model.recall import brief
                    view = stage_tools.shared.operate(project,stage)
                    context['shared'] = brief(view, str(args.get('key') or args.get('id') or ''))
        except (OSError,ValueError) as error:
            receipt = {'error':str(error)[:500]}
        receipts.append({'tool':name,'result':receipt})
        # Put the latest receipts first so the provider's context cap preserves them.
        context = {'receipts':[json.dumps(r,ensure_ascii=False)[:2200] for r in reversed(receipts)], **{k:v for k,v in context.items() if k!='receipts'}}
    if receipts:
        result['answer'] += '\n\n执行回执\n' + '\n'.join(json.dumps(r,ensure_ascii=False)[:2200] for r in receipts)
    return result
