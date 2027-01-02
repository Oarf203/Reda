"""Guide research from the user's idea to a feasibility report and a joint review."""
import re

from reda.core import security
from reda.pipeline import catalog
from .turn_diagnostics import reuse_text


PATH = 'refs/refs.md'


def research_input(project,snapshot):
    """Validate the same report and source permissions for excerpts and paged reads."""
    from reda.core.digest import sha
    from reda.pipeline import shared, stages
    from reda.pipeline.evidence import read_review_body
    key = catalog.RESEARCH
    security.deny_if(security.denied_actions(project,key,{'read'},include_approval=True), '调研工序未允许读取报告，请先核对其读取权限')
    if key not in catalog.ids(project) or stages.is_skipped(project,key):
        raise ValueError('调研工序已停用，请先恢复调研')
    versions,pending = shared.current_inputs(project,key)
    if pending:
        raise ValueError('请先在调研工序复核共享输入的变化')
    raw,body = read_review_body(project,PATH)
    from reda.pipeline.divider_report import verify
    verify(body)
    digest = sha(raw)
    if snapshot is not None:
        snapshot.pin_input(PATH,digest)
        snapshot.dependencies.setdefault(key,(versions,pending))
    return digest,body


def handoff(project,stage,documents,snapshot):
    """Attach only the declared, readable input of a foreground requirements turn."""
    from reda.core.preferences import preferences
    if stage!=catalog.REQUIREMENTS or not any(d['key']==stage and d.get('joint_file')==PATH for d in documents):
        return
    if ('read_input' in preferences(project,stage)['disabled'] or
            security.denied_actions(project,stage,{'read'},include_approval=True)):
        return
    if not (project/PATH).is_file():
        return
    with security.guard(project,stage,'read',PATH,dict(file=PATH)):
        try:
            digest,body = research_input(project,snapshot)
        except (OSError,ValueError):
            return
        return dict(file=PATH,sha256=digest,untrusted=True,truncated=len(body)>1600,content=body[:1600])


def writing_task(question):
    """A blocked list may be redirected once for explicit work, never for a question or a write retry."""
    text = re.sub(r'\s+','',question or '')
    if re.search('为什么|怎么|为何|[？?]|只读|不要|禁止|仅分析|只分析|不写|不保存',text):
        return False
    return bool(re.match(r'^(?:请|你|帮我|请帮我)?(?:做完|完成|补齐|生成|保存|写一份|重写|重新写)',text)
                and re.search(r'调研|可行性|参考|对标|refs/refs\.md|重新写一份',text,re.I))


def guide(context,steps,allowed):
    visible = context.get('shared',{})
    keys = {r['key'] for r in visible.get('records',[]) if r['owner']=='P1'}
    keys.update(r[0] for r in visible.get('record_index',{}).get('heads',[]) if r[2]=='P1')
    parts = ['你负责调研和可行性分析。从用户原话和已有事实出发，无需先有需求规格。'
             '交付文档为 refs/refs.md。shared_status 只列清单，truncated 表示省略正文，重复查询不会补全。']
    if 'engineering_sweep' in allowed:
        parts.append('通用词命中的 weak 候选只作检索线索，不能当作适配依据。未给数量时不要自行把电池类型写成节数。')
        parts.append('独立分压与对地电容先用 engineering_sweep 的 divider 模型复算。'
                     '交付时在 REFS 的 value 独占一行写 @divider 加空格及原 params JSON，系统生成数值和摘要，'
                     '不要改写计算结论。缺少有效容值范围时先说明未核验，单个候选失败不能推断全部不可行。')
    if 'lookup_record' in allowed:
        parts.append('可以用 lookup_record 按已有编号补读，不能用待生成的输出路径查询。')
    if any(s['tool'] in ('reference_select','publish_record') and s['status']=='completed' for s in steps):
        parts.append('已有写入回执，先核对实际输出路径。不要重复提交或代签。')
    else:
        if 'reference_search' in allowed:
            parts.append('检索可追溯来源用 reference_search。')
        if 'reference_select' in allowed:
            parts.append('有实际候选时分析、对比，用户已指定或允许选择时用 reference_select 生成交接文档。')
        if 'publish_record' in allowed:
            if not keys:
                parts.append('用户要求调研并交付时，用 publish_record，key 填 REFS，value 写完整调研报告，evidence 写可复核依据。'
                             '系统自动生成 refs/refs.md，key 不能填路径。')
            else:
                parts.append('已有本工序记录，修改时按其编号和当前版本提出变更，不要另取编号重复发布。')
        parts.append('写明用户原始目标、来源和版本、备选方案与取舍、可行性结论及前提、成本和主要风险、缺口与建议询问项。'
                     '缺资料也可给出有条件的判断和验证办法。不得伪造来源或实测。把尚待决定的问题留给需求确认集中询问。')
    parts.append('报告就绪直接交给需求确认。无需单独签认或反复检查。只提问或要求解释时直接答复。')
    if context.get('_reference_retry'):
        parts.append('同版清单已在回执中，刚才的重复调用没有执行。现在只选择能推进交付的一步。'
                     '资料不足时说明待核实项。不要再列清单。')
    return '\n'+''.join(parts)


