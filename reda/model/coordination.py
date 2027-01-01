"""One writer to a conversation at a time, including across desktop processes."""
from contextlib import contextmanager
from contextvars import ContextVar

from reda.core import security
from reda.core.locks import Busy, agent_lock


def active_job(db, stage, *, reconcile_project=None):
    sql = """SELECT id,state,updated FROM jobs JOIN dispatches USING(id)
        WHERE target=? AND state IN ('queued','running','approval_required','ready_to_resume')
        LIMIT 1"""
    job = db.execute(sql,(stage,)).fetchone()
    if job and reconcile_project is not None:
        from .jobs import reconcile
        reconcile(db,reconcile_project,members=(job['id'],))
        return db.execute(sql,(stage,)).fetchone()
    return job


@contextmanager
def lease(project, stage, job_id):
    from .thread_store import writer
    # Queue writers probe this same non-blocking lock inside BEGIN IMMEDIATE.
    # A foreground request entering during a queue commit must see the new row.
    with agent_lock(project,stage):
        if not job_id and stage!='project':
            with writer(project) as db:
                existing = active_job(db,stage,reconcile_project=project)
                if existing:
                    raise Busy('该工序已有后台任务 '+existing['id'][:8]+'，请先核对任务状态')
        yield


# Only steps actually observed by this invocation may survive a failed turn commit.
_CAPTURE = ContextVar('dispatch_capture',default=None)


@contextmanager
def capture():
    data = {}
    token = _CAPTURE.set(data)
    try:
        yield data
    finally:
        _CAPTURE.reset(token)


def track(steps):
    data = _CAPTURE.get()
    if data is not None:
        data['steps'] = steps


def progress_text(value):
    """Only use host-generated evidence here, never the free text of a worker."""
    if not isinstance(value,dict) or value.get('truncated'):
        return ''
    signed = value.get('signed',[])
    passed = value.get('passed',[])
    lines = []
    if signed:
        lines.append('、'.join(signed)+' 当前版本已签认，工序检查结果为通过。')
    other = [n for n in passed if n not in signed]
    if other:
        lines.append('、'.join(other)+' 同版工序检查结果为通过。')
    action = value.get('next_action') or {}
    number = action.get('stage')
    if number and action.get('hint') and (action.get('joint_file') or action.get('action') in ('clarify_requirements','recheck')
                                          or 'refs/refs.md' in action.get('missing',[])):
        lines.append(f"下一步 {number} "+action['hint'])
    elif number and action.get('action')=='human_review':
        lines.append(f"下一步请在 {number} 人工评审 {action['file']}。")
    elif number and action.get('missing'):
        lines.append(number+' 仍缺少 '+'、'.join(action['missing'])+'。')
    elif number:
        lines.append('下一步核对 '+number+'。')
    return '\n'.join(lines)


def completed_progress(question,steps):
    step = steps[-1]
    if (step['tool']=='engineering_decide' and step.get('reused') and
            sum(s.get('reused_from')==step['reused_from'] for s in steps)>=2):
        data = step['result']
        report = f"工程版本未变化，沿用第 {step['reused_from']} 步的项目复核结果。"
        card = next((c for c in data.get('cards',[]) if c.get('number')==data.get('next_check')),None)
        if card:
            report += f"\n{card['number']} {card['title']} · {card['reason']}。"
            if card.get('missing'):
                report += '缺少 '+'、'.join(card['missing'])+'。'
            report += card['next']+'。'
        return report
    if step['tool']!='engineering_progress' or step['status']!='completed':
        return
    value = step['result']
    if not isinstance(value,dict):
        return
    if len(steps)==1 and value.get('signed') and isinstance(question,str) and question.strip().rstrip('。！!') in (
            '已经确认','已确认','已签认','已经签认','已完成签认','我已签认'):
        return progress_text(value)
    if step.get('reused') and sum(s.get('reused_from')==step['reused_from'] for s in steps)>=2:
        return progress_text(value) or '工程进度未变化，请核对已有回执。'


def delivery(project,target):
    from reda.pipeline.progress import report
    try:
        if security.denied_actions(project,target,{'read'},include_approval=True):
            return dict(verification='UNVERIFIED')
        row = next(r for r in report(project)['stages'] if r['key']==target)
        result = dict(verification=row['verification'],approval=row['approval'],
                      missing=row['missing'][:4],changed=row['changed'][:4],revision=row['revision'])
        if 'document' in row:
            result['document'] = row['document']
        return result
    except (StopIteration,KeyError,ValueError,OSError):
        return dict(verification='UNVERIFIED')
