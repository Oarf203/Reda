"""Independent read-only checks for a proposed design revision."""
from collections import Counter
import math
import re
from pathlib import Path

from reda import acceptance, planning
from reda.references.catalog import fingerprint
from reda.references.service import parse_voltage
from . import handoff


def _range(value):
    return (isinstance(value,list) and len(value)==2 and
            all(type(v) in (float,int) and math.isfinite(v) for v in value) and value[0]<=value[1])


def _electrical(req, criteria, evidence, issue):
    search = req['reference_search']
    wanted = parse_voltage(search.get('voltage')) if search else []
    actual = evidence['facts'].get('input_v')
    if wanted:
        if not _range(actual):
            issue('supply_unknown','缺少整板输入电压区间，不能用芯片供电或电池电压代替。')
        elif actual[0]>wanted[0] or actual[1]<wanted[1]:
            issue('supply_conflict',f'整板输入 {actual} V 不覆盖目标 {wanted} V。')
    boards = evidence['boards']
    if len(boards)!=1:
        issue('board_scope','需要唯一可解析的目标板，不能跨板组合证据。')
        return []
    board, = boards
    if not board['components'] or not board['nets']:
        issue('board_empty','缺少器件或网络证据。')
    if not board['constraints'] or board['constraint_status']!='pass':
        issue('rails_pending','板内供电约束尚未全部核实。')
    for check in board['constraints']:
        rail,allowed = check.get('actual_v'),check.get('recommended_v')
        if check['status']=='fail' or (_range(rail) and _range(allowed) and
                                       (rail[0]<allowed[0] or rail[1]>allowed[1])):
            detail = f'供电范围 {rail} V，推荐范围 {allowed} V' if _range(rail) and _range(allowed) else '供电约束检查失败'
            issue('rail_conflict',f"{check['ref']} {check.get('model','')}：{detail}。请复核料号与手册依据：{check.get('source','未提供')}。")
        elif check['status']!='pass' or not _range(rail) or not _range(allowed):
            issue('rail_unknown',f"{check['ref']} 的供电证据不足。")
    branches = board['branches']
    if board['branch_count']>len(branches):
        issue('partial_topology','支路记录不完整，不能据此排除其他连接。')
    if req['fields'].get('breathing',{}).get('value') and not any(b['kind']=='ramp_led' for b in branches):
        issue('ramp_missing','未确认渐变驱动支路；开关闪烁不等于呼吸效果。')
    period = next((r for r in criteria['criteria'] if r['field']=='period_s'),None)
    estimates = []
    if period:
        for branch in branches:
            seconds = branch.get('nominal',{}).get('period_s')
            if branch['kind']!='timer_rc' or type(seconds) not in (float,int) or not math.isfinite(seconds) or seconds<=0:
                continue
            comparison = acceptance.compare(period,seconds,'s')
            estimates.append(dict(refs=branch['refs'],nominal_s=seconds,target=period['target'],comparison=comparison))
            if comparison=='outside':
                issue('period_gap','标称周期不满足目标，需调整定时参数、重算并安排实测。')
            if comparison=='blocked':
                issue('period_tolerance','周期容差尚未确认，不能把标称计算值判作合格。')
        if not estimates:
            issue('period_unknown','缺少可复核的定时参数计算，请补充计算和实测计划。')
    return estimates


def _changes(changes, binding, criteria, ref, issue):
    rows = {r['id']:r for r in criteria['criteria']}
    covered = set()
    if changes is None:
        issue('changes_missing','S6 差异建议不是逐项修改清单，请补充修改对象、影响、复验和回退方案。')
    else:
        if not isinstance(changes,dict) or set(changes)!={'schema','binding','scope','items'} or changes['schema']!='reda.changes.v1':
            raise ValueError('修改清单格式无效，需提供 schema、binding、scope、items')
        if changes['binding']!=binding:
            issue('stale_changes','修改清单未绑定当前需求、计划和参考证据版本。')
        if changes['scope']!='candidate_copy':
            issue('unsafe_scope','只能提出候选副本修改，禁止写入正式工程。')
        items = changes['items']
        if not isinstance(items,list): raise ValueError('修改条目必须是列表')
        if not items:
            issue('changes_missing','修改清单为空，请补充拟修改或保留的对象。')
        current = changes['binding']==binding and changes['scope']=='candidate_copy'
        counts = Counter(i['object'].strip().casefold() for i in items
                         if isinstance(i,dict) and isinstance(i.get('object'),str))
        addressed = set()
        for n,item in enumerate(items,1):
            def problem(code,message):
                issue(code,f'第 {n} 项：'+message)
            if not isinstance(item,dict) or set(item)!={'action','object','before','after','impact','rollback','verify','basis'}:
                problem('invalid_item','应列出动作、对象、前后状态、影响、回退、复验和差异依据。')
                continue
            action,obj = item['action'],item['object']
            if action not in ('keep','add','remove','replace') or not isinstance(obj,str) or not obj.strip():
                problem('invalid_action','修改动作或对象无效。')
                continue
            identity = obj.strip().casefold()
            if counts[identity]>1:
                problem('duplicate_object','同一对象被重复安排，请合并或消除冲突。')
                continue
            basis = item['basis']
            if type(basis) is not int or not 0<=basis<len(ref['differences'][action]):
                problem('missing_basis','缺少对应 S6 差异条目，索引从零开始。')
                continue
            if not all(isinstance(item[k],str) and item[k].strip() for k in ('before','after','impact','rollback')):
                problem('missing_safeguards','未写清前后状态、影响范围或回退措施。')
                continue
            if (item['before'].strip()==item['after'].strip()) != (action=='keep'):
                problem('inconsistent_action','前后状态与动作不一致。')
                continue
            ids = item['verify']
            if not isinstance(ids,list) or not ids or not all(isinstance(k,str) and k in rows for k in ids):
                problem('unknown_criterion','复验项缺失或未引用当前 H2 标准。')
                continue
            if current:
                addressed.add((action,basis))
                covered.update(ids)
        for action in ('keep','add','remove','replace'):
            for i in range(len(ref['differences'][action])):
                if (action,i) not in addressed:
                    issue('unplanned_difference',f'S6 的 {action}[{i}] 未在修改清单中说明。')
    coverage = []
    for key,row in rows.items():
        linked = key in covered
        coverage.append(dict(id=key,label=row['label'],linked=linked,priority=row['priority'],blocked_by=row['blocked_by']))
        if not linked and row['priority']=='required':
            issue('missing_verification',f"{key} · {row['label']} 未关联有效复验条目。")
    return coverage


