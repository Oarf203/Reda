"""Local clarification and recovery from typed observations, never from rejected prose."""
import json
import re

from reda.model import tool_registry
from .contract_errors import CALC_ERRORS, HINTS, repeated_calculation


def explanation(question,turns,stage='project',display=None):
    """Self-contained failure questions never require an engineering preflight."""
    from .turn_diagnostics import explain
    detail = explain(question,turns,stage,display)
    if detail:
        return dict(provider='Reda',model='本地诊断',answer=detail)
    text = re.sub(r'[\s？?。！!，,]','',question) if isinstance(question,str) else ''
    if not re.fullmatch(r'(?:请问|请解释一下|解释一下)?(?:为什么|为何|怎么|什么原因)?(?:会|总是|经常|频繁|一直)*'
                        r'(?:工具请求格式无效|工具调用格式错误|模型请求中断|请求中断)'
                        r'(?:(?:和|、|以及)(?:模型)?请求中断)?'
                        r'(?:发生得很频繁|这么频繁|是什么原因|是怎么回事|怎么办|怎么解决|了)?',text):
        return None
    parts = []
    if '格式' in text:
        parts.append('工具请求格式无效表示模型给出的调用没有通过协议校验。常见情况有说明文字夹着 JSON、参数结构错误或一次给出多条指令。被拒绝的指令没有执行，之前的回执仍然有效。')
    if '中断' in text:
        from .request_errors import RequestFailure, diagnostic
        detail = next((t['outcome']['request_error'] for t in reversed(turns)
                       if isinstance(t.get('outcome',{}).get('request_error'),dict)),{})
        code = detail.get('code')
        if isinstance(code,str):
            summary = diagnostic(RequestFailure(code,'',status=detail.get('http_status')))['summary']
            parts.append('本段最近一次记录的模型中断原因是'+summary+'。')
        else:
            parts.append('模型请求中断表示没有收到可用的完整回复。可能是超时、接口拒绝或流式回复提前结束。本段没有足够的诊断记录确定具体原因。')
    return dict(provider='Reda',model='本地诊断',answer='\n'.join(parts)+'\n可在时间线查看每次失败、纠正和重试的记录。')


_LAYERS = r'(?P<layers>(?:[1-9]\d?|[一二三四五六七八九十]{1,3})层)'
_SIMPLE = re.compile(
    r'(?:请)?(?:帮我|给我|我想要?|我需要)?(?:设计|制作|做|要)?(?:一[块个张]|[1１]块)?'
    rf'{_LAYERS}?的?'
    r'(?:开发板|控制板|核心板|电路板|PCB板?)', re.I)
# A single board request can name the application after the stackup.
_APPLICATION = re.compile(
    rf'(?:我想要|我需要|我想做)[一1１]块(?:高速|高频)?{_LAYERS}(?:PCB)?板的'
    r'(?P<purpose>[\u4e00-\u9fffA-Za-z0-9-]{0,16}(?:控制器|采集卡|传感器|飞控|模块|网关|终端|电源|主板|控制板))', re.I)
_MORE_WORK = re.compile(r'请|再|并|还|同时|顺便|直接|帮|查|画|绘|生成|设计|选型|推荐|保存|派给|对比|比较')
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
    if not question or step.get('truncated'):
        return False
    # A verified, same-revision plan from the preceding turn has a fresh
    # argument binding here. Compare it to this question, never the old one.
    if step.get('reused') and not (name=='workflow_plan' and step.get('reused_from_turn')):
        return False
    if name=='workflow_plan' and step['status']=='completed':
        return _text(args.get('text')) == _text(question)
    if name=='engineering_decide' and step['status']=='DRAFT' and step['result'].get('mode')=='wish':
        body = json.loads(args['params']) if isinstance(args.get('params'),str) else args.get('params',args)
        return (body.get('mode')=='wish' and not body.get('example') and not body.get('answers')
                and _text(body.get('text'))==_text(question))
    return False


def _questions(step, *, application=False):
    return '\n'.join(f"{i}. {q['question']}" for i,q in enumerate(items(step,application=application),1))


def items(step, *, application=False):
    data = step['result']
    key = 'next_questions' if step['tool']=='workflow_plan' else 'questions'
    questions = []
    for item in data.get(key,[])[:3]:
        field = item.get('field') if isinstance(item,dict) else None
        if not isinstance(field,str) or field not in _QUESTIONS or not item.get('question'):
            break  # never jump past a higher-priority question we cannot safely render
        text = _QUESTIONS[field]
        if application and field=='function':
            text = '除了已说明的用途，还需要哪些具体功能、接口或工作模式？'
        if any(q['field']==field for q in questions):
            continue
        row = dict(question=text,field=field,impact=item.get('impact','')[:180])
        options = {'runtime':['仅接电使用','拔线后也要工作'],'isolation':['需要隔离','无需隔离']}
        if field in options:
            row['options'] = [dict(label=value) for value in options[field]]
        questions.append(row)
    return questions


