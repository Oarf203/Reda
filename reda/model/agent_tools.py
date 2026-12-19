"""Agent-facing adapters. Existing application and hardware services own their gates."""
from inspect import signature
from reda.model.receipts import summarize

from reda.core import security
from reda.core.contracts.operations import TOOLS as BASE_TOOLS, WORKFLOWS, SKILL_TOOLS

TOOLS = dict(BASE_TOOLS)
from reda.core.arguments import InvalidArguments
from reda.model import agent_workspace as workspace


def register_hardware():
    from reda.hardware_ir.service import TOOLS as hardware
    for op,(action,handler) in hardware.items():
        # Direct arbitrary patches must go through reviewed H-05. No model restore of engineering data.
        if op in ('apply','restore'):
            continue
        fields = str(signature(handler)).replace('project, ','')
        if op in ('extract_module','save_module'):
            fields = '(source, snapshot, refs, name, ports?, license?, records?, rules?)'
        TOOLS['hardware_'+op] = (action,'params',f'Hardware IR {op}{fields}。params 为 JSON 对象字符串。',False)


def execute(project,actor,name,args,snapshot,directory):
    if actor!='project':
        raise security.AccessDenied('需要项目主代理')
    active = security.ACTIVE.get()
    if active and (security.key(active[0])!=security.key(project) or active[1]!=actor):
        raise security.AccessDenied('代理身份不匹配')
    with security.session(project,actor):
        if name.startswith(('workflow_','hardware_')):
            try:
                params = workspace.parse_json(args['params']) if 'params' in args else args
                if not isinstance(params,dict):
                    raise ValueError
            except ValueError as exc:
                raise InvalidArguments('params 必须为无重复键的 JSON 对象字符串') from exc
            if name=='workflow_materialize':
                from reda.model.agent_tasks import materialize
                if set(params)!={'evidence_id'} or not isinstance(params['evidence_id'],str):
                    raise InvalidArguments('需要原始证据编号')
                return materialize(project,actor,**params)
            if name=='workflow_verify' and 'receipt_id' in params:
                from reda.model.agent_tasks import previous
                if 'receipt' in params or not isinstance(params['receipt_id'],str):
                    raise InvalidArguments('需要唯一的回执')
                _,params['receipt'] = previous(project,actor,params.pop('receipt_id'),{'workflow_apply'})
            if name.startswith('hardware_'):
                from reda.hardware_ir.service import execute as hardware
                result = hardware(project,name.removeprefix('hardware_'),params,actor=actor)
                if name in ('hardware_inspect_hardware','hardware_verify_design') and result.get('files'):
                    from pathlib import Path
                    folder = Path(params['source']).parent
                    for path,digest in result['files'].items():
                        snapshot.pin_input((folder/path).as_posix(),digest)
            else:
                from reda.application import run
                result = run(project,name.removeprefix('workflow_'),params,actor=actor)
            return result if isinstance(result,dict) else dict(items=result)
        if name=='research_search':
            from reda.references.research import search
            return search(project,actor,**args)
        with security.guard(project,actor,security.classify(name),name,args):
            if name in SKILL_TOOLS:
                from reda.skill_engine.runtime import execute as skill
                return skill(project,actor,name,args)
            if name=='delegate_parallel':
                from reda.model.jobs import parallel
                return parallel(project,workspace.parse_json(args['tasks']),directory)
            if name=='job_result':
                from reda.model.jobs import result_page
                return result_page(project,**args)
            if name.startswith('evidence_'):
                from reda.model.agent_tasks import evidence
                return evidence(project,actor,name,**args)
            if name=='file_read':
                return workspace.page(*workspace.read(project,args['path'],snapshot),args.get('offset',0))
            if name=='file_search':
                return workspace.search(project,snapshot=snapshot,**args)
            if name.startswith('draft_'):
                return workspace.draft(project,actor,name,**args)
            if name=='python_calc':
                return workspace.calculate(args['code'])
            raise InvalidArguments('未注册的工程能力')
