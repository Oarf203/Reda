"""Explain the current thread's typed receipts without dispatching another task."""
import re

from . import assertions


_QUESTION = re.compile(
    r'(?:请问|请解释一下|解释一下)?(?P<stage>P[0-9]+)?(?:你|它|这|刚才|上轮|刚刚|这里|就|现在){0,4}'
    r'(?:(?:为什么|为何|怎么|为啥|咋|是怎么)(?:你|一直|又|还|在|总是|老是|会|要|就|老|反复|频繁|重新|全是|总){0,5}'
    r'(?:重复(?:调用|执行|请求|操作|查|读取)|复用|卡(?:在|死|住)?|停(?:在|了|住)|没(?:有)?(?:完成|回执|写入|保存|进展|生成)|没做完|未完成|报错|失败)'
    r'(?:了|的|呢|啊|嘛|吗|呀|第[一二三四五六七八九十0-9]+步|没有回执|这一步|工具|一直|不动|调用|这个|结果|上一步|回事){0,6}'
    r'|(?:一直|又|总是|在|还在|反复|重复)*(?:复用|重复调用|重复执行)(?:了|第[一二三四五六七八九十0-9]+步|工具|上一步|这个|的结果)*(?:干什么|干嘛|做什么|有什么用|是为什么|是怎么回事|是什么意思|了)'
    r'|(?:现在|到底|这是|还)?在干(?:什么|嘛)|(?:卡住|卡死|卡在没有回执|不动|没反应)(?:了|是为什么|怎么回事|是什么原因)*'
    r'|(?:回执(?:在|去)?哪[里儿]看|(?:在|去)?哪[里儿]看回执|回执在哪[里儿]?|怎么(?:又)?没有回执))'
    r'(?:啊|呢|呀|嘛|吗)?',re.I)
_CAUSES = {
    'no_progress':'连续操作没有获得新证据，系统停止了这轮任务',
    'missing_receipt':'回复中有操作完成的表述，但本轮没有对应的成功记录，原回复被回执校验拦下',
    'invalid_arguments':'工具参数未通过校验',
    'protocol_mismatch':'工具调用格式未通过校验',
    'model_error':'后续模型请求中断',
    'approval_required':'这次操作当时需要授权，当前是否仍待处理请查看审批卡片或安全中心',
    'review_conflict':'当时的答复与文档签认记录不一致，已按实际工序状态更正',
    'input_required':'正在等待你的答复',
    'write_failed':'写入未确认，请先核对文件',
    'record_exists':'同编号记录已经存在，需要按版本提出变更',
    'budget_limit':'已达到本轮预算上限',
    'duplicate_call':'重复操作已被拦截',
}


def question_kind(question):
    if not isinstance(question,str) or len(question)>96:
        return None
    text = re.sub(r'[\s？?。！!，,、：:]','',question)
    return _QUESTION.fullmatch(text)


def reuse_text(steps):
    hits = {}
    for i,step in enumerate(steps,1):
        src = step.get('reused_from')
        if (step.get('reused') and type(src) is int and 0<src<i
                and steps[src-1].get('tool')==step.get('tool')):
            hits[src] = hits.get(src,0)+1
    if not hits:
        return ''
    src = max(hits,key=hits.get)
    name = steps[src-1]['tool']
    label = {'shared_status':'共享记录清单','lookup_record':'共享记录正文',
             'engineering_progress':'工程进度','engineering_decide':'项目复核',
             'workflow_plan':'需求规划','read_input':'输入文件'}.get(name,'查询结果')
    detail = f'模型又请求了同一份{label}。Reda 沿用了第 {src} 步的结果 {hits[src]} 次，未获得新证据。'
    if name=='shared_status':
        detail += '列清单只能看到有哪些记录，不能生成文件。'
    return detail


def _missing(data):
    names = data.get('delivery',{}).get('missing',[])
    safe = [v for v in names[:4] if isinstance(v,str) and re.fullmatch(r'[\w./-]{1,120}',v)]
    if not safe:
        return ''
    docs = [v for v in safe if not v.startswith('reviews/')]
    detail = '当时还缺少 '+'、'.join(docs)+'。' if docs else ''
    if len(docs)<len(safe):
        detail += '文档准备好后，还需在工序中进行人工评审。'
    return detail