def clarification(question,context,steps):
    text = _text(question).replace(' ','')
    application = _APPLICATION.fullmatch(text)
    if application and _MORE_WORK.search(application['purpose']):
        return None
    match = application or _SIMPLE.fullmatch(text)
    if (not match or not steps[-1].get('matches_question')
            or any(s.get('code')!='invalid_arguments' for s in steps[:-1])
            or any(context.get(k) for k in ('drawing','current_draft','handoff','checkpoint','late_receipts'))
            or any(v!='pending' for v in context.get('progress',{}).values())
            or any(context.get('shared',{}).get(k) for k in ('records','record_count','changes','open_change_count'))):
        return None
    questions = _questions(steps[-1],application=bool(application))
    if not questions:
        return None
    known = f"你希望做的是{match['layers']}板。" if match['layers'] else ''
    # Keep the first planning turn bounded. Open questions become the research
    # brief, without a premature question card or a second model request.
    if research := next((doc for doc in context.get('review_documents',[]) if doc.get('handoff_to')),None):
        return (known+'先在「'+research['stage']+' 调研和可行性分析」比较可选方案、功能接口、供电电压和尺寸限制。'
                '报告直接交给需求确认，届时再集中回答关键问题、一次核对两份文档。')
    return known+'先确认一下需求，不确定的可以说“待定”：\n'+questions


def argument_hint(step,allowed):
    name = step['tool']
    if step.get('code')!='invalid_arguments' or name not in allowed:
        return ''
    if name=='ask_user_question':
        return ('\n上次提问未展示。请仅更正一次，用 questions 数组，每次最多 4 项，每项只填 question，'
                '可附 2–4 个不同的 options，省略 recommended 与 reason。勿重问 user_inputs 或重做项目复核。')
    fields = tool_registry.TOOLS[name].fields
    form = ('所有输入都与 mode 同级。许愿用 {"mode":"wish","text":"用户原话"}，'
            '预审用 {"mode":"knowledge","design":{"text":"用户原话"}}，text 换成实际原话。'
            if name=='engineering_decide' else f'只用声明字段：{fields or "无参数"}。')
    return f'\n{name} 参数无效。{form}只允许一次更正，缺少依据时直接询问，不要重发已执行的操作。'


def repeated_error(steps,base):
    errors = [s['tool'] for s in steps if s.get('code')=='invalid_arguments']
    return any(s.get('code')=='invalid_arguments' and errors.count(s['tool'])>1 for s in steps[base:])


def calculation_hint(steps,allowed):
    if not (code:=repeated_calculation(steps)):
        return ''
    hint = '\n连续两次计算出现同类错误。'+HINTS[code]+'保留已成功的值，不要重复失败参数。'
    if 'engineering_sweep' in allowed:
        hint += '多工况改用 engineering_sweep，提供 formula、bounds、cases。独立分压用 divider 和精确分数目标。'
    return hint+'条件不足时列出缺项。'


def correction_menu(allowed,steps=(),*,revision=False,question=''):
    """Keep a single-call recovery focused. Never grant a tool missing from the permitted menu."""
    from .activation import FAMILIES
    common = {'ask_user_question','read_input','shared_status','lookup_record','publish_record',
              'request_change','find_devices','query_detail','prepare_design','engineering_sweep',
              'engineering_compare','engineering_search','workflow_plan','activate_tools','delegate','resume_change'}
    if revision:
        common = {'request_change','read_input','lookup_record','ask_user_question'}
    elif steps and parts_ready(steps):
        common = {'prepare_design','ask_user_question','lookup_record','read_input'}
    else:
        for prefix,pattern in FAMILIES.values():
            if (steps and steps[-1]['tool'].startswith(prefix)) or re.search(pattern,question,re.I):
                common.update(n for n in allowed if n.startswith(prefix))
        common.update(n for n in allowed if n in question)
    for step in steps:
        if step['tool']=='activate_tools' and step['status']=='completed':
            common.update(step['result'].get('tools',()))
    return [name for name in allowed if name in common] or allowed


