"""Distinguish host actions from a provider's account of them. Never grant or retry here."""
import re


# A model can quote the local gate verbatim. Neither the quote nor an old
# checkpoint is a current request. Keep the source transcript unchanged.
_GATE = re.compile(r'(?:待审批|等待审批)\s*[：:·]\s*(?:cloud|local|copy|project|share|check|dispatch|archive|restore|note|snapshot)\b'
                   r'|请在对话卡片或安全中心核对并处理', re.I)
_PENDING = re.compile(r'待审批|等(?:待)?(?:你|您|用户)?(?:的)?审批|需要(?:你|您|用户)?(?:先)?审批'
                      r'|请(?:您|你)?(?:先)?(?:在.{0,18})?(?:点击|点)?(?:批准|审批)(?:此|该|这|后|再|并|$)'
                      r'|approval_required|\bpending approval\b', re.I)
_GRANTED = re.compile(r'(?:已(?:经)?(?:获(?:得)?|取得|完成|通过)?(?:了)?(?:审批|授权|批准)|(?:审批|授权)已(?:经)?(?:通过|完成|生效))')
_QUEUED = re.compile(r'(?:已(?:经)?|成功)(?:被)?(?:加入(?:了)?(?:后台|任务)?队列|入队|排队|进入(?:了)?(?:后台|任务)?队列)'
                     r'|入队成功|(?:任务|状态|state)\s*(?:为|是|=|[：:])?\s*queued\b|\b(?:task|job) (?:has been |is )?queued\b', re.I)
_DISPATCH = re.compile(r'(?:已(?:经)?|成功|刚刚|本轮|我)?(?:向|给)?(?:P[0-9]+\s*)?(?:派了|派发了|委派了|下发了|派给了|安排了.{0,8}任务)'
                       r'|(?:已(?:经)?|成功|刚刚|我把)(?:(?!不|未|没有|无需|停止|取消|建议|计划|准备|需要|将要|再决定)[^，。！？\n]){0,28}?(?:派给|派发|派工|委派|派单|下发任务|安排工序)'
                       r'|(?:派工|派单|派发|委派)成功', re.I)
_STAGE = re.compile(r'(?<![\w/])P[0-9]+(?![\w.-])', re.I|re.ASCII)
_QUALIFIED = re.compile(r'未曾|尚未|还没|没有|并非|无须|无需|不用|不再|不是|不能|不代表|不等于|不确定|无法|尚无|未能|未获|'
                        r'上(?:一)?轮|之前|当时|曾经|历史|此前|如果|假如|建议|计划|准备|打算|示例|比如|例如|已停止|取消|拒绝|是否|^若|'
                        r'通常|一般|可能|这类|不会|禁止|不要|不应|如何|怎么|为什么|为何|仅凭|(?:^|目前|当前)无|[未不]$')
_CLAUSES = re.compile(r'[，,。！!；;\n]')
_REACTION = re.compile(r'[。.…？?！!]+')


def gate_text(text):
    return bool(_GATE.search(text or ''))


def history_text(text):
    """Filter old machine prompts in model context only, including legacy summaries."""
    if not gate_text(text) and not _QUEUED.search(text or ''):
        return text
    lines = []
    for line in text.split('\n'):
        if m := _GATE.search(line):
            line = line[:m.start()]+'（历史操作提示已省略）'
        if _QUEUED.search(line):
            line = '（历史队列状态已省略，当前以任务列表为准）'
        lines.append(line)
    return '\n'.join(lines)


def history_flag(turn):
    """A display-only label. Never turn a transcript into an actionable approval."""
    outcome = turn.get('outcome') or {}
    if outcome.get('reason')=='approval_required':
        return 'approval_record'
    if not outcome.get('reason') and not outcome.get('unsupported_action'):
        if gate_text(turn['answer']):
            return 'unverified_approval'
        if not turn.get('steps') and unsupported(turn['answer'],[]) in ('queue','dispatch'):
            return 'unverified_dispatch'


