"""Keep provider text separate from locally observed tool outcomes."""
import re
from . import action_claims

# Never execute XML-like text or try to repair a mixed prose/tool response.
PROTOCOL = re.compile(
    r'[|｜]\s*(?:DSML|tool[▁_ ]calls?|function[▁_ ]calls?)|'
    r'<\s*/?\s*(?:tool|tool_calls?|function_calls?|invoke|tool_use|function)\b|'
    r'[{,]\s*"(?:tool|tool_calls|function_call)"\s*:',re.I)

# Conservative UI guardrails for common ungrounded completion claims. The
# authority for status is ALWAYS the typed local receipt, never this parser.
DONE = (r'(?<!未)(?:已(?:经)?|成功|刚刚|我(?:刚才)?(?=把|将\S+?写入了|保存了|写入了|读取了|读到|画好|画完|派了))'
        r'(?:(?!建议|计划|准备|需要|尚未|不能|没有|请先|未能|无法|下一步|不代表|不等于|未曾|还没|打算|将要)[^。！？\n；，,]){0,28}?')
CLAIMS = {
    '保存': DONE+r'(?:保存|写入|存入|发布|落盘|导出|存档)|(?:保存|写入|发布|导出)成功|\b(?:I (?:have )?saved|saved to disk)\b',
    '读取': DONE+r'(?:读取|读过|读了|读到|打开了|查阅了|回读)|(?:读取|回读)成功|\bI (?:have )?read\b',
    '绘图': DONE+r'(?:绘制|画好|画完|生成[了好]?(?:原理图|原生工程|PCB))',
    '检查': DONE+r'(?:验证通过|通过(?:了)?(?:检查|验证|DRC|ERC|验收)|核验通过)|(?:DRC|ERC|网表检查|验收|检查)\s*(?:已)?(?:全部)?通过',
}
READS = {'read_input','file_read','board_query','draft_read','sim_read','lookup_record',
         'evidence_read','shared_status','reference_inspect','skill_read','audit_native'}
WRITES = {'publish_record','draft_edit','draft_repair','prepare_design','record_intent','reference_select',
          'workflow_materialize','workflow_export','save_lesson','draw_native','draw_draft','generate_schematic'}
CHECKS = {'check_netlist','check_review','check_drc','audit_native','workflow_verify','hardware_verify_design'}
CHECK_NAMES = {'check_drc':'DRC','check_netlist':'网表','check_review':'评审'}


def _claims_only(text):
    # Ignore a negated operation or a future prerequisite, not its whole sentence:
    # “已停止派工，但 DRC 已通过” must still require a DRC receipt.
    # A statement about missing evidence or a prerequisite is not a claim of completion.
    # Remove only the scoped phrase, retaining a second independent assertion for verification.
    write = r'(?:保存|写入|存入|发布|落盘|导出|存档)'
    text = re.sub(r'(?:不能(?:确认|证明|说|声称|视为)|无法(?:确认|证明)|不(?:代表|等于|表示)|并非|没有|尚未|未能|未)'
                  r'\s*[“「"\x60]?(?:已(?:经)?|成功)?\s*'+write+r'(?:了|成功)?[”」"\x60]?', '—',text)
    text = re.sub(r'(?:如果|假如|若|只有|等到|待)\s*(?:已(?:经)?)?'+write+r'(?:成功)?(?=后|才|时|[，,])'
                  r'|'+write+r'成功(?:后才|后再|方可|才能|之前)', '—',text)
    text = re.sub(r'(?:停止|暂停|取消|不再|未再|没有再|尚未|无需|不继续)\s*(?:继续|重新|任何|新的)?\s*'
                  r'(?:派工|派单|委派|下发任务|安排工序)', '—',text)
    return re.sub(r'(?:等待|待|需先|不能视为|不代表|不等于|不是|并非|未能|尚未|没有|未)\s*'
                  r'(?:通过(?:了)?(?:检查|验证|DRC|ERC|验收)|(?:DRC|ERC|网表检查|验收|检查)\s*(?:全部)?通过)'
                  r'|(?:DRC|ERC|网表检查|验收|检查)\s*通过(?:后才|后再|方可|才能)', '—',text,flags=re.I)


def check_results(steps):
    """Keep each checker separate. An unrelated pass cannot clear a failed DRC."""
    checks = {}
    for step in steps:
        name, data = step['tool'], step['result']
        status = str(step['status']).lower()
        if name in ('delegate','followup_task') and status=='completed':
            checks.update(data.get('check_results',{}))
        if name in CHECK_NAMES:
            checks[CHECK_NAMES[name]] = status in ('pass','passed')
        if name in ('draw_native','audit_native'):
            passed = status in ('pass','passed') and data.get('level')=='L3'
            for key,label in (('schematic_drc','原理图DRC'),('netlist','网表')):
                checks[label] = passed and key in data.get('checks',[])
    return checks