def _drawing_summary(project,steps,inherited):
    """A published drawing can outlive the assistant turn. Never repeat a write here."""
    from .turn_evidence import digest, fresh
    from reda.pipeline.progress import reviewed_states
    from reda.schematic import workflow, draft, registration
    from reda.core import security

    latest = next(((step,data) for _,step,data in reversed(list(fresh(steps,inherited)))
                   if step.get('tool')=='draw_native'),None)
    if latest is None:
        return
    step,data = latest
    if (step.get('status')!='pass' or data.get('status')!='pass' or 'error' in data
            or data.get('scope')!='engineering_schematic' or data.get('level')!='L3'
            or data.get('authorized') is not False or data.get('release')!='BLOCKED'
            or data.get('hardware')!='UNVERIFIED' or not digest(data.get('revision'))):
        return
    retry = '绘图曾返回成功，当前文件或前置条件未能核实。请先重新核对工程版本，勿重复绘制。'
    try:
        if security.denied_actions(project,'P4',{'read'},include_approval=True):
            return retry
        proof = workflow.inspect(project)
        state = reviewed_states(project,through='P4')[-1]
        if (proof['artifacts'][workflow.POINTER]!=data['revision'] or proof['manifest']!=data.get('manifest')
                or proof['level']!='L3' or proof['status']!='pass'
                or any(proof[k]!=data.get(k) for k in ('pages','parts','pins','nets'))):
            return retry
        reg = registration.describe(project,dict(state,current_revision=data['revision']),proof=proof)
    except draft.ERRORS:
        return retry
    summary = (f"原理图已保存，共 {proof['pages']} 页、{proof['parts']} 个器件、"
               f"{proof['pins']} 个引脚、{proof['nets']} 个网络。")
    if reg['state']=='registered':
        return summary+'同版网表检查已登记，无需重复绘图或检查。'
    if state['status']=='skipped':
        return summary+'当前工序已停用。'
    if reg['state']=='checking':
        return summary+'工序仍在检查，请等待本次检查结果。'
    if reg['state']=='disabled':
        return summary+'请核对网表检查插件和工序权限。'
    # A verified replacement invalidates the old registration immediately.
    # That old pass says nothing about checks on the newly published drawing.
    replaced = (state['status']=='blocked' and state.get('scope')=='engineering_schematic'
                and digest(state.get('native_revision')) and state['native_revision']!=data['revision']
                and not state['engineering']['blocked_by'])
    if state['status'] in ('blocked','failed') and not replaced:
        return summary+'网表检查未通过，请查看工序提示并核对前置条件。'
    return retry if reg['state']!='ready' else summary+'请继续网表核对并登记工序，无需重新绘图。'


def research_summary(project,result,steps,inherited):
    from .reference_turn import saved_status
    if status := saved_status(project,steps,inherited):
        # Correct claims about this write without replacing advice or stop diagnostics.
        answer = result['answer']
        if not result.get('reason'):
            claims = (r'交接|(?:移交|交给|交至)\s*(?:了|到)?\s*[「“]?(?:P\d+|需求|下游|下一)'
                      r'|(?:已|未|待|完成)(?:经|同版|联合|人工)*签认|已保存调研报告 refs/refs\.md')
            answer = ''.join(s for s in re.split(r'(?<=[。！？；\n])|(?<=，)(?=建议|需要|请核实|另请)',answer)
                             if not re.search(claims,s))
        result['answer'] = (status+'\n'+answer.strip()).strip()


def parts_ready(steps):
    last = steps[-1]
    return (last['tool']=='query_detail' and last['status']=='completed'
            and last['result'].get('next_action')=='prepare_design')


def fallback(result,steps,*,project=None,stage=None,inherited=0):
    if result.get('reason') not in ('protocol_mismatch','invalid_arguments','no_progress','budget_limit','model_error'):
        return
    if result['reason']=='no_progress' and parts_ready(steps):
        result['answer'] = ('本批候选详情已读完，重复请求已复用。请核对位号要求和逐脚网络，'
                            '资料齐全后用 prepare_design 准备设计。查询编号仅限本轮使用。')
        return
    if stage=='P4' and project is not None:
        drawing = _drawing_summary(project,steps,inherited)
        if drawing:
            result['answer'] = drawing+'\n'+result['answer']
            return
    plan = next((s for s in reversed(steps) if s['tool'] in ('workflow_plan','engineering_decide')
                 and s['status']!='error'),None)
    if plan and plan.get('matches_question') and plan['status'] in ('completed','DRAFT'):
        questions = _questions(plan)
        if questions:
            source = '沿用上轮同版规划，以下问题仍待确认' if plan.get('reused_from_turn') else '本轮需求规划留下了以下待确认项'
            result['answer'] = source+'：\n'+questions+'\n\n'+result['answer']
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
          'reason':('text_format','native_format','native_arguments','draft_arguments','batch_overflow','mixed','invalid_arguments',
                    'call_id','batch_scope',*CALC_ERRORS),
          'shape':('dsml','xml','json_like','other','structured','empty')}


def _diagnostic_schema(name):
    schema = tool_registry.parameters(name)
    # Historical diagnostics may describe the legacy envelope. Keep its type
    # visible on the local timeline without adding it to the model contract.
    if name=='engineering_decide':
        schema['properties']['params'] = {}
    return schema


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
        schema = _diagnostic_schema(name)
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
        schema = _diagnostic_schema(name)
        fields = schema['properties']
        detail.update(tool=name,shape='structured',missing=sorted(set(schema['required'])-args.keys()),
                      extra=len(args.keys()-fields.keys()),types={k:_TYPES.get(type(args[k])) for k in fields if k in args})
    else:
        detail['shape'] = ('dsml' if re.search(r'[|｜]\s*DSML',text,re.I) else 'xml' if '<' in text
                           else 'json_like' if '{' in text else 'other' if text.strip() else 'empty')
    return detail
