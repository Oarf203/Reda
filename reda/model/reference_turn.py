"""Guide the built-in reference stage from a specification to a reviewable draft."""
import re

from .turn_diagnostics import reuse_text


PATH = 'refs/refs.md'


def writing_task(question):
    """A blocked list may be redirected once for explicit work, never for a question or a write retry."""
    text = re.sub(r'\s+','',question or '')
    if re.search('为什么|怎么|为何|[？?]|只读|不要|禁止|仅分析|只分析|不写|不保存',text):
        return False
    return bool(re.match(r'^(?:请|你|帮我|请帮我)?(?:做完|完成|补齐|生成|保存|写一份|重写|重新写)',text)
                and re.search(r'参考|对标|refs/refs\.md|重新写一份',text,re.I))


def guide(context,steps,allowed):
    visible = context.get('shared',{})
    keys = {r['key'] for r in visible.get('records',[]) if r['owner']=='P1'}
    keys.update(r[0] for r in visible.get('record_index',{}).get('heads',[]) if r[2]=='P1')
    read = any(s['tool'] in ('lookup_record','read_input') and s['status']=='completed'
               and 'spec.md' in s.get('targets',[]) and not s.get('truncated') for s in steps)
    parts = ['参考与对标的交付文档为 refs/refs.md。shared_status 只列清单，truncated 表示省略正文，重复查询不会补全。']
    if read:
        parts.append('本轮已取得 spec.md，直接根据回执继续，不要重复读取。')
    else:
        if 'read_input' in allowed:
            parts.append('可直接用 read_input(file="spec.md") 读取上游需求文件，长文按 next 续读。')
        if 'lookup_record' in allowed:
            parts.append('需要按共享记录核对时，用 lookup_record 读取已有编号一次。不要用待生成的输出路径查询记录。')
    if any(s['tool'] in ('reference_select','publish_record') and s['status']=='completed' for s in steps):
        parts.append('已有写入回执，先核对实际输出路径。不要重复提交或代签。')
    else:
        if 'reference_search' in allowed:
            parts.append('检索可追溯来源用 reference_search。')
        if 'reference_select' in allowed:
            parts.append('有实际候选时分析、对比，用户已指定或允许选择时用 reference_select 生成交接文档。')
        if 'publish_record' in allowed:
            if not keys:
                parts.append('用户要求撰写或补齐文档时，可用 publish_record，key 填 REFS，value 写对标正文，evidence 写可复核依据。'
                             '系统自动生成 refs/refs.md，key 不能填路径或上游 spec.md。')
            else:
                parts.append('已有本工序记录，修改时按其编号和当前版本提出变更，不要覆盖上游规格或另取编号重复发布。')
        parts.append('按要求、参考来源、差异和待核实项组织草稿。无可靠来源必须标明缺口，需要用户选择时直接询问，禁止编造对标结果。')
    parts.append('reviews/P1.json 由人工评审产生，不能代写。缺签认时不要反复检查。只提问或要求解释时直接答复。')
    if context.get('_reference_retry'):
        parts.append('同版清单已在回执中，刚才的重复调用没有执行。现在只选择能推进交付的一步。'
                     '缺少完整规格时可按编号读取，资料不足时明确询问。不要再列清单。')
    return '\n'+''.join(parts)


def stalled(steps,*,listed=False):
    detail = '模型再次请求同一版共享记录清单，已拦截，未重复执行。' if listed else reuse_text(steps)
    if not detail:
        detail = '本轮连续操作没有获得新证据。'
    if any(s['tool'] in ('lookup_record','read_input') and 'spec.md' in s.get('targets',[])
           and s['status']=='completed' for s in steps):
        detail += '已读到 spec.md。'
    if not any(s['tool'] in ('publish_record','reference_select') for s in steps):
        detail += '本轮还没有发起生成 refs/refs.md 的操作。下一步应核实参考来源，整理对标草稿并提交人工评审。'
    return detail


def draft_answer(question,step):
    """Close a single-document request with its real write result. Leave compound work open."""
    if not re.fullmatch(r'(?:请|你|帮我|请帮我)?(?:做完|完成|补齐|生成|保存|写|重写|重新写)(?:一份)?'
                        r'(?:P\d+)?(?:参考与对标|对标|参考)?(?:文档|草稿|材料|refs/refs\.md)?(?:嘛|吧)?'
                        r'(?:[，,]在干什么)?[。？！!?]*',re.sub(r'\s+','',question or ''),re.I):
        return None
    if step.get('status')!='completed' or step.get('truncated') or step.get('reused'):
        return None
    data = step['result']
    draft = data.get('draft') or {}
    if (step['tool']=='publish_record' and draft.get('stage')=='P1' and draft.get('path')==PATH
            and draft.get('status')=='draft' and PATH in step.get('targets',[])
            and re.fullmatch('[0-9a-f]{64}',draft.get('sha256',''))):
        return f"已保存对标草稿 {PATH}（{data['key']} v{data['version']}）。请在「参考与对标」核对来源和差异后进行人工评审，当前未签认。"
