"""Project-scoped, structured entry points. The original executors own authorization."""
from pathlib import Path

from reda import acceptance, delivery, learning, planning, requirements, skills, verification
from reda.core import security
from . import capabilities
from reda.core.arguments import REFERENCE_FIELDS
from reda.core.jsonio import load_json
from reda.hardware_ir import checked, service as hardware
from reda.references import changes, service as references


def plan(project, text: str) -> dict:
    if not isinstance(text,str) or not 0<len(text.strip())<=8000:
        raise ValueError('需要 1 到 8000 字的需求')
    req = requirements.parse(text)
    from reda.caba.wish import preview
    criteria = acceptance.build(req)
    result = dict(requirements=req,acceptance=criteria,execution_plan=planning.build(req,criteria,project=project),
                  suggestions=preview(req),authorized=False)
    fields = req['fields']
    if (fields.get('inverter',{}).get('value') and fields.get('output_w',{}).get('operator')=='eq'
            and fields.get('efficiency_pct',{}).get('operator') in ('min','eq')):
        from reda.inverter.loss import budget
        result['power_budget'] = budget(fields['output_w']['value'],fields['efficiency_pct']['value'])
    return result


def propose(project, text, execution=None):
    data = plan(project,text)
    _,proposal,report = changes.prepare(project,data['requirements'],data['acceptance'],
                                        data['execution_plan'],execution=execution)
    return dict(data,changes=proposal,review=report)


def _dispatch(project,folder,task_id):
    from reda.model import jobs
    return jobs.enqueue_plan(project,folder,task_id)


def _preview(project,folder):
    return skills.run(project,folder)


def _apply(project,folder,request):
    if not isinstance(request,str) or len(request)!=64:
        raise ValueError('需要预览编号')
    return skills.run(project,folder,request=request)


def _receipt(project,receipt):
    if isinstance(receipt,str):
        path = checked(project,receipt)
        if path.suffix.lower()!='.json' or path.stat().st_size>16*1024**2:
            raise ValueError('需要项目内的 JSON 回执')
        receipt = load_json(path)
    if not isinstance(receipt,dict):
        raise ValueError('回执必须是 JSON 对象')
    return receipt


def _verify(project,folder,receipt,*,drc_file=None,check_format=False,propose=False,
            previous_folder=None,previous=None):
    receipt = _receipt(project,receipt)
    if type(propose)!=bool or type(check_format)!=bool:
        raise ValueError('复验参数无效')
    if previous is not None or previous_folder is not None:
        if propose or not isinstance(previous_folder,str) or not previous_folder:
            raise ValueError('修复复验需原回执和审查目录，不得再次提案')
        return verification.recheck(project,folder,receipt,previous_folder,_receipt(project,previous),
                                    drc_file=drc_file,check_format=check_format)
    return verification.verify(project,folder,receipt,drc_file=drc_file,check_format=check_format,propose=propose)


def _deliver(project,out,**inputs):
    report = delivery.build(project,**inputs)
    delivery.export(project,out,report,check_format=inputs.get('check_format',False))
    return report


def _catalog(project):
    return dict(capabilities=capabilities.catalog(),authorized=False)


def _inverter(project,file,measurements=None,simulate=False):
    from reda.inverter import run
    return run(project,file,measurements,simulate)


OPERATIONS = {
    'inverter': _inverter,
    'plan': plan, 'propose': propose, 'dispatch': _dispatch,
    'preview': _preview, 'apply': _apply, 'verify': _verify,
    'delivery': delivery.build, 'export': _deliver, 'check': delivery.check,
    'capture': learning.capture, 'find': learning.find, 'capabilities': _catalog,
}
ANALYSIS = frozenset(('plan','propose','preview','verify','delivery','check','find','capabilities','inverter'))


def run(project, name: str, params: dict, *, actor='project'):
    project = Path(project).resolve(strict=True)
    active = security.ACTIVE.get()
    if active:
        if security.key(active[0])!=security.key(project):
            raise security.AccessDenied('不能跨项目操作')
        actor = active[1]
    state = project/'.pipeline'
    if state.resolve()!=state or not (state/'P0.json').is_file() or not isinstance(params,dict):
        raise ValueError('需要已初始化项目和结构化参数')
    if name in REFERENCE_FIELDS:
        with security.guard(project,actor,security.classify(name),name,params):
            return references.run(project,actor,name,params)
    if name.startswith('hardware.'):
        op = name.removeprefix('hardware.')
        if op not in hardware.TOOLS or hardware.TOOLS[op][0] not in ('analysis','read'):
            raise security.AccessDenied('工作流的副本写入须经技能预览和审批')
        return hardware.execute(project,op,params,actor=actor)
    if name not in OPERATIONS:
        raise ValueError('未知工作流操作')
    if actor!='project' and name not in ('plan','find','capabilities'):
        raise security.AccessDenied('该操作需要项目主代理')
    try:
        if name in ANALYSIS:
            with security.guard(project,actor,'analysis','workflow.'+name,params),security.session(project,actor):
                return OPERATIONS[name](project,**params)
        return OPERATIONS[name](project,**params)
    except (TypeError,KeyError,IndexError,AttributeError) as exc:
        raise ValueError('工作流输入或材料不完整：'+str(exc)) from exc
