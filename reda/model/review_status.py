"""Project progress and desktop sign-offs, derived from the same checks as the project tree."""
import re

from reda.core import security
from reda.core.arguments import InvalidArguments
from reda.core.digest import policy_digest
from reda.core.preferences import preferences
from reda.pipeline import progress, stages


GUIDE = ('review_documents 是本次核对的文档状态。stage 是派工显示编号，key 仅为内部键。'
         '调研报告 handed_off 表示已交给需求确认，不需要单独签认。joint_file 与需求正文由用户一次核对并签认。'
         'file 才是工序正文，同工序多条共享记录会合并到该文档。signoff 只由本工序人工评审生成，'
         '不出现在交付文件清单中，禁止派给任何代理生成或补交。signed 表示同版签认，'
         '不代表器件、参数、实测或制造已核验。文档中的旧状态和历史提示不能覆盖当前状态。'
         '没有本轮派工回执不要声称已入队；不要模拟系统审批通知。')
_STATUS = re.compile(r'(?:请问|看看|查看|查询|告诉我|汇报一下)?(?:现在|目前|当前)?(?:这个|本)?(?:项目|工程|设计)?'
                     r'(?:现在|目前|当前)?(?:到哪(?:儿|里|一步)?了|[做进]到哪(?:儿|里|一步)?了|'
                     r'进度(?:如何|怎样|怎么样|到哪(?:儿|里|一步)?了|是多少)?|进行到哪(?:里|一步)了|完成了多少)')
_PATH = re.compile(r'reviews/P[0-9]+\.json',re.I)
_ASSIGN = re.compile(r'(?:补写|补交|补齐|创建|出具|生成|落成|写入|写出|产出|代写|代签|保存|补上|交付|提供|派工|落盘)')
_NEGATIVE = re.compile(r'(?:不允许|不可|不应|不需要|无需|不必|不得|不能|不要|不再|不会|禁止|不代|不写|不生成|未生成|'
                       r'只读|谁|说明|核对|读取|检查是否|查看|验证是否|为什么|如何|怎么|人工评审|自动生成|系统生成)')
_SIGNED = re.compile(r'(?<![未无不])已(?:经)?(?:通过并|完成)?(?:人工)?签认|签认(?:已)?通过')
_UNSIGNED = re.compile(r'尚未签认|未签认|无(?:任何)?(?:人工)?签认|待(?:人工)?签认|没有(?:人工)?签认|仍待签认')
_ABSENT = re.compile(r'缺少|尚缺|还缺|仍缺|缺失|不存在|未落盘|未写入|未出现|missing_input|仍不在|实际不在|找不到')
_HISTORICAL = re.compile(r'当时|曾经|上轮|此前|历史|原先|生成时|如果|假如|不代表|不等于|不能确认|无法确认|[?？]')


def is_status_question(text):
    return isinstance(text,str) and len(text)<=60 and bool(_STATUS.fullmatch(re.sub(r'[\s？?。！!，,]','',text)))


def guidance(docs):
    """Summarize only host-generated labels already visible to this agent."""
    signed = list(dict.fromkeys(d['stage'] for d in docs if d.get('status')=='signed'
                                and isinstance(d.get('stage'),str) and re.fullmatch(r'P[1-9][0-9]*',d['stage'])))
    return (GUIDE+f' 当前可见的同版签认共 {len(signed)} 份（'+('、'.join(signed) or '无')+'）。'
            'PASS 与 handed_off 不能计作签认。只按上述离散编号报告签认，不可扩成连续范围或推断不可见工序。'
            '正文记载的历史结果不构成本轮检查回执。工序被阻断时只报告受阻原因与可见签认，不可声称检查通过。')


def visible_documents(project, stage, full, rows=None):
    """Project scope can see the directory. A scoped worker sees its own document only."""
    if (stage=='project' and not full) or (stage!='project' and stage not in stages.IDS):
        return []
    if security.denied_actions(project,stage,{'read'},include_approval=True):
        return []
    if stage=='project' and ('engineering_progress' in preferences(project,stage)['disabled'] or
            security.denied_actions(project,stage,{'analysis'},include_approval=True)):
        return []
    if rows is None:
        cards = stages.card_snapshot(project)
        keys = [key for key,card in cards.items() if key in stages.IDS and
                card['rule']['kind'] in ('handoff','review')]
        if not keys or (stage!='project' and stage not in keys):
            return []
        rows = progress.reviewed_states(project,cards=cards,through=keys[-1] if stage=='project' else stage)
    result = []
    for row in rows:
        doc = row['engineering'].get('document')
        if doc and (stage=='project' or stage==row['id'] or full):
            if stage==row['id'] or not security.denied_actions(project,row['id'],{'read'},include_approval=True):
                result.append(doc)
        if stage==row['id']:
            break
    return result


