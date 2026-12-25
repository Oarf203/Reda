"""Local clarification and recovery from typed observations, never from rejected prose."""
import json
import re

from reda.model import tool_registry


_SIMPLE = re.compile(
    r'(?:请)?(?:帮我|给我|我想要?|我需要)?(?:设计|制作|做|要)?(?:一[块个张]|[1１]块)?'
    r'(?P<layers>(?:[1-9]\d?|[一二三四五六七八九十]{1,3})层)?(?:的)?'
    r'(?:开发板|控制板|核心板|电路板|PCB板?)', re.I)
_QUESTIONS = {
    'function':'这块板主要用来做什么？需要哪些功能或接口？',
    'input_v':'打算怎么供电？知道输入电压或范围的话，也请告诉我。',
    'board_mm':'板子有尺寸、安装孔或接口位置限制吗？',
    'runtime':'只在接电时工作，还是拔线后也要工作？',
    'cost_cny':'单板预算是多少？预计做多少块？',
    'pricing':'预算包含电路板和焊接吗？预计做多少块？',
    'isolation':'输入和输出之间是否需要电气隔离？',
}


def _text(text):
    return text.strip().rstrip('。！!').strip() if isinstance(text,str) else ''


def matches_plan(question,call,step):
    """Bind pending questions to the real user input, not a model example or invented brief."""
    name, args = call
    if not question or step.get('reused') or step.get('truncated'):
        return False
    if name=='workflow_plan' and step['status']=='completed':
        return _text(args.get('text')) == _text(question)
    if name=='engineering_decide' and step['status']=='DRAFT' and step['result'].get('mode')=='wish':
        body = json.loads(args['params']) if isinstance(args.get('params'),str) else args.get('params',args)
        return (body.get('mode')=='wish' and not body.get('example') and not body.get('answers')
                and _text(body.get('text'))==_text(question))
    return False


def _questions(step):
    data = step['result']
    key = 'next_questions' if step['tool']=='workflow_plan' else 'questions'
    questions = []
    for item in data.get(key,[])[:3]:
        field = item.get('field') if isinstance(item,dict) else None
        if not isinstance(field,str) or field not in _QUESTIONS or not item.get('question'):
            break  # never jump past a higher-priority question we cannot safely render
        if _QUESTIONS[field] not in questions:
            questions.append(_QUESTIONS[field])
    return '\n'.join(f'{i}. {text}' for i,text in enumerate(questions,1))


def clarification(question,context,steps):
    match = _SIMPLE.fullmatch(_text(question).replace(' ',''))
    if (not match or not steps[-1].get('matches_question')
            or any(s.get('code')!='invalid_arguments' for s in steps[:-1])
            or any(context.get(k) for k in ('drawing','current_draft','handoff','checkpoint','late_receipts'))
            or any(v!='pending' for v in context.get('progress',{}).values())
            or any(context.get('shared',{}).get(k) for k in ('records','record_count','changes','open_change_count'))):
        return None
    questions = _questions(steps[-1])
    if not questions:
        return None
    known = f"你希望做的是{match['layers']}板。" if match['layers'] else ''
    return known+'先确认一下需求，不确定的可以说“待定”：\n'+questions


def argument_hint(step,allowed):
    name = step['tool']
    if step.get('code')!='invalid_arguments' or name not in allowed:
        return ''
    fields = tool_registry.TOOLS[name].fields
    form = ('许愿参数示例：{"mode":"wish","text":"用户原话"}，text 换成实际原话，勿与 params 混用。'
            if name=='engineering_decide' else f'只用声明字段：{fields or "无参数"}。')
    return f'\n{name} 参数无效。{form}只允许一次更正，缺少依据时直接询问，不要重发已执行的操作。'


def repeated_error(steps,base):
    errors = [s['tool'] for s in steps if s.get('code')=='invalid_arguments']
    return any(s.get('code')=='invalid_arguments' and errors.count(s['tool'])>1 for s in steps[base:])


def fallback(result,steps):
    if result.get('reason') not in ('protocol_mismatch','invalid_arguments','no_progress','budget_limit'):
        return
    plan = next((s for s in reversed(steps) if s['tool'] in ('workflow_plan','engineering_decide')
                 and s['status']!='error'),None)
    if plan and plan.get('matches_question') and plan['status'] in ('completed','DRAFT'):
        questions = _questions(plan)
        if questions:
            result['answer'] = '本轮需求规划留下了以下待确认项：\n'+questions+'\n\n'+result['answer']
            return
    if result.get('reason')=='protocol_mismatch':
        saved = [str(i) for i,s in enumerate(steps,1)
                 if s['tool']=='publish_record' and s['status']=='completed']
        if saved:
            result['answer'] = '第 '+'、'.join(saved)+' 步已有保存回执，请勿重复写入。\n'+result['answer']
        elif any(s['status'] in ('completed','proposed','DRAFT','pass','passed') for s in steps):
            result['answer'] = '此前的执行回执已保留，请先核对下方记录。\n'+result['answer']


_TYPES = {str:'string',list:'array',bool:'boolean',int:'integer',float:'number',dict:'object',type(None):'null'}
_ENUMS = {'mode':('native','text'),
          'reason':('text_format','native_format','batch_overflow','mixed','invalid_arguments'),
          'shape':('dsml','xml','json_like','other','structured','empty')}


def safe_diagnostic(detail):
    """Whitelist both keys and values on database write and timeline read."""
    if not isinstance(detail,dict):
        return {}
    safe = {k:detail[k] for k,values in _ENUMS.items() if detail.get(k) in values}
    for k in ('step','extra'):
        if type(detail.get(k)) is int and 0<=detail[k]<=100000:
            safe[k] = detail[k]
    name = detail.get('tool')
    if isinstance(name,str) and name in tool_registry.TOOLS:
        safe['tool'] = name
        schema = tool_registry.parameters(name)
        missing,types = detail.get('missing'),detail.get('types')
        if isinstance(missing,list):
            safe['missing'] = [k for k in schema['required'] if k in missing]
        if isinstance(types,dict):
            safe['types'] = {k:types[k] for k in schema['properties'] if types.get(k) in _TYPES.values()}
    return safe


def diagnostic(native,reason,step,*,text='',call=None):
    detail = dict(mode='native' if native else 'text',reason=reason,step=step)
    if call:
        name,args = call
        schema = tool_registry.parameters(name)
        fields = schema['properties']
        detail.update(tool=name,shape='structured',missing=sorted(set(schema['required'])-args.keys()),
                      extra=len(args.keys()-fields.keys()),types={k:_TYPES.get(type(args[k])) for k in fields if k in args})
    else:
        detail['shape'] = ('dsml' if re.search(r'[|｜]\s*DSML',text,re.I) else 'xml' if '<' in text
                           else 'json_like' if '{' in text else 'other' if text.strip() else 'empty')
    return detail