def dispatch_detail(reason,steps,evidence):
    """Never splice untrusted model prose into a parent failure message."""
    cause = _CAUSES.get(reason)
    lines = [cause+'。'] if cause else []
    if reason=='no_progress':
        lines.append(reuse_text(steps))
    if 'spec.md' in evidence.get('operation_targets',{}).get('读取',[]):
        lines.append('已读到 spec.md。')
    lines.append(_missing(evidence))
    return ''.join(lines)


def explain(question, turns, stage, display=None):
    if turns and isinstance(question,str) and re.fullmatch(
            r'[。.…？?！!]+|(?:为什么|为何|怎么)(?:又|还|一直|卡在|显示|在|要|需要|是)*(?:待审批|等待审批|审批|没有派工)[了呢？?。！!]*',
            question.strip()):
        from .action_claims import HINTS, history_flag
        prior = turns[-1]
        kind = prior.get('outcome',{}).get('unsupported_action')
        if not kind:
            kind = {'unverified_approval':'approval','unverified_dispatch':'dispatch'}.get(history_flag(prior))
        if kind in HINTS:
            return f"刚才第 {prior['id']} 轮的记录显示，"+HINTS[kind]+' 没有自动重试原问题。'
        if prior.get('outcome',{}).get('reason')=='approval_required':
            return f"第 {prior['id']} 轮曾在执行前暂停。"+_CAUSES['approval_required']+'。'
    match = question_kind(question)
    if not match:
        return None
    text = match[0]
    number = (match['stage'] or '').upper()
    rows = [t for t in reversed(turns) if t.get('steps') or t.get('outcome',{}).get('reason')]
    if number and stage=='project':
        rows = [t for t in rows if any(s.get('tool') in ('delegate','followup_task')
                and s['result'].get('stage')==number for s in t.get('steps',[]))]
    elif number and display and number!=display:
        rows = []
    if '复用' in text or '重复' in text:
        rows = [t for t in rows if reuse_text(t.get('steps',[])) or
                t.get('outcome',{}).get('reason')=='duplicate_call' or any(
                s.get('tool') in ('delegate','followup_task') and s['result'].get('cause')=='no_progress'
                for s in t.get('steps',[]))]
    if not rows:
        return '当前这段对话里没有匹配的操作记录，无法确认当时的原因。可展开对应回复下方的「工具调用」，或在「设计工具」中查看时间线。'
    turn = rows[0]
    steps = turn.get('steps',[])
    reason = turn.get('outcome',{}).get('reason')
    if action := turn.get('outcome',{}).get('unsupported_action'):
        from .action_claims import HINTS
        if action in HINTS:
            return f"第 {turn['id']} 轮的记录显示，"+HINTS[action]
    delegate = next((s['result'] for s in reversed(steps) if s.get('tool') in ('delegate','followup_task')
                     and (not number or s['result'].get('stage')==number)),None)
    lines = [f"第 {turn['id']} 轮" + ('的工序回执显示，' if delegate else '的记录显示，')]
    if delegate:
        reason = delegate.get('cause') or delegate.get('code') or reason
        lines.append(dispatch_detail(reason,[],delegate) or '派工已有回执，是否通过还要看同版签认。')
    else:
        detail = reuse_text(steps)
        lines.append(detail)
        if reason=='no_progress' and detail:
            lines.append('系统随后停止了这一轮。')
        elif reason in _CAUSES:
            lines.append(_CAUSES[reason]+'。')
        if not detail and reason not in _CAUSES:
            lines.append(f'共有 {len(steps)} 条工具回执。')
        if any(s.get('tool')=='engineering_search' and s.get('code')=='invalid_arguments' for s in steps):
            lines.append('其中一次工程检索的参数不符合工具声明。')
        if any(s.get('tool') in ('lookup_record','read_input') and
               (s.get('result',{}).get('key')=='spec.md' or 'spec.md' in s.get('targets',[]))
               and s.get('status')=='completed' for s in steps):
            lines.append('读到的是 spec.md。')
        if '保存' not in assertions.observed(steps):
            if stage=='P1' and not any(s.get('tool') in ('publish_record','reference_select') for s in steps):
                lines.append('这一轮没有发起生成 refs/refs.md 的操作。')
            else:
                lines.append('这一轮没有成功的保存回执。')
    if '回执' in text:
        lines.append('展开该轮回复下方的「工具调用」就能看到每一步，也可以在「设计工具」中查看时间线。')
    return ''.join(lines)
