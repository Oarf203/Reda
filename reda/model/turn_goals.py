"""Narrow, receipt-backed stopping conditions for the current turn."""
import re

from reda.pipeline.shared_drafts import targets as draft_paths


def revision_target(stage, question, visible):
    """Resolve intent from the user's request and disclosed heads, never from a proposed new name."""
    text = re.sub(r'\s+', '', question)
    # A field-specific restriction does not cancel an independent edit to the other field.
    fixed = re.compile(r'(?:不要|无需|别|勿|禁止|不)(?:修改|改|动|更新)(正文|依据)|(正文|依据)(?:保持不变|不动|别动|不要改|不改)')
    preserve = {a or b for a,b in fixed.findall(text)}
    if len(preserve)>1:
        return
    text = fixed.sub('',text)
    change = re.search(r'修改|修正|[仅只]改|改写|改成|改为|改一下|更新|替换|换成|重写|修订|重新整理|不要另|别另|不另|提变更', text)
    if not change or re.search(r'(?:怎么|如何|别|不要|无需|不必|不能|勿|暂不|禁止)(?:再|直接)?(?:修|改|更新|换|重写|替换)'
                               r'|只(?:讨论|解释|分析|看看)|先别动|不动原稿',text):
        return
    if re.search(r'(?<!不要)(?<!不)(?<!别)(?<!勿)(?:新增|另建|添加|单独|另存|独立).{0,12}(?:附录|章节|记录|文件|清单)', text):
        return
    rows = [(r['key'],r['version'],r['owner']) for r in visible.get('records',())]
    rows.extend(visible.get('record_index',{}).get('heads',()))
    owned = {key:v for key,v,owner in rows if owner==stage}
    named = [k for k in owned if re.search(r'(?<![a-z0-9_.-])'+re.escape(k)+r'(?![a-z0-9_.-])',question,re.I)]
    if len(named)>1:
        return
    default = {'P0':'SPEC','P1':'REFS'}.get(stage)
    target = {'P0':'需求|规格|试装单','P1':'调研|报告|选购单'}.get(stage)
    document = target and re.search(target+'|原稿|这版|原文|原记录|原来那份|现有草稿',text)
    key = named[0] if named else default if document and default in owned else None
    if key is None and len(owned)==1 and re.search('原稿|原来|原记录|原需求|原报告|不另建',text):
        key = next(iter(owned))
    if key:
        body = bool(re.search(r'正文.{0,8}(?:换|改|重写|补|写清)|(?:改|换|重写|补充).{0,5}正文|正文和.{0,4}依据',text)
                    and not re.search(r'只改依据|仅改依据|不改正文|正文(?:保持)?不[变改动]',text))
        result = dict(key=key,version=owned[key],path=draft_paths(stage)[0],require_body=body)
        only = re.search(r'(?:只|仅)(?:改|修改|修正|更新|重写)(?:开头的?)?(正文|依据)(?![和及与、])',text)
        if only or preserve:
            field = only[1] if only else '依据' if '正文' in preserve else '正文'
            result.update(only=field,require_body=field=='正文')
        base = re.search(rf'(?:{re.escape(key)}的?|基于|基版为?|以|从)(?:v([1-9]\d{{0,17}})|第([1-9]\d{{0,17}})版)(?!\d|\.\d)',
                         text,re.I)
        if base and not re.search('(?:写成|改成|改为|更新为|升到|替换为|提交|提出)$',text[:base.start()]):
            version = int(base[1] or base[2])
            if version!=owned[key]:
                result['requested_base'] = version
        return result


_START = r'请?(?:帮我)?(?:[只仅](?:需|要求)?)?'
_ONE = r'[一1](?:份|个|次)'
_PUNCT = '，,。；;！!、\n'
_LIMIT = re.compile(
    r'(?:不(?:要|用|得|必)?|无需|禁止|勿)(?:自行|自动|代为|再次|重复)?'
    r'(?:批准|审批|签认|签核|代签|放行|生效|查询|发布|覆盖(?:[vV]\d+|原版)?)(?:或(?:放行|重复发布))?'
    r'|供我(?:对照)?评审|保留(?:原|已有)提案(?:[a-zA-Z0-9_-]+)?')
_NUMBER = re.compile(
    r'(?:(?:完成(?:提案)?|提交(?:提案)?|提案)(?:一次)?(?:成功)?后|然后|之后|后|并)?'
    r'(?:请)?(?:只需|仅需|只|仅)?(?:直接)?(?:返回|回复|告诉我|告知我?|给我|给出)'
    r'(?:新)?(?:变更)?(?:提案)?(?:编号|[iI][dD])')


def _limits(text):
    return all(_LIMIT.fullmatch(part) for part in re.split(f'[{_PUNCT}]', text) if part)


