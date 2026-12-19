"""H-05: review-bound, one-shot hardware copy operations."""
from pathlib import Path
from uuid import uuid4

from reda import review
from reda.core import security
from reda.core.jsonio import load_json
from reda.hardware_ir import service
from reda.ops import edit_journal
from reda.ops.edit_journal import PendingEdit
from reda.references import analysis
from reda.references.catalog import fingerprint
from reda.requirements.spec import render
from .registry import require, catalog


def gate(report):
    require(isinstance(report,dict) and report.get('schema')=='reda.review.v1' and
            report.get('authorized') is False,'需要未授权的 H4 审查报告')
    reasons = [f['message'] for f in report['findings']]
    if report['status']!='pending_review' or not report.get('reference'):
        reasons.append('H4 未进入待人工复核状态')
    if not report.get('execution'):
        reasons.append('缺少经 H4 审查的具体副本操作，文字建议不能直接执行')
    return dict(status='blocked' if reasons else 'needs_preflight',reasons=reasons,
                review_sha256=fingerprint(report),authorized=False)


def _read(project,folder):
    path = security.safe_path(project,folder)
    require(path==project/folder and path.is_dir() and not Path(folder).anchor,'需要项目内的审查材料目录')
    def read(name):
        file = path/(name+'.json')
        require(security.safe_path(project,file)==file and file.stat().st_size<=8*1024*1024,'材料路径或大小无效')
        return load_json(file)
    return [read(k) for k in ('requirements','acceptance','execution_plan','changes','review')]


def _check(project,folder):
    req,criteria,plan,changes,report = _read(project,folder)
    refs = security.safe_path(project,'refs')
    require(refs==project/'refs' and security.safe_path(project,'spec.md')==project/'spec.md','交接路径不能是链接')
    require((project/'spec.md').read_bytes()==render(req).encode(),'项目规格已变化')
    expected = review.build(req,criteria,plan,project=project,refs=refs,changes=changes)
    require(fingerprint(report)==fingerprint(expected),'H4 报告已变化，请重新审查')
    result = gate(expected)
    require(not result['reasons'],'；'.join(result['reasons']))
    ref = review.handoff.read(refs,req)
    require(fingerprint(ref['digests'])==expected['binding']['refs_sha256'],'交接材料已变化')
    evaluated = analysis.evaluate(ref['source'],ref['evidence'],ref['query'],ref['voltage'])
    require(evaluated['reuse']=='pending_review' and not evaluated['gates'],'复用条件未满足')
    return expected,ref


def _preview(project,folder,actor):
    report,ref = _check(project,folder)
    execution = report['execution']
    source = execution['source']
    ir = service.execute(project,'inspect_hardware',dict(source=source))
    require(ir['snapshot']==execution['snapshot'],'工程版本已变化')
    require(ir['pcb'] and ref['evidence']['boards'][0]['sha256']==ir['files'][ir['pcb']],
            '工程 PCB 与拟选板证据不一致')
    for file in ref['source']['files']:
        if file['kind'] in ('project','schematic','pcb','profile','bom','netlist'):
            require(ir['files'].get(file['path'])==file['sha256'],'拟选工程附件版本不一致：'+file['path'])
    steps = [item['step'] for item in execution['operations']]
    failures = ir['baseline']['failures']
    if failures:
        pins = {pin.rsplit('.',1)[0] for step in steps if step['op']=='sync_pcb' for pin in step['pins']}
        require(set(failures)<={p+' PCB 与 ENET 引脚不一致' for p in pins},'工程存在未处理的基线冲突')
    params = dict(source=source,snapshot=ir['snapshot'],steps=steps)
    preview = service.execute(project,'preview',params)
    require(fingerprint(_check(project,folder)[0])==fingerprint(report),'预览期间审查材料已变化')
    result = dict(schema='reda.skills.v1',status='pending_approval',authorized=False,
                  review_sha256=fingerprint(report),actor=actor,project_sha256=fingerprint(security.key(project)),
                  execution=execution,stages=report['stages'],baseline=ir['baseline'],
                  changed_files=preview['changed_files'],preview_sha256=fingerprint(preview),
                  reference=report['reference']['id'],license=report['reference']['license'])
    result['request'] = fingerprint(result)
    return result,params


