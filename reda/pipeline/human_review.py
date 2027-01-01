"""Desktop-only review. Requirements and their research report share one signature."""
from datetime import datetime, timezone

from reda.core.arguments import reject_if, require
from reda.core import security
from reda.core.digest import file_sha, policy_digest, sha
from reda.core.jsonio import store
from reda.core.locks import writer
from reda.core.preferences import preferences
from reda.pipeline import progress, shared, stages
from reda.pipeline.evidence import REPORT, SAMPLE_HOLD, read_review_body, sample_on_hold
from reda.pipeline.shared_drafts import checked_path
from reda.pipeline import templates


def _reviewable(project, stage):
    security.deny_if(security.ACTIVE.get() is not None or stage not in stages.IDS, '仅允许桌面评审人核对内置工序文档')
    reject_if(stage==stages.catalog.RESEARCH, '调研报告直接交给需求确认，请在需求确认中一次核对两份文档并签认')
    template = templates.builtin_for(stage)
    security.deny_if(not template or template['rule']['kind']!='review', '自动检查工序不能由人工签认替代')
    reject_if('check_review' in preferences(project,stage)['disabled'], '评审检查插件已停用')
    state = progress.report(project)
    step = next((s for s in state['stages'] if s['key']==stage),None)
    require(step and step['ready'], '请先核对上游、已通过或停用的工序')
    name, signoff = stages.card_for(project,stage)['rule']['files']
    reject_if([name,signoff]!=template['rule']['files'] or signoff!=f'reviews/{stage}.json', '评审文件与内置模板不匹配')
    binding = {}
    if stage in stages.IDS[5:] and (project/'native-schematic.json').exists():
        from reda.schematic.workflow import inspect, POINTER
        proof = inspect(project)
        binding['native_revision'] = proof['artifacts'][POINTER]
        if stage=='P5':
            name = proof['bom']
            reject_if(name!=step['document']['file'], '原生物料版本已变化，请刷新后重新评审')
    raw,text = read_review_body(project,name)
    if sample_on_hold(name,raw):
        raise ValueError(SAMPLE_HOLD)
    if stage in ('P6','P7','P10'):
        from reda.pipeline import board_evidence
        parent = stages.read_stage(project,'P8') if stage=='P10' and 'P8' in stages.catalog.ids(project) else None
        details, attached = board_evidence.verify(project,stage,text,parent)
        if attached:
            binding.update(details,attachments_revision=policy_digest(attached))
    previous = checked_path(project,signoff)
    reject_if(previous.exists() and (not previous.is_file() or previous.stat().st_size>65536), '签认文件异常，请人工核对')
    old = file_sha(previous) if previous.exists() else None
    inputs, pending = shared.inputs(project,stage)
    if pending:
        raise ValueError('请先复核变更：'+'、'.join(pending))
    review = dict(stage=stage,number=step['number'],file=name,signoff=signoff,previous=old,
                  inputs_revision=policy_digest(inputs),**binding,
                  artifact_sha256=sha(raw),upstream_revision=step['upstream_revision'])
    extra = {}
    if stage==stages.catalog.REQUIREMENTS:
        upstream = next((s for s in state['stages'] if s['key']==stages.catalog.RESEARCH),None)
        report,body = read_review_body(project,REPORT)
        digest = sha(report)
        reject_if(not upstream or upstream['verification']!='PASS' or
                  upstream['revision']!=policy_digest({REPORT:digest}), '调研报告已变化，请刷新后一起核对两份文档')
        review['research_sha256'] = digest
        extra['research'] = dict(file=REPORT,number=upstream['number'],content=body,sha256=digest)
    revision = policy_digest([review,inputs,stages.card_hash(project,stage,stages.CARDS)])
    return dict(review,revision=revision,content=text,**extra)


def preview(project,stage):
    return _reviewable(project,stage)


def submit(project,stage,data):
    security.deny_if(security.ACTIVE.get() is not None, '模型不能代替人工签认')
    if not isinstance(data,dict) or set(data)!={'reviewer','approved','revision'} or data['approved'] is not True:
        raise ValueError('请明确同意签认当前版本')
    name = data['reviewer']
    require(isinstance(name,str) and 1<=len(name.strip())<=80 and name.isprintable(), '请填写评审人姓名')
    checked_path(project,'.pipeline/locks/write.lock',internal=True)
    with writer(project):
        current = _reviewable(project,stage)
        reject_if(current['revision']!=data['revision'], '文档、前置证据或签认已变化，请重新评审')
        path = checked_path(project,current['signoff'])
        path.parent.mkdir(parents=True,exist_ok=True)
        checked_path(project,current['signoff'])
        old = current['previous']
        if old:
            backup = checked_path(project,f'.pipeline/review-history/{stage}/{old}.json',internal=True)
            backup.parent.mkdir(parents=True,exist_ok=True)
            if not backup.exists():
                with backup.open('xb') as out:
                    out.write(path.read_bytes())
            reject_if(file_sha(backup)!=old or file_sha(path)!=old, '旧签认已变更，未覆盖')
        elif path.exists():
            raise ValueError('已有新的签认，请刷新')
        security.checkpoint()
        joint = {k:current[k] for k in ('research_sha256','inputs_revision','native_revision',
                                      'attachments_revision') if k in current}
        store(path,dict(reviewer=name.strip(),approved=True,artifact_sha256=current['artifact_sha256'],**joint,
                        upstream_revision=current['upstream_revision'],
                        reviewed_at=datetime.now(timezone.utc).isoformat(),previous=old))
    # The ordinary gate re-reads both files and verifies every upstream dependency.
    # The signature alone must never assign a passed state.
    return stages.run(project,stage)
