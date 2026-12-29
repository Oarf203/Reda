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
    TOOLS['hardware_module_plan'] = ('analysis','params',
        '预览参数化阻容副本。params 为 JSON 字符串，含已验证模块的 key 和参数对象 values。'
        '公式与范围从模块 rules.parameters 读取。只读，候选须另行授权。',False)
    TOOLS['hardware_engineering_check'] = ('analysis','params',
        '分层复验。params 为 JSON 字符串，含 source、snapshot，可选 options、simulation、system、'
        'inverter {file:本版配置路径,measurements:可选实测报告路径}。主机仿真不代替实测。',False)
    TOOLS['hardware_pcb_plan'] = ('analysis','params',
        '预览 PCB 布局布线。params 为 JSON 字符串，含 source、snapshot、可选 options。'
        '同步空板自动四层使用 options={"autoboard":"board-constraints.json"}，按项目根约束输出 plan_id。'
        'options.engines 可用 ["astar","channel"]。electrical 规则含 kind、source 及 '
        'isolation 的 area、loop 的 refs 和 max_mil 或 sense 的 net 和 max_mil。',False)
    TOOLS['hardware_pcb_apply'] = ('copy','params',
        '按预览生成候选副本。params 为 JSON 字符串，传相同 source、snapshot、options 和预览的 plan_id。'
        '自动四层会后台重铺、原生 DRC、导出核对。不会改变源板或签认生产。',False)
    TOOLS['hardware_screen_parts'] = ('analysis','params',
        '候选料手册复核。params 为 JSON 字符串，含 source、snapshot、ref 和 candidates 料号列表。'
        '按项目报价、封装、引脚与复核过的手册供电范围筛选。',False)
    TOOLS['hardware_system_check'] = ('analysis','params',
        '整机接口复核。params 为 JSON 字符串，含 source、snapshot、system {required:必需模块列表、'
        'modules:模块到位号列表、links:网络到 {kind:power或signal,driver:位号.引脚,voltage:[下限,上限],'
        'loads:接收引脚到电压区间,basis:依据}}。可选 candidate、candidate_snapshot 和 reviews '
        '复核项到 {refs,nets,after,stage_key,evidence}，用于换件影响分析。', False)


def execute(project,actor,name,args,snapshot,directory):
    if actor!='project':
        raise security.AccessDenied('需要项目主代理')
    active = security.ACTIVE.get()
    if active and (security.key(active[0])!=security.key(project) or active[1]!=actor):
        raise security.AccessDenied('代理身份不匹配')
    with security.session(project,actor):
        if name=='schedule_stages':
            from reda.model.jobs import schedule_stages
            return schedule_stages(project,args['tasks'],directory,args.get('batch'))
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
                if name=='hardware_pcb_apply' and result.get('engine')=='autoboard':
                    from .board_tools import pin_candidate
                    pin_candidate(snapshot,result)
                if name in ('hardware_system_check','hardware_screen_parts','hardware_module_plan',
                            'hardware_pcb_compare','hardware_pcb_plan','hardware_pcb_apply',
                            'hardware_engineering_check','hardware_engineering_native'):
                    for path,digest in result.get('inputs',{}).items():
                        snapshot.pin_input(path,digest)
                if name in ('hardware_inspect_hardware','hardware_verify_design','hardware_engineering_check',
                            'hardware_pcb_plan') and result.get('files'):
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
                return parallel(project,workspace.parse_json(args['tasks']),directory,args.get('batch'))
            if name in ('engineering_sweep','engineering_compare'):
                from reda.checks import study
                operation = study.sweep if name=='engineering_sweep' else study.compare
                return operation(workspace.parse_json(args['params']))
            if name=='engineering_decide':
                from reda.caba import evaluate
                return evaluate(workspace.parse_json(args['params']),project=project,actor=actor,snapshot=snapshot)
            if name=='engineering_progress':
                from reda.pipeline.progress import report
                return report(project,snapshot=snapshot,**args)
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
            if name in ('sim_plan','sim_run','sim_status','sim_read'):
                from reda.simulation import report
                try:
                    params = workspace.parse_json(args['params']) if 'params' in args else dict(args)
                except ValueError as exc:
                    raise InvalidArguments('params 必须为无重复键的 JSON 对象字符串') from exc
                if not isinstance(params,dict):
                    raise InvalidArguments('params 必须为 JSON 对象')
                if name=='sim_plan':
                    return report.plan(project,actor,params)
                if name=='sim_run':
                    return report.execute(project,actor,params)
                if name=='sim_status':
                    if params.get('run_id'):
                        return report.check(project,actor,params['run_id'])
                    return report.list_runs(project,actor)
                if not params.get('run_id'):
                    raise InvalidArguments('缺少仿真记录编号')
                return report.read(project,actor,params['run_id'],params.get('file','result.json'))
            raise InvalidArguments('未注册的工程能力')
