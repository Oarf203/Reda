"""G-13. Shared, guarded H-05/H-06 adapter. No model prompts or project scripts."""
from pathlib import Path

from reda.core import security
from reda.core.contracts.operations import HARDWARE_ACTIONS
from reda.core.locks import writer
from reda.ops import driver
from .facts import changes, verify
from .system import assess, impact
from . import diff, edit, matching, modules, parameters, parts, read, synthesis


def inspect_hardware(project,source):
    return read(project,source)


def analyze_modules(project,source):
    model = read(project,source)
    return dict(snapshot=model['snapshot'],modules=modules.detect(model))


def system_check(project,source,snapshot,system,candidate=None,candidate_snapshot=None,reviews=None):
    """Check one revision, or compare two pinned revisions with the same declaration."""
    if (candidate is None)!=(candidate_snapshot is None) or (reviews is not None and candidate is None):
        raise ValueError('影响分析需同时指定候选工程及其版本')
    model = read(project,source)
    if model['snapshot']!=snapshot:
        return dict(status='BLOCKED',reason='基线工程版本变化',snapshot=model['snapshot'],authorized=False)
    result = assess(model,system)
    inputs = {}
    def pin(record):
        folder = Path(record['source']).parent
        for name,digest in record['files'].items():
            path = (folder/name).as_posix()
            edit.require(inputs.setdefault(path,digest)==digest,'工程文件版本冲突')
    pin(model)
    if candidate is not None:
        other = read(project,candidate)
        if other['snapshot']!=candidate_snapshot:
            return dict(status='BLOCKED',reason='候选工程版本变化',snapshot=other['snapshot'],authorized=False)
        pin(other)
        new = assess(other,system)
        result = dict(schema='reda.system.comparison.v1',before=result,after=new,
                      snapshot=snapshot,candidate_snapshot=candidate_snapshot,
                      revision=result['revision'],status=new['status'],authorized=False)
        if reviews is not None:
            result['impact'] = impact(model,other,reviews)
            if result['impact']['recheck'] and result['status']=='PASS':
                result.update(status='UNVERIFIED',reason='变更影响项待复核')
        edit.require(read(project,source)['snapshot']==snapshot,'对比期间基线变化')
    return dict(result,inputs=inputs)


def extract_module(project,source,snapshot,**params):
    model = read(project,source)
    edit.require(snapshot==model['snapshot'],'模块来源版本已变化')
    return modules.extract(model,**params)


def save_module(project,**params):
    with writer(project):
        item = extract_module(project,**params)
        security.checkpoint()
        return modules.save(project,item)


def verify_design(project,source,snapshot):
    model = read(project,source)
    return verify(model, snapshot)


def verify_format(project,source,snapshot):
    model = read(project,source)
    edit.require(model['snapshot']==snapshot and model['pcb'],'工程版本不符或缺少 PCB')
    file = (project/source).parent/model['pcb']
    security.checkpoint()
    result = driver.call('format','validate','--file',file,'--max-problems','100')
    edit.require(isinstance(result,dict) and type(result.get('ok')) is bool,'CLI 返回格式无效')
    edit.require(read(project,source)['snapshot']==snapshot,'格式检查期间文件变化')
    return dict(status='PASS' if result['ok'] else 'FAIL',scope='PCB 文件格式',
                snapshot=snapshot,summary=result.get('summary'),problems=result.get('problems',[]),
                authorized=False)


def compare_design(project,source,candidate):
    a,b = read(project,source),read(project,candidate)
    return dict(**changes(a,b),
                baseline=a['baseline'],candidate=b['baseline'])


def preview(project,source,snapshot,steps):
    model = read(project,source)
    edit.require(model['snapshot']==snapshot and model['pcb'],'缺少同版 PCB')
    root = (project/source).parent
    rev = edit.Revision(root,model)
    files = rev.generate(steps)
    edit.require(files and edit.inventory(root)==model['files'],'生成预览时版本变化或没有改动')
    return dict(snapshot=snapshot,changed_files=sorted(files),operations=[s['op'] for s in steps],
                expected_components=rev.expected,authorized=False)


def pcb_plan(project,source,snapshot,options=None):
    from reda.pcb import run
    return run('pcb_plan',project,source=source,snapshot=snapshot,options=options)


def pcb_apply(project,source,snapshot,plan_id,options=None):
    from reda.pcb import run
    return run('pcb_apply',project,source=source,snapshot=snapshot,plan_id=plan_id,options=options)


