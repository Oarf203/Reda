"""Guide research from the user's idea to a feasibility report and a joint review."""
import re

from .turn_diagnostics import reuse_text


PATH = 'refs/refs.md'


def research_input(project,snapshot):
    """Validate the same report and source permissions for excerpts and paged reads."""
    from reda.core import security
    from reda.core.digest import sha
    from reda.pipeline import catalog, shared, stages
    from reda.pipeline.evidence import read_review_body
    key = catalog.RESEARCH
    if security.denied_actions(project,key,{'read'},include_approval=True):
        raise security.AccessDenied('调研工序未允许读取报告，请先核对其读取权限')
    if key not in catalog.ids(project) or stages.is_skipped(project,key):
        raise ValueError('调研工序已停用，请先恢复调研')
    versions,pending = shared.current_inputs(project,key)
    if pending:
        raise ValueError('请先在调研工序复核共享输入的变化')
    raw,body = read_review_body(project,PATH)
    digest = sha(raw)
    if snapshot is not None:
        snapshot.pin_input(PATH,digest)
        snapshot.dependencies.setdefault(key,(versions,pending))
    return digest,body


def handoff(project,stage,documents,snapshot):
    """Attach only the declared, readable input of a foreground requirements turn."""
    from reda.core import security
    from reda.core.preferences import preferences
    from reda.pipeline import catalog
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


def draft_answer(question,step):
    """Close a single-document request with its real write result. Leave compound work open."""
    if not re.fullmatch(r'(?:请|你|帮我|请帮我)?(?:做完|完成|补齐|生成|保存|写|重写|重新写)(?:一份)?'
                        r'(?:P\d+)?(?:调研和可行性分析|调研|可行性分析|参考与对标|对标|参考)?(?:报告|文档|草稿|材料|refs/refs\.md)?(?:嘛|吧)?'
                        r'(?:[，,]在干什么)?[。？！!?]*',re.sub(r'\s+','',question or ''),re.I):
        return None
    if step.get('status')!='completed' or step.get('truncated') or step.get('reused'):
        return None
    data = step['result']
    draft = data.get('draft') or {}
    if (step['tool']=='publish_record' and draft.get('stage')=='P1' and draft.get('path')==PATH
            and draft.get('status')=='draft' and PATH in step.get('targets',[])
            and re.fullmatch('[0-9a-f]{64}',draft.get('sha256',''))):
        return f"已保存调研报告 {PATH}（{data['key']} v{data['version']}）。请进入「需求确认」查看调研摘要、回答关键问题，最后一次核对调研和需求。"