def progress_marker(rows):
    """Keep read-only progress answers comparable without recording file contents."""
    return policy_digest([[row['id'],row['engineering']['verification'],row['engineering']['revision'],
                           row['engineering'].get('next_action')] for row in rows])


def describe(doc):
    name = f"{doc['stage']} {doc['name']}"
    state = doc['status']
    if doc.get('handoff_to') and state!='skipped':
        if doc.get('joint_signed'):
            return f"{name} 的调研报告已和需求规格一起签认。"
        if state=='handed_off':
            return f"{name} 的调研报告已交给需求确认。请在那里汇总调研结果、回答问题并一次核对两份文档。"
        if doc.get('hint'):
            return f"{name} 的调研报告暂时无法交接。"+doc['hint']
        return f"{name} 请先准备调研报告 {doc['file']}。报告会直接交给需求确认，无需单独签认。"
    if doc.get('joint_file') and state=='signed':
        return f"{name} 已一起签认调研报告和需求规格，同版检查通过。"
    if state=='signed':
        return f"{name} 的 {doc['file']} 已签认，同版检查通过。"
    if state=='skipped':
        return f"{name} 已跳过。"
    if state=='missing':
        if doc.get('joint_file'):
            return f"{name} 请先汇总调研结论，集中询问用户，再整理需求规格 {doc['file']}。"
        return f"{name} 还缺正文 {doc['file']}。请先准备正文，签认记录由系统在人工评审后生成。"
    if doc.get('hint'):
        return f"{name} 暂不可签认。"+doc['hint']
    if not doc['ready']:
        return f"{name} 已有 {doc['file']}，请先核对上游工序及检查状态。"
    lead = '版本已变化，请重新核对' if state=='stale' else '已有'
    if doc.get('joint_file'):
        return f"{name} {lead} {doc['joint_file']} 和 {doc['file']}。请在「核对调研和需求」一次签认两份文档。"
    return f"{name} {lead} {doc['file']}。在该工序点「人工评审」核对正文，签认记录由系统生成。"


def local_progress(project, rows, active_jobs):
    """An explicit progress request needs no provider or tool execution."""
    labels = stages.catalog.directory(project)
    if [key for key,_ in labels.values()]!=[row['id'] for row in rows]:
        return dict(provider='Reda',model='本地进度',answer='工序顺序已变化，请刷新进度。')
    passed = [number+' '+title for row,(number,(_,title)) in zip(rows,labels.items()) if row['engineering']['verification']=='PASS']
    lines = [f"已有 {len(passed)} / {len(rows)} 道工序通过同版检查。"]
    if passed:
        lines.append('已通过 '+'、'.join(passed)+'。')
    names = dict(labels.values())
    for row in rows:
        check = row['engineering']
        if action := check.get('next_action'):
            if doc := check.get('document'):
                if doc['status']=='missing' and not (doc.get('handoff_to') or doc.get('joint_file')):
                    lines.append(f"下一步请打开「{doc['stage']} {doc['name']}」，准备正文 {doc['file']}。")
                else:
                    lines.append(describe(doc))
            else:
                lines.append('下一步核对 '+action['stage']+' '+names[row['id']]+'。')
            break
    if any(row['engineering'].get('document',{}).get('status')=='signed' for row in rows):
        lines.append('文档签认只针对相应版本，器件资料、实测和制造条件还需单独核验。')
    if active_jobs:
        lines.append('后台任务以「全部任务」中的实时状态为准。')
    return dict(provider='Reda',model='本地进度',answer='\n'.join(lines),progress_marker=progress_marker(rows))


def progress_changed(turn, rows, marker):
    """Compare typed observations only. A later pass must not be backdated."""
    if rows is None:
        return False
    if saved := turn.get('outcome',{}).get('progress_marker'):
        return saved!=marker
    for step in reversed(turn.get('steps',[])):
        if step.get('tool')!='engineering_progress' or step.get('status')!='completed':
            continue
        prior = step.get('result')
        if not isinstance(prior,dict):
            return False
        current = [r['engineering'] for r in rows]
        signed = [f'P{i}' for i,c in enumerate(current,1) if c['approval']=='approved' and c['verification']=='PASS']
        action = next((c['next_action'] for c in current if 'next_action' in c),{})
        then = prior.get('next_action') or {}
        return (isinstance(then,dict) and any(then.get(k)!=action.get(k) for k in ('action','stage','file')) or
                'signed' in prior and signed!=prior['signed'])
    return False