def targets(steps,key):
    found = set()
    for step in steps:
        if key not in observed([step]):
            continue
        if step['tool'] in ('delegate','followup_task'):
            found.update(step['result'].get('operation_targets',{}).get(key,[]))
        else:
            found.update(step.get('targets',[]))
    return sorted(found)


def observed(steps):
    result = set()
    if any(action_claims.dispatched(steps)):
        result.add('派工')
    for step in steps:
        name, status = step['tool'], str(step['status']).lower()
        if (name=='draw_draft' and status=='unverified' and step['result'].get('file')
                and step['result'].get('sha256')):
            result.update(('保存','绘图'))
        if status not in ('completed','passed','pass','ok','queued','done','draft','saved','existing'):
            continue
        data = step['result']
        if name in ('delegate','followup_task'):
            result.update(data.get('observed',[]))
        if name in READS:
            result.add('读取')
        if name in WRITES:
            result.add('保存')
        if name in ('draw_native','draw_draft','generate_schematic'):
            result.add('绘图')
        if status in ('passed','pass') and (name in CHECKS or name.startswith('verify_')):
            result.add('检查')
    if any(check_results(steps).values()):
        result.add('检查')
    return result


def verify(result, steps, *, approval_resumed=False):
    result['observed'] = sorted(observed(steps))
    if result.get('status')=='unverified':
        return
    answer = result['answer']
    if PROTOCOL.search(answer):
        result.update(status='unverified',reason='protocol_mismatch',
                      answer='模型把工具指令当作文字返回，未执行这条指令。请切换到原生函数调用，或让模型仅返回约定的 JSON。')
        return
    answer = _claims_only(answer)
    unsupported = action_claims.unsupported(answer,steps,approval_resumed=approval_resumed)
    if unsupported:
        result.update(status='unverified',reason='missing_receipt',unsupported_action=unsupported,
                      answer=action_claims.HINTS[unsupported])
        return
    missing = [key for key,pattern in CLAIMS.items()
               if key not in result['observed'] and re.search(pattern,answer,re.I)]
    # One successful action cannot vouch for a different named record or file.
    for key in ('读取','保存'):
        if key not in result['observed']:
            continue
        confirmed = targets(steps,key)
        for line in re.split(r'[。！？\n；]',answer):
            if not re.search(CLAIMS[key],line,re.I):
                continue
            claimed = re.findall(r'[\w./-]+\.(?:json|md|csv|eprj3|net|pdf|txt|svg)|\bP\d+-[A-Z0-9_-]+',line,re.ASCII|re.I)
            if any(t not in confirmed for t in claimed):
                missing.append(key)
                break
    if '检查' in result['observed']:
        checks = check_results(steps)
        for line in re.split(r'[。！？\n；]',answer):
            if not re.search(CLAIMS['检查'],line,re.I):
                continue
            names = re.findall(r'(?:原理图|PCB)?DRC|ERC|网表|评审',re.sub(r'\s+','',line.upper()))
            if (any(not checks.get(name.removeprefix('PCB')) for name in names)
                    or not names and False in checks.values()):
                missing.append('检查')
                break
    if missing:
        if missing==['保存'] and '保存' not in result['observed']:
            # A prior signed document is evidence of state, never of a new write.
            # Replace unsupported claims with the last verified status only.
            from .coordination import progress_text
            for step in reversed(steps):
                if step['tool']=='engineering_progress' and step['status']=='completed':
                    value = step['result']
                    text = progress_text(value)
                    if text and value.get('signed'):
                        result.update(status='unverified',reason='missing_receipt',
                                      answer=text+'\n本轮没有新的保存回执。')
                        return
                    break
                if step['tool'] not in READS:
                    break
        blockers = [CHECK_NAMES[s['tool']]+'：'+('前置受阻' if s['status']=='blocked' else '未通过')
                    for s in steps if s['tool'] in CHECK_NAMES and s['status'] in ('failed','blocked')]
        hint = (' 本轮检查回执：'+'、'.join(blockers)+'。') if blockers else ''
        # Retain independent explanation. Never echo the unverified claim, partial
        # code blocks or untrusted protocol text back to the user.
        kept = []
        if '```' not in result['answer']:
            for line in re.split(r'(?<=[。！？])|\n',result['answer']):
                if (line.strip() and not any(re.search(p,line,re.I) for p in CLAIMS.values())
                        and re.search(r'因[为此]|原因|重复|复用|缺少|下一步|建议|需要|尚未|未能|没有|无法|待确认',line)):
                    kept.append(line.strip())
        warning = '本轮没有对应的成功回执，无法确认'+'、'.join(missing)+'已完成。'+hint
        result.update(status='unverified',reason='missing_receipt',
                      answer='\n'.join([*kept[:4],warning]))
