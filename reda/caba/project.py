"""T-16. Re-read current artifacts instead of promoting an imported verdict."""
from pathlib import Path
from reda.core.digest import fingerprint
from reda.pipeline import progress


def _native(project, board, snapshot):
    """A generic P8 state cannot bind a DRC to a particular engineering copy."""
    from reda.pcb.service import load, saved_drc
    if not isinstance(board,dict) or set(board)-{'source','snapshot','drc'}:
        raise ValueError('板级复核仅接受 source、snapshot 及可选 drc 回执路径')
    model, _, _, _ = load(project,board['source'],board['snapshot'],{})
    folder = Path(board['source']).parent
    inputs = {(folder/name).as_posix():digest for name,digest in model['files'].items()}
    result = (saved_drc(project,board['drc'],model,inputs)
              if board.get('drc') else dict(status='UNVERIFIED'))
    if snapshot is not None:
        for path,digest in inputs.items():
            snapshot.pin_input(path,digest)
    return dict(result, source=board['source'], snapshot=model['snapshot'], inputs=inputs)


def _revision(report,native):
    return fingerprint([report['revision'],native])


def current_revision(project,snapshot):
    """Same inputs as a project review without an optional board or DRC."""
    report = progress.report(project,mode='manufacturing',snapshot=snapshot)
    return _revision(report,dict(status='UNVERIFIED'))


def review(project, params, snapshot):
    if project is None or set(params)-{'revision','board'}:
        raise ValueError('只接受上次复核的 revision 和可选 board 版本')
    report = progress.report(project,mode='manufacturing',snapshot=snapshot)
    native = _native(project,params['board'],snapshot) if 'board' in params else dict(status='UNVERIFIED')
    revision = _revision(report,native)
    stale = 'revision' in params and params['revision'] != revision
    cards = []
    stages = {s['key']:s for s in report['stages']}
    for row in stages.values():
        if row['verification']=='PASS' and row['scope']!='logical_draft':
            continue
        parent = stages.get(row['blocked_by'])
        missing = progress.required_inputs(row)
        hint = row.get('document',{}).get('hint')
        review = row.get('document') and row['ready'] and not missing and not hint
        reason = ('前置未通过：'+parent['number']+' '+parent['name'] if parent else
                  '暂不可签认' if hint else
                  '交付物已变化' if row['changed'] else '文件缺失' if missing else
                  '正文已就绪，待人工评审' if review else
                  '逻辑草案不能用于制造' if row['scope']=='logical_draft' else '缺少本版验收')
        action = ('先复核 '+parent['number'] if parent else
                  hint if hint else
                  '在副本重开并重新导出原生 DRC' if row['key']=='P8' else
                  '补充试样、工况和首件实测记录，提交人工复核' if row['key']=='P11' else
                  '恢复工序并重新复核' if row['execution']=='skipped' else
                  '准备调研和可行性分析报告，直接交给需求确认' if row['key']=='P1' else
                  '一次核对调研和需求并签认' if row['key']=='P0' and review else
                  '汇总调研结果，询问用户并整理需求规格' if row['key']=='P0' else
                  '在本工序核对正文并人工签认，系统自动生成签认记录' if review else
                  '准备正文 '+row['document']['file']+' 后提交人工评审' if row.get('document') else
                  '补齐交付物并重新签认' if row['approval']=='pending' else '核对当前版本并重新运行检查')
        cards.append(dict(key=row['key'], number=row['number'], title=row['name'], reason=reason,
                          next=action, changed=row['changed'], missing=missing, revision=row['revision'],
                          affects=[s['number'] for s in stages.values() if s['blocked_by']==row['key']],
                          approval=row['approval'], verification=row['verification']))
    blocked = bool(cards or report['review_warnings'] or native['status']!='PASS')
    warnings = list(report['review_warnings'])
    if native['status']!='PASS':
        warnings.append('尚无匹配当前板、文档和版本的原生 DRC 通过回执')
    return dict(status='STALE' if stale else 'BLOCKED' if blocked else 'PENDING_REVIEW',
                authorized=False, revision=revision, cards=cards, warnings=warnings,
                next_check=report['next_check'], stop='snapshot_changed' if stale else 'manual_review',
                drc_stage=stages.get('P8',{}).get('verification','UNVERIFIED'),
                native_drc=native['status'], board=native, first_article=report['sample'],
                measurements='UNVERIFIED', production='BLOCKED',
                scope='仅复核工序文件与签认；不代替原生复验、实测或放行')
