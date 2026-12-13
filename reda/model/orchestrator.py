"""Bounded, synchronous dispatch through each stage's own conversation."""
import json
import time

from reda.model import stage_tools
from reda.pipeline import stages


def respond(project, stage, context, infer, wake, *, readonly=False, profile=None):
    profile = profile or {}
    native = profile.get('tool_mode') == 'native'
    limit = int(profile.get('max_tools') or 12)
    deadline = time.monotonic() + int(profile.get('max_seconds') or 300)
    tokens, token_limit = 0, int(profile.get('max_tokens_total') or 0)
    spent, ceiling = 0.0, profile.get('max_cost',0)
    priced = {'input_price','output_price'} <= profile.keys()
    measured = True
    from reda.core import security
    master = stage == 'project'
    from reda.model.library import preferences
    disabled = preferences(project,stage)['disabled']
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
            allowed = ('read_input','lookup_record','shared_status','find_lessons','memory_search','board_query')
            allowed += tuple(t for t in context['capabilities']['tools'] if t.startswith('verify_'))
            context['capabilities']['tools'] = [t for t in allowed if t not in disabled]
            context['capabilities']['arguments'] = {k:v for k,v in context['capabilities']['arguments'].items() if k in allowed}
        guide = '需要读取输入或执行检查时，仅返回 {"tool":"工具名","args":{}}。read_input 参数为 file。只使用 capabilities 中的工具。'
    guide += ' 需查细节可用 memory_search，args 为 kind(records/changes/notes/turns), query, offset(默认0)。记录原文可用 lookup_record，args 为 key 和可选 version。'
    guide += ' 历史问答按消息编号查询：memory_search 的 kind=turns，id 为整数，offset 为字符偏移。以当前生效版本为准，历史摘录仅作追溯。'
    if disabled:
        guide += ' 以下工具已停用，不得调用：' + '、'.join(disabled)
    receipts, wire, seen = [], [], set()
    if native:
        from reda.model.library import MASTER
        names = MASTER if master else [*context['capabilities']['tools'],'memory_search']
        context['_allowed'] = sorted(set(names)-set(disabled))
        guide = '使用已声明的函数，每步调用一个。按 stage_directory 显示编号派工。历史只作参考，以当前生效记录为准。'
    for index in range(limit+1):
        security.checkpoint()
        final = index == limit
        if index and time.monotonic() >= deadline:
            result['answer'] = '已达到运行时间上限。'
            break
        if native:
            context = {**context, '_wire':list(wire)}
            if final: context['_allowed'] = []
        result = dict(infer(context, '请根据已有回执给出最终文字答复。' if final else guide))
        security.checkpoint()
        usage = result.get('usage') or {}
        cost = usage.get('total')
        if cost is None and usage.get('prompt') is not None and usage.get('completion') is not None:
            cost = usage['prompt'] + usage['completion']
        tokens += cost or 0
        measured = measured and cost is not None
        if usage.get('prompt') is None or usage.get('completion') is None:
            priced = False
        if priced:
            spent += (usage['prompt']*profile['input_price'] + usage['completion']*profile['output_price']) / 1_000_000
        if usage:
            result['usage'] = dict(usage,run_tokens=tokens if measured else None,estimated_cost=spent if priced else None)
        if result.get('data_scope')=='question':
            break
        call = result.pop('call', None) if native else stage_tools.request_from(result['answer'])
        assistant = result.pop('assistant',None)
        if call is None:
            break
        if time.monotonic() >= deadline:
            result['answer'] = '已达到运行时间上限。'
            break
        if ceiling and (not priced or spent >= ceiling):
            result['answer'] = '已达到费用预算。' if priced else '未上报计费用量，已停止。'
            break
        if token_limit and (cost is None or tokens >= token_limit):
            result['answer'] = '未上报完整用量，已停止。' if cost is None else '已达到 Token 预算。'
            break
        if final:
            result['answer'] = '本轮工具调用额度已用完。'
            break
        name, args = call
        signature = json.dumps([name,args],sort_keys=True)
        if signature in seen:
            result['answer'] = '检测到重复调用，已停止：'+name
            break
        seen.add(signature)
        try:
            if name in preferences(project,stage)['disabled']:
                raise ValueError('此代理已停用该插件')
            if result.get('data_scope')=='stage' and name in ('memory_search','delegate','delegate_background'):
                raise ValueError('当前外发范围不允许查询历史或跨代理取回对话')
            security.checkpoint()
            if master or name=='memory_search':
                security.authorize(project,stage,security.classify(name),name,args)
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
                security.authorize(project,target,'dispatch',name,args)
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
        from reda.engine.operations import record
        record(project,stage,'tool',dict(name=name,status=receipt.get('status',receipt.get('state',
               'error' if 'error' in receipt else 'completed')) if isinstance(receipt,dict) else 'completed'))
        if native:
            content=json.dumps(receipt,ensure_ascii=False)
            if len(content)>2200:
                content=json.dumps({'truncated':True,'excerpt':content[:1900]},ensure_ascii=False)
            wire.extend([assistant,dict(role='tool',tool_call_id=assistant['tool_calls'][0]['id'],
                                        content=content)])
        # Put the latest receipts first so the provider's context cap preserves them.
        context = {'receipts':[json.dumps(r,ensure_ascii=False)[:2200] for r in reversed(receipts)], **{k:v for k,v in context.items() if k!='receipts'}}
    if receipts:
        result['answer'] += '\n\n执行回执\n' + '\n'.join(json.dumps(r,ensure_ascii=False)[:2200] for r in receipts)
    return result