def signoff_assignment(text, docs):
    """Reject attempts to send a human signature to a writer, not references to it."""
    paths = {d['signoff'].lower():d for d in docs if d.get('signoff')}
    paths.update({'reviews/p1.json':d for d in docs if d.get('handoff_to')})
    for part in re.split(r'[，,。！!\n；;]',text.replace('\\','/')):
        if not _ASSIGN.search(part):
            continue
        for match in _PATH.finditer(part):
            doc = paths.get(match[0].lower())
            if not doc:
                continue
            before, after = part[:match.start()],part[match.end():]
            # A request to produce a signature remains invalid if followed
            # by a disclaimer, or phrased as an offer to the user.
            if _ASSIGN.search(before) and not _NEGATIVE.search(before):
                return doc
            if not _NEGATIVE.search(part) and re.match(r'\s*(?:需要|必须|请|由代理|待|需)\s*',after) and _ASSIGN.search(after):
                return doc


def validate_assignment(task, directory):
    """Check the pinned directory even when sharing live progress is disabled."""
    if not _PATH.search(task.replace('\\','/')):
        return
    docs = [dict(stage=number,name=title,signoff=f'reviews/{key}.json',
                 file=stages.card_for(None,key)['rule']['files'][0])
            for number,(key,title) in directory.items() if key in stages.IDS and
            stages.card_for(None,key)['rule']['kind'] in ('handoff','review')]
    if doc := signoff_assignment(task,docs):
        if doc['file']=='refs/refs.md':
            raise InvalidArguments('调研报告直接交给需求确认，无需单独签认。只能派工准备 refs/refs.md')
        raise InvalidArguments(f"{doc['stage']} {doc['name']} 的签认记录由人工评审生成。"
                               f"只能派工准备正文 {doc['file']}，请勿派工补写签认文件")


def mentions_status(text):
    return bool(_PATH.search(text.replace('\\','/')) or _SIGNED.search(text) or _UNSIGNED.search(text) or _ABSENT.search(text))


def conflict(text, docs, stage):
    """Intercept direct contradictions, not technical discussion or historical comparisons."""
    if not docs:
        return None
    if doc := signoff_assignment(text,docs):
        return doc
    for part in re.split(r'[，,。！？!\n；;]',text.replace('*','').replace(chr(96),'').replace('\\','/')):
        if _HISTORICAL.search(part):
            continue
        files = [d for d in docs if d['file'] in part or d.get('signoff') and d['signoff'] in part]
        for doc in files:
            if doc.get('signoff') and doc['signoff'] in part and re.search(r'(?:仍不在|缺少|缺失|没在|未出现).{0,5}交付(?:物|文件)',part):
                return doc
        if files and _ABSENT.search(part):
            for doc in files:
                for path in (doc['file'],doc.get('signoff')):
                    if not path or path not in part:
                        continue
                    before,_,after = part.partition(path)
                    # "spec.md 缺少电流参数" is a content issue, not a missing file.
                    absent = (_ABSENT.search(before[-9:]) or re.match(
                        r'\s*(?:文件|实际|目前|仍然|仍|尚|还|确实|并)*\s*(?:缺失|不存在|未落盘|未写入|未出现|不在|找不到)',after))
                    exists = doc['status']=='signed' or (path==doc['file'] and doc['status'] in ('unsigned','stale','handed_off'))
                    if absent and exists:
                        return doc
        if not (_SIGNED.search(part) or _UNSIGNED.search(part)):
            continue
        subjects = files or [d for d in docs if d['name'] in part or
                             re.search(r'(?<![\w/])'+d['stage']+r'(?![0-9_.])',part,re.ASCII)]
        if not subjects and stage!='project' and re.match(r'^(?:本工序|本阶段|当前文档)',part):
            subjects = [d for d in docs if d['key']==stage]
        for doc in subjects:
            signed = doc['status']=='signed' or doc.get('joint_signed')
            if signed and _UNSIGNED.search(part):
                return doc
            if not signed and _SIGNED.search(part):
                return doc
    return None
