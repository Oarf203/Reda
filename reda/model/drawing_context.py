"""Bind drawing claims to the current validated draft, not a file-search hit."""
import re

from reda.schematic import draft


def refresh(project, context):
    view = draft.head(project)
    if view is None:
        context.pop('current_draft',None)
    else:
        context['current_draft'] = view
    return view


def verify(result, view):
    """Reject explicit mismatches. A matching label is not verification of connectivity."""
    if result.get('reason'):
        return
    view = view or {}
    answer = result['answer'].split('\n\n执行回执\n',1)[0]
    conflict = False
    # Keep "old ..., current ..." comparisons local to their respective clauses.
    for line in re.split(r'[。！？；;\n]|[，,]\s*(?=当前|目前|最新|现在|旧版|历史|另存)',answer):
        current = re.search(r'当前|目前|最新|现在',line)
        if not current and re.search(r'旧版|旧图|历史|原先|之前|另存.*L0|L0.*另存',line,re.I):
            continue
        hashes = re.findall(r'schematic-drafts[/\\]([a-f0-9]{8,64})',line,re.I)
        if any(not view.get('sha256','').startswith(h.lower()) for h in hashes):
            conflict = True
        if view.get('level')!='L1' or not (hashes or re.search(r'L1|接线草图|逻辑草图',line,re.I)):
            continue
        if re.search(r'拟|计划|改为|从.+到',line):
            continue
        for field,unit in [('pins',r'pins?\b|引脚'),('nets',r'nets?\b|网络')]:
            for match in re.finditer(r'(?<![a-z0-9_.])([0-9]{1,6})\s*(?:个\s*)?(?:逻辑)?(?:'+unit+')',line,re.I):
                # A package pin count is not the total for the drawing.
                if field=='pins' and re.search(r'(?:封装|芯片|器件|(?:U|IC|J)\d+)\s*(?:有|为|含)?\s*$',line[:match.start()]):
                    continue
                if int(match[1])!=view[field]:
                    conflict = True
    if conflict:
        label = ('当前 '+view['level']+' · '+view['sha256'][:12] if 'sha256' in view
                 else '无法核对当前草图，请重新绘制')
        if 'pins' in view:
            label += f" · {view['pins']} 个引脚 / {view['nets']} 个网络"
        suffix = result['answer'][len(answer):]
        result.update(reason='drawing_conflict',status='unverified',
                      answer='图纸版本或数量与当前索引不符，已拦下旧结论。'+label+'。草图未验证，不能据此投板。'+suffix)
