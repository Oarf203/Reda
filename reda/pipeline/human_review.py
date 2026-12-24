"""Local desktop review of the four pre-schematic text documents, never a model tool."""
from datetime import datetime, timezone

from reda.core import security
from reda.core.digest import policy_digest, sha
from reda.core.jsonio import store
from reda.core.locks import writer
from reda.core.preferences import preferences
from reda.pipeline import progress, shared, stages
from reda.pipeline.shared_drafts import checked_path, targets


def _reviewable(project, stage):
    if security.ACTIVE.get() is not None or stage not in stages.IDS[:4]:
        raise security.AccessDenied('仅允许桌面评审人核对需求、参考、架构和电源文档')
    if 'check_review' in preferences(project,stage)['disabled']:
        raise ValueError('评审检查插件已停用')
    state = progress.report(project)
    step = next((s for s in state['stages'] if s['key']==stage),None)
    if not step or not step['ready']:
        raise ValueError('请先核对上游、已通过或停用的工序')
    name, signoff = stages.card_for(project,stage)['rule']['files']
    if name!=targets(stage)[0] or signoff!=f'reviews/{stage}.json':
        raise ValueError('评审文件与内置模板不匹配')
    path = checked_path(project,name)
    if not path.is_file() or not 0 < path.stat().st_size <= 256*1024:
        raise ValueError(f'请先准备非空且不超过 256 KiB 的 {name}')
    raw = path.read_bytes()
    text = raw.decode('utf-8-sig')
    if not text.strip() or '\0' in text:
        raise ValueError('请提供可阅读的 UTF-8 文档')
    previous = checked_path(project,signoff)
    if previous.exists() and (not previous.is_file() or previous.stat().st_size>65536):
        raise ValueError('签认文件异常，请人工核对')
    old = sha(previous.read_bytes()) if previous.exists() else None
    inputs, pending = shared.inputs(project,stage)
    if pending:
        raise ValueError('请先复核变更：'+'、'.join(pending))
    review = dict(stage=stage,number=step['number'],file=name,signoff=signoff,previous=old,
                  artifact_sha256=sha(raw),upstream_revision=step['upstream_revision'])
    revision = policy_digest([review,inputs,stages.card_hash(project,stage,stages.CARDS)])
    return dict(review,revision=revision,content=text)


def preview(project,stage):
    return _reviewable(project,stage)


def submit(project,stage,data):
    if security.ACTIVE.get() is not None:
        raise security.AccessDenied('模型不能代替人工签认')
    if not isinstance(data,dict) or set(data)!={'reviewer','approved','revision'} or data['approved'] is not True:
        raise ValueError('请明确同意签认当前版本')
    name = data['reviewer']
    if not isinstance(name,str) or not 1<=len(name.strip())<=80 or not name.isprintable():
        raise ValueError('请填写评审人姓名')
    checked_path(project,'.pipeline/locks/write.lock',internal=True)
    with writer(project):
        current = _reviewable(project,stage)
        if current['revision']!=data['revision']:
            raise ValueError('文档、前置证据或签认已变化，请重新评审')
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
            if sha(backup.read_bytes())!=old or sha(path.read_bytes())!=old:
                raise ValueError('旧签认已变更，未覆盖')
        elif path.exists():
            raise ValueError('已有新的签认，请刷新')
        security.checkpoint()
        store(path,dict(reviewer=name.strip(),approved=True,artifact_sha256=current['artifact_sha256'],
                        upstream_revision=current['upstream_revision'],
                        reviewed_at=datetime.now(timezone.utc).isoformat(),previous=old))
    # The ordinary gate re-reads both files and verifies every upstream dependency.
    # The signature alone must never assign a passed state.
    return stages.run(project,stage)
