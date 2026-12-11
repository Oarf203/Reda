"""Bounded, synchronous dispatch through each stage's own conversation."""
import json

from reda.model import stage_tools
from reda.pipeline import stages


def respond(project, stage, context, infer, wake):
    master = stage == 'project'
    if master:
        context['stages'] = {s: stage_tools.catalog(s,project)['plugin'] for s in stages.catalog.ids(project)}
        context['stage_directory'] = {s: stages.catalog.label(s,project)+' '+stages.card_for(project,s)['name'] for s in stages.catalog.ids(project)}
        guide = '用户使用展示编号，请按 stage_directory 的键派工。需要派工时仅返回 {"tool":"delegate","args":{"stage":"P8","task":"具体任务"}}。按回执继续或向用户汇总。'
    else:
        context['capabilities'] = stage_tools.catalog(stage,project)
        guide = '需要读取输入或执行检查时，仅返回 {"tool":"工具名","args":{}}。read_input 参数为 file。只使用 capabilities 中的工具。'
    guide += ' 需查细节可用 memory_search，args 为 kind(records/changes/notes/turns), query, offset(默认0)。记录原文可用 lookup_record，args 为 key 和可选 version。'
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
                target, task = args.get('stage'), args.get('task')
                if name != 'delegate' or target not in stages.catalog.ids(project) or not isinstance(task,str) or not 0 < len(task.strip()) <= 8000:
                    raise ValueError('无效的工序派单')
                if stages.read_stage(project,target)['status'] == 'skipped':
                    raise ValueError(f'{target} 已跳过')
                worker = wake(target,task)
                receipt = {'stage':target,'provider':worker['provider'],'answer':worker['answer'][:2000]}
            else:
                receipt = stage_tools.execute(project,stage,name,args)
        except (OSError,ValueError) as error:
            receipt = {'error':str(error)[:500]}
        receipts.append({'tool':name,'result':receipt})
        # Put the latest receipts first so the provider's context cap preserves them.
        context = {'receipts':[json.dumps(r,ensure_ascii=False)[:2200] for r in receipts], **{k:v for k,v in context.items() if k!='receipts'}}
    if receipts:
        result['answer'] += '\n\n执行回执\n' + '\n'.join(json.dumps(r,ensure_ascii=False)[:2200] for r in receipts)
    return result