def build(requirements,criteria,plan,*,refs=None,changes=None,project=None,analysis=None):
    planning.validate(plan,requirements,criteria,project=project)
    findings = []
    def issue(code,message):
        findings.append(dict(code=code,message=message))
    if criteria['conflicts'] or criteria['unparsed']:
        issue('requirements_conflict','存在冲突或未解析的需求，需重新确认。')
    if criteria['questions']:
        issue('questions_open',f"尚有 {len(criteria['questions'])} 项需求待确认。")
    review = next(t for t in plan['tasks'] if t['id']=='review')
    for gate in review['blocked_by']:
        if gate!='revise': issue('stage_blocked',plan['gates'][gate])
    binding = dict(requirements_sha256=plan['requirements_sha256'],acceptance_sha256=plan['acceptance_sha256'],
                   plan_sha256=fingerprint(plan))
    ref = reference = diagnostic = None
    estimates = []
    if refs is None:
        issue('reference_missing','未提供 S6 交接目录，不能确认来源、许可和工程差异。')
        if changes is not None: raise ValueError('审查修改清单需要提供对应的 S6 交接目录')
    elif analysis is not None:
        raise ValueError('未拟选分析与 S6 交接不能混用')
    try:
        if refs is not None:
            ref = handoff.read(Path(refs),requirements)
            source,row = ref['source'],ref['row']
            binding.update(candidate=ref['id'],comparison=ref['comparison'],refs_sha256=fingerprint(ref['digests']))
            reference = {k:source[k] for k in ('title','origin','revision','license','policy')}
            reference.update(id=ref['id'],pending=row['pending'],differences=ref['differences'],files=ref['digests'])
            if source['policy']=='research_only':
                issue('research_only','参考仅限研究，不能直接复用源文件、原理图或布局。')
            search = requirements['reference_search']
            if not search or search['query']!=ref['query'] or parse_voltage(search.get('voltage'))!=ref['voltage']:
                issue('search_mismatch','候选检索与当前需求的关键词或输入电压不一致，请重新对比。')
            if row['conflicts'] or row['status']=='fail':
                issue('candidate_conflict','选中候选存在硬冲突，需重新选择。')
            if row['status']!='pass' or row['pending'] or ref['evidence']['warnings']:
                issue('reference_pending','候选仍有待核实项，请核对所附分析记录。')
            estimates = _electrical(requirements,criteria,ref['evidence'],issue)
        elif analysis is not None:
            if not (re.fullmatch('[a-f0-9]{20}',analysis['id']) and re.fullmatch('[a-f0-9]{64}',analysis['version'])
                    and isinstance(analysis['boards'],list) and all(isinstance(b['file'],str) and b['file'].strip()
                    and re.fullmatch('[a-f0-9]{64}',b['sha256']) for b in analysis['boards'])):
                raise ValueError('参考分析缺少有效编号、版本或板文件摘要')
            diagnostic = dict(id=analysis['id'],version=analysis['version'],sha256=fingerprint(analysis),
                              boards=[dict(file=b['file'],sha256=b['sha256']) for b in analysis['boards']])
            if analysis['warnings']:
                issue('analysis_warnings','参考分析包含警告，请核对原始分析记录。')
            estimates = _electrical(requirements,criteria,analysis,issue)
    except (KeyError,IndexError,AttributeError,TypeError,OverflowError) as exc:
        raise ValueError('参考交接或分析结构不完整，或字段类型错误') from exc
    extras = {}
    proposal = changes
    if isinstance(changes,dict) and changes.get('schema')=='reda.changes.v2':
        from reda.skills.registry import validate
        proposal = dict(changes,schema='reda.changes.v1')
        execution = proposal.pop('execution',None)
        stages = validate(execution,plan,criteria)
        extras = dict(execution=execution,stages=stages)
        if ref['row'].get('reuse')!='pending_review' or ref['row'].get('gates')!=[]:
            issue('reuse_blocked','S6 复用条件未满足：'+'；'.join(ref['row'].get('gates',[]) or ['需重新核对复用资格']))
    coverage = _changes(proposal,binding,criteria,ref,issue)
    return dict(schema='reda.review.v1',status='blocked' if findings else 'pending_review',**extras,
                authorized=False,binding=binding,changes_sha256=fingerprint(changes) if changes is not None else None,
                reference=reference,diagnostic=diagnostic,questions=criteria['questions'],findings=findings,coverage=coverage,
                estimates=estimates,manual_checks=['核实授权范围、署名义务与适用性','人工核对修改内容、回退可行性和验证记录','副本写入须另行审批，实测结果另行验收'])