def recovery_source(turns):
    """Recover the last user's request only if nothing was executed or resumed."""
    if not turns:
        return None
    last = turns[-1]
    if len(turns)>1 and _REACTION.fullmatch(last['question'].strip()) and not (last.get('steps') or last.get('outcome')):
        last = turns[-2]
    outcome = last.get('outcome') or {}
    if last.get('steps') or any(k in outcome for k in ('source','approved_turn','answered_turn','resumed_from')):
        return None
    if outcome.get('unsupported_action') or history_flag(last) in ('unverified_dispatch','unverified_approval'):
        return last


def history_answer(turn):
    outcome = turn.get('outcome') or {}
    if outcome.get('unsupported_action'):
        return '（上一轮未取得对应的操作凭据）'
    flag = history_flag(turn)
    if flag in ('approval_record','unverified_approval'):
        return '（已省略历史审批提示，当前权限以本地审批记录为准）'
    if flag=='unverified_dispatch':
        return '（历史答复没有派工凭据，当前以任务列表为准）'
    return history_text(turn['answer'])


def dispatched(steps):
    """Only newly submitted jobs and successful foreground delegations count."""
    foreground, queued = set(), set()
    for step in steps:
        data = step.get('result')
        if not isinstance(data,dict) or step.get('reused') or data.get('reused'):
            continue
        name, status = step.get('tool'), step.get('status')
        if name in ('delegate','followup_task') and status=='completed' and data.get('dispatch_id') and data.get('stage'):
            foreground.add(data.get('stage'))
        elif name=='delegate_background' and status=='queued' and data.get('id') and data.get('stage'):
            queued.add(data.get('stage'))
        elif name in ('delegate_parallel','schedule_stages') and status in ('queued','partial'):
            queued.update(item.get('number') for item in data.get('items',[])
                          if item.get('number') and item.get('id') and not item.get('reused') and item.get('status')=='queued')
    return foreground, queued


def unsupported(text, steps, *, approval_resumed=False):
    """Check matching targets as well as verbs. A message is not a new job."""
    text = text.replace('*','').replace(chr(96),'')
    if gate_text(text):
        return 'approval'
    # “未申请批准” ends in “请批准”. Remove just the negation, not a
    # separate request or grant that may follow it in the very same clause.
    text = re.sub(r'(?:未曾|未|没有|无需|无须|不会|不要|不再|不)申请(?:批准|审批)', '—', text)
    foreground, queued = dispatched(steps)
    def ids(tool,status):
        return {s['result']['id'] for s in steps if s.get('tool')==tool and s.get('status')==status
                and isinstance(s.get('result'),dict) and s['result'].get('id')}
    pending = ids('job_result','approval_required')
    proposal = ids('request_change','proposed')
    for part in _CLAUSES.split(text):
        if not part or part.rstrip().endswith(('？','?','吗','么')):
            continue
        for pattern, kind in ((_PENDING,'approval'), (_GRANTED,'grant'), (_QUEUED,'queue'), (_DISPATCH,'dispatch')):
            match = pattern.search(part)
            if not match:
                continue
            if (_QUALIFIED.search(part[:match.start()]) or
                    re.match(r'后|前|时|才|才能|不代表|不等于|可能|的(?:流程|原因|提示)',part[match.end():])):
                continue
            if kind=='approval':
                if pending and ('后台任务' in part or any(i in part for i in pending)):
                    continue
                if proposal and ('提案' in text or '变更' in text or any(i in text for i in proposal)) and '待审批' in part:
                    continue
            elif kind=='grant':
                if approval_resumed and re.fullmatch(
                        r'(?:用户|你|您|该操作|本次操作|本次)?(?:已(?:经)?(?:获得|取得)?(?:授权|批准)|审批已(?:经)?通过)',part.strip()):
                    continue
                if any(i in part for i in ids('job_result','ready_to_resume')):
                    continue
            else:
                actual = queued if kind=='queue' else foreground|queued
                claimed = set(_STAGE.findall(part.upper()))
                if actual and claimed<=actual:
                    continue
            return kind


HINTS = {
    'approval':'本轮没有收到对应的审批请求。模型只返回了文字，请以当前审批卡片和安全中心为准。',
    'grant':'本轮没有对应的授权凭据。请以安全中心的实际决定为准。',
    'queue':'本轮没有对应的任务入队回执。请勿等待这条任务，可在「全部任务」查看实际进度。',
    'dispatch':'本轮没有对应的派工回执。请在「全部任务」查看实际进度。',
}