# A specification can describe tests and approval criteria. Only allow prose
# inside a versioned, single proposal with an edit list and explicit ID response.
_EDITS = re.compile(r'(?:只|仅)?(?:修改|修正|改|补充)(?:以下|如下|[一二三四五六七八九十\d]+处)')
_OTHER_WORK = re.compile(
    r'核验|查验|核对|检查|复查|回查|查证|校验|对比|比对|(?<!工程师)(?<!工程)复核'
    r'|派工|派单|委派|调度|调用|执行|运行|导出|汇报|总结|摘要|另存|写文件|交给|安排|转交'
    r'|提交|另提|提出|发起|批准|签认|签核|代签|放行|覆盖|查询|发布|保存草稿'
    r'|分别|各自|各提|[多两二三2-9]份|(?:另[一1]|[多两二三2-9])个?(?:键|提案|草稿|候选|记录)'
    r'|另外|同时|然后|接着|随后|顺便|请|帮我|继续(?!为)|保存(?:到|为|一|另|[A-Za-z]|共享)'
    r'|(?:先|再|并|之后|完成后|还要|还需)(?:读|回读|查|做|给|写|列|修改|更新)'
    r'|(?:[，,。；;：:\n]|再|并|之后|需)(?:验证|输出|返回|回复|派给|同步|通知|审查|回读|读取|确认)'
    r'|[?？]|(?:lookup|shared|request|publish|delegate|schedule|check|read|draft)_', re.I)


def _proposal_details(before, after):
    # Keep checking both sides of the ID request, including appended material.
    # A trailing numbered list must belong to the proposal's editing instructions.
    if not before or before[-1] not in _PUNCT:
        return False
    numbered = re.match(r'[：:]\n?1[.、]', after)
    if _limits(after):
        after = ''
    elif not numbered and not ('下附' in before and re.match(r'[。；;]候选[A-Za-z0-9]+[：:]', after)):
        return False
    parts = [s for s in re.split(f'[{_PUNCT}]', before) if s and not _LIMIT.fullmatch(s)]
    if not parts or not re.match(r'保留|沿用|下附|候选|(?:只|仅)?(?:修改|修正|改|补充)', parts[0]):
        return False
    if not any(_EDITS.match(part) and (numbered or re.search(r'[：:].', part)) for part in parts):
        return False
    body = '，'.join(parts) + after
    body = re.sub(r'(?:不得|禁止)(?:代签或|以\w{1,6})?放行|未签认|不覆盖', '', body)
    return not _OTHER_WORK.search(body)


def _proposal_goal(text, key, base):
    target = re.escape(key)
    head = re.match(
        _START + r'(?:(?:基于|针对|为|给|对)(?:[A-Za-z0-9_.-]+(?=现行|当前|共享))?'
        r'(?:现行|当前|仍)?(?:生效)?的?(?:共享规格|共享记录|记录|规格)?'
        rf'{target} *(?:[vV](?P<base>[1-9]\d{{0,17}}))?[，,]?)?'
        rf'(?:只|仅)?(?:提交|提出|另提|发起)(?P<one>{_ONE})?(?:完整的?|新的?)?'
        rf'(?:{target} *的?)?(?:[vV](?P<next>[1-9]\d{{0,17}}))?'
        r'(?P<kind>(?:变更)?提案|候选[A-Za-z0-9]+)?', text)
    if not head or (not head['kind'] and head['one'] not in ('一次', '1次')):
        return None
    requested = head['base'] and int(head['base'])
    if base and requested and requested != base:
        return None
    if head['next'] and (base or requested) and int(head['next']) != (base or requested) + 1:
        return None
    tail = text[head.end():].removeprefix('即可')
    number = _NUMBER.search(tail)
    if not (head['one'] or number):
        return None
    if head['kind'] not in ('提案', '变更提案') and not (number and '提案' in number[0]):
        return None
    before, after = (tail[:number.start()], tail[number.end():]) if number else (tail, '')
    simple = _limits(before) and _limits(after)
    if not simple and not (requested and head['one'] and number and _proposal_details(before, after)):
        return None
    if base:
        return f'基版 {key} v{base}'
    # AE receipts without a preceding lookup do not attest to a version.
    return f'指定基版 {key} v{requested}（回执未列基版）' if requested else None


def _version(value):
    return type(value) is int and 0 < value < 2**63