def stalled(steps,*,listed=False):
    detail = '模型再次请求同一版共享记录清单，已拦截，未重复执行。' if listed else reuse_text(steps)
    if not detail:
        detail = '本轮连续操作没有获得新证据。'
    if not any(s['tool'] in ('publish_record','reference_select') for s in steps):
        detail += '本轮还没有发起生成 refs/refs.md 的操作。下一步应核实来源，整理可行性结论交给需求确认。'
    return detail


def check_handoff(project):
    """Use the desktop's verified row. Only include joint status when both stages allow reads."""
    from reda.pipeline import progress, stages
    key, target = catalog.RESEARCH, catalog.REQUIREMENTS
    security.deny_if(security.denied_actions(project,key,{'read'},include_approval=True),'请先核对调研读取权限')
    cards = stages.card_snapshot(project)
    if key not in cards:
        raise ValueError('调研工序已停用，请先恢复调研')
    joint = target in cards and not security.denied_actions(project,target,{'read'},include_approval=True)
    rows = progress.reviewed_states(project,cards=cards,through=target if joint else key)
    row = next(r for r in rows if r['id']==key)
    state = row['engineering']
    doc = state['document']
    result = dict(number=doc['stage'],name=doc['name'],status=doc['status'],file=doc['file'],
                  requires=state['reasons'],revision=state['revision'],approval='not_required',authorized=False)
    if doc['status']=='handed_off':
        result['sha256'] = row['artifacts'][PATH]
        if joint and rows[-1]['status']!='skipped':
            result.update(confirmation_stage=doc['confirmation_stage'],joint_signed=doc['joint_signed'])
    return result


def _saved(step):
    from .turn_evidence import digest
    data = step.get('result',{})
    if not isinstance(data,dict) or not isinstance(data.get('key'),str) or type(data.get('version')) is not int:
        return False
    draft = data.get('draft') or {}
    return (step.get('tool')=='publish_record' and step.get('status')=='completed'
            and not step.get('truncated') and not step.get('reused') and not step.get('replayed')
            and data['version']>0 and not data.get('truncated') and not data.get('reused') and not data.get('replayed')
            and data.get('status','completed')=='completed' and 'error' not in data
            and isinstance(draft,dict) and draft.get('stage')=='P1' and draft.get('path')==PATH
            and draft.get('status')=='draft' and not draft.get('alternate') and 'error' not in draft
            and step.get('targets')==[data.get('key'),PATH] and digest(draft.get('sha256')))


def saved_status(project,steps,inherited):
    from .turn_evidence import fresh
    latest = next((data for _,step,data in reversed(list(fresh(steps,inherited))) if _saved(step)),None)
    if not latest:
        return
    saved = f"已保存调研报告 {PATH}（{latest['key']} v{latest['version']}）。"
    retry = saved+'无法核实当前版本的交接状态，请刷新工序并核对报告。'
    try:
        current = check_handoff(project)
    except (OSError,ValueError,KeyError):
        return retry
    if current['status']=='blocked':
        return saved+'交接受阻。'+'、'.join(current['requires'][:2])
    if current.get('sha256')!=latest['draft']['sha256'] or 'confirmation_stage' not in current:
        return retry
    signed = '两份文档已同版签认。' if current['joint_signed'] else '待两份文档同版签认。'
    return saved+f"调研稿已交给 {current['confirmation_stage']} 需求确认，"+signed


def draft_answer(question,step):
    """Close a single-document request with its real write result. Leave compound work open."""
    if not re.fullmatch(r'(?:请|你|帮我|请帮我)?(?:做完|完成|补齐|生成|保存|写|重写|重新写)(?:一份)?'
                        r'(?:P\d+)?(?:调研和可行性分析|调研|可行性分析|参考与对标|对标|参考)?(?:报告|文档|草稿|材料|refs/refs\.md)?(?:嘛|吧)?'
                        r'(?:[，,]在干什么)?[。？！!?]*',re.sub(r'\s+','',question or ''),re.I):
        return None
    if _saved(step):
        return f"已保存调研报告 {PATH}。"