def _approve(project,actor,preview,epoch):
    # A broad policy grant is not evidence of human review of this specific revision.
    digest = preview['request']
    resource = 'H5 复核许可、影响和回退后仅批准一次 · '+digest+' · '+preview['execution']['source'][:90]
    return security.approve_copy_once(project,actor,resource,digest,epoch)


def _start(project,actor,preview,approval):
    operation = uuid4().hex
    source = preview['execution']['source']
    detail = dict(operation_id=operation,manifest=source,request=preview['request'],approval=approval,
                  before=preview['execution']['snapshot'],skills=[i['step']['op'] for i in preview['execution']['operations']])
    edit_journal.begin(project,actor,detail)
    return detail


_finish = edit_journal.finish
read_proposal = _read
check_proposal = _check
preview_proposal = _preview


def run(project,folder,*,request=None):
    project = Path(project).resolve(strict=True)
    active = security.ACTIVE.get()
    if active and Path(active[0]).resolve()!=project:
        raise security.AccessDenied('不能跨项目执行技能')
    actor = active[1] if active else 'project'
    with security.session(project,actor) as epoch, security.guard(project,actor,'analysis','H5 预检'):
        preview,params = _preview(project,folder,actor)
        if request is None:
            return preview
        require(request==preview['request'],'预览与当前版本不一致，需重新预览')
        require(actor=='project' or set(preview['stages'])=={actor},'禁止跨工序执行技能')
        if security.denied_actions(project,actor,{'copy','project'}):
            raise security.AccessDenied('策略禁止写入副本')
        edit_journal.ensure_clear(project,params['source'])
        approval = _approve(project,actor,preview,epoch)
        require(fingerprint(_check(project,folder)[0])==preview['review_sha256'],'审批期间审查材料已变化')
        security.checkpoint()
        detail = _start(project,actor,preview,approval)
    operation = detail['operation_id']
    try:
        security.ensure(epoch)
        with edit_journal.bind(project,detail):
            receipt = service.execute(project,'apply',params,actor=actor)
    except (security.ApprovalRequired,security.AccessDenied):
        _finish(project,detail,'denied')
        raise
    except Exception as exc:
        raise PendingEdit(operation,'副本结果待人工核对，禁止自动重发：'+operation+' · '+str(exc)) from exc
    try:
        require(receipt['status']=='PASS' and receipt['before']==params['snapshot'] and
                receipt['source'].startswith('candidates/') and receipt['snapshot']!=params['snapshot'],
                '副本回执与预览不一致')
        detail.update(candidate=receipt['source'],after=receipt['snapshot'],recovery=receipt['recovery'])
        with security.session(project,actor):
            security.ensure(epoch)
            actual = service.execute(project,'compare_design',dict(source=params['source'],candidate=receipt['source']))
            require(actual['before']==params['snapshot'] and actual['after']==receipt['snapshot'] and
                    sorted(f['key'] for f in actual['delta']['files'])==preview['changed_files'] and
                    fingerprint(actual['delta'])==fingerprint(receipt['delta']),'副本磁盘差异与预览或回执不一致')
            require(fingerprint(_check(project,folder)[0])==preview['review_sha256'],'执行期间审查材料已变化')
            security.ensure(epoch)
        _finish(project,detail,'applied')
    except Exception as exc:
        raise PendingEdit(operation,'副本回读待人工核对，禁止自动重发：'+operation+' · '+str(exc)) from exc
    return dict(schema='reda.skills.v1',status='pending_verification',authorized=False,request=request,
                operation_id=operation,review_sha256=preview['review_sha256'],receipt=receipt,
                verify=sorted({k for item in preview['execution']['operations'] for k in item['verify']}))