def _proposal(text, steps, key):
    step = steps[-1]
    data = step['result']
    identifier = data.get('id')
    if (step.get('status') != 'proposed' or data.get('status') != 'proposed'
            or not isinstance(identifier, str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}', identifier)
            or step.get('targets', [key]) != [key]):
        return None
    versions = [row['base'] for row in (step, data) if 'base' in row]
    for prior in steps[:-1]:
        if prior['tool'] == 'lookup_record':
            record = prior['result']
            if record.get('key') != key or prior.get('targets', [key]) != [key] or record.get('historical'):
                return None
            versions.extend([record.get('version'), record.get('current_version')])
    if versions and not all(_version(v) and v == versions[0] for v in versions):
        return None
    basis = _proposal_goal(text, key, versions[0] if versions else None)
    return f'提案编号 {identifier}，{basis}。待审批，尚未生效，未签认。' if basis else None


_DEFER = re.compile(
    r'[，,。；;](?:没确定的地方|未确定项|未决项|不确定的部分|待定项)'
    r'(?:先)?(?:留着|留到|保留)?(?:以后|之后|后续)再(?:说|定|确认|处理)[。！!]?'
)


def _draft(text, step, key):
    data = step['result']
    draft = data.get('draft')
    if (step.get('status') != 'completed' or data.get('status', 'completed') != 'completed'
            or data.get('key') != key or not _version(data.get('version'))
            or not isinstance(draft, dict) or draft.get('status') != 'draft' or 'error' in draft
            or not isinstance(draft.get('sha256'), str) or not re.fullmatch('[a-f0-9]{64}', draft['sha256'])):
        return None
    stage, path = draft.get('stage'), draft.get('path')
    if (not isinstance(stage, str) or not re.fullmatch(r'P[0-9]+|project', stage)
            or path not in draft_paths(stage) or step.get('targets') != list(dict.fromkeys([key, path]))):
        return None
    subject = rf'(?:{re.escape(key)}|{re.escape(path)}|共享记录'
    if stage == 'P0':
        subject += r'|(?:项目|共享)?(?:需求规格|需求|规格)'
    subject += ')'
    goal = re.match(r'(?:再试(?:一次|一下)[，,。])?' + _START +
                    rf'(?:(?:把|将)(?:这份|上述|以上)?(?:{subject}|内容))?先?保存(?:为|成)?'
                    rf'(?:[一1]份)?(?:{subject}的?)?草稿(?:到{re.escape(path)})?(?:即可)?', text)
    if goal and (_limits(text[goal.end():]) or _DEFER.fullmatch(text[goal.end():])):
        if stage=='P1' and path=='refs/refs.md':
            return f'已保存调研报告 {path}（{key} v{data["version"]}）。'
        return f'已保存草稿 {path}（{key} v{data["version"]}）。待人工复核，未签认、未放行。'
    return None


def completion(question, steps) -> str | None:
    """Return a local answer only for a single, matching final write in this turn."""
    if not isinstance(question, str) or not isinstance(steps, (list, tuple)) or not steps:
        return None
    step = steps[-1]
    if not isinstance(step, dict) or step.get('tool') not in ('request_change', 'publish_record'):
        return None
    if (not isinstance(step.get('result'),dict) or 'error' in step['result'] or 'error' in step
            or step.get('reused') or step.get('truncated') or step['result'].get('truncated')):
        return None
    missing_input = False
    for prior in steps[:-1]:
        if not isinstance(prior,dict) or not isinstance(prior.get('result'),dict) or 'error' in prior:
            return None
        # Both errors occur before any mutation. Verify only the later save;
        # a missing input remains missing and must be reported to the user.
        if (step['tool']=='publish_record' and prior.get('status')=='error' and
                prior.get('code')==prior['result'].get('code') and 'error' in prior['result']):
            if prior.get('tool')=='publish_record' and prior.get('code')=='invalid_arguments':
                continue
            if prior.get('tool')=='read_input' and prior.get('code')=='missing_input':
                missing_input = True
                continue
        if (prior.get('tool') not in ('lookup_record', 'shared_status', 'activate_tools')
                or prior.get('status') != 'completed' or 'error' in prior['result']
                or (prior['tool'] == 'lookup_record' and step['tool'] == 'publish_record')):
            return None
    targets = step.get('targets')
    key = step['result'].get('key', targets[0] if isinstance(targets, list) and targets else None)
    if not isinstance(key, str) or not re.fullmatch(r'[\w.-]{1,80}', key):
        return None
    # Preserve token boundaries between ASCII identifiers (e.g. two keys).
    text = re.sub(r'[ \t\r]+', ' ', question.strip())
    text = re.sub(r'(?<![a-zA-Z0-9_.-]) | (?![a-zA-Z0-9_.-])', '', text)
    if step['tool'] == 'request_change':
        return _proposal(text, steps, key)
    answer = _draft(text, step, key)
    if answer and missing_input:
        answer += '此前有输入文件未找到，草稿内容仍需核对。'
    return answer