def pcb_compare(project,source,snapshot,other,options=None,drc_reports=None):
    from reda.pcb import run
    return run('pcb_compare',project,source=source,snapshot=snapshot,other=other,options=options,
               drc_reports=drc_reports)


def pcb_export(project,source,snapshot,options=None):
    from reda.pcb import run
    return run('pcb_export',project,source=source,snapshot=snapshot,options=options)


def pcb_drc(project,source,snapshot):
    from reda.pcb.native import check
    return check(project,source,snapshot)


def pcb_ibom(project,source,snapshot,options=None):
    from reda.pcb import run
    return run('pcb_ibom',project,source=source,snapshot=snapshot,options=options)


def pcb_dfm(project,source,snapshot,options=None):
    from reda.pcb import run
    return run('pcb_dfm',project,source=source,snapshot=snapshot,options=options)


def schematic_plan(project,source,snapshot,groups):
    from .sheets import run
    return run(project,source,snapshot,groups)


def schematic_apply(project,source,snapshot,groups,plan_id):
    from .sheets import run
    edit.require(isinstance(plan_id,str),'缺少原理图计划')
    return run(project,source,snapshot,groups,plan_id)


def engineering_check(project,source,snapshot,options=None,simulation=None,system=None,inverter=None):
    from reda.pcb.joint import verify
    return verify(project,source,snapshot,options,simulation,False,system=system,inverter=inverter)


def engineering_native(project,source,snapshot,options=None,simulation=None,system=None,inverter=None):
    from reda.pcb.joint import verify
    return verify(project,source,snapshot,options,simulation,True,system=system,inverter=inverter)


_HANDLERS = {
    'synthesis_plan': synthesis.plan,
    'synthesis_publish': synthesis.publish,
    'inspect_parts': parts.inspect,
    'screen_parts': parts.screen,
    'match_modules': matching.match,
    'engineering_check': engineering_check,
    'engineering_native': engineering_native,
    'schematic_plan': schematic_plan,
    'schematic_apply': schematic_apply,
    'pcb_plan': pcb_plan,
    'pcb_apply': pcb_apply,
    'pcb_compare': pcb_compare,
    'pcb_export': pcb_export,
    'pcb_drc': pcb_drc,
    'pcb_ibom': pcb_ibom,
    'pcb_dfm': pcb_dfm,
    'inspect_hardware': inspect_hardware,
    'analyze_modules': analyze_modules,
    'module_plan': parameters.plan,
    'module_apply': parameters.apply,
    'system_check': system_check,
    'extract_module': extract_module,
    'save_module': save_module,
    'search_modules': modules.search,
    'get_module': modules.load,
    'compose_modules': modules.compose,
    'compare_design': compare_design,
    'verify_design': verify_design,
    'verify_format': verify_format,
    'preview': preview,
    'apply': edit.apply,
    'restore': edit.restore,
}
if _HANDLERS.keys() != HARDWARE_ACTIONS.keys():
    raise RuntimeError('Hardware IR handler and permission sets differ')
TOOLS = {name: (HARDWARE_ACTIONS[name], handler) for name, handler in _HANDLERS.items()}



def execute(project,name,params,*,actor='project'):
    """Raise on invalid inputs or denied permission. Verification scope is explicit."""
    project = Path(project).resolve()
    if name not in TOOLS or not isinstance(params,dict):
        raise ValueError('未知硬件操作或请求参数无效')
    state = project/'.pipeline'
    if state.resolve()!=state or not (state/'P0.json').is_file():
        raise ValueError('需要已初始化的 Reda 项目')
    active = security.ACTIVE.get()
    if active:
        if Path(active[0]).resolve()!=project:
            raise security.AccessDenied('不能跨项目操作')
        actor = active[1]
    action,handler = TOOLS[name]
    scope = 'hardware.'+name
    paired=active and name=='pcb_apply' and isinstance(params.get('options'),dict) and 'autoboard' in params['options']
    gate=(security.pcb_candidate_guard(project,actor,scope,params,params) if paired else
          security.guard(project,actor,action,scope,params))
    with gate,security.session(project,actor):
        # Model-invoked edits need explicit project authorization in addition to copy policy.
        if active and not paired and name in ('apply','restore','pcb_apply','pcb_export','pcb_drc','schematic_apply','engineering_native','synthesis_publish','module_apply'):
            security.authorize(project,actor,'project',scope,params)
        try:
            return handler(project,**params)
        except (TypeError,KeyError,AttributeError,IndexError,StopIteration,OverflowError) as exc:
            raise ValueError(f'{name} 参数或工程记录不完整 · {exc}') from exc
